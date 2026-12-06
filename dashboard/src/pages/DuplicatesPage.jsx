import React, { useEffect, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";

export default function DuplicatesPage({ onOpenTopic, onPrepareMerge }) {
  const [mode, setMode] = useState("semantic");
  const [threshold, setThreshold] = useState(0.85);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [reindexing, setReindexing] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadDuplicates = async (nextMode = mode, nextThresh = threshold) => {
    setLoading(true);
    setError("");
    try {
      const res = await apiGet("/duplicates", { mode: nextMode, threshold: nextThresh });
      setData(res);
    } catch (err) {
      setError(err.message || "Failed to load duplicate pairs");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadDuplicates("semantic", 0.85);
  }, []);

  const handleReindex = async () => {
    setReindexing(true);
    setError("");
    setNotice("");
    try {
      const res = await apiPostJson("/embed/reindex", {});
      setNotice(res.message || `Re-indexed ${res.indexed ?? 0} topics.`);
      await loadDuplicates();
    } catch (err) {
      setError(err.message || "Embedding re-index failed");
    } finally {
      setReindexing(false);
    }
  };

  const pairs = data?.duplicates || [];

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
      {data?.fallback_used && (
        <div className="px-3 py-2 rounded border border-status-review/40 bg-status-review-bg text-on-status-review-bg text-xs">
          Embeddings unavailable — automatically fell back to lexical similarity.
        </div>
      )}

      <div className="dg-card flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-on-surface">
            Semantic &amp; Lexical Duplicate Detection
          </h2>
          <p className="text-xs text-on-surface-muted mt-0.5">
            Compare cosine similarity from local Ollama embeddings against V1 token overlap.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={mode}
            onChange={(e) => {
              setMode(e.target.value);
              loadDuplicates(e.target.value, threshold);
            }}
            className="dg-select"
          >
            <option value="semantic">Semantic Mode</option>
            <option value="lexical">Lexical Mode</option>
          </select>
          <input
            type="number"
            min="0.5"
            max="0.99"
            step="0.01"
            value={threshold}
            onChange={(e) => setThreshold(Number(e.target.value))}
            className="dg-input w-20 font-mono"
          />
          <button type="button" onClick={() => loadDuplicates()} className="dg-btn">
            Refresh
          </button>
          <button type="button" onClick={handleReindex} disabled={reindexing} className="dg-btn-primary">
            {reindexing ? "Re-indexing..." : "Re-index Embeddings"}
          </button>
        </div>
      </div>

      <div className="dg-card p-0 overflow-hidden">
        <table className="dg-table">
          <thead>
            <tr>
              <th>Topic A</th>
              <th>Topic B</th>
              <th>Semantic Score</th>
              <th>Lexical Score</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr>
                <td colSpan={5} className="text-center text-on-surface-subtle">
                  Scanning topics...
                </td>
              </tr>
            ) : pairs.length === 0 ? (
              <tr>
                <td colSpan={5} className="text-center text-on-surface-subtle">
                  No duplicate pairs found above {threshold}.
                </td>
              </tr>
            ) : (
              pairs.slice(0, 50).map((p, idx) => (
                <tr key={idx}>
                  <td>
                    <button
                      type="button"
                      onClick={() => onOpenTopic && onOpenTopic(p.file_path_a || p.topic_a)}
                      className="text-left font-medium text-primary hover:underline"
                    >
                      {p.title_a || p.topic_a}
                    </button>
                    <div className="text-[11px] font-mono text-on-surface-subtle">
                      {p.file_path_a || p.topic_a}
                    </div>
                  </td>
                  <td>
                    <button
                      type="button"
                      onClick={() => onOpenTopic && onOpenTopic(p.file_path_b || p.topic_b)}
                      className="text-left font-medium text-primary hover:underline"
                    >
                      {p.title_b || p.topic_b}
                    </button>
                    <div className="text-[11px] font-mono text-on-surface-subtle">
                      {p.file_path_b || p.topic_b}
                    </div>
                  </td>
                  <td className="font-mono tabular-nums">
                    <span className="dg-badge bg-primary-container text-on-primary-container">
                      {Number(p.semantic_score ?? p.similarity ?? 0).toFixed(2)}
                    </span>
                  </td>
                  <td className="font-mono tabular-nums">
                    <span className="dg-badge bg-surface-container-high text-on-surface-muted">
                      {Number(p.lexical_score ?? p.similarity ?? 0).toFixed(2)}
                    </span>
                  </td>
                  <td>
                    <button
                      type="button"
                      onClick={() =>
                        onPrepareMerge &&
                        onPrepareMerge({
                          canonical_topic: p.file_path_a || p.topic_a,
                          deprecated_topics: [p.file_path_b || p.topic_b],
                        })
                      }
                      className="dg-btn-primary px-2.5 py-1"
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
    </div>
  );
}
