import React, { useMemo } from "react";

const HEALTH_COLORS = {
  healthy: "#22C55E",
  warning: "#F59E0B",
  critical: "#EF4444",
  orphan: "#A855F7",
  archived: "#64748B",
};

export default function OwlGraphCanvas({
  nodes = [],
  edges = [],
  selectedNodeKey = "",
  hopDepth = "2-hop",
  onSelectNode,
}) {
  const neighborKeys = useMemo(() => {
    const out = new Set();
    if (!selectedNodeKey) return out;
    const maxHops = hopDepth === "1-hop" ? 1 : hopDepth === "3-hop" ? 3 : 2;
    let frontier = new Set([selectedNodeKey]);
    for (let h = 0; h < maxHops; h += 1) {
      const next = new Set();
      for (const e of edges) {
        if (frontier.has(e.source) && e.target !== selectedNodeKey) {
          out.add(e.target);
          next.add(e.target);
        }
        if (frontier.has(e.target) && e.source !== selectedNodeKey) {
          out.add(e.source);
          next.add(e.source);
        }
      }
      frontier = next;
    }
    return out;
  }, [edges, selectedNodeKey, hopDepth]);
  const { mainNodes, orphanNodes, layoutEdges } = useMemo(() => {
    const orphans = nodes.filter((n) => n.health === "orphan").slice(0, 12);
    const connected = nodes.filter((n) => n.health !== "orphan").slice(0, 28);

    const cx = 360;
    const cy = 260;
    const positioned = new Map();

    connected.forEach((n, idx) => {
      if (idx === 0) {
        positioned.set(n.node_key, { node: n, x: cx, y: cy });
      } else {
        const ring = idx <= 8 ? 130 : 220;
        const countInRing = idx <= 8 ? Math.min(8, connected.length - 1) : Math.max(1, connected.length - 9);
        const posIdx = idx <= 8 ? idx - 1 : idx - 9;
        const angle = (posIdx / countInRing) * Math.PI * 2 - Math.PI / 2;
        positioned.set(n.node_key, {
          node: n,
          x: cx + Math.cos(angle) * ring,
          y: cy + Math.sin(angle) * ring,
        });
      }
    });

    const mappedOrphans = orphans.map((n, idx) => ({
      node: n,
      x: 740 + (idx % 2) * 95,
      y: 95 + Math.floor(idx / 2) * 68,
    }));

    const visibleEdges = edges
      .filter((e) => positioned.has(e.source) && positioned.has(e.target))
      .slice(0, 36)
      .map((e) => ({
        edge: e,
        from: positioned.get(e.source),
        to: positioned.get(e.target),
      }));

    return {
      mainNodes: Array.from(positioned.values()),
      orphanNodes: mappedOrphans,
      layoutEdges: visibleEdges,
    };
  }, [nodes, edges]);

  return (
    <div className="w-full h-full overflow-auto flex items-center justify-center p-2">
      <svg
        viewBox="0 0 920 520"
        data-testid="owl-graph-svg"
        className="w-full h-full max-w-[920px] max-h-[520px]"
      >
        {nodes.length === 0 && (
          <text
            x="460"
            y="260"
            textAnchor="middle"
            fill="#94A3B8"
            fontSize="14"
            fontFamily="Inter, sans-serif"
          >
            No graph nodes match the active filters
          </text>
        )}
        {/* Floating Violet Orphan Ring */}
        <rect
          x="675"
          y="36"
          width="220"
          height="448"
          rx="14"
          fill="rgba(168, 85, 247, 0.06)"
          stroke="#A855F7"
          strokeDasharray="6 4"
          strokeWidth="1.5"
        />
        <text x="785" y="60" textAnchor="middle" fill="#A855F7" fontSize="11" fontWeight="600">
          ORPHAN RING ({orphanNodes.length})
        </text>

        {/* Directed OWL Edges with property pills */}
        {layoutEdges.map(({ edge, from, to }) => {
          const mx = (from.x + to.x) / 2;
          const my = (from.y + to.y) / 2;
          const isConref = edge.edge_type === "CONREFS";
          return (
            <g key={edge.id}>
              <line
                x1={from.x}
                y1={from.y}
                x2={to.x}
                y2={to.y}
                stroke={isConref ? "#F59E0B" : "#475569"}
                strokeWidth={isConref ? 1.8 : 1.1}
                strokeDasharray={isConref ? "5 4" : undefined}
                opacity={0.75}
              />
              <rect
                x={mx - 36}
                y={my - 9}
                width="72"
                height="18"
                rx="3"
                fill="#13161C"
                stroke={isConref ? "#F59E0B" : "#262C36"}
                strokeWidth="1"
              />
              <text
                x={mx}
                y={my + 3}
                textAnchor="middle"
                fill={isConref ? "#F59E0B" : "#94A3B8"}
                fontSize="9"
                fontFamily="JetBrains Mono, monospace"
              >
                {edge.owl_property}
              </text>
            </g>
          );
        })}

        {/* Main VOWL circular nodes */}
        {mainNodes.map(({ node, x, y }) => {
          const isSel = node.node_key === selectedNodeKey;
          const isNeighbor = neighborKeys.has(node.node_key);
          const color = HEALTH_COLORS[node.health] || "#22C55E";
          return (
            <g
              key={node.node_key}
              onClick={() => onSelectNode && onSelectNode(node)}
              data-highlighted={isSel || isNeighbor ? "true" : "false"}
              className="cursor-pointer"
            >
              {(isSel || isNeighbor) && (
                <circle
                  cx={x}
                  cy={y}
                  r="31"
                  fill="none"
                  stroke={isSel ? "#3B82F6" : "#60A5FA"}
                  strokeWidth={isSel ? "2.5" : "1.5"}
                  strokeDasharray={isNeighbor && !isSel ? "3 2" : undefined}
                />
              )}
              <circle
                cx={x}
                cy={y}
                r="24"
                fill="#13161C"
                stroke={color}
                strokeWidth="2.2"
              />
              <text
                x={x}
                y={y + 3}
                textAnchor="middle"
                fill="#F1F5F9"
                fontSize="9"
                fontFamily="JetBrains Mono, monospace"
              >
                {String(node.id || "topic").slice(0, 9)}
              </text>
            </g>
          );
        })}

        {/* Orphan nodes inside violet ring */}
        {orphanNodes.map(({ node, x, y }) => {
          const isSel = node.node_key === selectedNodeKey;
          return (
            <g
              key={node.node_key}
              onClick={() => onSelectNode && onSelectNode(node)}
              className="cursor-pointer"
            >
              <circle
                cx={x}
                cy={y}
                r="20"
                fill="#13161C"
                stroke={isSel ? "#3B82F6" : "#A855F7"}
                strokeDasharray="4 3"
                strokeWidth="2"
              />
              <text
                x={x}
                y={y + 3}
                textAnchor="middle"
                fill="#E9D5FF"
                fontSize="8"
                fontFamily="JetBrains Mono, monospace"
              >
                {String(node.id || "orphan").slice(0, 8)}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
