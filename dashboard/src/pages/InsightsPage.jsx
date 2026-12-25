import React, { useCallback, useEffect, useMemo, useState } from "react";
import { docgraphClient } from "../api/docgraphClient.ts";

function normalizeSubScores(report) {
  if (!report) return [];
  const raw = report.dimensions || report.sub_scores;
  if (Array.isArray(raw)) {
    return raw.map((item, idx) => ({
      key: item.key || `dim-${idx}`,
      label: item.label || item.key || `Dimension ${idx + 1}`,
      score: Math.round(Number(item.score ?? 0)),
      max: Number(item.max_score ?? 100),
    }));
  }
  if (raw && typeof raw === "object") {
    return Object.entries(raw).map(([k, v]) => ({
      key: k,
      label: k.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
      score: Math.round(Number(v ?? 0)),
      max: 100,
    }));
  }
  return [
    { key: "llms_txt", label: "llms.txt Coverage", score: 0, max: 100 },
    { key: "structure", label: "Structured Markup", score: 0, max: 100 },
    { key: "citations", label: "Citation Grounding", score: 0, max: 100 },
    { key: "openapi", label: "OpenAPI Coverage", score: 0, max: 100 },
    { key: "freshness", label: "Freshness & Health", score: 0, max: 100 },
  ];
}

function ReadinessGauge({ score }) {
  const clamped = Math.max(0, Math.min(100, Math.round(Number(score || 0))));
  const r = 44;
  const c = 2 * Math.PI * r;
  const offset = c - (clamped / 100) * c;
  const strokeColor =
    clamped >= 80 ? "#22C55E" : clamped >= 50 ? "#F59E0B" : "#EF4444";

  return (
    <div className="relative w-28 h-28 flex items-center justify-center shrink-0" data-testid="readiness-gauge">
      <svg className="w-full h-full -rotate-90" viewBox="0 0 104 104" aria-label={`Readiness score ${clamped} out of 100`}>
        <circle
          cx="52"
          cy="52"
          r={r}
          fill="none"
          stroke="currentColor"
          className="text-outline"
          strokeWidth="8"
        />
        <circle
          cx="52"
          cy="52"
          r={r}
          fill="none"
          stroke={strokeColor}
          strokeWidth="8"
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={offset}
        />
      </svg>
      <div className="absolute text-center">
        <div className="text-2xl font-bold font-mono tabular-nums text-on-surface">{clamped}</div>
        <div className="text-[10px] font-mono text-on-surface-subtle">/ 100</div>
      </div>
    </div>
  );
}

export default function InsightsPage() {
  const [readiness, setReadiness] = useState(null);
  const [insights, setInsights] = useState(null);
  const [gaps, setGaps] = useState([]);
  const [activity, setActivity] = useState([]);
  const [llmsTab, setLlmsTab] = useState("llms"); // llms | full
  const [llmsTxt, setLlmsTxt] = useState("");
  const [llmsFullTxt, setLlmsFullTxt] = useState("");

  const [computing, setComputing] = useState(false);
  const [generatingAi, setGeneratingAi] = useState(false);
  const [notice, setNotice] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  const loadAll = useCallback(async () => {
    setErrorMsg("");
    const [rRes, iRes, gRes, aRes, lTxt, lfTxt] = await Promise.allSettled([
      docgraphClient.getReadiness(),
      docgraphClient.getInsights(),
      docgraphClient.getAskGaps(),
      docgraphClient.getActivity(50),
      docgraphClient.getLlmsTxt(),
      docgraphClient.getLlmsFullTxt(),
    ]);

    if (rRes.status === "fulfilled") setReadiness(rRes.value);
    if (iRes.status === "fulfilled") setInsights(iRes.value);
    if (gRes.status === "fulfilled") {
      const raw = gRes.value;
      setGaps(Array.isArray(raw) ? raw : raw?.gaps || raw?.items || []);
    }
    if (aRes.status === "fulfilled") {
      setActivity(aRes.value?.items || aRes.value?.activity || []);
    }
    if (lTxt.status === "fulfilled") setLlmsTxt(lTxt.value || "");
    if (lfTxt.status === "fulfilled") setLlmsFullTxt(lfTxt.value || "");
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const subScores = useMemo(() => normalizeSubScores(readiness), [readiness]);
  const activeLlmsContent = llmsTab === "llms" ? llmsTxt : llmsFullTxt;

  const handleComputeReadiness = async () => {
    setComputing(true);
    setErrorMsg("");
    setNotice("");
    try {
      const res = await docgraphClient.computeReadiness();
      setReadiness(res);
      setNotice(`Computed Agent Readiness Score: ${Math.round(Number(res?.score ?? 0))}/100.`);
    } catch (err) {
      setErrorMsg(err?.message || "Failed to compute readiness score.");
    } finally {
      setComputing(false);
    }
  };

  const handleGenerateAiAccess = async () => {
    setGeneratingAi(true);
    setErrorMsg("");
    setNotice("");
    try {
      const res = await docgraphClient.generateAiAccess();
      if (res?.llms_txt) setLlmsTxt(res.llms_txt);
      if (res?.llms_full_txt) setLlmsFullTxt(res.llms_full_txt);
      const [t, tf] = await Promise.allSettled([
        docgraphClient.getLlmsTxt(),
        docgraphClient.getLlmsFullTxt(),
      ]);
      if (t.status === "fulfilled") setLlmsTxt(t.value || "");
      if (tf.status === "fulfilled") setLlmsFullTxt(tf.value || "");
      setNotice("Regenerated llms.txt and llms-full.txt.");
    } catch (err) {
      setErrorMsg(err?.message || "Failed to generate AI access files.");
    } finally {
      setGeneratingAi(false);
    }
  };

  const handleCopyLlms = async () => {
    try {
      await navigator.clipboard.writeText(activeLlmsContent);
      setNotice(`Copied ${llmsTab === "llms" ? "llms.txt" : "llms-full.txt"} to clipboard.`);
    } catch {
      setErrorMsg("Clipboard access denied.");
    }
  };

  const handleDownloadLlms = () => {
    const name = llmsTab === "llms" ? "llms.txt" : "llms-full.txt";
    const blob = new Blob([activeLlmsContent], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    URL.revokeObjectURL(url);
  };

  const pageViews = insights?.page_views ?? insights?.total_views ?? 0;
  const helpfulRateRaw = insights?.helpful_rate ?? 0;
  const helpfulRate = helpfulRateRaw <= 1 && helpfulRateRaw > 0 ? Math.round(helpfulRateRaw * 100) : Math.round(helpfulRateRaw);
  const openFeedback = insights?.open_feedback ?? insights?.feedback_count ?? 0;
  const contentGapsCount = insights?.content_gaps ?? insights?.gaps_count ?? gaps.length;

  return (
    <div className="space-y-4 max-w-6xl mx-auto" data-testid="insights-page">
      <div className="dg-card flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-on-surface">
            Analytics, Agent Readiness &amp; AI Insights
          </h2>
          <p className="text-xs text-on-surface-muted mt-0.5">
            Monitor reader engagement, Ask AI confidence gaps, llms.txt exports, and governance audit logs.
          </p>
        </div>
        <button
          type="button"
          data-testid="compute-readiness-btn"
          disabled={computing}
          onClick={handleComputeReadiness}
          className="dg-btn-primary"
        >
          {computing ? "Computing..." : "Compute Score"}
        </button>
      </div>

      {notice && (
        <div role="status" className="px-3 py-2 rounded border border-status-active/40 bg-status-active-bg text-on-status-active-bg text-xs">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div role="alert" className="px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs">
          {errorMsg}
        </div>
      )}

      {/* KPI Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3" data-testid="insights-kpi-grid">
        {[
          { label: "Page Views", value: pageViews, icon: "visibility", color: "text-primary" },
          { label: "Helpful Rate", value: `${helpfulRate}%`, icon: "thumb_up", color: "text-status-active" },
          { label: "Open Feedback", value: openFeedback, icon: "chat_bubble", color: "text-status-review" },
          { label: "Content Gaps", value: contentGapsCount, icon: "warning", color: "text-status-deprecated" },
        ].map((kpi) => (
          <div key={kpi.label} className="dg-card flex items-center justify-between gap-2">
            <div>
              <div className="text-[11px] text-on-surface-subtle uppercase tracking-wider font-semibold">
                {kpi.label}
              </div>
              <div className="text-2xl font-bold font-mono tabular-nums text-on-surface mt-1">
                {kpi.value}
              </div>
            </div>
            <span className={`material-symbols-outlined text-[24px] ${kpi.color}`}>{kpi.icon}</span>
          </div>
        ))}
      </div>

      {/* Agent Readiness + llms.txt */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="dg-card space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-on-surface">Agent Readiness Score</h3>
            {readiness?.grade && (
              <span className="dg-badge bg-primary-container text-on-primary-container font-mono">
                Grade {readiness.grade}
              </span>
            )}
          </div>
          <div className="flex flex-col sm:flex-row items-center gap-5">
            <ReadinessGauge score={readiness?.score ?? 0} />
            <div className="flex-1 w-full space-y-2.5">
              {subScores.slice(0, 5).map((dim) => {
                const pct = Math.max(0, Math.min(100, Math.round((dim.score / (dim.max || 100)) * 100)));
                const barColor =
                  pct >= 80 ? "bg-status-active" : pct >= 50 ? "bg-status-review" : "bg-status-deprecated";
                return (
                  <div key={dim.key} className="space-y-1">
                    <div className="flex justify-between text-[11px]">
                      <span className="text-on-surface-muted">{dim.label}</span>
                      <span className="font-mono text-on-surface">{pct}%</span>
                    </div>
                    <div className="h-1.5 rounded-full bg-surface-container-high overflow-hidden">
                      <div className={`h-full rounded-full ${barColor}`} style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        {/* llms.txt / llms-full.txt */}
        <div className="dg-card space-y-3 flex flex-col">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div role="tablist" aria-label="AI Access files" className="inline-flex rounded border border-outline bg-surface-container p-0.5 text-[11px]">
              {[
                ["llms", "llms.txt"],
                ["full", "llms-full.txt"],
              ].map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={llmsTab === id}
                  onClick={() => setLlmsTab(id)}
                  className={`px-2.5 py-1 rounded-sm font-mono ${
                    llmsTab === id ? "bg-primary text-white" : "text-on-surface-muted hover:text-on-surface"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-1.5">
              <button type="button" onClick={handleCopyLlms} className="dg-btn px-2 py-1 text-[11px]">
                Copy
              </button>
              <button type="button" onClick={handleDownloadLlms} className="dg-btn px-2 py-1 text-[11px]">
                Download
              </button>
              <button
                type="button"
                disabled={generatingAi}
                onClick={handleGenerateAiAccess}
                className="dg-btn-primary px-2 py-1 text-[11px]"
              >
                {generatingAi ? "Generating..." : "Regenerate"}
              </button>
            </div>
          </div>
          <pre
            data-testid="llms-txt-preview"
            className="flex-1 max-h-56 overflow-auto p-3 rounded border border-outline bg-surface-container font-mono text-[11px] text-on-surface whitespace-pre-wrap"
          >
            {activeLlmsContent || "No llms.txt generated yet. Click Regenerate to build AI access artifacts."}
          </pre>
        </div>
      </div>

      {/* Low-Confidence Ask AI Queries / Content Gaps */}
      <div className="dg-card space-y-3">
        <h3 className="text-sm font-semibold text-on-surface">
          Low-Confidence Ask AI Queries &amp; Content Gaps ({gaps.length})
        </h3>
        {gaps.length === 0 ? (
          <p className="text-xs text-on-surface-muted">
            No low-confidence Ask AI gaps recorded yet.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="dg-table">
              <thead>
                <tr>
                  <th>Query</th>
                  <th>Confidence</th>
                  <th>Occurrences</th>
                  <th>Reason</th>
                </tr>
              </thead>
              <tbody>
                {gaps.map((g, i) => {
                  const conf = Number(g.confidence ?? 0);
                  const pct = conf <= 1 ? Math.round(conf * 100) : Math.round(conf);
                  return (
                    <tr key={g.id || `${g.query}-${i}`}>
                      <td className="font-medium">{g.query}</td>
                      <td>
                        <span className="dg-badge bg-status-review-bg text-on-status-review-bg font-mono">
                          {pct}%
                        </span>
                      </td>
                      <td className="font-mono">{g.count ?? 1}</td>
                      <td className="text-on-surface-muted">{g.reason || "Low citation match"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Audit Activity Log */}
      <div className="dg-card space-y-3">
        <h3 className="text-sm font-semibold text-on-surface">
          Audit Activity Log ({activity.length})
        </h3>
        {activity.length === 0 ? (
          <p className="text-xs text-on-surface-muted">No recent audit activity recorded.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="dg-table">
              <thead>
                <tr>
                  <th>Action</th>
                  <th>Actor</th>
                  <th>Change ID</th>
                  <th>Status</th>
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                {activity.slice(0, 25).map((item, idx) => (
                  <tr key={item.id || idx}>
                    <td className="font-medium">{item.action}</td>
                    <td className="font-mono text-on-surface-muted">{item.actor || "system"}</td>
                    <td className="font-mono text-primary">{item.change_id || "—"}</td>
                    <td>
                      <span
                        className={`dg-badge text-[10px] ${
                          item.approved === false
                            ? "bg-status-deprecated-bg text-on-status-deprecated-bg"
                            : "bg-status-active-bg text-on-status-active-bg"
                        }`}
                      >
                        {item.approved === false ? "Rejected" : "Logged"}
                      </span>
                    </td>
                    <td className="text-on-surface-muted truncate max-w-xs">
                      {item.human_override || item.ai_suggestion || "—"}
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
