import React, { useCallback, useEffect, useMemo, useState } from "react";
import { docgraphClient } from "../api/docgraphClient.ts";

const TRIGGER_TYPES = [
  { id: "cron", label: "Cron Schedule", icon: "schedule" },
  { id: "webhook", label: "Webhook / PR", icon: "webhook" },
  { id: "feedback", label: "Reader Feedback", icon: "feedback" },
  { id: "changelog", label: "Release Changelog", icon: "new_releases" },
];

function normalizeList(res, key) {
  if (Array.isArray(res)) return res;
  if (Array.isArray(res?.[key])) return res[key];
  if (Array.isArray(res?.items)) return res.items;
  return [];
}

function StatusBadge({ status }) {
  const s = String(status || "pending_approval").toLowerCase();
  const cls =
    s === "approved" || s === "completed"
      ? "bg-status-active-bg text-on-status-active-bg"
      : s === "rejected" || s === "failed"
      ? "bg-status-deprecated-bg text-on-status-deprecated-bg"
      : s === "pending_approval" || s === "pending"
      ? "bg-status-review-bg text-on-status-review-bg"
      : "bg-status-archived-bg text-on-status-archived-bg";
  return <span className={`dg-badge uppercase font-mono text-[10px] ${cls}`}>{s.replace(/_/g, " ")}</span>;
}

function DiffViewer({ diff }) {
  if (!diff) {
    return (
      <div className="p-3 rounded border border-outline bg-surface-container text-xs text-on-surface-subtle italic">
        No unified diff attached to this run.
      </div>
    );
  }
  const lines = String(diff).split(/\r?\n/);
  return (
    <pre
      data-testid="automation-diff-viewer"
      className="p-3 rounded border border-outline bg-surface-container font-mono text-[11px] overflow-x-auto leading-relaxed space-y-0.5"
    >
      {lines.map((line, i) => {
        const isAdd = line.startsWith("+") && !line.startsWith("+++");
        const isDel = line.startsWith("-") && !line.startsWith("---");
        const isMeta = line.startsWith("@@") || line.startsWith("---") || line.startsWith("+++");
        return (
          <div
            key={i}
            className={`px-1.5 rounded-sm ${
              isAdd
                ? "bg-emerald-500/15 text-emerald-400"
                : isDel
                ? "bg-red-500/15 text-red-400"
                : isMeta
                ? "text-primary"
                : "text-on-surface-muted"
            }`}
          >
            {line || " "}
          </div>
        );
      })}
    </pre>
  );
}

export default function AutomationsPage({ onOpenPendingCount }) {
  const [tab, setTab] = useState("inbox"); // inbox | triggers
  const [automations, setAutomations] = useState([]);
  const [runs, setRuns] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  // Create Trigger Modal
  const [createOpen, setCreateOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [newTrigger, setNewTrigger] = useState("webhook");
  const [newSchedule, setNewSchedule] = useState("0 9 * * 1");
  const [newTargetScope, setNewTargetScope] = useState("topics/**");
  const [newInstructions, setNewInstructions] = useState("Check for doc drift and draft updates for human approval.");

  // Run Now Modal
  const [runTarget, setRunTarget] = useState(null);
  const [runDiff, setRunDiff] = useState("");
  const [runTicket, setRunTicket] = useState("");

  // Reject Modal
  const [rejectTarget, setRejectTarget] = useState(null);
  const [rejectReason, setRejectReason] = useState("");

  const [selectedRunId, setSelectedRunId] = useState(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setErrorMsg("");
    try {
      const [autoRes, runsRes] = await Promise.all([
        docgraphClient.listAutomations().catch(() => ({ automations: [] })),
        docgraphClient.listAutomationRuns().catch(() => ({ runs: [] })),
      ]);
      const aList = normalizeList(autoRes, "automations");
      const rList = normalizeList(runsRes, "runs");
      setAutomations(aList);
      setRuns(rList);
      if (rList.length > 0 && !selectedRunId) {
        setSelectedRunId(rList[0].id);
      }
      if (onOpenPendingCount) {
        const pending = rList.filter((r) => String(r.status).includes("pending")).length;
        onOpenPendingCount(pending);
      }
    } catch (err) {
      setErrorMsg(err?.message || "Failed to load automations.");
    } finally {
      setLoading(false);
    }
  }, [onOpenPendingCount, selectedRunId]);

  useEffect(() => {
    loadData();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const pendingCount = useMemo(
    () => runs.filter((r) => String(r.status).toLowerCase().includes("pending")).length,
    [runs]
  );

  const selectedRun = useMemo(
    () => runs.find((r) => r.id === selectedRunId) || runs[0] || null,
    [runs, selectedRunId]
  );

  const handleCreateAutomation = async (e) => {
    e.preventDefault();
    if (!newName.trim()) return;
    setBusy(true);
    setErrorMsg("");
    setNotice("");
    try {
      await docgraphClient.createAutomation({
        name: newName.trim(),
        trigger_type: newTrigger,
        schedule: newTrigger === "cron" ? newSchedule.trim() : undefined,
        target_scope: newTargetScope.trim() || "topics/**",
        instructions: newInstructions.trim(),
        enabled: true,
      });
      setNotice(`Created automation "${newName.trim()}".`);
      setNewName("");
      setCreateOpen(false);
      await loadData();
    } catch (err) {
      setErrorMsg(err?.message || "Failed to create automation.");
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteAutomation = async (id, name) => {
    setBusy(true);
    setErrorMsg("");
    setNotice("");
    try {
      await docgraphClient.deleteAutomation(id);
      setNotice(`Deleted automation "${name || id}".`);
      await loadData();
    } catch (err) {
      setErrorMsg(err?.message || "Failed to delete automation.");
    } finally {
      setBusy(false);
    }
  };

  const handleRunNow = async (e) => {
    e.preventDefault();
    if (!runTarget) return;
    setBusy(true);
    setErrorMsg("");
    setNotice("");
    try {
      const res = await docgraphClient.runAutomation(runTarget.id, {
        code_diff: runDiff.trim() || undefined,
        ticket: runTicket.trim() || undefined,
        context: [runTicket, runDiff].filter(Boolean).join("\n"),
        actor: "human",
      });
      const createdRun = res?.run || res;
      setNotice(`Triggered "${runTarget.name}". Draft queued in Approval Inbox.`);
      setRunTarget(null);
      setRunDiff("");
      setRunTicket("");
      setTab("inbox");
      await loadData();
      if (createdRun?.id) setSelectedRunId(createdRun.id);
    } catch (err) {
      setErrorMsg(err?.message || "Failed to run automation.");
    } finally {
      setBusy(false);
    }
  };

  const handleApproveRun = async (run) => {
    setBusy(true);
    setErrorMsg("");
    setNotice("");
    try {
      await docgraphClient.approveAutomationRun(run.id, "human");
      setNotice(`Approved run ${run.id} (approval=true).`);
      await loadData();
    } catch (err) {
      setErrorMsg(err?.message || "Failed to approve run.");
    } finally {
      setBusy(false);
    }
  };

  const handleRejectRun = async (e) => {
    e.preventDefault();
    if (!rejectTarget) return;
    setBusy(true);
    setErrorMsg("");
    setNotice("");
    try {
      await docgraphClient.rejectAutomationRun(
        rejectTarget.id,
        rejectReason.trim() || "Rejected by reviewer"
      );
      setNotice(`Rejected run ${rejectTarget.id}.`);
      setRejectTarget(null);
      setRejectReason("");
      await loadData();
    } catch (err) {
      setErrorMsg(err?.message || "Failed to reject run.");
    } finally {
      setBusy(false);
    }
  };

  const extractSummary = (run) => {
    const s = run?.summary && typeof run.summary === "object" ? run.summary : {};
    return {
      changed: run?.changed || s.changed || [],
      already_covered: run?.already_covered || s.already_covered || [],
      why:
        run?.why ||
        s.why ||
        (typeof run?.summary === "string" ? run.summary : "Generated draft awaiting human approval."),
    };
  };

  return (
    <div className="space-y-4 max-w-6xl mx-auto" data-testid="automations-page">
      {/* Header */}
      <div className="dg-card flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-on-surface">
            Automations &amp; Approval Inbox
          </h2>
          <p className="text-xs text-on-surface-muted mt-0.5">
            Schedule continuous doc maintenance across cron, webhooks, feedback, and changelogs. All mutations require explicit human approval.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div role="tablist" aria-label="Automations sections" className="inline-flex rounded border border-outline bg-surface-container p-0.5 text-xs">
            <button
              type="button"
              role="tab"
              aria-selected={tab === "inbox"}
              onClick={() => setTab("inbox")}
              className={`px-3 py-1 rounded-sm font-medium ${
                tab === "inbox" ? "bg-primary text-white" : "text-on-surface-muted hover:text-on-surface"
              }`}
            >
              Approval Inbox {pendingCount > 0 ? `(${pendingCount})` : ""}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "triggers"}
              onClick={() => setTab("triggers")}
              className={`px-3 py-1 rounded-sm font-medium ${
                tab === "triggers" ? "bg-primary text-white" : "text-on-surface-muted hover:text-on-surface"
              }`}
            >
              Triggers ({automations.length})
            </button>
          </div>
          <button
            type="button"
            data-testid="create-automation-btn"
            onClick={() => setCreateOpen(true)}
            className="dg-btn-primary"
          >
            + New Automation
          </button>
        </div>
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

      {/* Tab: Approval Inbox */}
      {tab === "inbox" && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4" data-testid="approval-inbox">
          <div className="dg-card space-y-2 lg:col-span-1">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-on-surface-subtle">
              Automation Runs ({runs.length})
            </h3>
            {loading ? (
              <p className="text-xs text-on-surface-muted">Loading runs...</p>
            ) : runs.length === 0 ? (
              <div className="p-4 rounded border border-outline bg-surface-container text-xs text-on-surface-muted space-y-1">
                <div className="font-medium text-on-surface">Inbox is clear</div>
                <p>Run an automation from the Triggers tab to generate a draft diff for review.</p>
              </div>
            ) : (
              <div className="space-y-1.5 max-h-[520px] overflow-y-auto">
                {runs.map((run) => {
                  const isActive = selectedRun?.id === run.id;
                  return (
                    <button
                      key={run.id}
                      type="button"
                      onClick={() => setSelectedRunId(run.id)}
                      className={`w-full text-left p-2.5 rounded border transition-colors space-y-1 ${
                        isActive
                          ? "border-primary bg-primary-container/30"
                          : "border-outline bg-surface-container hover:bg-surface-container-high"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-on-surface truncate">
                          {run.automation_name || run.automation_id || run.id}
                        </span>
                        <StatusBadge status={run.status} />
                      </div>
                      <div className="text-[11px] font-mono text-on-surface-subtle truncate">
                        {run.target_file || run.id}
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <div className="dg-card lg:col-span-2 space-y-4">
            {!selectedRun ? (
              <div className="p-6 text-center text-xs text-on-surface-subtle">
                Select an automation run to inspect its summary, diff, and approval controls.
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-outline pb-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="text-sm font-semibold text-on-surface">
                        {selectedRun.automation_name || selectedRun.id}
                      </h3>
                      <StatusBadge status={selectedRun.status} />
                    </div>
                    <div className="text-[11px] font-mono text-primary mt-0.5">
                      {selectedRun.target_file || "docs/auto-draft.dita"} · run {selectedRun.id}
                    </div>
                  </div>

                  {String(selectedRun.status).toLowerCase().includes("pending") && (
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        data-testid="reject-run-btn"
                        disabled={busy}
                        onClick={() => setRejectTarget(selectedRun)}
                        className="dg-btn-danger px-2.5 py-1 text-xs"
                      >
                        Reject
                      </button>
                      <button
                        type="button"
                        data-testid="approve-run-btn"
                        disabled={busy}
                        onClick={() => handleApproveRun(selectedRun)}
                        className="dg-btn-primary px-2.5 py-1 text-xs"
                      >
                        Accept &amp; Approve
                      </button>
                    </div>
                  )}
                </div>

                {/* Run Summary: Changed / Already Covered / Why */}
                {(() => {
                  const s = extractSummary(selectedRun);
                  return (
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 text-xs">
                      <div className="p-3 rounded border border-outline bg-surface-container space-y-1">
                        <div className="text-[10px] font-semibold uppercase tracking-wider text-status-active">
                          Changed
                        </div>
                        {s.changed.length > 0 ? (
                          <ul className="space-y-0.5 font-mono text-[11px]">
                            {s.changed.map((item, i) => (
                              <li key={i}>• {item}</li>
                            ))}
                          </ul>
                        ) : (
                          <div className="text-on-surface-subtle text-[11px]">Draft ready for review</div>
                        )}
                      </div>
                      <div className="p-3 rounded border border-outline bg-surface-container space-y-1">
                        <div className="text-[10px] font-semibold uppercase tracking-wider text-primary">
                          Already Covered
                        </div>
                        {s.already_covered.length > 0 ? (
                          <ul className="space-y-0.5 font-mono text-[11px]">
                            {s.already_covered.map((item, i) => (
                              <li key={i}>• {item}</li>
                            ))}
                          </ul>
                        ) : (
                          <div className="text-on-surface-subtle text-[11px]">None flagged</div>
                        )}
                      </div>
                      <div className="p-3 rounded border border-outline bg-surface-container space-y-1">
                        <div className="text-[10px] font-semibold uppercase tracking-wider text-status-review">
                          Why
                        </div>
                        <p className="text-[11px] text-on-surface-muted leading-relaxed">{s.why}</p>
                      </div>
                    </div>
                  );
                })()}

                <div className="space-y-1.5">
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-on-surface-subtle">
                    Unified Draft Diff
                  </div>
                  <DiffViewer diff={selectedRun.diff || selectedRun.draft_content} />
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {/* Tab: Triggers */}
      {tab === "triggers" && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3" data-testid="automations-triggers-list">
          {loading ? (
            <div className="dg-card text-xs text-on-surface-muted">Loading triggers...</div>
          ) : automations.length === 0 ? (
            <div className="dg-card md:col-span-2 text-center py-8 space-y-2">
              <div className="text-sm font-semibold text-on-surface">No automations configured yet</div>
              <p className="text-xs text-on-surface-muted">
                Create a cron, webhook, feedback, or changelog trigger to start generating reviewable doc updates.
              </p>
              <button type="button" onClick={() => setCreateOpen(true)} className="dg-btn-primary">
                Create First Automation
              </button>
            </div>
          ) : (
            automations.map((auto) => {
              const tMeta = TRIGGER_TYPES.find((t) => t.id === auto.trigger_type) || TRIGGER_TYPES[0];
              return (
                <div key={auto.id} className="dg-card space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="material-symbols-outlined text-[18px] text-primary">{tMeta.icon}</span>
                        <h3 className="text-sm font-semibold text-on-surface truncate">{auto.name}</h3>
                      </div>
                      <div className="flex flex-wrap items-center gap-2 mt-1 text-[11px] font-mono text-on-surface-subtle">
                        <span className="dg-badge bg-primary-container/40 text-primary">{auto.trigger_type}</span>
                        <span>{auto.target_scope || "topics/**"}</span>
                        {auto.schedule && <span>· {auto.schedule}</span>}
                      </div>
                    </div>
                    <span
                      className={`dg-badge text-[10px] ${
                        auto.enabled
                          ? "bg-status-active-bg text-on-status-active-bg"
                          : "bg-status-archived-bg text-on-status-archived-bg"
                      }`}
                    >
                      {auto.enabled ? "Enabled" : "Paused"}
                    </span>
                  </div>
                  {auto.instructions && (
                    <p className="text-xs text-on-surface-muted leading-relaxed">{auto.instructions}</p>
                  )}
                  <div className="flex items-center justify-end gap-2 pt-2 border-t border-outline">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleDeleteAutomation(auto.id, auto.name)}
                      className="dg-btn px-2 py-1 text-[11px] text-status-deprecated"
                    >
                      Delete
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => setRunTarget(auto)}
                      className="dg-btn-primary px-2.5 py-1 text-[11px]"
                    >
                      Run Now
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>
      )}

      {/* Create Automation Modal */}
      {createOpen && (
        <div role="dialog" aria-modal="true" aria-label="Create Automation" className="fixed inset-0 z-50 bg-slate-950/60 flex items-center justify-center p-4">
          <form onSubmit={handleCreateAutomation} className="w-full max-w-lg dg-card space-y-3">
            <h3 className="text-sm font-semibold text-on-surface">New Automation Trigger</h3>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Name</span>
              <input
                type="text"
                required
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="e.g., Weekly API Drift Audit"
                className="dg-input"
              />
            </label>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <label className="block">
                <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Trigger Type</span>
                <select
                  aria-label="Trigger type"
                  value={newTrigger}
                  onChange={(e) => setNewTrigger(e.target.value)}
                  className="dg-select w-full"
                >
                  {TRIGGER_TYPES.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block">
                <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Target Scope</span>
                <input
                  type="text"
                  value={newTargetScope}
                  onChange={(e) => setNewTargetScope(e.target.value)}
                  className="dg-input font-mono"
                />
              </label>
            </div>
            {newTrigger === "cron" && (
              <label className="block">
                <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Cron Schedule</span>
                <input
                  type="text"
                  value={newSchedule}
                  onChange={(e) => setNewSchedule(e.target.value)}
                  className="dg-input font-mono"
                />
              </label>
            )}
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Instructions</span>
              <textarea
                rows={3}
                value={newInstructions}
                onChange={(e) => setNewInstructions(e.target.value)}
                className="dg-input"
              />
            </label>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setCreateOpen(false)} className="dg-btn">
                Cancel
              </button>
              <button type="submit" disabled={busy} className="dg-btn-primary">
                Create Trigger
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Run Now Modal */}
      {runTarget && (
        <div role="dialog" aria-modal="true" aria-label="Run Automation Now" className="fixed inset-0 z-50 bg-slate-950/60 flex items-center justify-center p-4">
          <form onSubmit={handleRunNow} className="w-full max-w-lg dg-card space-y-3">
            <h3 className="text-sm font-semibold text-on-surface">
              Run Now: {runTarget.name}
            </h3>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
                Ticket / Changelog Summary (optional)
              </span>
              <input
                type="text"
                value={runTicket}
                onChange={(e) => setRunTicket(e.target.value)}
                placeholder="DOC-421: Updated auth rate limit headers"
                className="dg-input"
              />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
                Code Diff / PR Context (optional)
              </span>
              <textarea
                rows={5}
                value={runDiff}
                onChange={(e) => setRunDiff(e.target.value)}
                placeholder="- rate_limit = 60\n+ rate_limit = 120"
                className="dg-input font-mono"
              />
            </label>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setRunTarget(null)} className="dg-btn">
                Cancel
              </button>
              <button type="submit" disabled={busy} className="dg-btn-primary">
                Execute &amp; Draft
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Reject Run Modal */}
      {rejectTarget && (
        <div role="dialog" aria-modal="true" aria-label="Reject Automation Run" className="fixed inset-0 z-50 bg-slate-950/60 flex items-center justify-center p-4">
          <form onSubmit={handleRejectRun} className="w-full max-w-md dg-card space-y-3">
            <h3 className="text-sm font-semibold text-on-surface">
              Reject Draft: {rejectTarget.id}
            </h3>
            <textarea
              required
              rows={3}
              value={rejectReason}
              onChange={(e) => setRejectReason(e.target.value)}
              placeholder="Reason for rejecting this generated draft..."
              className="dg-input"
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setRejectTarget(null)} className="dg-btn">
                Cancel
              </button>
              <button type="submit" disabled={busy} className="dg-btn-danger">
                Confirm Reject
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
