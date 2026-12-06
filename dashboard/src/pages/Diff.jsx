import React, { useEffect, useState } from "react";
import {
  approveDiff,
  compareDiff,
  listDiffBaselines,
  listDiffResults,
  saveDiffBaseline,
} from "../api.js";

export default function Diff() {
  const [baselines, setBaselines] = useState([]);
  const [results, setResults] = useState([]);
  const [topicId, setTopicId] = useState("");
  const [viewport, setViewport] = useState("1280x800");
  const [baselineImagePath, setBaselineImagePath] = useState("");
  const [currentImagePath, setCurrentImagePath] = useState("");
  const [threshold, setThreshold] = useState("0.1");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [lastCompare, setLastCompare] = useState(null);

  const loadAll = async () => {
    setLoading(true);
    setError("");
    try {
      const [bRes, rRes] = await Promise.all([
        listDiffBaselines(),
        listDiffResults({ limit: 50 }),
      ]);
      setBaselines(bRes.baselines || []);
      setResults(rRes.results || []);
    } catch (err) {
      setError(err.message || "Failed to load visual diff history.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const handleSaveBaseline = async (e) => {
    e.preventDefault();
    if (!topicId.trim() || !baselineImagePath.trim()) return;
    setBusy(true);
    setError("");
    try {
      await saveDiffBaseline({
        repo_id: 1,
        topic_id: topicId.trim(),
        viewport: viewport.trim() || "1280x800",
        image_path: baselineImagePath.trim(),
      });
      await loadAll();
    } catch (err) {
      setError(err.message || "Failed to save baseline.");
    } finally {
      setBusy(false);
    }
  };

  const handleCompare = async (e) => {
    e.preventDefault();
    if (!topicId.trim()) return;
    setBusy(true);
    setError("");
    try {
      const res = await compareDiff({
        repo_id: 1,
        topic_id: topicId.trim(),
        viewport: viewport.trim() || "1280x800",
        current_path: currentImagePath.trim() || undefined,
        threshold: Number(threshold) || 0.1,
      });
      setLastCompare(res);
      await loadAll();
    } catch (err) {
      setError(err.message || "Comparison failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleApprove = async (diffId) => {
    setBusy(true);
    setError("");
    try {
      await approveDiff({ diff_id: diffId, actor: "human" });
      await loadAll();
    } catch (err) {
      setError(err.message || "Failed to approve diff.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-lg font-semibold text-on-surface">Visual Diff</h2>
        <p className="text-sm text-on-surface-muted">
          Manage rendered DITA topic PNG baselines, inspect pixel regression scores, and approve intentional visual updates.
        </p>
      </div>

      {error && (
        <div className="rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <form
          onSubmit={handleSaveBaseline}
          className="bg-surface border border-border-hairline rounded-lg p-5 space-y-3"
        >
          <h3 className="text-sm font-semibold text-on-surface">Save Visual Baseline</h3>
          <div className="grid grid-cols-2 gap-3">
            <input
              type="text"
              value={topicId}
              onChange={(e) => setTopicId(e.target.value)}
              placeholder="Topic ID (e.g. install-v3)"
              className="rounded border border-border-hairline bg-white px-3 py-2 text-xs text-on-surface"
            />
            <input
              type="text"
              value={viewport}
              onChange={(e) => setViewport(e.target.value)}
              placeholder="1280x800"
              className="rounded border border-border-hairline bg-white px-3 py-2 text-xs text-on-surface font-mono"
            />
          </div>
          <input
            type="text"
            value={baselineImagePath}
            onChange={(e) => setBaselineImagePath(e.target.value)}
            placeholder="Baseline PNG path"
            className="w-full rounded border border-border-hairline bg-white px-3 py-2 text-xs text-on-surface font-mono"
          />
          <button
            type="submit"
            disabled={busy || !topicId.trim() || !baselineImagePath.trim()}
            className="px-3 py-2 rounded bg-slate-900 text-white text-xs font-medium hover:bg-slate-800 disabled:opacity-50"
          >
            Save Baseline
          </button>
        </form>

        <form
          onSubmit={handleCompare}
          className="bg-surface border border-border-hairline rounded-lg p-5 space-y-3"
        >
          <h3 className="text-sm font-semibold text-on-surface">Compare Current Render</h3>
          <input
            type="text"
            value={currentImagePath}
            onChange={(e) => setCurrentImagePath(e.target.value)}
            placeholder="Current PNG path"
            className="w-full rounded border border-border-hairline bg-white px-3 py-2 text-xs text-on-surface font-mono"
          />
          <div className="flex items-center gap-3">
            <label className="text-xs text-on-surface-muted">Threshold</label>
            <input
              type="text"
              value={threshold}
              onChange={(e) => setThreshold(e.target.value)}
              className="w-24 rounded border border-border-hairline bg-white px-2.5 py-1.5 text-xs font-mono"
            />
            <button
              type="submit"
              disabled={busy || !topicId.trim()}
              className="ml-auto px-3 py-2 rounded bg-primary text-white text-xs font-medium hover:bg-indigo-700 disabled:opacity-50"
            >
              Run Visual Diff
            </button>
          </div>
          {lastCompare && (
            <div className="rounded border border-border-hairline bg-white p-3 text-xs">
              {lastCompare.error === "no_baseline" ? (
                <span className="text-amber-700 font-medium">No baseline recorded for {lastCompare.topic_id} ({lastCompare.viewport}).</span>
              ) : (
                <span>
                  Score: <strong className="font-mono">{lastCompare.diff_score}</strong> ({lastCompare.diff_pixels} px) —{" "}
                  <strong className={lastCompare.passed ? "text-emerald-700" : "text-red-600"}>
                    {lastCompare.passed ? "PASSED" : "FAILED"}
                  </strong>
                </span>
              )}
            </div>
          )}
        </form>
      </div>

      <div className="bg-surface border border-border-hairline rounded-lg p-5">
        <h3 className="text-sm font-semibold text-on-surface mb-3">
          Baselines ({baselines.length}) &amp; Diff Results ({results.length})
        </h3>
        {loading ? (
          <p className="text-sm text-on-surface-muted">Loading visual diff records...</p>
        ) : results.length === 0 ? (
          <p className="text-sm text-on-surface-muted">No visual diff comparisons recorded yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="border-b border-border-hairline text-on-surface-muted">
                  <th className="py-2 pr-3">ID</th>
                  <th className="py-2 pr-3">Topic</th>
                  <th className="py-2 pr-3">Viewport</th>
                  <th className="py-2 pr-3">Diff Score</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2">Approval</th>
                </tr>
              </thead>
              <tbody>
                {results.map((r) => (
                  <tr key={r.id} className="border-b border-border-hairline/60">
                    <td className="py-2 pr-3 font-mono">#{r.id}</td>
                    <td className="py-2 pr-3 font-mono">{r.topic_id}</td>
                    <td className="py-2 pr-3 font-mono">{r.viewport}</td>
                    <td className="py-2 pr-3 font-mono">{r.diff_score} ({r.diff_pixels} px)</td>
                    <td className="py-2 pr-3">
                      <span
                        className={`px-2 py-0.5 rounded text-[11px] font-medium ${
                          r.passed ? "bg-emerald-100 text-emerald-800" : "bg-red-100 text-red-700"
                        }`}
                      >
                        {r.passed ? "Passed" : "Changed"}
                      </span>
                    </td>
                    <td className="py-2">
                      {r.approved ? (
                        <span className="text-emerald-700 font-medium">
                          Approved ({r.approved_by || "human"})
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => handleApprove(r.id)}
                          disabled={busy}
                          className="px-2 py-1 rounded bg-primary/10 text-primary font-medium hover:bg-primary/20"
                        >
                          Approve Diff
                        </button>
                      )}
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
