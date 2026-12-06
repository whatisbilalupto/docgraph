import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  useReactFlow,
} from "@xyflow/react";
import { apiGet } from "../api.js";
import TopicContentModal from "../components/TopicContentModal.jsx";

const ALL_EDGE_TYPES = ["INCLUDES", "XREFS", "CONREFS", "KEYREFS", "REPLACED_BY"];

const REPO_BORDER_PALETTE = [
  "#2563EB",
  "#9333EA",
  "#0891B2",
  "#EA580C",
  "#16A34A",
];

function getRepoBorderColor(repo, reposList = []) {
  if (!repo || repo === "default") return null;
  const idx = reposList.findIndex((r) => r.name === repo || r === repo);
  if (idx >= 0) return REPO_BORDER_PALETTE[idx % REPO_BORDER_PALETTE.length];
  let hash = 0;
  for (let i = 0; i < repo.length; i += 1) hash = (hash * 31 + repo.charCodeAt(i)) | 0;
  return REPO_BORDER_PALETTE[Math.abs(hash) % REPO_BORDER_PALETTE.length];
}

function getStatusAccent(status, nodeType) {
  const s = String(status || "").toLowerCase();
  if (s === "active" || s === "published") return { border: "#16A34A", bg: "#DCFCE7", text: "#166534" };
  if (s === "deprecated") return { border: "#DC2626", bg: "#FEE2E2", text: "#991B1B" };
  if (s === "needs-review" || s === "review") return { border: "#D97706", bg: "#FEF3C7", text: "#92400E" };
  if (s === "archived") return { border: "#64748B", bg: "#F1F5F9", text: "#475569" };
  return nodeType === "map"
    ? { border: "#4F46E5", bg: "#EEF2FF", text: "#3730A3" }
    : { border: "#16A34A", bg: "#DCFCE7", text: "#166534" };
}

function layoutNodes(rawNodes, startKeys = [], federatedMode = false, repoList = []) {
  const startSet = new Set(startKeys || []);
  const total = rawNodes.length;
  const cols = Math.max(4, Math.ceil(Math.sqrt(total)));
  const xGap = 240;
  const yGap = 110;

  return rawNodes.map((node, idx) => {
    const key = node.federated_key || node.node_key || node.key || String(idx);
    const status = node.status || (node.node_type === "map" ? "published" : "active");
    const accent = getStatusAccent(status, node.node_type);
    const isSeed = startSet.has(key) || startSet.has(node.node_key);
    const repoColor = federatedMode ? getRepoBorderColor(node.repo, repoList) : null;

    let x = (idx % cols) * xGap;
    let y = Math.floor(idx / cols) * yGap;
    if (isSeed && total > 1) {
      x = Math.floor((cols * xGap) / 2) - 105;
      y = 0;
    } else if (startSet.size > 0 && total > 1) {
      const angle = (2 * Math.PI * idx) / Math.max(1, total);
      const radius = Math.max(220, Math.min(540, total * 18));
      x = Math.round(420 + radius * Math.cos(angle));
      y = Math.round(300 + radius * Math.sin(angle));
    }

    const label = node.title || node.id || node.file_path || key;
    return {
      id: key,
      position: { x, y },
      data: {
        label: (
          <div className="text-left">
            <div className="flex items-center justify-between gap-1 mb-0.5">
              <span
                className="px-1.5 py-0.2 rounded-sm font-mono text-[9px] uppercase font-semibold"
                style={{ backgroundColor: accent.bg, color: accent.text }}
              >
                {node.node_type === "map" ? "MAP" : status}
              </span>
              {federatedMode && node.repo && (
                <span className="font-mono text-[9px] text-on-surface-subtle truncate max-w-[85px]">
                  {node.repo}
                </span>
              )}
            </div>
            <div className="text-xs font-semibold text-on-surface truncate">{label}</div>
            <div className="text-[10px] font-mono text-on-surface-subtle truncate">
              {node.file_path}
            </div>
          </div>
        ),
        raw: node,
      },
      style: {
        background: "#FFFFFF",
        color: "#0F172A",
        border: isSeed
          ? "2px solid #4F46E5"
          : repoColor
          ? `2px solid ${repoColor}`
          : "1px solid #E2E8F0",
        borderLeft: `4px solid ${accent.border}`,
        borderRadius: 6,
        padding: "8px 10px",
        width: 210,
        boxShadow: isSeed ? "0 0 0 2px rgba(79, 70, 229, 0.2)" : "0 1px 2px rgba(15, 23, 42, 0.05)",
      },
    };
  });
}

function layoutEdges(rawEdges) {
  return rawEdges.map((edge, idx) => {
    const src = edge.source || edge.source_key || "";
    const tgt = edge.target || edge.target_key || "";
    const et = edge.edge_type || "LINK";
    const isCrossRepo = Boolean(edge.cross_repo);
    const stroke =
      et === "CONREF" || et === "CONREFS"
        ? "#DC2626"
        : et === "REPLACED_BY"
        ? "#9333EA"
        : et === "KEYREFS"
        ? "#2563EB"
        : isCrossRepo
        ? "#D97706"
        : "#64748B";
    return {
      id: `e-${edge.id ?? idx}-${src}-${tgt}`,
      source: src,
      target: tgt,
      label: isCrossRepo ? `${et} (cross-repo)` : et,
      animated: et === "REPLACED_BY",
      style: {
        stroke,
        strokeWidth: isCrossRepo ? 2.2 : 1.5,
        strokeDasharray: isCrossRepo ? "6 4" : undefined,
      },
      labelStyle: { fontSize: 10, fill: "#475569" },
      data: edge,
    };
  });
}

export default function GraphExplorer({ initialTopicId = "", onNavigate }) {
  const { fitView, zoomIn, zoomOut } = useReactFlow();

  const [topicId, setTopicId] = useState(initialTopicId);
  const [hops, setHops] = useState(1);
  const [product, setProduct] = useState("");
  const [version, setVersion] = useState("");
  const [status, setStatus] = useState("");
  const [selectedEdges, setSelectedEdges] = useState(["INCLUDES", "XREFS", "CONREFS"]);
  const [offset, setOffset] = useState(0);
  const [federationRepos, setFederationRepos] = useState([]);
  const [federatedView, setFederatedView] = useState(false);
  const [selectedRepo, setSelectedRepo] = useState("");
  const [showCrossRepo, setShowCrossRepo] = useState(true);

  const [graphData, setGraphData] = useState({ nodes: [], edges: [], total_nodes: 0, start_keys: [] });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [selectedNode, setSelectedNode] = useState(null);
  const [modalState, setModalState] = useState({ filePath: "", mode: "view" });

  useEffect(() => {
    apiGet("/federation/repos")
      .then((res) => setFederationRepos(res.repos || []))
      .catch(() => setFederationRepos([]));
  }, []);

  useEffect(() => {
    if (initialTopicId) setTopicId(initialTopicId);
  }, [initialTopicId]);

  const fetchGraph = useCallback(
    async (overrides = {}) => {
      const qTopic = overrides.topicId !== undefined ? overrides.topicId : topicId;
      const qHops = overrides.hops !== undefined ? overrides.hops : hops;
      const qProduct = overrides.product !== undefined ? overrides.product : product;
      const qVersion = overrides.version !== undefined ? overrides.version : version;
      const qStatus = overrides.status !== undefined ? overrides.status : status;
      const qEdges = overrides.selectedEdges !== undefined ? overrides.selectedEdges : selectedEdges;
      const qOffset = overrides.offset !== undefined ? overrides.offset : offset;
      const qFed = overrides.federatedView !== undefined ? overrides.federatedView : federatedView;
      const qRepo = overrides.selectedRepo !== undefined ? overrides.selectedRepo : selectedRepo;
      const qCross = overrides.showCrossRepo !== undefined ? overrides.showCrossRepo : showCrossRepo;

      setLoading(true);
      setError("");
      try {
        let data;
        if (qFed || qRepo) {
          data = await apiGet("/federation/graph", {
            topic_id: qTopic || undefined,
            repo: qRepo || undefined,
            depth: qHops,
          });
          if (!qCross) {
            data.edges = (data.edges || []).filter((e) => !e.cross_repo);
          }
          if (qEdges.length > 0 && qEdges.length < ALL_EDGE_TYPES.length) {
            data.edges = (data.edges || []).filter((e) => qEdges.includes(e.edge_type));
          }
        } else {
          data = await apiGet("/graph", {
            topic_id: qTopic || undefined,
            hops: qHops,
            product: qProduct || undefined,
            version: qVersion || undefined,
            status: qStatus || undefined,
            edge_type: qEdges.length > 0 && qEdges.length < ALL_EDGE_TYPES.length ? qEdges.join(",") : undefined,
            limit: 200,
            offset: qOffset,
          });
        }
        setGraphData(data);
        if (data.nodes?.length > 0) {
          const seed = (data.start_keys || [])[0];
          const firstMatch =
            data.nodes.find((n) => n.node_key === seed || n.federated_key === seed) ||
            data.nodes[0];
          setSelectedNode(firstMatch);
        } else {
          setSelectedNode(null);
        }
        setTimeout(() => fitView({ padding: 0.18, duration: 200 }), 40);
      } catch (err) {
        setError(err.message || "Failed to load graph");
      } finally {
        setLoading(false);
      }
    },
    [
      topicId,
      hops,
      product,
      version,
      status,
      selectedEdges,
      offset,
      federatedView,
      selectedRepo,
      showCrossRepo,
      fitView,
    ]
  );

  useEffect(() => {
    fetchGraph({ topicId: initialTopicId || "" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialTopicId]);

  const rfNodes = useMemo(
    () =>
      layoutNodes(
        graphData.nodes || [],
        graphData.start_keys || [],
        federatedView || Boolean(selectedRepo),
        federationRepos
      ),
    [graphData, federatedView, selectedRepo, federationRepos]
  );

  const rfEdges = useMemo(() => layoutEdges(graphData.edges || []), [graphData]);

  const toggleEdgeType = (et) => {
    setSelectedEdges((prev) =>
      prev.includes(et) ? prev.filter((item) => item !== et) : [...prev, et]
    );
  };

  const handleReset = () => {
    setTopicId("");
    setProduct("");
    setVersion("");
    setStatus("");
    setSelectedEdges(["INCLUDES", "XREFS", "CONREFS"]);
    setSelectedRepo("");
    setFederatedView(false);
    setHops(1);
    setOffset(0);
    fetchGraph({
      topicId: "",
      product: "",
      version: "",
      status: "",
      selectedEdges: ["INCLUDES", "XREFS", "CONREFS"],
      selectedRepo: "",
      federatedView: false,
      hops: 1,
      offset: 0,
    });
  };

  const selectedKey = selectedNode?.federated_key || selectedNode?.node_key || selectedNode?.key;
  const incomingLinks = (graphData.edges || []).filter((e) => e.target === selectedKey);
  const outgoingLinks = (graphData.edges || []).filter((e) => e.source === selectedKey);

  return (
    <div className="flex h-full min-h-0 overflow-hidden bg-surface">
      {/* Left Collapsible Filter Rail (280px) */}
      <aside className="w-[280px] shrink-0 bg-surface border-r border-outline p-4 flex flex-col gap-4 overflow-y-auto">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-on-surface-muted">
            Filters
          </h2>
          <span className="text-[11px] font-mono tabular-nums text-on-surface-subtle">
            {graphData.nodes?.length || 0}
            {graphData.total_nodes ? ` / ${graphData.total_nodes}` : ""} nodes
          </span>
        </div>

        <label className="block">
          <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
            Topic Search
          </span>
          <input
            type="text"
            value={topicId}
            onChange={(e) => setTopicId(e.target.value)}
            placeholder="topic_id or path..."
            className="dg-input font-mono"
          />
        </label>

        <div className="grid grid-cols-2 gap-2">
          <label className="block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
              Product
            </span>
            <select
              value={product}
              onChange={(e) => setProduct(e.target.value)}
              className="dg-select w-full"
            >
              <option value="">All</option>
              <option value="NimbusX">NimbusX</option>
              <option value="NimbusX Pro">NimbusX Pro</option>
            </select>
          </label>
          <label className="block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
              Version
            </span>
            <select
              value={version}
              onChange={(e) => setVersion(e.target.value)}
              className="dg-select w-full"
            >
              <option value="">All</option>
              <option value="3.0">3.0</option>
              <option value="2.0">2.0</option>
            </select>
          </label>
        </div>

        <label className="block">
          <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Status</span>
          <select
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            className="dg-select w-full"
          >
            <option value="">All</option>
            <option value="published">Active / Published</option>
            <option value="deprecated">Deprecated</option>
            <option value="review">Needs Review</option>
            <option value="archived">Archived</option>
          </select>
        </label>

        <div>
          <div className="text-[11px] font-medium text-on-surface-muted mb-1.5">
            Relationship Edges
          </div>
          <div className="space-y-1.5">
            {ALL_EDGE_TYPES.map((et) => (
              <label key={et} className="flex items-center gap-2 text-xs font-mono text-on-surface cursor-pointer">
                <input
                  type="checkbox"
                  checked={selectedEdges.includes(et)}
                  onChange={() => toggleEdgeType(et)}
                  className="rounded border-outline text-primary focus:ring-primary"
                />
                {et}
              </label>
            ))}
          </div>
        </div>

        {/* V2 Federation Controls */}
        <div className="pt-2 border-t border-outline space-y-2">
          <label className="block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
              Repo (V2 Federation)
            </span>
            <select
              value={selectedRepo}
              onChange={(e) => {
                const val = e.target.value;
                setSelectedRepo(val);
                if (val) setFederatedView(true);
              }}
              className="dg-select w-full font-mono"
            >
              <option value="">All (Single / Local)</option>
              {federationRepos.map((r) => (
                <option key={r.name} value={r.name}>
                  {r.name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-2 text-xs text-on-surface cursor-pointer">
            <input
              type="checkbox"
              checked={showCrossRepo}
              onChange={(e) => setShowCrossRepo(e.target.checked)}
              className="rounded border-outline text-primary focus:ring-primary"
            />
            Show cross-repo edges (dashed)
          </label>
        </div>

        {/* Hop Depth */}
        <div className="pt-2 border-t border-outline">
          <div className="text-[11px] font-medium text-on-surface-muted mb-1.5">Traversal Hops</div>
          <div className="flex items-center gap-4 text-xs">
            {[1, 2].map((h) => (
              <label key={h} className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="radio"
                  name="graphHops"
                  checked={hops === h}
                  onChange={() => setHops(h)}
                  className="text-primary focus:ring-primary"
                />
                {h}-hop
              </label>
            ))}
          </div>
        </div>

        <div className="flex gap-2 pt-1">
          <button
            type="button"
            onClick={() => fetchGraph()}
            disabled={loading}
            className="dg-btn-primary flex-1"
          >
            {loading ? "Loading..." : "Apply Filters"}
          </button>
          <button type="button" onClick={handleReset} className="dg-btn">
            Reset
          </button>
        </div>
      </aside>

      {/* Center Dot-Grid Canvas */}
      <main className="flex-1 min-w-0 dot-grid-light relative flex flex-col overflow-hidden">
        {error && (
          <div className="m-3 px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs z-10">
            {error}
          </div>
        )}

        {/* Floating Canvas Toolbar */}
        <div className="absolute top-3 left-3 z-10 flex items-center gap-1.5 bg-surface/95 border border-outline rounded-md px-2 py-1 shadow-sm">
          <button type="button" onClick={() => zoomIn()} className="dg-btn px-2 py-1" title="Zoom in">
            +
          </button>
          <button type="button" onClick={() => zoomOut()} className="dg-btn px-2 py-1" title="Zoom out">
            -
          </button>
          <button type="button" onClick={() => fitView({ padding: 0.18 })} className="dg-btn px-2 py-1">
            Fit
          </button>
          <span className="w-px h-4 bg-outline mx-1" />
          {[1, 2].map((h) => (
            <button
              key={h}
              type="button"
              onClick={() => {
                setHops(h);
                fetchGraph({ hops: h });
              }}
              className={hops === h ? "dg-btn-primary px-2 py-1" : "dg-btn px-2 py-1"}
            >
              {h}-hop
            </button>
          ))}
        </div>

        <div className="flex-1 min-h-0">
          {rfNodes.length === 0 && !loading ? (
            <div className="h-full flex items-center justify-center p-6">
              <div className="dg-card max-w-sm text-center">
                <div className="text-sm font-semibold text-on-surface">No Graph Nodes Found</div>
                <p className="text-xs text-on-surface-muted mt-1">
                  Adjust filters or run indexing from Connect Repo to populate nodes.
                </p>
                <button type="button" onClick={handleReset} className="dg-btn-primary mt-3">
                  Reset Filters
                </button>
              </div>
            </div>
          ) : (
            <ReactFlow
              nodes={rfNodes}
              edges={rfEdges}
              fitView
              onNodeClick={(_evt, node) => setSelectedNode(node.data?.raw || null)}
            >
              <Background gap={20} color="#CBD5E1" />
              <Controls />
              <MiniMap />
            </ReactFlow>
          )}
        </div>
      </main>

      {/* Right Topic Inspector Drawer (320px / w-80) */}
      <aside className="w-80 shrink-0 bg-surface border-l border-outline p-4 flex flex-col gap-4 overflow-y-auto">
        <div className="flex items-center justify-between border-b border-outline pb-2.5">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-on-surface-muted">
            Topic Inspector
          </h2>
          {selectedNode?.file_path && (
            <button
              type="button"
              onClick={() => setModalState({ filePath: selectedNode.file_path, mode: "edit" })}
              className="dg-btn px-2 py-1"
            >
              <span className="material-symbols-outlined text-[14px]">edit</span>
              Edit
            </button>
          )}
        </div>

        {selectedNode ? (
          <>
            <div className="space-y-1.5">
              <div className="text-sm font-semibold text-on-surface">
                {selectedNode.title || selectedNode.id}
              </div>
              <div className="text-[11px] font-mono text-on-surface-muted break-all">
                {selectedNode.file_path}
              </div>
              <div className="flex flex-wrap gap-1.5 pt-1">
                <span className="dg-badge bg-primary-container text-on-primary-container font-mono">
                  {selectedNode.product || "NimbusX"} {selectedNode.version || "3.0"}
                </span>
                <span className="dg-badge bg-status-active-bg text-on-status-active-bg font-mono">
                  {selectedNode.status || selectedNode.node_type || "active"}
                </span>
                {selectedNode.repo && selectedNode.repo !== "default" && (
                  <a
                    href={selectedNode.repo_dashboard_url || selectedNode.repo_url || "#"}
                    target="_blank"
                    rel="noreferrer"
                    className="dg-badge bg-status-info-bg text-on-status-info-bg font-mono hover:underline"
                  >
                    repo:{selectedNode.repo}
                  </a>
                )}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => onNavigate && onNavigate("ChangesPage")}
                className="dg-btn-primary"
              >
                View Impact
              </button>
              <button
                type="button"
                disabled={!selectedNode.file_path}
                onClick={() => setModalState({ filePath: selectedNode.file_path, mode: "view" })}
                className="dg-btn"
              >
                View Content
              </button>
              <button
                type="button"
                onClick={() => fetchGraph({ topicId: selectedNode.id || selectedNode.file_path, hops: 2 })}
                className="dg-btn col-span-2"
              >
                Show Impact (2-hop Neighbors)
              </button>
            </div>

            <div className="space-y-3 pt-2 border-t border-outline">
              <div>
                <div className="text-[11px] font-semibold uppercase tracking-wider text-on-surface-muted mb-1">
                  Incoming ({incomingLinks.length})
                </div>
                <div className="space-y-1 max-h-36 overflow-y-auto">
                  {incomingLinks.length === 0 ? (
                    <div className="text-xs text-on-surface-subtle">None in current view.</div>
                  ) : (
                    incomingLinks.map((e, idx) => (
                      <div key={idx} className="p-2 rounded bg-surface-container border border-outline text-[11px] font-mono">
                        <span className="text-primary font-semibold">{e.edge_type}</span> ←{" "}
                        <span className="text-on-surface break-all">{e.source}</span>
                      </div>
                    ))
                  )}
                </div>
              </div>

              <div>
                <div className="text-[11px] font-semibold uppercase tracking-wider text-on-surface-muted mb-1">
                  Outgoing ({outgoingLinks.length})
                </div>
                <div className="space-y-1 max-h-36 overflow-y-auto">
                  {outgoingLinks.length === 0 ? (
                    <div className="text-xs text-on-surface-subtle">None in current view.</div>
                  ) : (
                    outgoingLinks.map((e, idx) => (
                      <div key={idx} className="p-2 rounded bg-surface-container border border-outline text-[11px] font-mono">
                        <span className="text-primary font-semibold">{e.edge_type}</span> →{" "}
                        <span className="text-on-surface break-all">{e.target}</span>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </div>
          </>
        ) : (
          <div className="text-xs text-on-surface-subtle">
            Click any graph node to inspect DITA metadata, links, and source XML.
          </div>
        )}
      </aside>

      <TopicContentModal
        filePath={modalState.filePath}
        initialMode={modalState.mode}
        onClose={() => setModalState({ filePath: "", mode: "view" })}
        onSaved={() => fetchGraph()}
      />
    </div>
  );
}
