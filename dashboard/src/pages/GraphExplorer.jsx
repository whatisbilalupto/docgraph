import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
} from "@xyflow/react";
import { apiGet } from "../api.js";

const EDGE_TYPES = ["", "TOPICREF", "INCLUDES", "XREF", "XREFS", "CONREF", "CONREFS", "KEYREFS", "REPLACED_BY"];

const REPO_BORDER_PALETTE = [
  "#2563eb",
  "#9333ea",
  "#ea580c",
  "#0d9488",
  "#db2777",
  "#4f46e5",
];

function getRepoBorderColor(repoName, repoIndexMap = {}) {
  if (!repoName) return null;
  if (repoName in repoIndexMap) {
    return REPO_BORDER_PALETTE[repoIndexMap[repoName] % REPO_BORDER_PALETTE.length];
  }
  let hash = 0;
  for (let i = 0; i < repoName.length; i += 1) {
    hash = (hash * 31 + repoName.charCodeAt(i)) >>> 0;
  }
  return REPO_BORDER_PALETTE[hash % REPO_BORDER_PALETTE.length];
}

function getStatusColor(status, nodeType) {
  const s = String(status || "").toLowerCase();
  if (s === "active" || s === "published") return "#22c55e";
  if (s === "deprecated") return "#ef4444";
  if (s === "needs-review" || s === "review") return "#eab308";
  if (s === "archived") return "#94a3b8";
  return nodeType === "map" ? "#64748b" : "#22c55e";
}

function getStatusTextColor(bg) {
  return bg === "#eab308" ? "#0f172a" : "#ffffff";
}

function layoutNodes(rawNodes, startKeys = [], federatedMode = false, repoIndexMap = {}) {
  const startSet = new Set(startKeys || []);
  const total = rawNodes.length;
  const cols = Math.max(4, Math.ceil(Math.sqrt(total)));
  const xGap = 240;
  const yGap = 110;

  return rawNodes.map((node, idx) => {
    const key = node.federated_key || node.node_key || node.key || String(idx);
    const status = node.status || (node.node_type === "map" ? "published" : "active");
    const color = getStatusColor(status, node.node_type);
    const isSeed = startSet.has(key);
    const repoColor = federatedMode && node.repo ? getRepoBorderColor(node.repo, repoIndexMap) : null;
    const borderStyle = isSeed
      ? `3px solid ${repoColor || "#0f172a"}`
      : repoColor
      ? `3px solid ${repoColor}`
      : "1px solid rgba(15,23,42,0.25)";

    let x = (idx % cols) * xGap;
    let y = Math.floor(idx / cols) * yGap;
    if (isSeed && total > 1) {
      x = Math.floor((cols * xGap) / 2) - 100;
      y = 0;
    } else if (startSet.size > 0 && total > 1) {
      const nonSeedIdx = idx;
      const angle = (2 * Math.PI * nonSeedIdx) / Math.max(1, total);
      const radius = Math.max(220, Math.min(540, total * 18));
      x = Math.round(420 + radius * Math.cos(angle));
      y = Math.round(300 + radius * Math.sin(angle));
    }

    const label = node.title || node.id || node.file_path || key;
    const prefix = federatedMode && node.repo ? `[${node.repo}] ` : "";
    return {
      id: key,
      position: { x, y },
      data: {
        label: `${prefix}${node.node_type === "map" ? "[MAP] " : ""}${label}`,
        raw: node,
      },
      style: {
        background: color,
        color: getStatusTextColor(color),
        border: borderStyle,
        borderRadius: 8,
        padding: "8px 10px",
        fontSize: 12,
        fontWeight: 600,
        width: 210,
        boxShadow: isSeed ? "0 4px 12px rgba(15,23,42,0.25)" : "0 1px 3px rgba(15,23,42,0.12)",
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
        ? "#dc2626"
        : et === "REPLACED_BY"
        ? "#9333ea"
        : et === "KEYREFS"
        ? "#0284c7"
        : isCrossRepo
        ? "#f97316"
        : "#64748b";
    return {
      id: `e-${edge.id ?? idx}-${src}-${tgt}`,
      source: src,
      target: tgt,
      label: isCrossRepo ? `${et} (cross-repo)` : et,
      animated: et === "REPLACED_BY",
      style: {
        stroke,
        strokeWidth: isCrossRepo ? 2.2 : 1.6,
        strokeDasharray: isCrossRepo ? "6 4" : undefined,
      },
      labelStyle: { fontSize: 10, fill: "#334155", fontWeight: 600 },
      data: { raw: edge },
    };
  });
}

function GraphExplorerInner({ initialTopicId = "" }) {
  const { zoomIn, zoomOut, fitView } = useReactFlow();

  const [searchInput, setSearchInput] = useState(initialTopicId);
  const [activeTopicId, setActiveTopicId] = useState(initialTopicId);
  const [hops, setHops] = useState(1);
  const [product, setProduct] = useState("");
  const [version, setVersion] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [edgeType, setEdgeType] = useState("");
  const [limit, setLimit] = useState(200);
  const [offset, setOffset] = useState(0);

  const [federatedRepos, setFederatedRepos] = useState([]);
  const [federatedMode, setFederatedMode] = useState(false);
  const [repoFilter, setRepoFilter] = useState("");

  const [graphData, setGraphData] = useState({
    nodes: [],
    edges: [],
    total_nodes: 0,
    start_keys: [],
    cross_repo_count: 0,
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const [selectedNode, setSelectedNode] = useState(null);
  const [selectedEdge, setSelectedEdge] = useState(null);

  useEffect(() => {
    apiGet("/federation/repos")
      .then((res) => {
        if (Array.isArray(res?.repos)) {
          setFederatedRepos(res.repos);
        }
      })
      .catch(() => {
        // Keep V1 single-repo mode gracefully when federation endpoint is unavailable.
      });
  }, []);

  useEffect(() => {
    if (initialTopicId) {
      setSearchInput(initialTopicId);
      setActiveTopicId(initialTopicId);
      setOffset(0);
    }
  }, [initialTopicId]);

  const fetchGraph = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      if (federatedMode) {
        const fedParams = {
          depth: hops,
        };
        if (activeTopicId.trim()) {
          fedParams.topic_id = activeTopicId.trim();
        }
        if (repoFilter.trim()) {
          fedParams.repo = repoFilter.trim();
        }
        const res = await apiGet("/federation/graph", fedParams);
        if (Array.isArray(res?.repos) && res.repos.length > 0) {
          setFederatedRepos(res.repos);
        }
        setGraphData(res);
        setSelectedNode(null);
        setSelectedEdge(null);
        return;
      }

      const cappedLimit = Math.min(200, Math.max(1, Number(limit) || 200));
      const params = {
        limit: cappedLimit,
        offset,
        hops,
        product,
        version,
        status: statusFilter,
        edge_type: edgeType,
      };
      if (activeTopicId.trim()) {
        params.topic_id = activeTopicId.trim();
      }
      const res = await apiGet("/graph", params);
      setGraphData(res);
      setSelectedNode(null);
      setSelectedEdge(null);
    } catch (err) {
      setError(err.message || "Failed to load graph");
    } finally {
      setLoading(false);
    }
  }, [federatedMode, repoFilter, activeTopicId, hops, product, version, statusFilter, edgeType, limit, offset]);

  useEffect(() => {
    fetchGraph();
  }, [fetchGraph]);

  const repoIndexMap = useMemo(() => {
    const map = {};
    federatedRepos.forEach((r, idx) => {
      if (r?.name) map[r.name] = idx;
    });
    return map;
  }, [federatedRepos]);

  const filteredRawNodes = useMemo(() => {
    let raw = graphData.nodes || [];
    if (federatedMode) {
      if (product.trim()) {
        const p = product.trim().toLowerCase();
        raw = raw.filter((n) => String(n.product || "").toLowerCase().includes(p));
      }
      if (version.trim()) {
        const v = version.trim().toLowerCase();
        raw = raw.filter((n) => String(n.version || "").toLowerCase().includes(v));
      }
      if (statusFilter) {
        raw = raw.filter((n) => String(n.status || "active") === statusFilter);
      }
    }
    const q = searchInput.trim().toLowerCase();
    if (!q || activeTopicId.trim()) return raw;
    return raw.filter((n) => {
      const hay = `${n.repo || ""} ${n.id || ""} ${n.title || ""} ${n.file_path || ""} ${n.node_key || ""}`.toLowerCase();
      return hay.includes(q);
    });
  }, [graphData.nodes, federatedMode, product, version, statusFilter, searchInput, activeTopicId]);

  const filteredNodeIds = useMemo(
    () => new Set(filteredRawNodes.map((n) => n.federated_key || n.node_key || n.key)),
    [filteredRawNodes]
  );

  const rfNodes = useMemo(
    () => layoutNodes(filteredRawNodes, graphData.start_keys || [], federatedMode, repoIndexMap),
    [filteredRawNodes, graphData.start_keys, federatedMode, repoIndexMap]
  );

  const rfEdges = useMemo(() => {
    const edges = (graphData.edges || []).filter((e) => {
      const s = e.source || e.source_key;
      const t = e.target || e.target_key;
      if (!filteredNodeIds.has(s) || !filteredNodeIds.has(t)) return false;
      if (federatedMode && edgeType) {
        return String(e.edge_type || "") === edgeType;
      }
      return true;
    });
    return layoutEdges(edges);
  }, [graphData.edges, filteredNodeIds, federatedMode, edgeType]);

  const selectedLinks = useMemo(() => {
    if (!selectedNode) return { incoming: [], outgoing: [] };
    const nk = selectedNode.federated_key || selectedNode.node_key || selectedNode.key;
    const allEdges = graphData.edges || [];
    return {
      incoming: allEdges.filter((e) => (e.target || e.target_key) === nk),
      outgoing: allEdges.filter((e) => (e.source || e.source_key) === nk),
    };
  }, [selectedNode, graphData.edges]);

  const totalNodes = graphData.total_nodes ?? filteredRawNodes.length;
  const canPrev = !activeTopicId.trim() && offset > 0;
  const canNext = !activeTopicId.trim() && offset + limit < totalNodes;

  const handleSearchSubmit = (e) => {
    e.preventDefault();
    setOffset(0);
    setActiveTopicId(searchInput.trim());
  };

  const handleClearSearch = () => {
    setSearchInput("");
    setActiveTopicId("");
    setOffset(0);
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%", width: "100%" }}>
      {/* Toolbar */}
      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          gap: 8,
          alignItems: "center",
          padding: "10px 16px",
          background: "#fff",
          borderBottom: "1px solid #e2e8f0",
        }}
      >
        <form onSubmit={handleSearchSubmit} style={{ display: "flex", gap: 6, alignItems: "center" }}>
          <input
            className="input"
            style={{ width: 230 }}
            placeholder="Search topic_id, title, or path..."
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
          />
          <button type="submit" className="btn btn-primary">
            Focus Topic
          </button>
          {(searchInput || activeTopicId) && (
            <button type="button" className="btn" onClick={handleClearSearch}>
              Reset
            </button>
          )}
        </form>

        <input
          className="input"
          style={{ width: 110 }}
          placeholder="Product"
          value={product}
          onChange={(e) => {
            setOffset(0);
            setProduct(e.target.value);
          }}
        />
        <input
          className="input"
          style={{ width: 85 }}
          placeholder="Version"
          value={version}
          onChange={(e) => {
            setOffset(0);
            setVersion(e.target.value);
          }}
        />
        <select
          className="select"
          value={statusFilter}
          onChange={(e) => {
            setOffset(0);
            setStatusFilter(e.target.value);
          }}
        >
          <option value="">All Statuses</option>
          <option value="active">active</option>
          <option value="published">published</option>
          <option value="deprecated">deprecated</option>
          <option value="needs-review">needs-review</option>
          <option value="archived">archived</option>
        </select>
        <select
          className="select"
          value={edgeType}
          onChange={(e) => setEdgeType(e.target.value)}
        >
          {EDGE_TYPES.map((et) => (
            <option key={et || "all"} value={et}>
              {et || "All Edge Types"}
            </option>
          ))}
        </select>
        <select
          className="select"
          value={limit}
          onChange={(e) => {
            setOffset(0);
            setLimit(Math.min(200, Number(e.target.value)));
          }}
        >
          <option value={50}>50 nodes</option>
          <option value={100}>100 nodes</option>
          <option value={200}>200 nodes (max)</option>
        </select>

        {(federatedRepos.length > 0 || federatedMode) && (
          <>
            <button
              type="button"
              className={`btn ${federatedMode ? "btn-primary" : ""}`}
              onClick={() => {
                setOffset(0);
                setFederatedMode((prev) => !prev);
              }}
            >
              Federated View
            </button>
            <select
              className="select"
              aria-label="Repo Filter"
              value={repoFilter}
              onChange={(e) => {
                setOffset(0);
                setRepoFilter(e.target.value);
                if (!federatedMode && e.target.value) {
                  setFederatedMode(true);
                }
              }}
            >
              <option value="">All Repos</option>
              {federatedRepos.map((r) => (
                <option key={r.name} value={r.name}>
                  {r.name}
                </option>
              ))}
            </select>
          </>
        )}

        <div style={{ display: "flex", gap: 4, marginLeft: "auto" }}>
          <button
            type="button"
            className={`btn ${hops === 1 ? "btn-primary" : ""}`}
            onClick={() => setHops(1)}
          >
            1-hop
          </button>
          <button
            type="button"
            className={`btn ${hops === 2 ? "btn-primary" : ""}`}
            onClick={() => setHops(2)}
          >
            2-hop
          </button>
          <button type="button" className="btn" onClick={() => zoomIn()}>
            Zoom In
          </button>
          <button type="button" className="btn" onClick={() => zoomOut()}>
            Zoom Out
          </button>
          <button type="button" className="btn" onClick={() => fitView({ padding: 0.15 })}>
            Fit View
          </button>
        </div>
      </div>

      {/* Status + Pagination bar */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          padding: "6px 16px",
          background: "#f1f5f9",
          borderBottom: "1px solid #e2e8f0",
          fontSize: 12,
        }}
      >
        <div style={{ display: "flex", gap: 14, alignItems: "center" }}>
          <span>
            Showing <strong>{rfNodes.length}</strong> of <strong>{totalNodes}</strong> nodes •{" "}
            <strong>{rfEdges.length}</strong> edges{" "}
            {federatedMode ? `• ${graphData.cross_repo_count || 0} cross-repo` : ""}{" "}
            {loading ? "(Loading...)" : ""}
          </span>
          <span style={{ display: "inline-flex", gap: 10, alignItems: "center" }}>
            <span><span style={{ color: "#22c55e" }}>●</span> active/published</span>
            <span><span style={{ color: "#ef4444" }}>●</span> deprecated</span>
            <span><span style={{ color: "#eab308" }}>●</span> needs-review</span>
            <span><span style={{ color: "#94a3b8" }}>●</span> archived</span>
            {federatedMode && (
              <span>--- dashed = cross-repo edge</span>
            )}
          </span>
        </div>
        <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
          <button
            type="button"
            className="btn"
            style={{ padding: "3px 10px", fontSize: 12 }}
            disabled={!canPrev}
            onClick={() => setOffset(Math.max(0, offset - limit))}
          >
            Prev
          </button>
          <span className="muted">
            Page {Math.floor(offset / limit) + 1} / {Math.max(1, Math.ceil(totalNodes / limit))}
          </span>
          <button
            type="button"
            className="btn"
            style={{ padding: "3px 10px", fontSize: 12 }}
            disabled={!canNext}
            onClick={() => setOffset(offset + limit)}
          >
            Next
          </button>
        </div>
      </div>

      {error && (
        <div className="alert alert-error" style={{ margin: 12 }}>
          {error}
        </div>
      )}

      {/* Main Split: Canvas + Inspector */}
      <div style={{ flex: 1, display: "flex", minHeight: 0 }}>
        <div style={{ flex: 1, position: "relative", minWidth: 0 }}>
          <ReactFlow
            nodes={rfNodes}
            edges={rfEdges}
            fitView
            onNodeClick={(_, node) => {
              setSelectedEdge(null);
              setSelectedNode(node.data?.raw || null);
            }}
            onEdgeClick={(_, edge) => {
              setSelectedNode(null);
              setSelectedEdge(edge.data?.raw || null);
            }}
          >
            <Background />
            <Controls />
            <MiniMap pannable zoomable />
          </ReactFlow>
        </div>

        {/* Right Inspector Panel */}
        <aside
          style={{
            width: 340,
            borderLeft: "1px solid #e2e8f0",
            background: "#fff",
            padding: 16,
            overflowY: "auto",
            flexShrink: 0,
          }}
        >
          <h3 style={{ marginTop: 0, marginBottom: 10, fontSize: 15 }}>Inspector</h3>
          {!selectedNode && !selectedEdge && (
            <p className="muted" style={{ fontSize: 13 }}>
              Click any node or edge in the graph to inspect its metadata, links, and source details.
            </p>
          )}

          {selectedNode && (
            <div style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 13 }}>
              {selectedNode.repo && (
                <div
                  style={{
                    background: "#eff6ff",
                    border: "1px solid #bfdbfe",
                    borderRadius: 6,
                    padding: "8px 10px",
                    display: "flex",
                    flexDirection: "column",
                    gap: 4,
                  }}
                >
                  <div className="muted" style={{ fontSize: 11 }}>REPOSITORY</div>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                    <span className="badge badge-blue">{selectedNode.repo}</span>
                    {(selectedNode.repo_dashboard_url || selectedNode.repo_url) && (
                      <a
                        href={selectedNode.repo_dashboard_url || selectedNode.repo_url}
                        target="_blank"
                        rel="noreferrer"
                        style={{ fontSize: 12, color: "#1d4ed8", fontWeight: 600 }}
                      >
                        Open Repo Dashboard ↗
                      </a>
                    )}
                  </div>
                </div>
              )}
              <div>
                <div className="muted" style={{ fontSize: 11 }}>TITLE</div>
                <strong>{selectedNode.title || "(untitled)"}</strong>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                <div>
                  <div className="muted" style={{ fontSize: 11 }}>PRODUCT</div>
                  <div>{selectedNode.product || "—"}</div>
                </div>
                <div>
                  <div className="muted" style={{ fontSize: 11 }}>VERSION</div>
                  <div>{selectedNode.version || "—"}</div>
                </div>
              </div>
              <div>
                <div className="muted" style={{ fontSize: 11 }}>STATUS</div>
                <span className="badge badge-grey">{selectedNode.status || "active"}</span>
              </div>
              <div>
                <div className="muted" style={{ fontSize: 11 }}>FILE PATH</div>
                <div className="mono">{selectedNode.file_path}</div>
              </div>
              <div>
                <div className="muted" style={{ fontSize: 11 }}>PREVIEW</div>
                <div
                  style={{
                    background: "#f8fafc",
                    border: "1px solid #e2e8f0",
                    borderRadius: 6,
                    padding: 8,
                    fontSize: 12,
                  }}
                >
                  {selectedNode.metadata?.shortdesc ||
                    selectedNode.shortdesc ||
                    `Type: ${selectedNode.topic_type || selectedNode.map_type || selectedNode.node_type}`}
                </div>
              </div>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => {
                  setSearchInput(selectedNode.file_path || selectedNode.node_key);
                  setActiveTopicId(selectedNode.file_path || selectedNode.node_key);
                }}
              >
                Center Neighborhood Here
              </button>
              <div>
                <div className="muted" style={{ fontSize: 11, marginBottom: 4 }}>
                  INCOMING LINKS ({selectedLinks.incoming.length})
                </div>
                {selectedLinks.incoming.length === 0 ? (
                  <div className="muted" style={{ fontSize: 12 }}>None in current view</div>
                ) : (
                  <ul style={{ margin: 0, paddingLeft: 16, fontSize: 12 }}>
                    {selectedLinks.incoming.map((e, i) => (
                      <li key={i} className="mono">
                        [{e.edge_type}] {e.source}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <div>
                <div className="muted" style={{ fontSize: 11, marginBottom: 4 }}>
                  OUTGOING LINKS ({selectedLinks.outgoing.length})
                </div>
                {selectedLinks.outgoing.length === 0 ? (
                  <div className="muted" style={{ fontSize: 12 }}>None in current view</div>
                ) : (
                  <ul style={{ margin: 0, paddingLeft: 16, fontSize: 12 }}>
                    {selectedLinks.outgoing.map((e, i) => (
                      <li key={i} className="mono">
                        [{e.edge_type}] {e.target}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}

          {selectedEdge && (
            <div style={{ display: "flex", flexDirection: "column", gap: 10, fontSize: 13 }}>
              <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                <div>
                  <div className="muted" style={{ fontSize: 11 }}>EDGE TYPE</div>
                  <span className="badge badge-blue">{selectedEdge.edge_type}</span>
                </div>
                {selectedEdge.cross_repo && (
                  <span className="badge badge-yellow">CROSS-REPO</span>
                )}
              </div>
              {selectedEdge.cross_repo && (
                <div>
                  <div className="muted" style={{ fontSize: 11 }}>REPOS</div>
                  <div className="mono">
                    {selectedEdge.source_repo} → {selectedEdge.target_repo}
                  </div>
                </div>
              )}
              <div>
                <div className="muted" style={{ fontSize: 11 }}>SOURCE FILE</div>
                <div className="mono">{selectedEdge.source_file || selectedEdge.source}</div>
              </div>
              <div>
                <div className="muted" style={{ fontSize: 11 }}>TARGET</div>
                <div className="mono">{selectedEdge.target}</div>
              </div>
              <div>
                <div className="muted" style={{ fontSize: 11 }}>LINE</div>
                <div className="mono">{selectedEdge.line ?? "—"}</div>
              </div>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}

export default function GraphExplorer({ initialTopicId = "" }) {
  return (
    <ReactFlowProvider>
      <GraphExplorerInner initialTopicId={initialTopicId} />
    </ReactFlowProvider>
  );
}
