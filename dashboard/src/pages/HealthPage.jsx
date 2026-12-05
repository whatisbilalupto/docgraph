import React, { useEffect, useState } from "react";
import { apiGet } from "../api.js";

const CATEGORIES = [
  {
    key: "orphans",
    title: "Orphans",
    subtitle: "Topics not included in any DITA map",
    badgeClass: "badge-yellow",
    fixGuidance:
      "Review orphan topics in Placement Page to insert <topicref> into the appropriate DITA map, or archive obsolete topics.",
  },
  {
    key: "broken_links",
    title: "Broken links",
    subtitle: "Broken xrefs, missing conref IDs, undefined keys, invalid XML",
    badgeClass: "badge-red",
    fixGuidance:
      "Inspect each broken link in Graph Explorer or run `docgraph validate` to update href/conref targets or define missing keys.",
  },
  {
    key: "duplicates",
    title: "Duplicates",
    subtitle: "Near-duplicate topics (>85% text similarity)",
    badgeClass: "badge-yellow",
    fixGuidance:
      "Consolidate duplicate topics using <conref> or <xref> reuse instead of maintaining redundant copies.",
  },
  {
    key: "unused_keys",
    title: "Unused keys",
    subtitle: "Defined <keydef> entries with no referencing keyref",
    badgeClass: "badge-grey",
    fixGuidance:
      "Verify whether these <keydef> entries are reserved for future releases; otherwise remove unused definitions from maps.",
  },
];

export default function HealthPage({ onOpenTopic, onNavigate }) {
  const [health, setHealth] = useState(null);
  const [activeCategory, setActiveCategory] = useState("orphans");
  const [showFixFor, setShowFixFor] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const loadHealth = async () => {
    setLoading(true);
    setError("");
    try {
      const data = await apiGet("/health");
      setHealth(data);
    } catch (err) {
      setError(err.message || "Failed to fetch repository health");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadHealth();
  }, []);

  const counts = health?.counts || {};
  const activeItems = health ? health[activeCategory] || [] : [];
  const activeMeta = CATEGORIES.find((c) => c.key === activeCategory);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18 }}>Repository Health</h2>
          <div className="muted" style={{ fontSize: 13 }}>
            Orphans, broken links, near-duplicates, and unused key definitions
          </div>
        </div>
        <button type="button" className="btn btn-primary" disabled={loading} onClick={loadHealth}>
          {loading ? "Scanning..." : "Refresh Health"}
        </button>
      </div>

      {error && <div className="alert alert-error">{error}</div>}

      <div className="grid-4">
        {CATEGORIES.map((cat) => {
          const count = counts[cat.key] ?? 0;
          const isSelected = activeCategory === cat.key;
          return (
            <div
              key={cat.key}
              className="card"
              style={{
                borderColor: isSelected ? "#2563eb" : undefined,
                display: "flex",
                flexDirection: "column",
                justifyContent: "space-between",
                gap: 12,
              }}
            >
              <div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong style={{ fontSize: 15 }}>{cat.title}</strong>
                  <span className={`badge ${count > 0 ? cat.badgeClass : "badge-green"}`}>
                    {count}
                  </span>
                </div>
                <div style={{ fontSize: 28, fontWeight: 800, margin: "8px 0 4px" }}>{count}</div>
                <div className="muted" style={{ fontSize: 12 }}>{cat.subtitle}</div>
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                <button
                  type="button"
                  className={`btn ${isSelected ? "btn-primary" : ""}`}
                  style={{ flex: 1, justifyContent: "center" }}
                  onClick={() => setActiveCategory(cat.key)}
                >
                  View List
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setActiveCategory(cat.key);
                    setShowFixFor(showFixFor === cat.key ? "" : cat.key);
                  }}
                >
                  Fix
                </button>
              </div>
            </div>
          );
        })}
      </div>

      {showFixFor && activeMeta && (
        <div className="alert alert-info" style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div>
            <strong>Fix Guidance ({activeMeta.title}):</strong> {activeMeta.fixGuidance}
          </div>
          {showFixFor === "orphans" && onNavigate && (
            <button type="button" className="btn btn-primary" onClick={() => onNavigate("PlacementPage")}>
              Open Placement Page
            </button>
          )}
        </div>
      )}

      <div className="card">
        <h3 style={{ marginTop: 0, fontSize: 15 }}>
          {activeMeta?.title} ({activeItems.length})
        </h3>
        {activeItems.length === 0 ? (
          <p className="muted" style={{ fontSize: 13 }}>
            {loading ? "Loading..." : `No ${activeMeta?.title.toLowerCase()} detected.`}
          </p>
        ) : (
          <div className="table-wrap" style={{ maxHeight: 420, overflowY: "auto" }}>
            {activeCategory === "orphans" && (
              <table>
                <thead>
                  <tr>
                    <th>File Path</th>
                    <th>Title</th>
                    <th>Product</th>
                    <th>Version</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {activeItems.map((item, idx) => (
                    <tr key={item.node_key || idx}>
                      <td className="mono">
                        <button
                          type="button"
                          onClick={() => onOpenTopic && onOpenTopic(item.file_path)}
                          style={{
                            background: "none",
                            border: "none",
                            color: "#2563eb",
                            cursor: "pointer",
                            padding: 0,
                            font: "inherit",
                            textDecoration: "underline",
                          }}
                        >
                          {item.file_path}
                        </button>
                      </td>
                      <td>{item.title || "—"}</td>
                      <td>{item.product || "—"}</td>
                      <td>{item.version || "—"}</td>
                      <td><span className="badge badge-yellow">{item.status || "orphan"}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}

            {activeCategory === "broken_links" && (
              <table>
                <thead>
                  <tr>
                    <th>Code</th>
                    <th>File</th>
                    <th>Line</th>
                    <th>Message</th>
                  </tr>
                </thead>
                <tbody>
                  {activeItems.map((item, idx) => (
                    <tr key={idx}>
                      <td><span className="badge badge-red">{item.code}</span></td>
                      <td className="mono">{item.file_path}</td>
                      <td className="mono">{item.line ?? "—"}</td>
                      <td>{item.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}

            {activeCategory === "duplicates" && (
              <table>
                <thead>
                  <tr>
                    <th>Topic A</th>
                    <th>Topic B</th>
                    <th>Similarity</th>
                  </tr>
                </thead>
                <tbody>
                  {activeItems.map((item, idx) => (
                    <tr key={idx}>
                      <td className="mono">{item.topic_a}</td>
                      <td className="mono">{item.topic_b}</td>
                      <td>{Math.round((item.similarity || 0) * 100)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}

            {activeCategory === "unused_keys" && (
              <table>
                <thead>
                  <tr>
                    <th>Key Name</th>
                    <th>Map Node</th>
                    <th>Href / Value</th>
                    <th>Product / Version</th>
                  </tr>
                </thead>
                <tbody>
                  {activeItems.map((item, idx) => (
                    <tr key={idx}>
                      <td className="mono">{item.key_name || item.keyname}</td>
                      <td className="mono">{item.map_node_key}</td>
                      <td className="mono">{item.href || item.value || "—"}</td>
                      <td>{[item.product, item.version].filter(Boolean).join(" ") || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
