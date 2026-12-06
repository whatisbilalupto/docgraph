import React, { useEffect, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";

export default function TranslationPage({ onOpenTopic }) {
  const [topicFilter, setTopicFilter] = useState("");
  const [changeFilter, setChangeFilter] = useState("");
  const [statusData, setStatusData] = useState(null);
  const [impactData, setImpactData] = useState(null);

  // Stitch Screen 6 AI Copilot panel
  const [aiQuery, setAiQuery] = useState("");
  const [aiDraftYaml, setAiDraftYaml] = useState("");
  const [showYaml, setShowYaml] = useState(false);
  const [aiStatus, setAiStatus] = useState("");

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadStatus = async (tId = topicFilter) => {
    setLoading(true);
    setError("");
    try {
      const res = await apiGet("/translation-status", { topic_id: tId.trim() || undefined });
      setStatusData(res);
    } catch (err) {
      setError(err.message || "Failed to load translation status");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadStatus("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleLoadImpact = async (e) => {
    e.preventDefault();
    if (!changeFilter.trim()) return;
    try {
      const res = await apiGet("/translation-impact", { change_id: changeFilter.trim() });
      setImpactData(res);
    } catch (err) {
      setError(err.message || "Failed to query translation impact");
    }
  };

  const handleExportXliff = async () => {
    setError("");
    try {
      const res = await apiGet("/translation-export", {
        topic_id: topicFilter.trim() || undefined,
      });
      const blob = new Blob([JSON.stringify(res, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "xliff-invalidation-list.json";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      setNotice(`Exported ${res.count ?? (res.items || []).length} XLIFF items (auto-translate disabled).`);
    } catch (err) {
      setError(err.message || "Export failed");
    }
  };

  const handleAiSend = async (e) => {
    e.preventDefault();
    if (!aiQuery.trim()) return;
    setError("");
    setAiStatus("Proposing change.yaml...");
    try {
      const res = await apiPostJson("/agent/propose", { request: aiQuery.trim() });
      const yamlStr = res.draft_yaml || res.yaml_text || res.yaml || "";
      setAiDraftYaml(yamlStr);
      setShowYaml(Boolean(yamlStr));
      setAiStatus("Proposal ready — click Approve to validate and apply.");
    } catch (err) {
      setError(err.message || "AI agent failed");
      setAiStatus("");
    }
  };

  const handleAiApprove = async () => {
    if (!aiDraftYaml) return;
    setError("");
    try {
      await apiPostJson("/apply", {
        yaml: aiDraftYaml,
        dry_run: false,
        approval: true,
        approver: "bob",
        role: "lead",
      });
      setNotice("AI proposal approved & applied safely (translation hooks updated).");
      loadStatus();
    } catch (err) {
      setError(err.message || "Approval blocked");
    }
  };

  const languages = statusData?.languages || [];
  const items = statusData?.units || statusData?.items || [];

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

      {/* Top Row: Translation Controls & AI Chat Panel */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <section className="lg:col-span-2 dg-card space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-on-surface">
                Translation &amp; Localization Impact
              </h2>
              <p className="text-xs text-on-surface-muted">
                Tracks XLIFF element invalidations across locales without auto-translating &lt;target&gt; text.
              </p>
            </div>
            <button type="button" onClick={handleExportXliff} className="dg-btn-primary">
              Export XLIFF list
            </button>
          </div>

          <div className="flex flex-wrap gap-2">
            <input
              type="text"
              value={topicFilter}
              onChange={(e) => setTopicFilter(e.target.value)}
              placeholder="Filter topic_id..."
              className="dg-input font-mono max-w-xs"
            />
            <button type="button" onClick={() => loadStatus(topicFilter)} className="dg-btn">
              Filter
            </button>
            <form onSubmit={handleLoadImpact} className="flex gap-2">
              <input
                type="text"
                value={changeFilter}
                onChange={(e) => setChangeFilter(e.target.value)}
                placeholder="Change ID (e.g. PR-12)..."
                className="dg-input font-mono w-44"
              />
              <button type="submit" className="dg-btn">
                Check Impact
              </button>
            </form>
          </div>

          {/* Language Summary Pills */}
          <div className="flex flex-wrap gap-2">
            {languages.length === 0 ? (
              <span className="text-xs text-on-surface-subtle">
                {loading ? "Scanning translations/..." : "No XLIFF locales indexed yet."}
              </span>
            ) : (
              languages.map((lang) => (
                <div
                  key={lang.language}
                  className="px-3 py-1.5 rounded bg-surface-container border border-outline text-xs flex items-center gap-2 font-mono tabular-nums"
                >
                  <span className="font-semibold text-on-surface">{lang.language}</span>
                  <span className="text-status-deprecated">{lang.invalid} invalid</span>
                  <span className="text-status-active">{lang.valid} valid</span>
                </div>
              ))
            )}
          </div>

          {impactData && (
            <div className="p-2.5 rounded bg-surface-container border border-outline text-xs font-mono">
              Change {impactData.change_id}: {impactData.invalid_count ?? 0} invalidated elements
            </div>
          )}
        </section>

        {/* AI Chat Assistant Card (from Stitch Screen 6) */}
        <section className="dg-card space-y-2.5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-on-surface">AI Chat</h2>
            <div className="flex gap-1.5">
              <button
                type="button"
                onClick={() => setShowYaml((v) => !v)}
                disabled={!aiDraftYaml}
                className="dg-btn px-2 py-1"
              >
                View Change.yaml
              </button>
              <button
                type="button"
                onClick={handleAiApprove}
                disabled={!aiDraftYaml}
                className="dg-btn-primary px-2 py-1"
              >
                Approve
              </button>
            </div>
          </div>
          {aiStatus && <div className="text-xs text-primary">{aiStatus}</div>}
          {showYaml && aiDraftYaml && (
            <pre className="p-2 rounded bg-surface-container border border-outline font-mono text-[11px] max-h-32 overflow-auto">
              {aiDraftYaml}
            </pre>
          )}
          <form onSubmit={handleAiSend} className="flex gap-2">
            <input
              type="text"
              value={aiQuery}
              onChange={(e) => setAiQuery(e.target.value)}
              placeholder="Ask DocGraph... e.g. Deprecate v2"
              className="dg-input flex-1"
            />
            <button type="submit" className="dg-btn-primary">
              Send
            </button>
          </form>
        </section>
      </div>

      {/* Elements Table */}
      <div className="dg-card p-0 overflow-hidden">
        <div className="px-4 py-2.5 border-b border-outline bg-surface-container text-xs font-semibold text-on-surface">
          Tracked XLIFF Translation Units ({items.length})
        </div>
        <div className="max-h-96 overflow-y-auto">
          <table className="dg-table">
            <thead>
              <tr>
                <th>Element ID</th>
                <th>Topic</th>
                <th>Language</th>
                <th>Status</th>
                <th>Last Change</th>
              </tr>
            </thead>
            <tbody>
              {items.length === 0 ? (
                <tr>
                  <td colSpan={5} className="text-center text-on-surface-subtle">
                    No XLIFF translation units found in current repository.
                  </td>
                </tr>
              ) : (
                items.map((row, idx) => (
                  <tr key={idx}>
                    <td className="font-mono font-medium">{row.element_id}</td>
                    <td>
                      <button
                        type="button"
                        onClick={() => onOpenTopic && onOpenTopic(row.topic_id || row.file_path)}
                        className="font-mono text-primary hover:underline"
                      >
                        {row.topic_id || row.file_path}
                      </button>
                    </td>
                    <td className="font-mono">{row.language}</td>
                    <td>
                      <span
                        className={`dg-badge font-mono ${
                          row.status === "invalid"
                            ? "bg-status-deprecated-bg text-on-status-deprecated-bg"
                            : "bg-status-active-bg text-on-status-active-bg"
                        }`}
                      >
                        {row.status}
                      </span>
                    </td>
                    <td className="font-mono text-on-surface-subtle">{row.last_change_id || "—"}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
