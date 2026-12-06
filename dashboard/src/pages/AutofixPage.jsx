import React, { useEffect, useState } from "react";
import { applyAutofix, getAutofixHistory, previewAutofix } from "../api.js";

export default function AutofixPage() {
  const [filePath, setFilePath] = useState("");
  const [brokenHref, setBrokenHref] = useState("");
  const [threshold, setThreshold] = useState("0.85");
  const [normalize, setNormalize] = useState(true);
  const [actor, setActor] = useState("alice");
  const [previewData, setPreviewData] = useState(null);
  const [applyResult, setApplyResult] = useState(null);
  const [history, setHistory] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const loadHistory = async () => {
    setLoading(true);
    setError("");
    try {
      const res = await getAutofixHistory({ limit: 100 });
      setHistory(res.history || []);
    } catch (err) {
      setError(err.message || "Failed to load auto-fix audit history.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadHistory();
  }, []);

  const buildPayload = () => ({
    file_path: filePath.trim(),
    ...(brokenHref.trim() ? { broken_href: brokenHref.trim() } : {}),
    threshold: Number(threshold) || 0.85,
    normalize,
    actor: actor.trim() || "autofix",
  });

  const handlePreview = async (e) => {
    e.preventDefault();
    if (!filePath.trim()) return;
    setBusy(true);
    setError("");
    setApplyResult(null);
    try {
      const res = await previewAutofix(buildPayload());
      setPreviewData(res);
    } catch (err) {
      setError(err.message || "Preview failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleApply = async () => {
    if (!filePath.trim()) return;
    setBusy(true);
    setError("");
    try {
      const res = await applyAutofix(buildPayload());
      setApplyResult(res);
      await loadHistory();
    } catch (err) {
      setError(err.message || "Apply failed.");
    } finally {
      setBusy(false);
    }
  };

  const linkFix = previewData?.broken_link_fix || applyResult?.broken_link_fix;
  const norm = previewData?.normalization || applyResult?.normalization;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-on-surface">Auto-Fix Governance</h2>
          <p className="text-sm text-on-surface-muted">
            Preview broken-link repairs and safe `lxml` XML normalizations with strict `&gt;= 0.85` auto-apply gating.
          </p>
        </div>
        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-indigo-50 border border-indigo-200 text-xs font-mono text-primary font-medium">
          <span className="material-symbols-outlined text-[15px]">verified_user</span>
          &gt;= 0.85 Auto-Apply Gate
        </span>
      </div>

      {error && (
        <div className="rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <form
          onSubmit={handlePreview}
          className="bg-surface border border-border-hairline rounded-lg p-5 space-y-4"
        >
          <h3 className="text-sm font-semibold text-on-surface">Auto-Fix Parameters</h3>
          <div>
            <label className="block text-xs font-medium text-on-surface-muted mb-1">
              Topic File Path
            </label>
            <input
              type="text"
              value={filePath}
              onChange={(e) => setFilePath(e.target.value)}
              placeholder="topics/overview.dita"
              className="w-full rounded border border-border-hairline bg-white px-3 py-2 text-xs font-mono text-on-surface"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-on-surface-muted mb-1">
              Broken Href / Conref (optional)
            </label>
            <input
              type="text"
              value={brokenHref}
              onChange={(e) => setBrokenHref(e.target.value)}
              placeholder="install-kubernets.dita"
              className="w-full rounded border border-border-hairline bg-white px-3 py-2 text-xs font-mono text-on-surface"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-on-surface-muted mb-1">
                Confidence Threshold
              </label>
              <input
                type="text"
                value={threshold}
                onChange={(e) => setThreshold(e.target.value)}
                className="w-full rounded border border-border-hairline bg-white px-3 py-2 text-xs font-mono"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-on-surface-muted mb-1">
                Actor
              </label>
              <input
                type="text"
                value={actor}
                onChange={(e) => setActor(e.target.value)}
                className="w-full rounded border border-border-hairline bg-white px-3 py-2 text-xs font-mono"
              />
            </div>
          </div>
          <label className="flex items-center gap-2 text-xs text-on-surface cursor-pointer">
            <input
              type="checkbox"
              checked={normalize}
              onChange={(e) => setNormalize(e.target.checked)}
              className="rounded border-border-hairline text-primary focus:ring-primary"
            />
            Normalize whitespace, heading hierarchy &amp; empty elements via lxml
          </label>
          <div className="flex items-center gap-3 pt-1">
            <button
              type="submit"
              disabled={busy || !filePath.trim()}
              className="px-3.5 py-2 rounded border border-border-hairline bg-white text-xs font-medium text-on-surface hover:bg-slate-50 disabled:opacity-50"
            >
              Preview Fix
            </button>
            <button
              type="button"
              onClick={handleApply}
              disabled={busy || !filePath.trim()}
              className="px-3.5 py-2 rounded bg-primary text-white text-xs font-medium hover:bg-indigo-700 disabled:opacity-50"
            >
              Apply Safe Fix
            </button>
          </div>
        </form>

        <div className="bg-surface border border-border-hairline rounded-lg p-5 space-y-4">
          <h3 className="text-sm font-semibold text-on-surface">Preview &amp; Suggestion Panel</h3>
          {!previewData && !applyResult ? (
            <p className="text-sm text-on-surface-muted">
              Run Preview Fix to inspect confidence scores and proposed XML updates without mutating SQLite or files.
            </p>
          ) : (
            <div className="space-y-3 text-xs">
              {applyResult && (
                <div
                  className={`rounded border px-3 py-2 font-medium ${
                    applyResult.applied
                      ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                      : "border-amber-200 bg-amber-50 text-amber-800"
                  }`}
                >
                  {applyResult.applied
                    ? "Safe auto-fix applied and logged to audit history."
                    : "No mutations applied (confidence below threshold or no changes needed)."}
                </div>
              )}

              {linkFix && (
                <div className="rounded border border-border-hairline bg-white p-3 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-on-surface">Broken Link Repair</span>
                    <span
                      className={`px-2 py-0.5 rounded font-mono text-[11px] font-medium ${
                        linkFix.eligible
                          ? "bg-emerald-100 text-emerald-800"
                          : "bg-amber-100 text-amber-800"
                      }`}
                    >
                      Confidence {(Number(linkFix.confidence || 0) * 100).toFixed(1)}%
                    </span>
                  </div>
                  <div className="font-mono text-on-surface-muted">
                    {linkFix.broken_href} &rarr;{" "}
                    <span className="text-on-surface font-semibold">
                      {linkFix.suggested_href || "none"}
                    </span>
                  </div>
                  <p className="text-on-surface-muted">{linkFix.reason}</p>
                </div>
              )}

              {norm && (
                <div className="rounded border border-border-hairline bg-white p-3 space-y-1.5">
                  <div className="font-semibold text-on-surface">XML Normalization Summary</div>
                  <div className="grid grid-cols-3 gap-2 font-mono text-[11px]">
                    <div>Whitespace: {norm.whitespace_changes ?? 0}</div>
                    <div>Headings: {norm.heading_fixes ?? 0}</div>
                    <div>Empty Nodes: {norm.empty_topic_fixes ?? 0}</div>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      <div className="bg-surface border border-border-hairline rounded-lg p-5">
        <h3 className="text-sm font-semibold text-on-surface mb-3">
          Audited Auto-Fix History ({history.length})
        </h3>
        {loading ? (
          <p className="text-sm text-on-surface-muted">Loading auto-fix history...</p>
        ) : history.length === 0 ? (
          <p className="text-sm text-on-surface-muted">No auto-fix mutations recorded yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="border-b border-border-hairline text-on-surface-muted">
                  <th className="py-2 pr-3">ID</th>
                  <th className="py-2 pr-3">File Path</th>
                  <th className="py-2 pr-3">Type</th>
                  <th className="py-2 pr-3">Original &rarr; Fixed</th>
                  <th className="py-2 pr-3">Confidence</th>
                  <th className="py-2 pr-3">Actor</th>
                  <th className="py-2">Status</th>
                </tr>
              </thead>
              <tbody>
                {history.map((row) => (
                  <tr key={row.id} className="border-b border-border-hairline/60">
                    <td className="py-2 pr-3 font-mono">#{row.id}</td>
                    <td className="py-2 pr-3 font-mono">{row.file_path}</td>
                    <td className="py-2 pr-3 font-mono">{row.fix_type}</td>
                    <td className="py-2 pr-3 font-mono">
                      {row.original_value} &rarr; {row.fixed_value}
                    </td>
                    <td className="py-2 pr-3 font-mono">{Number(row.confidence || 0).toFixed(2)}</td>
                    <td className="py-2 pr-3">{row.actor}</td>
                    <td className="py-2">
                      <span className="px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 font-medium">
                        {row.status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
