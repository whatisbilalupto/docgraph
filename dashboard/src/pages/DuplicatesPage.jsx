import React, { useEffect, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";

function formatPct(score) {
  if (score === null || score === undefined || Number.isNaN(Number(score))) {
    return "N/A";
  }
  return `${Math.round(Number(score) * 100)}%`;
}

export default function DuplicatesPage({ onOpenTopic, onSuggestMerge }) {
  const [mode, setMode] = useState("semantic");
  const [threshold, setThreshold] = useState(0.85);
  const [result, setResult] = useState(null);
  const [reindexInfo, setReindexInfo] = useState(null);
  const [selectedPair, setSelectedPair] = useState(null);
  const [loading, setLoading] = useState(false);
  const [reindexing, setReindexing] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadDuplicates = async (targetMode = mode, targetThreshold = threshold) => {
    setLoading(true);
    setError("");
    try {
      const data = await apiGet("/duplicates", {
        mode: targetMode,
        threshold: targetThreshold,
      });
      setResult(data);
    } catch (err) {
      setError(err.message || "Failed to detect duplicate topics");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadDuplicates(mode, threshold);
  }, [mode]);

  const handleReindex = async () => {
    setReindexing(true);
    setError("");
    setNotice("");
    try {
      const res = await apiPostJson("/embed/reindex", {});
      setReindexInfo(res);
      setNotice(
        res.message ||
          `Indexed ${res.indexed || 0} topic embedding(s) using ${res.model || "default model"}.`
      );
      await loadDuplicates(mode, threshold);
    } catch (err) {
      setError(err.message || "Failed to re-index embeddings");
    } finally {
      setReindexing(false);
    }
  };

  const handleApplyThreshold = (e) => {
    e.preventDefault();
    loadDuplicates(mode, threshold);
  };

  const duplicates = result?.duplicates || [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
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
            <h2 style={{ margin: 0, fontSize: 16 }}>Duplicate Topics</h2>
            <p className="muted" style={{ margin: "4px 0 0", fontSize: 13 }}>
              Compare DITA topics using semantic vector similarity and lexical overlap.
            </p>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <div style={{ display: "flex", gap: 4 }} role="group" aria-label="Similarity mode">
              <button
                type="button"
                className={`btn ${mode === "semantic" ? "btn-primary" : ""}`}
                onClick={() => setMode("semantic")}
                disabled={loading || reindexing}
              >
                Semantic
              </button>
              <button
                type="button"
                className={`btn ${mode === "lexical" ? "btn-primary" : ""}`}
                onClick={() => setMode("lexical")}
                disabled={loading || reindexing}
              >
                Lexical
              </button>
            </div>

            <form onSubmit={handleApplyThreshold} style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <label style={{ fontSize: 12, fontWeight: 600 }}>
                Threshold:{" "}
                <input
                  type="number"
                  min="0.1"
                  max="1.0"
                  step="0.05"
                  value={threshold}
                  onChange={(e) => setThreshold(Number(e.target.value))}
                  className="input"
                  style={{ width: 74 }}
                />
              </label>
              <button type="submit" className="btn" disabled={loading || reindexing}>
                {loading ? "Scanning..." : "Scan"}
              </button>
            </form>

            <button
              type="button"
              className="btn btn-primary"
              onClick={handleReindex}
              disabled={reindexing || loading}
            >
              {reindexing ? "Re-indexing..." : "Re-index Embeddings"}
            </button>
          </div>
        </div>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {notice && <div className="alert alert-success">{notice}</div>}

      {result?.fallback_used && (
        <div className="alert alert-info">
          Embeddings unavailable — fell back to lexical similarity ({result.mode}).
        </div>
      )}

      {reindexInfo && (
        <div className="card" style={{ fontSize: 13, display: "flex", gap: 16, flexWrap: "wrap" }}>
          <span>
            <strong>Model:</strong> <span className="mono">{reindexInfo.model || "—"}</span>
          </span>
          <span>
            <strong>Indexed:</strong> {reindexInfo.indexed ?? 0}
          </span>
          <span>
            <strong>Skipped:</strong> {reindexInfo.skipped ?? 0}
          </span>
          <span>
            <strong>Fallback Used:</strong> {reindexInfo.fallback_used ? "Yes" : "No"}
          </span>
        </div>
      )}

      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
          <h3 style={{ margin: 0, fontSize: 15 }}>
            Detected Duplicate Pairs ({result?.count ?? duplicates.length})
          </h3>
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <span className="badge badge-grey">Mode: {result?.mode || mode}</span>
            <span className="badge badge-grey">
              Threshold: {Math.round(((result?.threshold ?? threshold) || 0) * 100)}%
            </span>
          </div>
        </div>

        {duplicates.length === 0 ? (
          <p className="muted" style={{ fontSize: 13, margin: 0 }}>
            {loading ? "Scanning repository topics..." : "No duplicate topic pairs above the current threshold."}
          </p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Topic A</th>
                  <th>Topic B</th>
                  <th>Semantic</th>
                  <th>Lexical</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {duplicates.map((pair, idx) => (
                  <tr key={`${pair.topic_a}-${pair.topic_b}-${idx}`}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{pair.title_a || pair.file_path_a}</div>
                      <button
                        type="button"
                        className="btn"
                        style={{ padding: "2px 6px", fontSize: 11, marginTop: 4 }}
                        onClick={() => onOpenTopic?.(pair.file_path_a)}
                      >
                        <span className="mono">{pair.file_path_a}</span>
                      </button>
                    </td>
                    <td>
                      <div style={{ fontWeight: 600 }}>{pair.title_b || pair.file_path_b}</div>
                      <button
                        type="button"
                        className="btn"
                        style={{ padding: "2px 6px", fontSize: 11, marginTop: 4 }}
                        onClick={() => onOpenTopic?.(pair.file_path_b)}
                      >
                        <span className="mono">{pair.file_path_b}</span>
                      </button>
                    </td>
                    <td>
                      <span
                        className={`badge ${
                          pair.semantic_score !== null && pair.semantic_score !== undefined
                            ? pair.semantic_score >= threshold
                              ? "badge-yellow"
                              : "badge-grey"
                            : "badge-grey"
                        }`}
                      >
                        {formatPct(pair.semantic_score)}
                      </span>
                    </td>
                    <td>
                      <span
                        className={`badge ${
                          (pair.lexical_score || 0) >= threshold ? "badge-yellow" : "badge-grey"
                        }`}
                      >
                        {formatPct(pair.lexical_score)}
                      </span>
                    </td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() => setSelectedPair(pair)}
                      >
                        Merge Suggestion
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {selectedPair && (
        <div className="card" style={{ borderColor: "#2563eb", display: "flex", flexDirection: "column", gap: 10 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h3 style={{ margin: 0, fontSize: 15 }}>Merge Suggestion Preview</h3>
            <button type="button" className="btn" onClick={() => setSelectedPair(null)}>
              Close
            </button>
          </div>
          <div style={{ fontSize: 13 }}>
            <div>
              <strong>Canonical Topic:</strong>{" "}
              <span className="mono">
                {selectedPair.merge_suggestion?.canonical_topic || selectedPair.file_path_a}
              </span>
            </div>
            <div style={{ marginTop: 4 }}>
              <strong>Deprecated Topic(s):</strong>{" "}
              <span className="mono">
                {(selectedPair.merge_suggestion?.deprecated_topics || [selectedPair.file_path_b]).join(", ")}
              </span>
            </div>
            <div style={{ marginTop: 4 }} className="muted">
              Semantic: {formatPct(selectedPair.semantic_score)} • Lexical:{" "}
              {formatPct(selectedPair.lexical_score)}
            </div>
          </div>
          <div>
            <button
              type="button"
              className="btn btn-success"
              onClick={() => {
                onSuggestMerge?.({
                  canonical_topic:
                    selectedPair.merge_suggestion?.canonical_topic || selectedPair.file_path_a,
                  deprecated_topics: selectedPair.merge_suggestion?.deprecated_topics || [
                    selectedPair.file_path_b,
                  ],
                  redirect: true,
                });
              }}
            >
              Open in Refactor (Merge)
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
