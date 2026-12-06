import React, { useEffect, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";

const DEFAULT_SPLIT_YAML = `source_topic: admin-guide/admin-overview.dita
delete_original: false
targets:
  - title: Admin Overview Concepts
    elements:
      - sec-concepts
  - title: Admin Overview Steps
    elements:
      - sec-steps`;

export default function RefactorPage({ onOpenTopic, initialMergePlan }) {
  const [activeTab, setActiveTab] = useState(initialMergePlan ? "merge" : "split");
  const [role, setRole] = useState("lead");
  const [topics, setTopics] = useState([]);

  // Split state
  const [splitSource, setSplitSource] = useState("admin-guide/admin-overview.dita");
  const [splitYaml, setSplitYaml] = useState(DEFAULT_SPLIT_YAML);
  const [splitResult, setSplitResult] = useState(null);

  // Merge state
  const [canonicalTopic, setCanonicalTopic] = useState(
    initialMergePlan?.canonical_topic || ""
  );
  const [deprecatedInput, setDeprecatedInput] = useState(
    (initialMergePlan?.deprecated_topics || []).join("\n")
  );
  const [redirectEnabled, setRedirectEnabled] = useState(
    initialMergePlan?.redirect !== undefined ? Boolean(initialMergePlan.redirect) : true
  );
  const [archiveMap, setArchiveMap] = useState("");
  const [mergeResult, setMergeResult] = useState(null);
  const [blockedInfo, setBlockedInfo] = useState(null);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (initialMergePlan) {
      setActiveTab("merge");
      if (initialMergePlan.canonical_topic) {
        setCanonicalTopic(initialMergePlan.canonical_topic);
      }
      if (Array.isArray(initialMergePlan.deprecated_topics)) {
        setDeprecatedInput(initialMergePlan.deprecated_topics.join("\n"));
      }
      if (initialMergePlan.redirect !== undefined) {
        setRedirectEnabled(Boolean(initialMergePlan.redirect));
      }
    }
  }, [initialMergePlan]);

  useEffect(() => {
    apiGet("/topics", { limit: 200 })
      .then((res) => setTopics(res.topics || []))
      .catch(() => {});
  }, []);

  const runSplit = async (dryRun) => {
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const payload = {
        plan_yaml: splitYaml,
        dry_run: dryRun,
        approval: true,
        role,
      };
      if (splitSource.trim()) {
        payload.source_topic = splitSource.trim();
      }
      const data = await apiPostJson("/split", payload);
      setSplitResult(data);
      setNotice(
        dryRun
          ? `Dry-run split preview ready for '${data.source_topic}' (${(data.new_topics || []).length} target topics).`
          : `Split approved and applied for '${data.source_topic}'.`
      );
    } catch (err) {
      setError(err.message || "Split operation failed");
    } finally {
      setLoading(false);
    }
  };

  const runMerge = async (dryRun) => {
    setLoading(true);
    setError("");
    setNotice("");
    setBlockedInfo(null);

    const deprecatedTopics = deprecatedInput
      .split(/[\n,]+/)
      .map((s) => s.trim())
      .filter(Boolean);

    try {
      const data = await apiPostJson("/merge", {
        plan: {
          canonical_topic: canonicalTopic.trim(),
          deprecated_topics: deprecatedTopics,
          redirect: redirectEnabled,
          archive_map: archiveMap.trim() || null,
        },
        dry_run: dryRun,
        approval: true,
        role,
      });
      setMergeResult(data);
      setNotice(
        dryRun
          ? `Dry-run merge preview ready: ${(data.deprecated_topics || []).length} topic(s) -> '${data.canonical_topic}'.`
          : `Merge approved and applied into '${data.canonical_topic}'.`
      );
    } catch (err) {
      if (err.data?.blocked) {
        setBlockedInfo(err.data);
      }
      setError(err.message || "Merge operation failed");
    } finally {
      setLoading(false);
    }
  };

  const splitPreviewSource = splitResult?.preview?.source || {};
  const splitPreviewTargets = splitResult?.preview?.targets || splitResult?.new_topics || [];

  const mergeCanonical = mergeResult?.preview?.canonical || {
    file_path: mergeResult?.canonical_topic,
    id: mergeResult?.canonical_id,
  };
  const mergeDeprecated = mergeResult?.preview?.deprecated || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <datalist id="refactor-topic-list">
        {topics.map((t) => (
          <option key={t.node_key || t.file_path} value={t.file_path}>
            {t.title || t.file_path}
          </option>
        ))}
      </datalist>

      <div className="card">
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 12,
          }}
        >
          <div>
            <h2 style={{ margin: 0, fontSize: 16 }}>Topic Refactor (Split &amp; Merge)</h2>
            <p className="muted" style={{ margin: "4px 0 0", fontSize: 13 }}>
              AST-safe DITA topic splitting and merging with dry-run preview and lead approval gate.
            </p>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <label style={{ fontSize: 12, fontWeight: 600 }}>
              Role:{" "}
              <select
                className="select"
                value={role}
                onChange={(e) => setRole(e.target.value)}
              >
                <option value="lead">lead</option>
                <option value="admin">admin</option>
                <option value="author">author</option>
              </select>
            </label>

            <div style={{ display: "flex", gap: 6 }}>
              <button
                type="button"
                className={`btn ${activeTab === "split" ? "btn-primary" : ""}`}
                onClick={() => {
                  setActiveTab("split");
                  setError("");
                  setNotice("");
                }}
              >
                Split
              </button>
              <button
                type="button"
                className={`btn ${activeTab === "merge" ? "btn-primary" : ""}`}
                onClick={() => {
                  setActiveTab("merge");
                  setError("");
                  setNotice("");
                }}
              >
                Merge
              </button>
            </div>
          </div>
        </div>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {notice && <div className="alert alert-success">{notice}</div>}

      {activeTab === "split" && (
        <>
          <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h3 style={{ margin: 0, fontSize: 15 }}>Split Plan</h3>
              <div style={{ display: "flex", gap: 8 }}>
                <button
                  type="button"
                  className="btn"
                  disabled={loading}
                  onClick={() => runSplit(true)}
                >
                  Preview
                </button>
                <button
                  type="button"
                  className="btn btn-success"
                  disabled={loading}
                  onClick={() => runSplit(false)}
                >
                  Approve
                </button>
              </div>
            </div>

            <div>
              <label style={{ display: "block", fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
                Source Topic Override (optional)
              </label>
              <input
                className="input"
                list="refactor-topic-list"
                style={{ width: "100%" }}
                placeholder="e.g. admin-guide/admin-overview.dita"
                value={splitSource}
                onChange={(e) => setSplitSource(e.target.value)}
              />
            </div>

            <div>
              <label style={{ display: "block", fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
                Split Plan YAML
              </label>
              <textarea
                className="textarea"
                rows={9}
                style={{ width: "100%" }}
                value={splitYaml}
                onChange={(e) => setSplitYaml(e.target.value)}
              />
            </div>
          </div>

          {splitResult && (
            <div className="grid-2">
              {/* Left Column: Old Topic */}
              <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <h3 style={{ margin: 0, fontSize: 15 }}>Old Topic</h3>
                  <span
                    className={`badge ${
                      splitResult.original_topic_status === "deleted" ? "badge-red" : "badge-yellow"
                    }`}
                  >
                    {splitResult.original_topic_status || "deprecated"}
                  </span>
                </div>

                <div style={{ fontSize: 13 }}>
                  <div>
                    <span className="muted">Path:</span>{" "}
                    <span className="mono">{splitResult.source_topic}</span>
                  </div>
                  <div>
                    <span className="muted">Original ID:</span>{" "}
                    <span className="mono">{splitResult.source_id || "—"}</span>
                  </div>
                  {splitPreviewSource.title && (
                    <div>
                      <span className="muted">Title:</span> {splitPreviewSource.title}
                    </div>
                  )}
                  {splitPreviewSource.redirect_to && (
                    <div>
                      <span className="muted">redirect-to:</span>{" "}
                      <span className="mono">{splitPreviewSource.redirect_to}</span>
                    </div>
                  )}
                </div>

                {onOpenTopic && (
                  <div>
                    <button
                      type="button"
                      className="btn"
                      onClick={() => onOpenTopic(splitResult.source_topic)}
                    >
                      View in Graph
                    </button>
                  </div>
                )}

                <div>
                  <h4 style={{ margin: "6px 0", fontSize: 13 }}>
                    Flagged Ambiguous Xrefs ({(splitResult.xrefs_flagged || []).length})
                  </h4>
                  {(splitResult.xrefs_flagged || []).length === 0 ? (
                    <p className="muted" style={{ fontSize: 12, margin: 0 }}>
                      No ambiguous xrefs flagged.
                    </p>
                  ) : (
                    <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12 }}>
                      {splitResult.xrefs_flagged.map((fx, i) => (
                        <li key={i}>
                          <span className="mono">{fx.source_file}</span>:{fx.line} —{" "}
                          <span className="mono">{fx.href}</span> ({fx.reason})
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div>
                  <h4 style={{ margin: "6px 0", fontSize: 13 }}>
                    Conref Warnings ({(splitResult.conref_warnings || []).length})
                  </h4>
                  {(splitResult.conref_warnings || []).length === 0 ? (
                    <p className="muted" style={{ fontSize: 12, margin: 0 }}>
                      No conref warnings.
                    </p>
                  ) : (
                    <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: "#92400e" }}>
                      {splitResult.conref_warnings.map((w, i) => (
                        <li key={i}>{w}</li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>

              {/* Right Column: Proposed New Topics */}
              <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <h3 style={{ margin: 0, fontSize: 15 }}>
                    Proposed New Topics ({splitPreviewTargets.length})
                  </h3>
                  <span className={`badge ${splitResult.dry_run ? "badge-blue" : "badge-green"}`}>
                    {splitResult.dry_run ? "Dry-Run Preview" : "Applied"}
                  </span>
                </div>

                {splitPreviewTargets.map((t, idx) => (
                  <div
                    key={t.id || idx}
                    style={{
                      border: "1px solid #e2e8f0",
                      borderRadius: 8,
                      padding: 10,
                      background: "#f8fafc",
                      fontSize: 13,
                    }}
                  >
                    <div style={{ fontWeight: 700 }}>{t.title}</div>
                    <div className="mono muted" style={{ fontSize: 12 }}>
                      {t.file_path} (id={t.id})
                    </div>
                    <div style={{ marginTop: 4, fontSize: 12 }}>
                      <span className="muted">Elements:</span>{" "}
                      {(t.elements || []).map((el) => (
                        <span key={el} className="badge badge-grey" style={{ marginRight: 4 }}>
                          #{el}
                        </span>
                      ))}
                    </div>
                  </div>
                ))}

                <div style={{ fontSize: 12 }}>
                  <strong>Xrefs Rewritten:</strong> {(splitResult.xrefs_rewritten || []).length} •{" "}
                  <strong>Conrefs Updated:</strong> {(splitResult.conrefs_updated || []).length} •{" "}
                  <strong>Maps Updated:</strong> {(splitResult.maps_updated || []).length}
                </div>

                {(splitResult.prs || []).length > 0 && (
                  <div style={{ fontSize: 12 }}>
                    <strong>PR Batches:</strong>{" "}
                    {splitResult.prs.map((p) => p.branch_name).join(", ")}
                  </div>
                )}
              </div>
            </div>
          )}
        </>
      )}

      {activeTab === "merge" && (
        <>
          <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h3 style={{ margin: 0, fontSize: 15 }}>Merge Plan</h3>
              <div style={{ display: "flex", gap: 8 }}>
                <button
                  type="button"
                  className="btn"
                  disabled={loading}
                  onClick={() => runMerge(true)}
                >
                  Preview
                </button>
                <button
                  type="button"
                  className="btn btn-success"
                  disabled={loading}
                  onClick={() => runMerge(false)}
                >
                  Approve
                </button>
              </div>
            </div>

            <div className="grid-2">
              <div>
                <label style={{ display: "block", fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
                  Canonical Topic
                </label>
                <input
                  className="input"
                  list="refactor-topic-list"
                  style={{ width: "100%" }}
                  placeholder="e.g. install-guide/install-overview.dita"
                  value={canonicalTopic}
                  onChange={(e) => setCanonicalTopic(e.target.value)}
                />
              </div>

              <div>
                <label style={{ display: "block", fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
                  Archive Map (optional)
                </label>
                <input
                  className="input"
                  style={{ width: "100%" }}
                  placeholder="e.g. maps/archive-2.0.ditamap"
                  value={archiveMap}
                  onChange={(e) => setArchiveMap(e.target.value)}
                />
              </div>
            </div>

            <div>
              <label style={{ display: "block", fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
                Deprecated Topics (comma or newline separated)
              </label>
              <textarea
                className="textarea"
                rows={4}
                style={{ width: "100%" }}
                placeholder="duplicates/dup-topic-01.dita"
                value={deprecatedInput}
                onChange={(e) => setDeprecatedInput(e.target.value)}
              />
            </div>

            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13 }}>
              <input
                type="checkbox"
                checked={redirectEnabled}
                onChange={(e) => setRedirectEnabled(e.target.checked)}
              />
              Add <code>&lt;othermeta name=&quot;redirect-to&quot;/&gt;</code> to deprecated topics
            </label>
          </div>

          {blockedInfo && (
            <div className="card" style={{ borderColor: "#fecaca", background: "#fef2f2" }}>
              <h3 style={{ margin: "0 0 8px", fontSize: 15, color: "#991b1b" }}>
                Merge Blocked: Missing Conref Element IDs
              </h3>
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
                {(blockedInfo.missing_conrefs || []).map((m, idx) => (
                  <li key={idx}>
                    <span className="mono">{m.source_file}</span>:{m.line} —{" "}
                    <span className="mono">{m.conref}</span> (missing{" "}
                    <span className="mono">#{m.missing_element_id}</span>)
                  </li>
                ))}
              </ul>
            </div>
          )}

          {mergeResult && (
            <div className="grid-2">
              {/* Left Column: Deprecated Diff */}
              <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <h3 style={{ margin: 0, fontSize: 15 }}>
                    Deprecated Topics ({(mergeResult.deprecated_topics || []).length})
                  </h3>
                  <span className="badge badge-yellow">status=deprecated</span>
                </div>

                {(mergeDeprecated.length > 0
                  ? mergeDeprecated
                  : (mergeResult.deprecated_topics || []).map((fp) => ({ file_path: fp }))
                ).map((dep, idx) => (
                  <div
                    key={dep.file_path || idx}
                    style={{
                      border: "1px solid #fde68a",
                      borderRadius: 8,
                      padding: 10,
                      background: "#fefce8",
                      fontSize: 13,
                    }}
                  >
                    <div className="mono" style={{ fontWeight: 700 }}>
                      - {dep.file_path}
                    </div>
                    {dep.title && <div>{dep.title}</div>}
                    <div className="muted" style={{ fontSize: 12 }}>
                      id={dep.id || "—"} • redirect-to={dep.redirect_to || mergeCanonical.id || "—"}
                    </div>
                  </div>
                ))}

                <div style={{ fontSize: 12 }}>
                  <strong>Archive Map:</strong>{" "}
                  <span className="mono">{mergeResult.archive_map || "—"}</span>
                </div>
              </div>

              {/* Right Column: Canonical Diff */}
              <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <h3 style={{ margin: 0, fontSize: 15 }}>Canonical Topic</h3>
                  <span className={`badge ${mergeResult.dry_run ? "badge-blue" : "badge-green"}`}>
                    {mergeResult.dry_run ? "Dry-Run Preview" : "Applied"}
                  </span>
                </div>

                <div
                  style={{
                    border: "1px solid #bbf7d0",
                    borderRadius: 8,
                    padding: 10,
                    background: "#f0fdf4",
                    fontSize: 13,
                  }}
                >
                  <div className="mono" style={{ fontWeight: 700 }}>
                    + {mergeCanonical.file_path}
                  </div>
                  {mergeCanonical.title && <div>{mergeCanonical.title}</div>}
                  <div className="muted" style={{ fontSize: 12 }}>
                    Kept ID: <span className="mono">{mergeCanonical.id || "—"}</span>
                  </div>
                </div>

                <div style={{ fontSize: 12 }}>
                  <strong>Xrefs Rewritten:</strong> {(mergeResult.xrefs_rewritten || []).length} •{" "}
                  <strong>Conrefs Rewritten:</strong> {(mergeResult.conrefs_rewritten || []).length} •{" "}
                  <strong>Keydefs Rewritten:</strong> {(mergeResult.keydefs_rewritten || []).length}
                </div>

                <div style={{ fontSize: 12 }}>
                  <strong>Active Maps Updated ({(mergeResult.maps_updated || []).length}):</strong>{" "}
                  {(mergeResult.maps_updated || []).length > 0
                    ? mergeResult.maps_updated.join(", ")
                    : "None"}
                </div>

                {(mergeResult.prs || []).length > 0 && (
                  <div style={{ fontSize: 12 }}>
                    <strong>PR Batches:</strong>{" "}
                    {mergeResult.prs.map((p) => p.branch_name).join(", ")}
                  </div>
                )}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
