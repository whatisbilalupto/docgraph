import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { createNimbusXMockSnapshot, docgraphClient } from "../api/docgraphClient.ts";
import GlobeProjectionCanvas from "../components/GlobeProjectionCanvas.jsx";
import OwlGraphCanvas from "../components/OwlGraphCanvas.jsx";
import { useDocGraph } from "../store/DocGraphContext.jsx";

const HEALTH_COLORS = {
  healthy: "#22C55E",
  warning: "#F59E0B",
  critical: "#EF4444",
  orphan: "#A855F7",
  archived: "#64748B",
};

const OWL_CLASSES = ["dita:Map", "dita:Task", "dita:Concept", "dita:Reference"];

export default function GraphExplorer() {
  const {
    selectedNode,
    explorationStack,
    setExplorationStack,
    openInspectorForNode,
    highlightedHopDepth,
    setHighlightedHopDepth,
  } = useDocGraph();

  const snapshot = useMemo(() => createNimbusXMockSnapshot(), []);
  const [liveNodes, setLiveNodes] = useState(null);
  const [liveEdges, setLiveEdges] = useState(null);

  const [projection, setProjection] = useState("owl"); // owl | globe | flat
  const hopDepth = highlightedHopDepth || "2-hop";
  const setHopDepth = setHighlightedHopDepth;
  const [searchQuery, setSearchQuery] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(() =>
    typeof window !== "undefined" ? window.innerWidth >= 1280 : true
  );
  const [activeGuide, setActiveGuide] = useState("all");
  const [activeOwlClass, setActiveOwlClass] = useState("all");
  const [healthFilters, setHealthFilters] = useState({
    healthy: true,
    warning: true,
    critical: true,
    orphan: true,
    archived: true,
  });
  const [flatPage, setFlatPage] = useState(0);
  const searchInputRef = useRef(null);

  useEffect(() => {
    docgraphClient
      .getGraph({ limit: 200 })
      .then((res) => {
        if (Array.isArray(res?.nodes) && res.nodes.length > 0) {
          const normalized = res.nodes.map((n, idx) => ({
            node_key: n.node_key || n.id || `node-${idx}`,
            id: n.id || `topic_${idx}`,
            title: n.title || n.id || n.file_path || `Topic ${idx}`,
            file_path: n.file_path || `topics/topic_${idx}.dita`,
            guide: (n.file_path || "").split("/")[0] || "install-guide",
            product: n.product || "NimbusX",
            version: n.version || "v3.0",
            status: n.status || "active",
            health:
              n.status === "deprecated"
                ? "critical"
                : n.status === "needs-review"
                ? "warning"
                : "healthy",
            health_score: 94,
            owl_class: n.topic_type === "map" ? "dita:Map" : "dita:Concept",
          }));
          setLiveNodes(normalized);
          setLiveEdges(
            (res.edges || []).map((e, i) => ({
              id: `e-${i}`,
              source: e.source,
              target: e.target,
              edge_type: e.edge_type || "XREFS",
              owl_property:
                e.edge_type === "CONREFS"
                  ? "dita:conrefs"
                  : e.edge_type === "INCLUDES"
                  ? "dita:includedIn"
                  : "dita:xrefs",
            }))
          );
        }
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    const onKeyDown = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const allNodes = liveNodes || snapshot.nodes;
  const allEdges = liveEdges || snapshot.edges;

  const healthCounts = useMemo(() => {
    const counts = { healthy: 0, warning: 0, critical: 0, orphan: 0, archived: 0 };
    for (const n of allNodes) {
      counts[n.health] = (counts[n.health] || 0) + 1;
    }
    return counts;
  }, [allNodes]);

  const filteredNodes = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return allNodes.filter((n) => {
      if (!healthFilters[n.health]) return false;
      if (activeGuide !== "all" && n.guide !== activeGuide) return false;
      if (activeOwlClass !== "all" && n.owl_class !== activeOwlClass) return false;
      if (q) {
        const hay = `${n.id} ${n.title} ${n.file_path} ${n.owl_class}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [allNodes, healthFilters, activeGuide, activeOwlClass, searchQuery]);

  const handleStepBack = () => {
    setExplorationStack((prev) => (prev.length > 1 ? prev.slice(0, -1) : prev));
  };

  const handleExportOwl = () => {
    const lines = [
      "@prefix dita: <http://docgraph.dev/ontology/dita#> .",
      "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
      "",
    ];
    for (const n of filteredNodes.slice(0, 120)) {
      lines.push(`dita:${n.id} rdf:type ${n.owl_class} ;`);
      lines.push(`  dita:filePath "${n.file_path}" ;`);
      lines.push(`  dita:health "${n.health}" .`);
    }
    const blob = new Blob([lines.join("\n")], { type: "text/turtle" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "nimbusx-knowledge-graph.owl.ttl";
    a.click();
    URL.revokeObjectURL(url);
  };

  // Bounded 2D Flat nodes (60 per page for crisp ReactFlow performance)
  const pageSize = 60;
  const flatSlice = filteredNodes.slice(flatPage * pageSize, (flatPage + 1) * pageSize);
  const rfNodes = useMemo(
    () =>
      flatSlice.map((n, idx) => ({
        id: n.node_key,
        position: { x: (idx % 6) * 210, y: Math.floor(idx / 6) * 85 },
        data: { label: `${n.id} (${n.health})` },
        style: {
          background: "#13161C",
          color: "#F1F5F9",
          border: `1.5px solid ${HEALTH_COLORS[n.health] || "#22C55E"}`,
          fontSize: "11px",
          fontFamily: "JetBrains Mono, monospace",
          padding: "6px 8px",
        },
      })),
    [flatSlice]
  );

  return (
    <div className="flex h-[calc(100vh-88px)] gap-3 overflow-hidden">
      {sidebarOpen && (
        <aside className="w-[260px] shrink-0 bg-surface border border-outline rounded-md p-3 flex flex-col gap-3 overflow-y-auto">
          <div className="relative">
            <input
              ref={searchInputRef}
              type="text"
              aria-label="Search topics or OWL class"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search topic_id, OWL class..."
              className="dg-input font-mono pr-10"
            />
            <span className="absolute right-2 top-1.5 text-[10px] font-mono text-on-surface-subtle border border-outline rounded px-1">
              ⌘K
            </span>
          </div>

          <div className="space-y-1.5">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-on-surface-subtle">
              Health Filter
            </div>
            {[
              ["healthy", "Healthy", "#22C55E"],
              ["warning", "Warning", "#F59E0B"],
              ["critical", "Critical", "#EF4444"],
              ["orphan", "Violet Orphans", "#A855F7"],
            ].map(([key, label, color]) => (
              <label key={key} className="flex items-center justify-between text-xs cursor-pointer">
                <span className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={healthFilters[key]}
                    onChange={(e) =>
                      setHealthFilters((prev) => ({ ...prev, [key]: e.target.checked }))
                    }
                  />
                  <span className="w-2 h-2 rounded-full" style={{ backgroundColor: color }} />
                  <span>{label}</span>
                </span>
                <span className="font-mono text-[11px] text-on-surface-subtle">
                  {healthCounts[key] || 0}
                </span>
              </label>
            ))}
          </div>

          <div className="space-y-1">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-on-surface-subtle">
              OWL Classes
            </div>
            <div className="flex flex-wrap gap-1">
              <button
                type="button"
                onClick={() => setActiveOwlClass("all")}
                className={`px-2 py-0.5 rounded text-[11px] font-mono border ${
                  activeOwlClass === "all"
                    ? "border-primary bg-primary-container/40 text-primary"
                    : "border-outline text-on-surface-muted"
                }`}
              >
                All
              </button>
              {OWL_CLASSES.map((cls) => (
                <button
                  key={cls}
                  type="button"
                  onClick={() => setActiveOwlClass(cls)}
                  className={`px-2 py-0.5 rounded text-[11px] font-mono border ${
                    activeOwlClass === cls
                      ? "border-primary bg-primary-container/40 text-primary"
                      : "border-outline text-on-surface-muted"
                  }`}
                >
                  {cls}
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-1">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-on-surface-subtle">
              Guides &amp; Maps (5)
            </div>
            <button
              type="button"
              onClick={() => setActiveGuide("all")}
              className={`w-full text-left px-2 py-1 rounded text-xs flex justify-between ${
                activeGuide === "all" ? "bg-surface-container-high font-medium" : "text-on-surface-muted"
              }`}
            >
              <span>All Guides</span>
              <span className="font-mono">{allNodes.length}</span>
            </button>
            {snapshot.guides.map((g) => (
              <button
                key={g.id}
                type="button"
                onClick={() => setActiveGuide(g.id)}
                className={`w-full text-left px-2 py-1 rounded text-xs flex items-center justify-between ${
                  activeGuide === g.id
                    ? "bg-primary-container/30 text-on-surface font-medium"
                    : "text-on-surface-muted hover:bg-surface-container-high"
                }`}
              >
                <span className="flex items-center gap-2 truncate">
                  <span className="w-2 h-2 rounded-full shrink-0" style={{ backgroundColor: g.color }} />
                  <span className="truncate font-mono text-[11px]">{g.label}</span>
                </span>
                <span className="font-mono text-[11px]">{g.count}</span>
              </button>
            ))}
          </div>
        </aside>
      )}

      <div className="flex-1 flex flex-col bg-surface border border-outline rounded-md overflow-hidden">
        {/* Top Floating Filter & Projection Bar */}
        <div className="px-3 py-2 border-b border-outline flex flex-wrap items-center justify-between gap-2 bg-surface">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setSidebarOpen((v) => !v)}
              className="dg-btn px-2 py-1 text-[11px]"
            >
              {sidebarOpen ? "Hide Filters" : "Show Filters"}
            </button>

            <div role="group" aria-label="Graph projection" className="inline-flex rounded border border-outline bg-surface-container p-0.5 text-[11px]">
              {[
                ["owl", "OWL Graph"],
                ["globe", "Globe"],
                ["flat", "2D Flat"],
              ].map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={projection === id}
                  onClick={() => setProjection(id)}
                  className={`px-2.5 py-1 rounded-sm font-medium ${
                    projection === id
                      ? "bg-primary text-white"
                      : "text-on-surface-muted hover:text-on-surface"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            <div role="group" aria-label="Hop depth" className="inline-flex rounded border border-outline bg-surface-container p-0.5 text-[11px]">
              {["1-hop", "2-hop", "3-hop"].map((d) => (
                <button
                  key={d}
                  type="button"
                  aria-pressed={hopDepth === d}
                  onClick={() => setHopDepth(d)}
                  className={`px-2 py-1 rounded-sm font-mono ${
                    hopDepth === d ? "bg-surface-container-high text-on-surface" : "text-on-surface-subtle"
                  }`}
                >
                  {d}
                </button>
              ))}
            </div>
          </div>

          <div className="flex items-center gap-2 text-[11px]">
            <span className="font-mono text-on-surface-muted">
              {filteredNodes.length} / {allNodes.length} projected
            </span>
            <button
              type="button"
              onClick={handleStepBack}
              disabled={explorationStack.length <= 1}
              className="dg-btn px-2 py-1 text-[11px]"
            >
              Step Back
            </button>
            <button
              type="button"
              onClick={handleExportOwl}
              className="dg-btn px-2 py-1 text-[11px]"
            >
              Export .OWL
            </button>
          </div>
        </div>

        {/* Drill-Down Breadcrumb */}
        <div className="px-3 py-1.5 border-b border-outline bg-surface-container text-[11px] font-mono text-on-surface-muted flex items-center gap-1.5 overflow-x-auto">
          {explorationStack.map((crumb, idx) => (
            <React.Fragment key={`${crumb}-${idx}`}>
              {idx > 0 && <span>&gt;</span>}
              <button
                type="button"
                onClick={() => setExplorationStack(explorationStack.slice(0, idx + 1))}
                className="hover:text-primary"
              >
                {crumb}
              </button>
            </React.Fragment>
          ))}
        </div>

        {/* Canvas */}
        <div className="flex-1 dot-grid-canvas relative overflow-hidden">
          {filteredNodes.length === 0 && (
            <div
              data-testid="graph-empty-state"
              className="absolute inset-0 z-10 flex items-center justify-center bg-surface/80 p-6 text-center"
            >
              <div className="space-y-1 max-w-sm">
                <div className="text-sm font-semibold text-on-surface">No matching topics</div>
                <div className="text-xs text-on-surface-muted">
                  Clear your search query or re-enable health and OWL class filters to view graph nodes.
                </div>
              </div>
            </div>
          )}
          {projection === "owl" && (
            <OwlGraphCanvas
              nodes={filteredNodes}
              edges={allEdges}
              selectedNodeKey={selectedNode?.node_key || ""}
              hopDepth={hopDepth}
              onSelectNode={openInspectorForNode}
            />
          )}
          {projection === "globe" && (
            <GlobeProjectionCanvas
              nodes={filteredNodes}
              edges={allEdges}
              selectedNodeKey={selectedNode?.node_key || ""}
              onSelectNode={openInspectorForNode}
            />
          )}
          {projection === "flat" && (
            <div className="w-full h-full flex flex-col">
              <div className="px-3 py-1.5 border-b border-outline bg-surface text-[11px] font-mono flex items-center justify-between">
                <span>
                  {filteredNodes.length === 0
                    ? "Showing 0 of 0 topics"
                    : `Showing ${flatPage * pageSize + 1}–${Math.min((flatPage + 1) * pageSize, filteredNodes.length)} of ${filteredNodes.length} (max ${pageSize}/page)`}
                </span>
                <div className="flex gap-1.5">
                  <button
                    type="button"
                    disabled={flatPage === 0}
                    onClick={() => setFlatPage((p) => Math.max(0, p - 1))}
                    className="dg-btn px-2 py-0.5 text-[11px]"
                  >
                    Prev
                  </button>
                  <button
                    type="button"
                    disabled={(flatPage + 1) * pageSize >= filteredNodes.length}
                    onClick={() => setFlatPage((p) => p + 1)}
                    className="dg-btn px-2 py-0.5 text-[11px]"
                  >
                    Next
                  </button>
                </div>
              </div>
              <div className="flex-1">
                <ReactFlowProvider>
                  <ReactFlow
                    nodes={rfNodes}
                    edges={[]}
                    fitView
                    onNodeClick={(_, rfNode) => {
                      const found = filteredNodes.find((n) => n.node_key === rfNode.id);
                      if (found) openInspectorForNode(found);
                    }}
                  >
                    <Background />
                    <Controls />
                    <MiniMap />
                  </ReactFlow>
                </ReactFlowProvider>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
