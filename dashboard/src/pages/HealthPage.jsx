import React, { useEffect, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";

function buildStatusBadgeClass(status) {
  switch ((status || "").toLowerCase()) {
    case "success":
      return "badge-green";
    case "warning":
      return "badge-yellow";
    case "failed":
      return "badge-red";
    case "skipped":
    default:
      return "badge-grey";
  }
}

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
  const [builds, setBuilds] = useState([]);
  const [selectedBuildId, setSelectedBuildId] = useState("");
  const [buildLoading, setBuildLoading] = useState(false);
  const [buildError, setBuildError] = useState("");
  const [buildNotice, setBuildNotice] = useState("");

  const loadBuilds = async () => {
    try {
      const data = await apiGet("/builds", { limit: 20 });
      const items = Array.isArray(data?.builds) ? data.builds : [];
      setBuilds(items);
      if (items.length > 0) {
        setSelectedBuildId((prev) =>
          items.some((b) => b.build_id === prev) ? prev : items[0].build_id
        );
      }
    } catch (err) {
      setBuildError(err.message || "Failed to fetch build reports");
    }
  };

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

  const handleRebuildImpacted = async () => {
    setBuildLoading(true);
    setBuildError("");
    setBuildNotice("");
    try {
      const res = await apiPostJson("/build", {
        rebuild_impacted: true,
        format: "html5",
      });
      setBuildNotice(res.summary || res.message || "Build completed.");
      await loadBuilds();
      if (res.build_id) {
        setSelectedBuildId(res.build_id);
      }
    } catch (err) {
      setBuildError(err.message || "Failed to trigger DITA-OT build");
    } finally {
      setBuildLoading(false);
    }
  };

  useEffect(() => {
    loadHealth();
    loadBuilds();
  }, []);

  const counts = health?.counts || {};
  const activeItems = health ? health[activeCategory] || [] : [];
  const activeMeta = CATEGORIES.find((c) => c.key === activeCategory);
  const lastBuild =
    builds.find((b) => b.build_id === selectedBuildId) || builds[0] || null;
  const warningRows = lastBuild
    ? lastBuild.warning_details && lastBuild.warning_details.length > 0
      ? lastBuild.warning_details
      : (lastBuild.warnings || []).map((w) =>
          typeof w === "string" ? { message: w, topic_path: "" } : w
        )
    : [];
  const errorRows = lastBuild ? lastBuild.errors || [] : [];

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

      <div className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <h3 style={{ margin: 0, fontSize: 16 }}>Build (DITA-OT Publishing Bridge)</h3>
              <span className={`badge ${buildStatusBadgeClass(lastBuild?.status)}`}>
                {lastBuild ? lastBuild.status : "no builds"}
              </span>
            </div>
            <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
              Targeted DITA-OT HTML5/PDF builds across impacted map INCLUDES closure
            </div>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            disabled={buildLoading}
            onClick={handleRebuildImpacted}
          >
            {buildLoading ? "Building..." : "Rebuild Impacted Maps"}
          </button>
        </div>

        {buildError && <div className="alert alert-error" style={{ marginBottom: 0 }}>{buildError}</div>}
        {buildNotice && <div className="alert alert-info" style={{ marginBottom: 0 }}>{buildNotice}</div>}

        {!lastBuild ? (
          <p className="muted" style={{ fontSize: 13, margin: 0 }}>
            No DITA-OT build reports recorded yet. Click "Rebuild Impacted Maps" to run a targeted build.
          </p>
        ) : (
          <>
            <div className="grid-4">
              <div className="card" style={{ padding: 12 }}>
                <div className="muted" style={{ fontSize: 11, textTransform: "uppercase" }}>Map</div>
                <div className="mono" style={{ fontSize: 13, fontWeight: 700, marginTop: 4, wordBreak: "break-all" }}>
                  {lastBuild.map}
                </div>
                <div className="muted" style={{ fontSize: 11, marginTop: 4 }}>
                  Format: {(lastBuild.format || "html5").toUpperCase()}
                </div>
              </div>
              <div className="card" style={{ padding: 12 }}>
                <div className="muted" style={{ fontSize: 11, textTransform: "uppercase" }}>Duration</div>
                <div style={{ fontSize: 22, fontWeight: 800, marginTop: 4 }}>
                  {Number(lastBuild.duration || 0).toFixed(2)}s
                </div>
                <div className="muted" style={{ fontSize: 11, marginTop: 4 }}>
                  ID: <span className="mono">{lastBuild.build_id}</span>
                </div>
              </div>
              <div className="card" style={{ padding: 12 }}>
                <div className="muted" style={{ fontSize: 11, textTransform: "uppercase" }}>Warnings</div>
                <div style={{ fontSize: 22, fontWeight: 800, marginTop: 4 }}>
                  {warningRows.length}
                </div>
                <div className="muted" style={{ fontSize: 11, marginTop: 4 }}>
                  Missing keys: {(lastBuild.missing_keys || []).length}
                </div>
              </div>
              <div className="card" style={{ padding: 12 }}>
                <div className="muted" style={{ fontSize: 11, textTransform: "uppercase" }}>Errors</div>
                <div style={{ fontSize: 22, fontWeight: 800, marginTop: 4 }}>
                  {errorRows.length}
                </div>
                <div className="muted" style={{ fontSize: 11, marginTop: 4 }}>
                  Broken links: {(lastBuild.broken_links || []).length}
                </div>
              </div>
            </div>

            {lastBuild.message && (
              <div className={`alert ${lastBuild.status === "failed" ? "alert-error" : "alert-info"}`} style={{ marginBottom: 0 }}>
                {lastBuild.message}
              </div>
            )}

            {warningRows.length > 0 && (
              <div>
                <h4 style={{ margin: "4px 0 8px", fontSize: 14 }}>
                  Build Warnings ({warningRows.length})
                </h4>
                <div className="table-wrap" style={{ maxHeight: 240, overflowY: "auto" }}>
                  <table>
                    <thead>
                      <tr>
                        <th>Topic</th>
                        <th>Line</th>
                        <th>Warning</th>
                      </tr>
                    </thead>
                    <tbody>
                      {warningRows.map((w, idx) => (
                        <tr key={idx}>
                          <td className="mono">
                            {w.topic_path ? (
                              <button
                                type="button"
                                onClick={() => onOpenTopic && onOpenTopic(w.topic_path)}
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
                                {w.topic_path}
                              </button>
                            ) : (
                              "—"
                            )}
                          </td>
                          <td className="mono">{w.line ?? "—"}</td>
                          <td>{w.message || String(w)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {errorRows.length > 0 && (
              <div>
                <h4 style={{ margin: "4px 0 8px", fontSize: 14, color: "#991b1b" }}>
                  Build Errors ({errorRows.length})
                </h4>
                <div className="table-wrap" style={{ maxHeight: 240, overflowY: "auto" }}>
                  <table>
                    <thead>
                      <tr>
                        <th>#</th>
                        <th>Error</th>
                      </tr>
                    </thead>
                    <tbody>
                      {errorRows.map((errMsg, idx) => (
                        <tr key={idx}>
                          <td className="mono">{idx + 1}</td>
                          <td className="mono" style={{ color: "#991b1b" }}>{errMsg}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {builds.length > 1 && (
              <div>
                <h4 style={{ margin: "4px 0 8px", fontSize: 14 }}>
                  Recent Builds ({builds.length})
                </h4>
                <div className="table-wrap" style={{ maxHeight: 200, overflowY: "auto" }}>
                  <table>
                    <thead>
                      <tr>
                        <th>Build ID</th>
                        <th>Map</th>
                        <th>Format</th>
                        <th>Status</th>
                        <th>Warnings</th>
                        <th>Errors</th>
                        <th>Duration</th>
                      </tr>
                    </thead>
                    <tbody>
                      {builds.map((b) => (
                        <tr
                          key={b.build_id}
                          onClick={() => setSelectedBuildId(b.build_id)}
                          style={{
                            cursor: "pointer",
                            background: b.build_id === lastBuild.build_id ? "#eff6ff" : undefined,
                          }}
                        >
                          <td className="mono">{b.build_id}</td>
                          <td className="mono">{b.map}</td>
                          <td>{(b.format || "html5").toUpperCase()}</td>
                          <td>
                            <span className={`badge ${buildStatusBadgeClass(b.status)}`}>
                              {b.status}
                            </span>
                          </td>
                          <td>{(b.warnings || []).length}</td>
                          <td>{(b.errors || []).length}</td>
                          <td>{Number(b.duration || 0).toFixed(2)}s</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
