import React, { useState } from "react";
import { askRag, buildRagIndex, searchRag } from "../api.js";

export default function RagPage() {
  const [query, setQuery] = useState("");
  const [product, setProduct] = useState("");
  const [version, setVersion] = useState("");
  const [topK, setTopK] = useState("5");
  const [indexInfo, setIndexInfo] = useState(null);
  const [searchResults, setSearchResults] = useState(null);
  const [askResult, setAskResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const handleRebuildIndex = async () => {
    setBusy(true);
    setError("");
    try {
      const res = await buildRagIndex({});
      setIndexInfo(res);
    } catch (err) {
      setError(err.message || "Failed to rebuild GraphRAG index.");
    } finally {
      setBusy(false);
    }
  };

  const handleSearch = async () => {
    if (!query.trim()) {
      setError("Enter a search query first.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const res = await searchRag({
        q: query.trim(),
        top_k: Number(topK) || 5,
        ...(product.trim() ? { product: product.trim() } : {}),
        ...(version.trim() ? { version: version.trim() } : {}),
      });
      setSearchResults(res);
    } catch (err) {
      setError(err.message || "GraphRAG search failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleAsk = async (e) => {
    e.preventDefault();
    if (!query.trim()) {
      setError("Enter a question first.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const res = await askRag({
        query: query.trim(),
        top_k: Number(topK) || 5,
        ...(product.trim() ? { product: product.trim() } : {}),
        ...(version.trim() ? { version: version.trim() } : {}),
      });
      setAskResult(res);
    } catch (err) {
      setError(err.message || "GraphRAG question answering failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-on-surface">GraphRAG Knowledge Retrieval</h2>
          <p className="text-sm text-on-surface-muted">
            Offline SQLite FTS5 retrieval with 1-hop knowledge-graph context and strictly extractive answers.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {indexInfo && (
            <span className="px-2.5 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-xs font-mono text-emerald-800">
              {indexInfo.backend?.toUpperCase()} &middot; {indexInfo.indexed_topics} topics
            </span>
          )}
          <button
            type="button"
            onClick={handleRebuildIndex}
            disabled={busy}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded bg-slate-900 text-white text-xs font-medium hover:bg-slate-800 disabled:opacity-50"
          >
            <span className="material-symbols-outlined text-[16px]">refresh</span>
            Rebuild RAG Index
          </button>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"
        >
          {error}
        </div>
      )}

      <form
        onSubmit={handleAsk}
        className="bg-surface border border-border-hairline rounded-lg p-5 space-y-3"
      >
        <div className="grid grid-cols-1 md:grid-cols-6 gap-3">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search or ask a DITA documentation question..."
            className="md:col-span-3 rounded border border-border-hairline bg-white px-3 py-2 text-xs text-on-surface"
          />
          <input
            type="text"
            value={product}
            onChange={(e) => setProduct(e.target.value)}
            placeholder="Product (optional)"
            className="rounded border border-border-hairline bg-white px-3 py-2 text-xs font-mono"
          />
          <input
            type="text"
            value={version}
            onChange={(e) => setVersion(e.target.value)}
            placeholder="Version (optional)"
            className="rounded border border-border-hairline bg-white px-3 py-2 text-xs font-mono"
          />
          <input
            type="text"
            value={topK}
            onChange={(e) => setTopK(e.target.value)}
            placeholder="Top-K"
            className="rounded border border-border-hairline bg-white px-3 py-2 text-xs font-mono"
          />
        </div>
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={handleSearch}
            disabled={busy}
            className="px-3.5 py-2 rounded border border-border-hairline bg-white text-xs font-medium hover:bg-slate-50 disabled:opacity-50"
          >
            Search Graph
          </button>
          <button
            type="submit"
            disabled={busy}
            className="px-3.5 py-2 rounded bg-primary text-white text-xs font-medium hover:bg-indigo-700 disabled:opacity-50"
          >
            Ask Grounded Question
          </button>
        </div>
      </form>

      {askResult && (
        <div className="bg-surface border border-border-hairline rounded-lg p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-on-surface">Extractive Answer</h3>
            <span className="px-2.5 py-0.5 rounded-full bg-indigo-50 border border-indigo-200 text-xs font-mono text-primary">
              Confidence: {Math.round(Number(askResult.confidence || 0) * 100)}%
            </span>
          </div>
          <p className="text-sm text-on-surface leading-relaxed bg-white border border-border-hairline rounded p-3.5">
            {askResult.answer}
          </p>
          <div>
            <h4 className="text-xs font-semibold uppercase tracking-wider text-on-surface-muted mb-2">
              Grounded Sources ({(askResult.sources || []).length})
            </h4>
            {(askResult.sources || []).length === 0 ? (
              <p className="text-xs text-on-surface-muted">No matching source topics.</p>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {askResult.sources.map((src) => (
                  <div key={src.node_key} className="rounded border border-border-hairline bg-white p-3 space-y-1.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-on-surface">{src.title || src.topic_id}</span>
                      <span className="font-mono text-[11px] text-on-surface-muted">{src.file_path}</span>
                    </div>
                    <p className="text-on-surface-muted">{src.snippet}</p>
                    {(src.neighbors || []).length > 0 && (
                      <div className="flex flex-wrap gap-1 pt-1">
                        {src.neighbors.slice(0, 5).map((n, idx) => (
                          <span
                            key={`${n.node_key}-${idx}`}
                            className="px-1.5 py-0.5 rounded bg-slate-100 font-mono text-[10px] text-slate-700"
                          >
                            {n.edge_type}: {n.node_key}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {searchResults && (
        <div className="bg-surface border border-border-hairline rounded-lg p-5 space-y-3">
          <h3 className="text-sm font-semibold text-on-surface">
            Search Results ({searchResults.count ?? 0})
          </h3>
          {(searchResults.results || []).length === 0 ? (
            <p className="text-sm text-on-surface-muted">No matching topics found for &ldquo;{searchResults.query}&rdquo;.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="border-b border-border-hairline text-on-surface-muted">
                    <th className="py-2 pr-3">Topic</th>
                    <th className="py-2 pr-3">Scope</th>
                    <th className="py-2 pr-3">Snippet</th>
                    <th className="py-2">1-Hop Neighbors</th>
                  </tr>
                </thead>
                <tbody>
                  {searchResults.results.map((r) => (
                    <tr key={r.node_key} className="border-b border-border-hairline/60">
                      <td className="py-2 pr-3">
                        <div className="font-semibold text-on-surface">{r.title || r.topic_id}</div>
                        <div className="font-mono text-[11px] text-on-surface-muted">{r.file_path}</div>
                      </td>
                      <td className="py-2 pr-3 font-mono">{r.product || "—"} {r.version}</td>
                      <td className="py-2 pr-3 text-on-surface-muted max-w-md">{r.snippet}</td>
                      <td className="py-2 font-mono">{(r.neighbors || []).length}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
