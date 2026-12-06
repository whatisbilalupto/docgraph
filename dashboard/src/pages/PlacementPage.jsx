import React, { useEffect, useState } from "react";
import { apiGet, apiPostJson, apiUploadFile } from "../api.js";

export default function PlacementPage({ initialTopicPath = "" }) {
  const [topicPath, setTopicPath] = useState(initialTopicPath);
  const [selectedFile, setSelectedFile] = useState(null);
  const [productFilter, setProductFilter] = useState("NimbusX");
  const [versionFilter, setVersionFilter] = useState("3.0");
  const [audienceFilter, setAudienceFilter] = useState("Admin");
  const [mode, setMode] = useState("semantic");

  const [proposal, setProposal] = useState(null);
  const [insertResult, setInsertResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (initialTopicPath) setTopicPath(initialTopicPath);
  }, [initialTopicPath]);

  const handleAnalyzePath = async (e) => {
    e.preventDefault();
    if (!topicPath.trim()) return;
    setLoading(true);
    setError("");
    setNotice("");
    setInsertResult(null);
    try {
      const data = await apiGet("/placement", {
        new_topic: topicPath.trim(),
        mode,
      });
      setProposal(data);
    } catch (err) {
      setError(err.message || "Failed to analyze topic placement");
    } finally {
      setLoading(false);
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
      setNotice(`Uploaded '${file.name}' and computed ${mode} placement suggestions.`);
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

  const suggestions = proposal?.suggestions || [];
  const duplicates = proposal?.duplicate_matches || proposal?.duplicates || [];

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

      {/* Upload & Metadata Form */}
      <div className="dg-card space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-on-surface">
              New Topic Placement &amp; Duplicate Check
            </h2>
            <p className="text-xs text-on-surface-muted mt-0.5">
              Compare lexical and semantic similarity (0.5 + 0.5) before inserting into compatible DITA maps.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <select value={mode} onChange={(e) => setMode(e.target.value)} className="dg-select">
              <option value="semantic">Semantic + Lexical (V2)</option>
              <option value="lexical">Lexical Only (V1)</option>
            </select>
          </div>
        </div>

        <form onSubmit={handleAnalyzePath} className="grid grid-cols-1 md:grid-cols-12 gap-3 items-end">
          <div className="md:col-span-3">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
              Upload .dita Topic
            </span>
            <label className="dg-btn w-full cursor-pointer">
              <span className="material-symbols-outlined text-[15px]">upload_file</span>
              {selectedFile ? selectedFile.name : "Choose File"}
              <input type="file" accept=".dita,.xml" onChange={handleUploadFile} className="hidden" />
            </label>
          </div>

          <label className="md:col-span-4 block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
              Existing Topic Path
            </span>
            <input
              type="text"
              value={topicPath}
              onChange={(e) => setTopicPath(e.target.value)}
              placeholder="install-guide/new-k8s-topic.dita"
              className="dg-input font-mono"
            />
          </label>

          <label className="md:col-span-1 block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Product</span>
            <input
              type="text"
              value={productFilter}
              onChange={(e) => setProductFilter(e.target.value)}
              className="dg-input"
            />
          </label>

          <label className="md:col-span-1 block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Version</span>
            <input
              type="text"
              value={versionFilter}
              onChange={(e) => setVersionFilter(e.target.value)}
              className="dg-input font-mono"
            />
          </label>

          <label className="md:col-span-1 block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Audience</span>
            <input
              type="text"
              value={audienceFilter}
              onChange={(e) => setAudienceFilter(e.target.value)}
              className="dg-input"
            />
          </label>

          <div className="md:col-span-2">
            <button type="submit" disabled={loading || !topicPath.trim()} className="dg-btn-primary w-full">
              {loading ? "Analyzing..." : "Suggest Placement"}
            </button>
          </div>
        </form>
      </div>

      {/* Placement Results & Mini Graph Preview */}
      {proposal && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 dg-card p-0 overflow-hidden">
            <div className="px-4 py-2.5 border-b border-outline bg-surface-container flex items-center justify-between">
              <h3 className="text-xs font-semibold text-on-surface">
                Mini Graph Preview &amp; Map Suggestions ({suggestions.length})
              </h3>
              <span className="text-[11px] font-mono text-on-surface-subtle">
                {proposal.new_topic_path}
              </span>
            </div>
            <table className="dg-table">
              <thead>
                <tr>
                  <th>Target Map</th>
                  <th>Insert After</th>
                  <th>Scores (Sem / Lex / Total)</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {suggestions.length === 0 ? (
                  <tr>
                    <td colSpan={4} className="text-center text-on-surface-subtle">
                      No compatible maps matched for this topic.
                    </td>
                  </tr>
                ) : (
                  suggestions.map((s, idx) => (
                    <tr key={idx}>
                      <td className="font-mono font-semibold text-on-surface">{s.map_file_path}</td>
                      <td className="font-mono text-on-surface-muted">{s.insert_after_file || "end of map"}</td>
                      <td className="font-mono text-[11px] tabular-nums">
                        <span className="dg-badge bg-primary-container text-on-primary-container mr-1">
                          comb {Number(s.combined_score ?? s.score ?? 0).toFixed(2)}
                        </span>
                        <span className="text-on-surface-subtle">
                          sem {Number(s.semantic_score ?? 0).toFixed(2)} · lex{" "}
                          {Number(s.lexical_score ?? s.score ?? 0).toFixed(2)}
                        </span>
                      </td>
                      <td>
                        <button
                          type="button"
                          onClick={() => handleInsertIntoMap(s)}
                          disabled={loading || proposal.blocked}
                          className="dg-btn-primary px-2.5 py-1"
                        >
                          Insert into Map
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          <div className="dg-card space-y-3">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-on-surface-muted">
              Duplicate Guard
            </h3>
            {proposal.blocked ? (
              <div className="p-2.5 rounded bg-status-deprecated-bg border border-status-deprecated/40 text-on-status-deprecated-bg text-xs">
                Placement blocked: similarity exceeds 0.85 threshold. Merge or update the existing topic instead.
              </div>
            ) : (
              <div className="p-2.5 rounded bg-status-active-bg border border-status-active/40 text-on-status-active-bg text-xs">
                Safe to place: no blocking duplicate detected.
              </div>
            )}
            {duplicates.length > 0 && (
              <div className="space-y-1.5">
                {duplicates.map((d, i) => (
                  <div key={i} className="p-2 rounded bg-surface-container border border-outline text-xs font-mono">
                    <div className="font-semibold">{d.file_path || d.topic_id}</div>
                    <div className="text-on-surface-subtle">
                      similarity: {Number(d.similarity || 0).toFixed(2)}
                    </div>
                  </div>
                ))}
              </div>
            )}
            {insertResult && (
              <div className="p-2.5 rounded bg-surface-container border border-outline text-xs font-mono">
                {insertResult.message || JSON.stringify(insertResult)}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
