import React, { useEffect, useMemo, useState } from "react";
import { docgraphClient } from "../api/docgraphClient.ts";
import UpdateGuardrailDrawer from "../components/UpdateGuardrailDrawer.jsx";
import { useDocGraph } from "../store/DocGraphContext.jsx";

const POLICY_CARDS = [
  { id: "styleguide", title: "Styleguide", categories: ["terminology", "branding", "styleguide", "style"] },
  { id: "a11y", title: "Accessibility WCAG 2.1", categories: ["accessibility", "a11y", "completeness"] },
  { id: "inclusiveness", title: "Inclusiveness", categories: ["inclusive-language", "inclusiveness", "security"] },
];

export default function GuardrailsPage() {
  const { stageFixInChanges, setGuardrailAudit } = useDocGraph();
  const [rules, setRules] = useState([]);
  const [audit, setAudit] = useState(null);
  const [provider, setProvider] = useState("ollama");
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [severityFilter, setSeverityFilter] = useState("all");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [expandedIdx, setExpandedIdx] = useState(null);
  const [overrideTarget, setOverrideTarget] = useState(null);
  const [overrideReason, setOverrideReason] = useState("");
  const [overrideError, setOverrideError] = useState("");
  const [policyModes, setPolicyModes] = useState(() => {
    try {
      const saved = localStorage.getItem("docgraph_policy_defaults");
      if (saved) return JSON.parse(saved);
    } catch {
      // Ignore storage access errors
    }
    return {
      styleguide: "block",
      a11y: "warn",
      inclusiveness: "warn",
    };
  });
  const [notice, setNotice] = useState("");
  const [loadError, setLoadError] = useState("");

  const loadGuardrails = async () => {
    setLoadError("");
    try {
      const res = await docgraphClient.getGuardrails();
      setRules(res.rules || []);
      setAudit(res.audit || null);
      if (res.audit) setGuardrailAudit(res.audit);
      if (res.provider) setProvider(res.provider);
    } catch (err) {
      setLoadError(err?.message || "Could not load guardrail rules. Check your backend connection and try again.");
    }
  };

  useEffect(() => {
    loadGuardrails();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const findings = useMemo(() => {
    const raw = audit?.findings || [];
    return raw.filter((f) => {
      if (severityFilter !== "all" && f.severity !== severityFilter) return false;
      if (categoryFilter !== "all" && f.category !== categoryFilter) return false;
      return true;
    });
  }, [audit, severityFilter, categoryFilter]);

  const availableCategories = useMemo(() => {
    const cats = new Set();
    for (const r of rules) if (r.category) cats.add(r.category);
    for (const f of audit?.findings || []) if (f.category) cats.add(f.category);
    return Array.from(cats).sort();
  }, [rules, audit]);

  const handleTogglePolicyMode = (policyId, mode) => {
    setPolicyModes((prev) => {
      const next = { ...prev, [policyId]: mode };
      try {
        localStorage.setItem("docgraph_policy_defaults", JSON.stringify(next));
      } catch {
        // Ignore storage write errors
      }
      return next;
    });
  };

  const handleSubmitOverride = async (e) => {
    e.preventDefault();
    if (!overrideTarget || !overrideReason.trim()) return;
    setOverrideError("");
    try {
      await docgraphClient.recordActivity({
        action: "Guardrail Override",
        change_id: overrideTarget.rule_id,
        actor: "human",
        approved: true,
        ai_suggestion: `Flagged ${overrideTarget.file_path}:${overrideTarget.line}`,
        human_override: overrideReason.trim(),
        details: overrideTarget,
      });
      setNotice(`Logged human override for ${overrideTarget.rule_id} (${overrideTarget.file_path}).`);
      setOverrideTarget(null);
      setOverrideReason("");
    } catch {
      setOverrideError(
        "Could not save override to the audit log. Check your backend connection and try again."
      );
    }
  };

  return (
    <div className="space-y-4">
      <div className="dg-card flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-on-surface">
            Guardrails — Styleguide, Accessibility &amp; Inclusiveness
          </h2>
          <p className="text-xs text-on-surface-muted mt-0.5">
            Enforce PR gates across {audit?.topics_scanned ?? 533} DITA topics. Gate:{" "}
            <strong className="font-mono uppercase">{audit?.pr_gate_status || "passed"}</strong>
          </p>
        </div>
        <button
          type="button"
          data-testid="open-guardrail-drawer"
          onClick={() => setDrawerOpen(true)}
          className="dg-btn-primary"
        >
          + Upload Ruleset
        </button>
      </div>

      {loadError && (
        <div role="alert" className="px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs">
          {loadError}
        </div>
      )}

      {notice && (
        <div role="status" className="px-3 py-2 rounded border border-status-active/40 bg-status-active-bg text-on-status-active-bg text-xs">
          {notice}
        </div>
      )}

      {/* 3 Policy Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        {POLICY_CARDS.map((card) => {
          const matchingRules = rules.filter((r) => card.categories.includes(r.category));
          const mode = policyModes[card.id] || "warn";
          return (
            <div key={card.id} className="dg-card space-y-3">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="text-sm font-semibold text-on-surface">{card.title}</div>
                  <div className="text-[11px] text-on-surface-subtle font-mono">
                    {matchingRules.length} rules · default for new rules: {mode}
                  </div>
                </div>
                <div className="inline-flex rounded border border-outline bg-surface-container p-0.5 text-[11px]">
                  {["warn", "block"].map((m) => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => handleTogglePolicyMode(card.id, m)}
                      className={`px-2 py-0.5 rounded-sm capitalize ${
                        mode === m ? "bg-primary text-white" : "text-on-surface-muted"
                      }`}
                    >
                      {m}
                    </button>
                  ))}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setDrawerOpen(true)}
                className="dg-btn w-full text-xs"
              >
                Edit Rules
              </button>
            </div>
          );
        })}
      </div>

      {/* Violations Table */}
      <div className="dg-card space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-on-surface">
            Guardrail Violations ({findings.length})
          </h3>
          <div className="flex gap-2 text-xs">
            <select
              aria-label="Filter by severity"
              value={severityFilter}
              onChange={(e) => setSeverityFilter(e.target.value)}
              className="dg-select"
            >
              <option value="all">All Severities</option>
              <option value="block">Block</option>
              <option value="warn">Warn</option>
            </select>
            <select
              aria-label="Filter by category"
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              className="dg-select"
            >
              <option value="all">All Categories</option>
              {availableCategories.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>
          </div>
        </div>

        {findings.length === 0 ? (
          <p className="text-xs text-on-surface-muted">No guardrail violations match the current filters.</p>
        ) : (
          <table className="dg-table">
            <thead>
              <tr>
                <th>Rule</th>
                <th>Severity</th>
                <th>File</th>
                <th>Match</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {findings.map((f, idx) => (
                <React.Fragment key={`${f.rule_id}-${f.file_path}-${idx}`}>
                  <tr
                    onClick={() => setExpandedIdx(expandedIdx === idx ? null : idx)}
                    className="cursor-pointer hover:bg-surface-container-high"
                  >
                    <td className="font-mono">{f.rule_id}</td>
                    <td>
                      <span
                        className={`dg-badge ${
                          f.severity === "block"
                            ? "bg-status-deprecated-bg text-on-status-deprecated-bg"
                            : "bg-status-review-bg text-on-status-review-bg"
                        }`}
                      >
                        {f.severity}
                      </span>
                    </td>
                    <td className="font-mono text-primary">
                      {f.file_path}:{f.line}
                    </td>
                    <td className="font-mono">{f.match}</td>
                    <td className="flex gap-1.5" onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        onClick={() =>
                          stageFixInChanges(
                            `change_id: CHG-FIX-${f.rule_id.toUpperCase()}\ntype: terminology_change\nold_term: "${f.match}"\nnew_term: "${f.replacement || ""}"\n`
                          )
                        }
                        className="dg-btn px-2 py-0.5 text-[11px]"
                      >
                        Stage Fix
                      </button>
                      <button
                        type="button"
                        onClick={() => setOverrideTarget(f)}
                        className="dg-btn px-2 py-0.5 text-[11px]"
                      >
                        Override
                      </button>
                    </td>
                  </tr>
                  {expandedIdx === idx && (
                    <tr>
                      <td colSpan={5} className="bg-surface-container p-3 font-mono text-[11px] space-y-1">
                        <div className="bg-red-500/15 text-red-400 px-2 py-1 rounded-sm">
                          - {f.match}
                        </div>
                        <div className="bg-emerald-500/15 text-emerald-400 px-2 py-1 rounded-sm">
                          + {f.replacement || "(remove placeholder)"}
                        </div>
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* Human Override Justification Modal */}
      {overrideTarget && (
        <div role="dialog" aria-modal="true" className="fixed inset-0 z-50 bg-slate-950/60 flex items-center justify-center p-4">
          <form onSubmit={handleSubmitOverride} className="w-full max-w-md dg-card space-y-3">
            <h3 className="text-sm font-semibold text-on-surface">Human Override Justification</h3>
            <p className="text-xs text-on-surface-muted font-mono">
              {overrideTarget.rule_id} · {overrideTarget.file_path}:{overrideTarget.line}
            </p>
            {overrideError && (
              <div role="alert" className="px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs">
                {overrideError}
              </div>
            )}
            <textarea
              required
              rows={3}
              value={overrideReason}
              onChange={(e) => setOverrideReason(e.target.value)}
              placeholder="Explain why this guardrail violation is intentionally waived..."
              className="dg-input"
            />
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setOverrideTarget(null)} className="dg-btn">
                Cancel
              </button>
              <button type="submit" className="dg-btn-primary">
                Confirm Override
              </button>
            </div>
          </form>
        </div>
      )}

      <UpdateGuardrailDrawer
        open={drawerOpen}
        initialRules={rules}
        defaultSeverity={policyModes.styleguide || "warn"}
        provider={provider}
        onClose={() => setDrawerOpen(false)}
        onSaved={(res) => {
          setRules(res?.rules || []);
          setAudit(res?.audit || null);
          if (res?.audit) setGuardrailAudit(res.audit);
          setNotice(
            `Policy Updated: audited ${res?.audit?.topics_scanned ?? 0} topics — PR gate ${(res?.pr_gate_status || "passed").toUpperCase()}.`
          );
        }}
      />
    </div>
  );
}
