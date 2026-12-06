import React, { useEffect, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";

export default function HealthPage({
  onOpenTopic,
  onNavigate,
  onSuggestPlacement,
  onPrepareMerge,
}) {
  const [health, setHealth] = useState(null);
  const [builds, setBuilds] = useState([]);
  const [duplicates, setDuplicates] = useState([]);
  const [activeList, setActiveList] = useState("orphans");
  const [loading, setLoading] = useState(true);
  const [rebuilding, setRebuilding] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadAll = async () => {
    setLoading(true);
    setError("");
    try {
      const [h, b] = await Promise.all([
        apiGet("/health"),
        apiGet("/builds").catch(() => ({ builds: [] })),
      ]);
      setHealth(h);
      setBuilds(b.builds || []);
      setDuplicates(h.duplicates || []);
    } catch (err) {
      setError(err.message || "Failed to load repository health");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const handleRebuild = async () => {
    setRebuilding(true);
    setError("");
    setNotice("");
    try {
      const res = await apiPostJson("/build", {
        rebuild_impacted: true,
        format: "html5",
      });
      setNotice(res.message || `Build completed (${res.status || "done"}).`);
      const b = await apiGet("/builds").catch(() => ({ builds: [] }));
      setBuilds(b.builds || []);
    } catch (err) {
      setError(err.message || "Build trigger failed");
    } finally {
      setRebuilding(false);
    }
  };

  const counts = health?.counts || {};
  const orphans = health?.orphans || [];
  const brokenLinks = health?.broken_links || [];
  const unusedKeys = health?.unused_keys || [];
  const latestBuild = builds[0] || null;
  const warnings = latestBuild?.warning_details?.length
    ? latestBuild.warning_details
    : (latestBuild?.warnings || []).map((w) => ({ message: w, topic_path: "" }));

  return (
    <div className="space-y-4">
      {error && (
        <div className="px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs">
          {error}
        </div>
      )}
      {notice && (
        <div className="px-3 py-2 rounded border border-status-active/40 bg-status-active-bg text-on-status-active-bg text-xs">
          {notice}
        </div>
      )}

      {/* 4 KPI Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {[
          { key: "orphans", label: "Orphan Topics", val: counts.orphans ?? orphans.length },
          { key: "broken", label: "Broken Links", val: counts.broken_links ?? brokenLinks.length },
          { key: "keys", label: "Unused Keys", val: counts.unused_keys ?? unusedKeys.length },
          { key: "duplicates", label: "Duplicates", val: duplicates.length },
        ].map((kpi) => (
          <div key={kpi.key} className="dg-card flex items-center justify-between">
            <div>
              <div className="text-[11px] font-medium text-on-surface-muted">{kpi.label}</div>
              <div className="text-xl font-semibold font-mono tabular-nums text-on-surface mt-0.5">
                {loading ? "—" : kpi.val}
              </div>
            </div>
            <button
              type="button"
              onClick={() => setActiveList(kpi.key)}
              className={activeList === kpi.key ? "dg-btn-primary" : "dg-btn"}
            >
              View List
            </button>
          </div>
        ))}
      </div>

      {/* DITA-OT Build Warnings Section */}
      <section className="dg-card space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-on-surface">Build Warnings</h2>
            <p className="text-xs text-on-surface-muted">
              Targeted DITA-OT publishing checks for impacted maps ({builds.length} stored build(s)).
            </p>
          </div>
          <div className="flex items-center gap-2">
            {latestBuild && (
              <span className="dg-badge bg-primary-container text-on-primary-container font-mono">
                {latestBuild.status}
              </span>
            )}
            <button type="button" onClick={handleRebuild} disabled={rebuilding} className="dg-btn-primary">
              {rebuilding ? "Rebuilding..." : "Rebuild"}
            </button>
          </div>
        </div>

        {warnings.length > 0 ? (
          <div className="space-y-1.5 max-h-48 overflow-y-auto">
            {warnings.slice(0, 12).map((w, idx) => (
              <div
                key={idx}
                className="flex items-center justify-between gap-2 p-2 rounded bg-status-review-bg/60 border border-status-review/30 text-xs"
              >
                <span className="font-mono text-on-status-review-bg truncate">{w.message || String(w)}</span>
                {w.topic_path && (
                  <button
                    type="button"
                    onClick={() => onOpenTopic && onOpenTopic(w.topic_path)}
                    className="dg-btn px-2 py-0.5 shrink-0"
                  >
                    Open Topic
                  </button>
                )}
              </div>
            ))}
          </div>
        ) : (
          <div className="text-xs text-on-surface-subtle">
            {latestBuild?.message || "No active build warnings recorded."}
          </div>
        )}
      </section>

      {/* Active Health List (Orphans / Broken Links / Unused Keys / Semantic Duplicates) */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <section className="dg-card p-0 overflow-hidden">
          <div className="px-4 py-2.5 border-b border-outline flex items-center justify-between bg-surface-container">
            <h2 className="text-xs font-semibold text-on-surface">
              {activeList === "broken"
                ? `Broken Links (${brokenLinks.length})`
                : activeList === "keys"
                ? `Unused Keys (${unusedKeys.length})`
                : `Orphans List (${orphans.length})`}
            </h2>
            <button type="button" onClick={loadAll} className="dg-btn px-2 py-1">
              Refresh
            </button>
          </div>
          <div className="max-h-80 overflow-y-auto">
            {activeList === "broken" ? (
              <table className="dg-table">
                <thead>
                  <tr>
                    <th>Source File</th>
                    <th>Target / Code</th>
                  </tr>
                </thead>
                <tbody>
                  {brokenLinks.length === 0 ? (
                    <tr>
                      <td colSpan={2} className="text-center text-on-surface-subtle">
                        No broken links detected.
                      </td>
                    </tr>
                  ) : (
                    brokenLinks.slice(0, 25).map((b, i) => (
                      <tr key={i}>
                        <td>
                          <button
                            type="button"
                            onClick={() => onOpenTopic && onOpenTopic(b.file_path)}
                            className="font-mono text-primary hover:underline text-left"
                          >
                            {b.file_path}
                          </button>
                        </td>
                        <td className="font-mono text-status-deprecated">{b.message || b.code}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            ) : activeList === "keys" ? (
              <table className="dg-table">
                <thead>
                  <tr>
                    <th>Key Name</th>
                    <th>Defined In</th>
                  </tr>
                </thead>
                <tbody>
                  {unusedKeys.length === 0 ? (
                    <tr>
                      <td colSpan={2} className="text-center text-on-surface-subtle">
                        No unused keys detected.
                      </td>
                    </tr>
                  ) : (
                    unusedKeys.slice(0, 25).map((k, i) => (
                      <tr key={i}>
                        <td className="font-mono font-semibold">{k.key_name || k.keyname}</td>
                        <td className="font-mono text-on-surface-muted">{k.source_file || k.file_path}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            ) : (
              <table className="dg-table">
                <thead>
                  <tr>
                    <th>Topic File</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {orphans.length === 0 ? (
                    <tr>
                      <td colSpan={2} className="text-center text-on-surface-subtle">
                        Zero orphan topics.
                      </td>
                    </tr>
                  ) : (
                    orphans.slice(0, 25).map((o, i) => {
                      const path = o.file_path || o.path || o.node_key || "";
                      return (
                        <tr key={i}>
                          <td>
                            <button
                              type="button"
                              onClick={() => onOpenTopic && onOpenTopic(path)}
                              className="font-mono text-primary hover:underline text-left"
                            >
                              {path}
                            </button>
                          </td>
                          <td>
                            <button
                              type="button"
                              onClick={() => {
                                if (onSuggestPlacement) onSuggestPlacement(path);
                                else if (onNavigate) onNavigate("PlacementPage");
                              }}
                              className="dg-btn px-2 py-1"
                            >
                              Add to Map
                            </button>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            )}
          </div>
        </section>

        {/* Semantic Duplicates (V2) */}
        <section className="dg-card p-0 overflow-hidden">
          <div className="px-4 py-2.5 border-b border-outline flex items-center justify-between bg-surface-container">
            <h2 className="text-xs font-semibold text-on-surface">
              Semantic Duplicates (V2) ({duplicates.length})
            </h2>
            <button
              type="button"
              onClick={() => onNavigate && onNavigate("DuplicatesPage")}
              className="text-xs font-medium text-primary hover:underline"
            >
              Open Full View
            </button>
          </div>
          <div className="max-h-80 overflow-y-auto">
            <table className="dg-table">
              <thead>
                <tr>
                  <th>Topic Pair</th>
                  <th>Scores</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {duplicates.length === 0 ? (
                  <tr>
                    <td colSpan={3} className="text-center text-on-surface-subtle">
                      No duplicate pairs above threshold.
                    </td>
                  </tr>
                ) : (
                  duplicates.slice(0, 15).map((d, i) => (
                    <tr key={i}>
                      <td className="font-mono text-[11px]">
                        <div className="font-semibold text-on-surface">{d.title_a || d.topic_a}</div>
                        <div className="text-on-surface-subtle">vs {d.title_b || d.topic_b}</div>
                      </td>
                      <td className="font-mono text-[11px] tabular-nums">
                        <div>sem: {Number(d.semantic_score ?? d.similarity ?? 0).toFixed(2)}</div>
                        <div className="text-on-surface-subtle">
                          lex: {Number(d.lexical_score ?? d.similarity ?? 0).toFixed(2)}
                        </div>
                      </td>
                      <td>
                        <button
                          type="button"
                          onClick={() => {
                            if (onPrepareMerge) {
                              onPrepareMerge({
                                canonical_topic: d.file_path_a || d.topic_a,
                                deprecated_topics: [d.file_path_b || d.topic_b],
                              });
                            } else if (onNavigate) {
                              onNavigate("RefactorPage");
                            }
                          }}
                          className="dg-btn px-2 py-1"
                        >
                          Merge Suggestion
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  );
}
