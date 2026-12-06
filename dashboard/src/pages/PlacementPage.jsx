import React, { useState } from "react";
import { apiGet, apiPostJson, apiUploadFile } from "../api.js";

export default function PlacementPage() {
  const [topicPath, setTopicPath] = useState("");
  const [mode, setMode] = useState("semantic");
  const [selectedFile, setSelectedFile] = useState(null);
  const [proposal, setProposal] = useState(null);
  const [insertResult, setInsertResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const analyzeExistingTopic = async (pathStr, targetMode = mode) => {
    if (!pathStr.trim()) return;
    setLoading(true);
    setError("");
    setNotice("");
    setInsertResult(null);
    try {
      const data = await apiGet("/placement", {
        new_topic: pathStr.trim(),
        mode: targetMode,
      });
      setProposal(data);
    } catch (err) {
      setError(err.message || "Failed to analyze topic placement");
    } finally {
      setLoading(false);
    }
  };

  const handleAnalyzePath = async (e) => {
    e.preventDefault();
    await analyzeExistingTopic(topicPath, mode);
  };

  const handleModeChange = async (nextMode) => {
    setMode(nextMode);
    if (topicPath.trim() && proposal) {
      await analyzeExistingTopic(topicPath, nextMode);
    }
  };

  const handleUploadFile = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setSelectedFile(file);
    setLoading(true);
    setError("");
    setNotice("");
    setInsertResult(null);
    try {
      const data = await apiUploadFile(`/placement/upload?mode=${encodeURIComponent(mode)}`, file);
      setProposal(data);
      if (data.new_topic_path) setTopicPath(data.new_topic_path);
      setNotice(`Uploaded '${file.name}' and analyzed placement.`);
    } catch (err) {
      setError(err.message || "Failed to upload topic");
    } finally {
      setLoading(false);
    }
  };

  const handleInsertIntoMap = async (suggestion) => {
    if (!proposal?.new_topic_path) return;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const res = await apiPostJson("/placement/insert", {
        new_topic: proposal.new_topic_path,
        map_file: suggestion.map_file_path,
        insert_after: suggestion.insert_after_file || "",
        approval: true,
      });
      setInsertResult(res);
      setNotice(res.message || `Inserted into ${suggestion.map_file_path}`);
    } catch (err) {
      setError(err.message || "Failed to insert topicref");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card">
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 10,
            marginBottom: 12,
          }}
        >
          <h2 style={{ margin: 0, fontSize: 16 }}>
            New Topic Placement &amp; Duplicate Check
          </h2>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }} role="group" aria-label="Placement scoring mode">
            <span className="muted" style={{ fontSize: 12, fontWeight: 600 }}>Mode:</span>
            <button
              type="button"
              className={`btn ${mode === "semantic" ? "btn-primary" : ""}`}
              disabled={loading}
              onClick={() => handleModeChange("semantic")}
            >
              Semantic
            </button>
            <button
              type="button"
              className={`btn ${mode === "lexical" ? "btn-primary" : ""}`}
              disabled={loading}
              onClick={() => handleModeChange("lexical")}
            >
              Lexical
            </button>
          </div>
        </div>
        <div className="grid-2">
          <div>
            <label style={{ display: "block", fontSize: 13, fontWeight: 600, marginBottom: 6 }}>
              Upload a .dita topic file
            </label>
            <input
              type="file"
              accept=".dita,.xml"
              onChange={handleUploadFile}
              className="input"
              style={{ width: "100%" }}
            />
            {selectedFile && (
              <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
                Selected: {selectedFile.name}
              </div>
            )}
          </div>

          <form onSubmit={handleAnalyzePath}>
            <label style={{ display: "block", fontSize: 13, fontWeight: 600, marginBottom: 6 }}>
              Or enter an existing topic path in the repo
            </label>
            <div style={{ display: "flex", gap: 8 }}>
              <input
                className="input"
                style={{ flex: 1 }}
                placeholder="e.g. orphans/orphan-topic-01.dita"
                value={topicPath}
                onChange={(e) => setTopicPath(e.target.value)}
              />
              <button type="submit" className="btn btn-primary" disabled={loading}>
                {loading ? "Analyzing..." : "Suggest Placement"}
              </button>
            </div>
          </form>
        </div>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {notice && <div className="alert alert-success">{notice}</div>}

      {proposal && (
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <div>
              <h3 style={{ margin: 0, fontSize: 15 }}>
                Placement Proposal for <span className="mono">{proposal.new_topic_path}</span>
              </h3>
              <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>
                Product: <strong>{proposal.product || "—"}</strong> • Version:{" "}
                <strong>{proposal.version || "—"}</strong> • Audience:{" "}
                <strong>{proposal.audience || "—"}</strong>
              </div>
            </div>
            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              {proposal.mode && (
                <span className="badge badge-grey">{proposal.mode}</span>
              )}
              <span className={`badge ${proposal.blocked ? "badge-red" : "badge-green"}`}>
                {proposal.status}
              </span>
            </div>
          </div>

          {proposal.fallback_used && (
            <div className="alert alert-info">
              Embeddings unavailable — fell back to lexical placement scores.
            </div>
          )}

          {proposal.message && <div className="alert alert-info">{proposal.message}</div>}

          {(proposal.duplicate_matches || []).length > 0 && (
            <div>
              <h4 style={{ margin: "0 0 8px", color: "#dc2626", fontSize: 14 }}>
                Near-Duplicate Matches ({proposal.duplicate_matches.length})
              </h4>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Existing File</th>
                      <th>Title</th>
                      <th>Similarity</th>
                      <th>Suggested Reuse</th>
                    </tr>
                  </thead>
                  <tbody>
                    {proposal.duplicate_matches.map((dup) => (
                      <tr key={dup.node_key}>
                        <td className="mono">{dup.file_path}</td>
                        <td>{dup.title || "—"}</td>
                        <td>{Math.round((dup.similarity || 0) * 100)}%</td>
                        <td className="mono">{dup.suggested_conref || dup.suggested_xref || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div>
            <h4 style={{ margin: "0 0 10px", fontSize: 14 }}>
              Suggested Maps ({(proposal.suggestions || []).length})
            </h4>
            {(proposal.suggestions || []).length === 0 ? (
              <p className="muted" style={{ fontSize: 13 }}>No map placement suggestions returned.</p>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                {proposal.suggestions.map((s, idx) => {
                  const pct = Math.min(100, Math.max(0, Math.round((s.confidence || 0) * 100)));
                  return (
                    <div
                      key={`${s.map_file_path}-${idx}`}
                      style={{
                        border: "1px solid #e2e8f0",
                        borderRadius: 8,
                        padding: 14,
                        background: "#f8fafc",
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
                        <div>
                          <div style={{ fontWeight: 700, fontSize: 14 }}>
                            {s.map_title || s.map_file_path}
                          </div>
                          <div className="mono muted">{s.map_file_path}</div>
                        </div>
                        <button
                          type="button"
                          className="btn btn-success"
                          disabled={loading || proposal.blocked}
                          onClick={() => handleInsertIntoMap(s)}
                        >
                          Insert into Map
                        </button>
                      </div>

                      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10, marginTop: 10, fontSize: 13 }}>
                        <div>
                          <span className="muted">Chapter:</span>{" "}
                          <strong>{s.chapter_title || "Root / Top-level"}</strong>
                        </div>
                        <div>
                          <span className="muted">Insert After:</span>{" "}
                          <strong className="mono">
                            {s.insert_after_file || s.insert_after_title || "End of map"}
                          </strong>
                        </div>
                      </div>

                      {/* Confidence & Score Breakdown */}
                      {(s.lexical_score !== undefined || s.semantic_score !== undefined) && (
                        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 10 }}>
                          <span className="badge badge-grey">
                            Lexical: {Math.round((s.lexical_score || 0) * 100)}%
                          </span>
                          <span className="badge badge-grey">
                            Semantic: {Math.round((s.semantic_score || 0) * 100)}%
                          </span>
                          <span className="badge badge-green">
                            Combined: {Math.round(((s.combined_score ?? s.confidence) || 0) * 100)}%
                          </span>
                        </div>
                      )}

                      <div style={{ marginTop: 10 }}>
                        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, marginBottom: 4 }}>
                          <span className="muted">
                            {s.combined_score !== undefined ? "Combined Confidence" : "Confidence"}
                          </span>
                          <strong>{pct}%</strong>
                        </div>
                        <div style={{ height: 8, background: "#e2e8f0", borderRadius: 999, overflow: "hidden" }}>
                          <div
                            style={{
                              width: `${pct}%`,
                              height: "100%",
                              background: pct >= 70 ? "#22c55e" : pct >= 40 ? "#eab308" : "#94a3b8",
                            }}
                          />
                        </div>
                      </div>

                      {s.reason && (
                        <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>
                          {s.reason}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          {insertResult && (
            <div className="alert alert-success">
              Inserted <span className="mono">{insertResult.topic_file_path}</span> into{" "}
              <span className="mono">{insertResult.map_file_path}</span>.
            </div>
          )}
        </div>
      )}
    </div>
  );
}
