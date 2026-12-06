import React, { useEffect, useState } from "react";
import {
  getReviewDuplicates,
  getReviewReadability,
  getReviewStale,
  getReviewSuggestions,
} from "../api.js";

export default function ReviewPage() {
  const [days, setDays] = useState("180");
  const [dupThreshold, setDupThreshold] = useState("0.8");
  const [readMin, setReadMin] = useState("50");
  const [readability, setReadability] = useState(null);
  const [stale, setStale] = useState(null);
  const [duplicates, setDuplicates] = useState(null);
  const [suggestions, setSuggestions] = useState(null);
  const [activeTab, setActiveTab] = useState("suggestions");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadReview = async () => {
    setLoading(true);
    setError("");
    const staleDays = Number(days) || 180;
    const thresh = Number(dupThreshold) || 0.8;
    const rMin = Number(readMin) || 50;
    try {
      const [rRes, stRes, dRes, sgRes] = await Promise.all([
        getReviewReadability(),
        getReviewStale(staleDays),
        getReviewDuplicates(thresh),
        getReviewSuggestions({ stale_days: staleDays, readability_min: rMin }),
      ]);
      setReadability(rRes);
      setStale(stRes);
      setDuplicates(dRes);
      setSuggestions(sgRes);
    } catch (err) {
      setError(err.message || "Failed to load Smart Review metrics.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadReview();
  }, []);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-on-surface">Smart Review &amp; Quality Insights</h2>
          <p className="text-sm text-on-surface-muted">
            Offline Flesch readability, stale `critdates` detection, `difflib` duplicates, and actionable fix suggestions.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label className="text-on-surface-muted">Stale Days</label>
          <input
            type="text"
            value={days}
            onChange={(e) => setDays(e.target.value)}
            className="w-16 rounded border border-border-hairline bg-white px-2 py-1.5 font-mono"
          />
          <label className="text-on-surface-muted">Dup Threshold</label>
          <input
            type="text"
            value={dupThreshold}
            onChange={(e) => setDupThreshold(e.target.value)}
            className="w-16 rounded border border-border-hairline bg-white px-2 py-1.5 font-mono"
          />
          <label className="text-on-surface-muted">Readability Min</label>
          <input
            type="text"
            value={readMin}
            onChange={(e) => setReadMin(e.target.value)}
            className="w-16 rounded border border-border-hairline bg-white px-2 py-1.5 font-mono"
          />
          <button
            type="button"
            onClick={loadReview}
            disabled={loading}
            className="px-3 py-1.5 rounded bg-primary text-white font-medium hover:bg-indigo-700 disabled:opacity-50"
          >
            Refresh Analysis
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
        </div>
      )}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-surface border border-border-hairline rounded-lg p-4">
          <div className="text-xs text-on-surface-muted">Avg Reading Ease</div>
          <div className="text-2xl font-semibold tabular-nums mt-1">
            {readability ? readability.average_reading_ease : "—"}
          </div>
        </div>
        <div className="bg-surface border border-border-hairline rounded-lg p-4">
          <div className="text-xs text-on-surface-muted">Stale Topics</div>
          <div className="text-2xl font-semibold tabular-nums mt-1">
            {stale ? stale.count : "—"}
          </div>
        </div>
        <div className="bg-surface border border-border-hairline rounded-lg p-4">
          <div className="text-xs text-on-surface-muted">Duplicate Pairs</div>
          <div className="text-2xl font-semibold tabular-nums mt-1">
            {duplicates ? duplicates.count : "—"}
          </div>
        </div>
        <div className="bg-surface border border-border-hairline rounded-lg p-4">
          <div className="text-xs text-on-surface-muted">Suggestions</div>
          <div className="text-2xl font-semibold tabular-nums mt-1">
            {suggestions ? suggestions.count : "—"}
          </div>
        </div>
      </div>

      <div className="bg-surface border border-border-hairline rounded-lg">
        <div className="flex border-b border-border-hairline px-4 pt-2 gap-4 text-xs font-medium">
          {[
            ["suggestions", `Suggestions (${suggestions?.count ?? 0})`],
            ["readability", `Readability (${readability?.count ?? 0})`],
            ["stale", `Stale Topics (${stale?.count ?? 0})`],
            ["duplicates", `Duplicates (${duplicates?.count ?? 0})`],
          ].map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => setActiveTab(key)}
              className={`pb-2.5 border-b-2 transition-colors ${
                activeTab === key
                  ? "border-primary text-primary"
                  : "border-transparent text-on-surface-muted hover:text-on-surface"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="p-5 overflow-x-auto">
          {loading ? (
            <p className="text-sm text-on-surface-muted">Analyzing repository topics...</p>
          ) : activeTab === "suggestions" ? (
            (suggestions?.suggestions || []).length === 0 ? (
              <p className="text-sm text-on-surface-muted">No review suggestions found.</p>
            ) : (
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="border-b border-border-hairline text-on-surface-muted">
                    <th className="py-2 pr-3">Category</th>
                    <th className="py-2 pr-3">File</th>
                    <th className="py-2 pr-3">Message</th>
                    <th className="py-2">Suggested Fix</th>
                  </tr>
                </thead>
                <tbody>
                  {suggestions.suggestions.map((s, idx) => (
                    <tr key={`${s.file_path}-${idx}`} className="border-b border-border-hairline/60">
                      <td className="py-2 pr-3 font-mono">{s.category}</td>
                      <td className="py-2 pr-3 font-mono">{s.file_path}</td>
                      <td className="py-2 pr-3">{s.message}</td>
                      <td className="py-2 text-primary">{s.suggestion}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
          ) : activeTab === "readability" ? (
            (readability?.topics || []).length === 0 ? (
              <p className="text-sm text-on-surface-muted">No topics evaluated yet.</p>
            ) : (
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="border-b border-border-hairline text-on-surface-muted">
                    <th className="py-2 pr-3">File</th>
                    <th className="py-2 pr-3">Words</th>
                    <th className="py-2 pr-3">Reading Ease</th>
                    <th className="py-2">Grade Level</th>
                  </tr>
                </thead>
                <tbody>
                  {readability.topics.map((t) => (
                    <tr key={t.file_path} className="border-b border-border-hairline/60">
                      <td className="py-2 pr-3 font-mono">{t.file_path}</td>
                      <td className="py-2 pr-3 font-mono">{t.word_count}</td>
                      <td className="py-2 pr-3 font-mono">{t.flesch_reading_ease}</td>
                      <td className="py-2 font-mono">{t.grade_level}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
          ) : activeTab === "stale" ? (
            (stale?.stale_topics || []).length === 0 ? (
              <p className="text-sm text-on-surface-muted">No stale topics exceed {days} days.</p>
            ) : (
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="border-b border-border-hairline text-on-surface-muted">
                    <th className="py-2 pr-3">Topic ID</th>
                    <th className="py-2 pr-3">File</th>
                    <th className="py-2 pr-3">Last Updated</th>
                    <th className="py-2 pr-3">Source</th>
                    <th className="py-2">Age (days)</th>
                  </tr>
                </thead>
                <tbody>
                  {stale.stale_topics.map((st) => (
                    <tr key={st.file_path} className="border-b border-border-hairline/60">
                      <td className="py-2 pr-3 font-mono">{st.topic_id}</td>
                      <td className="py-2 pr-3 font-mono">{st.file_path}</td>
                      <td className="py-2 pr-3 font-mono">{st.last_updated}</td>
                      <td className="py-2 pr-3 font-mono">{st.date_source}</td>
                      <td className="py-2 font-mono text-amber-700">{st.age_days}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
          ) : (duplicates?.duplicates || []).length === 0 ? (
            <p className="text-sm text-on-surface-muted">No duplicate pairs found above {dupThreshold}.</p>
          ) : (
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="border-b border-border-hairline text-on-surface-muted">
                  <th className="py-2 pr-3">Topic A</th>
                  <th className="py-2 pr-3">Topic B</th>
                  <th className="py-2">Similarity</th>
                </tr>
              </thead>
              <tbody>
                {duplicates.duplicates.map((d) => (
                  <tr key={`${d.topic_a}-${d.topic_b}`} className="border-b border-border-hairline/60">
                    <td className="py-2 pr-3 font-mono">{d.topic_a}</td>
                    <td className="py-2 pr-3 font-mono">{d.topic_b}</td>
                    <td className="py-2 font-mono">{d.similarity}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}
