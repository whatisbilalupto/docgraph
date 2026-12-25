import React, { useEffect, useMemo, useState } from "react";
import { apiGet, apiPostJson, docgraphClient } from "../api.js";
import { useDocGraph } from "../store/DocGraphContext.jsx";

const DEFAULT_CHANGE_YAML = `change_id: CHG-DEPRECATE-V2
type: deprecate
product: NimbusX
version: "2.0"
replacement_version: "3.0"
replacement_topic: install-guide/install-overview.dita
eol_date: "2026-12-31"
action_mode: mode_b
description: Deprecate NimbusX 2.0 installation and command topics in favor of 3.0.`;

const ROLE_OPTIONS = [
  { user: "alice", role: "writer", label: "Alice (writer)" },
  { user: "bob", role: "lead", label: "Bob (lead)" },
  { user: "carol", role: "admin", label: "Carol (admin)" },
];

export default function ChangesPage({ onOpenTopic, onNavigate }) {
  const [presets, setPresets] = useState([]);
  const [yamlText, setYamlText] = useState(DEFAULT_CHANGE_YAML);
  const [impact, setImpact] = useState(null);
  const [selectedKeys, setSelectedKeys] = useState(new Set());
  const [rejectedKeys, setRejectedKeys] = useState(new Set());
  const [approvalsState, setApprovalsState] = useState(null);
  const [applyResult, setApplyResult] = useState(null);

  const [proposer, setProposer] = useState("alice");
  const [actorUser, setActorUser] = useState("bob");
  const [newChangeOpen, setNewChangeOpen] = useState(false);
  const [aiPrompt, setAiPrompt] = useState("");
  const [aiLoading, setAiLoading] = useState(false);

  const { stagedChangeYaml, openXmlDiff } = useDocGraph();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [guardrailAudit, setGuardrailAudit] = useState(null);
  const [activeBatchIdx, setActiveBatchIdx] = useState(0);

  useEffect(() => {
    if (stagedChangeYaml) {
      setYamlText(stagedChangeYaml);
      setNewChangeOpen(true);
    }
  }, [stagedChangeYaml]);

  useEffect(() => {
    docgraphClient
      .getGuardrails()
      .then((res) => {
        if (res?.audit) setGuardrailAudit(res.audit);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    apiGet("/changes/presets")
      .then((res) => {
        const list = res.presets || [];
        setPresets(list);
        if (list[0]?.yaml && !stagedChangeYaml) setYamlText(list[0].yaml);
      })
      .catch(() => {});
  }, []);

  const currentRole =
    ROLE_OPTIONS.find((r) => r.user === actorUser)?.role || "writer";

  const activeChangeId = useMemo(() => {
    if (impact?.change_id) return impact.change_id;
    const match = yamlText.match(/^change_id:\s*([^\n\r#]+)/m);
    return match ? match[1].trim() : "CHG-DEPRECATE-V2";
  }, [impact, yamlText]);

  const loadApprovals = async (cid) => {
    if (!cid) return;
    try {
      const data = await apiGet("/approvals", { change_id: cid });
      setApprovalsState(data);
    } catch {
      // Optional
    }
  };

  useEffect(() => {
    loadApprovals(activeChangeId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeChangeId]);

  const runImpact = async (yamlOverride) => {
    setLoading(true);
    setError("");
    setNotice("");
    setApplyResult(null);
    try {
      const res = await apiPostJson("/impact", { yaml: yamlOverride ?? yamlText });
      setImpact(res);
      const keys = new Set((res.impacted || []).map((it) => it.node_key));
      setSelectedKeys(keys);
      setRejectedKeys(new Set());
      await loadApprovals(res.change_id || activeChangeId);
    } catch (err) {
      setError(err.message || "Failed to analyze impact");
    } finally {
      setLoading(false);
    }
  };

  const handleSelectPreset = (preset) => {
    if (preset.yaml) {
      setYamlText(preset.yaml);
      runImpact(preset.yaml);
    }
  };

  const handleAiPropose = async (e) => {
    e.preventDefault();
    if (!aiPrompt.trim()) return;
    setAiLoading(true);
    setError("");
    try {
      const res = await apiPostJson("/agent/propose", { request: aiPrompt.trim() });
      const proposedYaml = res.draft_yaml || res.yaml_text || res.yaml;
      if (proposedYaml) {
        setYamlText(proposedYaml);
        setNewChangeOpen(false);
        setNotice("AI agent proposed change.yaml draft. Review & preview impact before approval.");
        await runImpact(proposedYaml);
      }
    } catch (err) {
      setError(err.message || "AI proposal failed");
    } finally {
      setAiLoading(false);
    }
  };

  const handlePreviewPR = async () => {
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const includeTopics = Array.from(selectedKeys);
      const res = await apiPostJson("/apply", {
        yaml: yamlText,
        dry_run: true,
        approval: true,
        include_topics: includeTopics,
      });
      setApplyResult(res);
      setNotice("Dry-run PR preview generated (zero files mutated on disk).");
    } catch (err) {
      setError(err.message || "Preview failed");
    } finally {
      setLoading(false);
    }
  };

  const handleApproveAndApply = async () => {
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const fileCount =
        selectedKeys.size || impact?.impacted?.length || 1;
      const appRes = await apiPostJson("/approve", {
        change_id: activeChangeId,
        proposer,
        approver: actorUser,
        role: currentRole,
        action_type: impact?.change_type || "deprecate",
        file_count: fileCount,
      });
      setApprovalsState(appRes);

      const applied = await apiPostJson("/apply", {
        yaml: yamlText,
        dry_run: false,
        approval: true,
        approver: actorUser,
        role: currentRole,
        include_topics: Array.from(selectedKeys),
      });
      setApplyResult(applied);
      setNotice(`Approved by ${actorUser} (${currentRole}) and prepared PR branch.`);
      await loadApprovals(activeChangeId);
    } catch (err) {
      setError(err.message || "Approval blocked by RBAC");
      await loadApprovals(activeChangeId);
    } finally {
      setLoading(false);
    }
  };

  const handleRejectSelected = async () => {
    const toReject = Array.from(selectedKeys);
    if (toReject.length === 0) return;
    setLoading(true);
    setError("");
    try {
      const nextRej = new Set([...rejectedKeys, ...toReject]);
      setRejectedKeys(nextRej);
      setSelectedKeys(new Set());
      const rejRes = await apiPostJson("/reject", {
        change_id: activeChangeId,
        approver: actorUser,
        role: currentRole,
        reason: `Excluded ${toReject.length} topics from Changes UI`,
      });
      setApprovalsState(rejRes);
      setNotice(`Excluded ${toReject.length} selected topic(s) and recorded rejection.`);
    } catch (err) {
      setError(err.message || "Reject failed");
    } finally {
      setLoading(false);
    }
  };

  const impactedItems = impact?.impacted || [];
  const fileCount = selectedKeys.size || impactedItems.length;
  const needsAdmin = fileCount > 50;

  return (
    <div className="space-y-4">
      {/* Header Toolbar */}
      <div className="dg-card flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-on-surface">Changes &amp; Impact Governance</h2>
          <p className="text-xs text-on-surface-muted mt-0.5">
            Select a change spec or draft with AI, preview blast radius, and enforce RBAC approval chains.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Active reviewer"
            value={actorUser}
            onChange={(e) => setActorUser(e.target.value)}
            className="dg-select font-mono"
          >
            {ROLE_OPTIONS.map((r) => (
              <option key={r.user} value={r.user}>
                Reviewer: {r.label}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="dg-btn-primary"
            onClick={() => setNewChangeOpen((v) => !v)}
          >
            <span className="material-symbols-outlined text-[15px]">add</span>
            New Change
          </button>
        </div>
      </div>

      {guardrailAudit && (
        <div
          data-testid="changes-pr-gate-banner"
          className={`px-3 py-2 rounded border text-xs flex flex-wrap items-center justify-between gap-2 ${
            guardrailAudit.pr_gate_status === "blocked"
              ? "border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg"
              : "border-outline bg-surface-container text-on-surface"
          }`}
        >
          <span>
            PR Gate:{" "}
            <strong className="font-mono uppercase">
              {guardrailAudit.pr_gate_status || "passed"}
            </strong>{" "}
            · {guardrailAudit.block_count ?? 0} block · {guardrailAudit.warn_count ?? 0} warn across{" "}
            {guardrailAudit.topics_scanned ?? 0} topics
          </span>
          {onNavigate && (
            <button
              type="button"
              onClick={() => onNavigate("ReviewPage")}
              className="underline font-medium"
            >
              Open Guardrails
            </button>
          )}
        </div>
      )}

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

      {/* New Change / AI Assistant Drawer */}
      {newChangeOpen && (
        <div className="dg-card space-y-3 border-primary/40">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-primary">
              Draft Change Spec (YAML or AI Copilot)
            </h3>
            <button type="button" onClick={() => setNewChangeOpen(false)} className="dg-btn px-2 py-1">
              Close
            </button>
          </div>
          <form onSubmit={handleAiPropose} className="flex gap-2">
            <input
              type="text"
              value={aiPrompt}
              onChange={(e) => setAiPrompt(e.target.value)}
              placeholder="Ask DocGraph... e.g. Deprecate NimbusX v2, move to v3"
              className="dg-input flex-1"
            />
            <button type="submit" disabled={aiLoading} className="dg-btn-primary">
              {aiLoading ? "Drafting..." : "Propose with AI"}
            </button>
          </form>
          <textarea
            rows={7}
            value={yamlText}
            onChange={(e) => setYamlText(e.target.value)}
            className="dg-input font-mono"
          />
          <div className="flex justify-end">
            <button type="button" onClick={() => runImpact()} className="dg-btn-primary">
              Analyze YAML Impact
            </button>
          </div>
        </div>
      )}

      {/* Changes Presets Table */}
      <div className="dg-card p-0 overflow-hidden">
        <div className="px-4 py-2.5 border-b border-outline flex items-center justify-between bg-surface-container">
          <span className="text-xs font-semibold text-on-surface">
            Active Change Specifications
          </span>
          <button type="button" onClick={() => runImpact()} disabled={loading} className="dg-btn">
            {loading ? "Computing..." : "Run Impact"}
          </button>
        </div>
        <table className="dg-table">
          <thead>
            <tr>
              <th>Change ID</th>
              <th>Name / Description</th>
              <th>Proposer</th>
              <th>RBAC Chain Status</th>
            </tr>
          </thead>
          <tbody>
            {(presets.length > 0
              ? presets
              : [{ change_id: activeChangeId, type: "deprecate", filename: "change-deprecate-v2.yaml", yaml: yamlText }]
            ).map((p, idx) => (
              <tr
                key={p.change_id || p.filename || idx}
                onClick={() => handleSelectPreset(p)}
                className="cursor-pointer hover:bg-surface-container transition-colors"
              >
                <td className="font-mono font-semibold text-primary">
                  {p.change_id || p.filename}
                </td>
                <td className="text-on-surface-muted">
                  {p.type ? `${p.type} (${p.filename || "preset"})` : p.filename || "Click row to run impact"}
                </td>
                <td className="font-mono">{proposer}</td>
                <td>
                  <span className="dg-badge bg-status-review-bg text-on-status-review-bg">
                    {approvalsState?.workflow?.status || "pending-review"}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Summary & Approval Drawer */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 dg-card p-0 overflow-hidden">
          <div className="px-4 py-3 border-b border-outline flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-xs font-semibold text-on-surface">
                {activeChangeId} Summary ({impactedItems.length} impacted)
              </h3>
              <div className="flex items-center gap-3 mt-1 text-xs">
                <button
                  type="button"
                  onClick={() => onNavigate && onNavigate("TranslationPage")}
                  className="text-primary hover:underline font-medium"
                >
                  View Translation
                </button>
                <button
                  type="button"
                  onClick={() => onNavigate && onNavigate("HealthPage")}
                  className="text-primary hover:underline font-medium"
                >
                  View Build
                </button>
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              <button type="button" onClick={handlePreviewPR} disabled={loading} className="dg-btn">
                Preview PR
              </button>
              <button
                type="button"
                onClick={handleApproveAndApply}
                disabled={loading}
                title={needsAdmin ? "Need Admin approval for >50 files" : "Approve change"}
                className="dg-btn-primary"
              >
                {needsAdmin && currentRole !== "admin" ? "Approve (Need Admin)" : "Approve & Apply"}
              </button>
              <button
                type="button"
                onClick={handleRejectSelected}
                disabled={loading || selectedKeys.size === 0}
                className="dg-btn-danger"
              >
                Reject Selected
              </button>
            </div>
          </div>

          <div className="max-h-80 overflow-y-auto">
            {impactedItems.length === 0 ? (
              <div className="p-6 text-center text-xs text-on-surface-subtle">
                Click a preset row or &quot;Run Impact&quot; to inspect impacted topics &amp; classifications.
              </div>
            ) : (
              <table className="dg-table">
                <thead>
                  <tr>
                    <th className="w-8" />
                    <th>Topic / File</th>
                    <th>Classification</th>
                    <th>Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {impactedItems.map((item) => {
                    const checked = selectedKeys.has(item.node_key);
                    return (
                      <tr key={item.node_key}>
                        <td>
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => {
                              setSelectedKeys((prev) => {
                                const next = new Set(prev);
                                if (next.has(item.node_key)) next.delete(item.node_key);
                                else next.add(item.node_key);
                                return next;
                              });
                            }}
                            className="rounded border-outline text-primary"
                          />
                        </td>
                        <td>
                          <button
                            type="button"
                            onClick={() => onOpenTopic && onOpenTopic(item.file_path)}
                            className="text-left font-mono text-primary hover:underline"
                          >
                            {item.file_path}
                          </button>
                        </td>
                        <td>
                          <span className="dg-badge bg-surface-container-high text-on-surface-muted font-mono">
                            {item.classification}
                          </span>
                        </td>
                        <td className="text-on-surface-muted">{item.reason}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        </div>

        {/* RBAC Approval Chain Card */}
        <div className="dg-card space-y-3">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-on-surface-muted">
            RBAC Approval Chain
          </h3>
          <div className="p-2.5 rounded bg-surface-container border border-outline text-xs font-mono text-on-surface">
            {approvalsState?.chain ||
              approvalsState?.approval_chain ||
              `${proposer} proposed · awaiting lead review`}
          </div>
          {needsAdmin && currentRole !== "admin" && (
            <div className="p-2.5 rounded border border-status-review/40 bg-status-review-bg text-on-status-review-bg text-xs">
              &gt;50 impacted files ({fileCount}): requires Lead + Admin sign-off.
            </div>
          )}
          <label className="block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
              Proposer
            </span>
            <select
              value={proposer}
              onChange={(e) => setProposer(e.target.value)}
              className="dg-select w-full font-mono"
            >
              {ROLE_OPTIONS.map((r) => (
                <option key={r.user} value={r.user}>
                  {r.label}
                </option>
              ))}
            </select>
          </label>
          {applyResult && (
            <div className="p-2.5 rounded bg-surface-container border border-outline text-xs space-y-1">
              <div className="font-semibold text-on-surface">PR Output</div>
              <pre className="text-[11px] font-mono text-on-surface-muted whitespace-pre-wrap">
                {JSON.stringify(
                  {
                    dry_run: applyResult.dry_run,
                    modified_files: applyResult.modified_files?.length ?? 0,
                    prs: applyResult.prs?.length ?? 0,
                  },
                  null,
                  2
                )}
              </pre>
            </div>
          )}
        </div>
      </div>

      {/* Sticky Bottom PR Governance Bar */}
      <div className="sticky bottom-0 z-20 dg-card flex flex-wrap items-center justify-between gap-3 bg-surface/95 backdrop-blur">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-on-surface-subtle">
            PR Batches
          </span>
          {(() => {
            const total = Math.max(1, fileCount);
            const batchCount = Math.max(1, Math.ceil(total / 50));
            return Array.from({ length: batchCount }, (_, i) => {
              const sz = i === batchCount - 1 ? total - i * 50 : 50;
              return (
                <button
                  key={i}
                  type="button"
                  onClick={() => setActiveBatchIdx(i)}
                  className={`px-2 py-0.5 rounded font-mono text-[11px] border ${
                    activeBatchIdx === i
                      ? "border-primary bg-primary-container/40 text-primary"
                      : "border-outline text-on-surface-muted"
                  }`}
                >
                  part-{i + 1}/{batchCount} [{sz} files]
                </button>
              );
            });
          })()}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 text-[11px] font-mono">
            {[
              { label: "Style", cats: ["terminology", "branding", "styleguide", "style"] },
              { label: "A11y", cats: ["accessibility", "a11y", "completeness"] },
              { label: "Inclusive", cats: ["inclusive-language", "inclusiveness", "security"] },
            ].map(({ label, cats }) => {
              const findings = guardrailAudit?.findings || [];
              const hasBlock = findings.some(
                (f) => f.severity === "block" && cats.includes(f.category)
              );
              const hasWarn = findings.some(
                (f) => f.severity === "warn" && cats.includes(f.category)
              );
              const badgeClass = hasBlock
                ? "bg-status-deprecated-bg text-on-status-deprecated-bg"
                : hasWarn
                ? "bg-status-review-bg text-on-status-review-bg"
                : "bg-status-active-bg text-on-status-active-bg";
              return (
                <span key={label} className={`dg-badge ${badgeClass}`}>
                  {label}
                </span>
              );
            })}
          </div>
          {guardrailAudit?.pr_gate_status === "blocked" && (
            <button
              type="button"
              onClick={() => onNavigate && onNavigate("GuardrailsPage")}
              className="text-[11px] text-status-deprecated hover:underline"
            >
              Resolve blocking guardrail issues before applying
            </button>
          )}
          <button
            type="button"
            onClick={() =>
              openXmlDiff({
                changeId: activeChangeId,
                filePath: impactedItems[0]?.file_path || "topics/install-guide/install_prerequisites.dita",
              })
            }
            className="dg-btn"
          >
            Preview PR
          </button>
          <button
            type="button"
            disabled={loading || guardrailAudit?.pr_gate_status === "blocked"}
            onClick={handleApproveAndApply}
            className="dg-btn-primary"
          >
            Approve &amp; Apply
          </button>
        </div>
      </div>
    </div>
  );
}
