import React, { useEffect, useState } from "react";
import { docgraphClient } from "../api/docgraphClient.ts";
import {
  mergeGuardrailRules,
  parseGuardrailFile,
  parseGuardrailYaml,
  serializeRulesToYaml,
  validateGuardrailRule,
} from "../utils/guardrailParser.js";

export default function UpdateGuardrailDrawer({
  open,
  initialRules = [],
  defaultSeverity = "warn",
  provider = "ollama",
  onClose,
  onSaved,
}) {
  const [draftRules, setDraftRules] = useState([]);
  const [editorTab, setEditorTab] = useState("visual");
  const [rawYaml, setRawYaml] = useState("");
  const [pendingApproval, setPendingApproval] = useState(false);
  const [extracting, setExtracting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const isOfflineRuleBased =
    provider === "rule-based-offline" ||
    provider === "rule-based" ||
    provider === "rule_based";

  useEffect(() => {
    if (open) {
      const cloned = (initialRules || []).map((r) => ({ ...r }));
      setDraftRules(cloned);
      setRawYaml(serializeRulesToYaml(cloned));
      setEditorTab("visual");
      setPendingApproval(false);
      setError("");
      setNotice("");
    }
  }, [open, initialRules]);

  if (!open) return null;

  const handleRulesetUpload = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setError("");
    setNotice("");
    try {
      const text = await file.text();
      const parsed = parseGuardrailFile(file.name, text);
      const merged = mergeGuardrailRules(draftRules, parsed);
      setDraftRules(merged);
      setRawYaml(serializeRulesToYaml(merged));
      setNotice(`Merged ${parsed.length} rule(s) from ${file.name}. Review and click Save & Re-Audit.`);
    } catch (err) {
      setError(err.message || "Failed to parse ruleset file.");
    }
  };

  const handleStyleguideUpload = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || isOfflineRuleBased) return;
    setError("");
    setNotice("");
    setExtracting(true);
    try {
      const res = await docgraphClient.extractRulesFromDoc(file);
      const extracted = (res?.rules || []).map((r, idx) => validateGuardrailRule(r, idx));
      const merged = mergeGuardrailRules(draftRules, extracted);
      setDraftRules(merged);
      setRawYaml(serializeRulesToYaml(merged));
      setPendingApproval(true);
      setNotice(
        `Extracted ${extracted.length} rule(s) from ${file.name}. Review in Visual List or Raw YAML and click Save & Re-Audit to approve.`
      );
    } catch (err) {
      setError(err.message || "Failed to extract rules from styleguide.");
    } finally {
      setExtracting(false);
    }
  };

  const handleSwitchTab = (nextTab) => {
    setError("");
    if (nextTab === "yaml" && editorTab === "visual") {
      setRawYaml(serializeRulesToYaml(draftRules));
      setEditorTab("yaml");
      return;
    }
    if (nextTab === "visual" && editorTab === "yaml") {
      try {
        const parsed = parseGuardrailYaml(rawYaml);
        setDraftRules(parsed);
        setEditorTab("visual");
      } catch (err) {
        setError(err.message || "Invalid YAML syntax.");
      }
      return;
    }
    setEditorTab(nextTab);
  };

  const handleUpdateRuleField = (index, field, value) => {
    const next = draftRules.map((r, i) => (i === index ? { ...r, [field]: value } : r));
    setDraftRules(next);
    setRawYaml(serializeRulesToYaml(next));
  };

  const handleRemoveRule = (index) => {
    const next = draftRules.filter((_, i) => i !== index);
    setDraftRules(next);
    setRawYaml(serializeRulesToYaml(next));
  };

  const handleAddRule = () => {
    const next = [
      ...draftRules,
      {
        id: `custom-rule-${draftRules.length + 1}`,
        category: "terminology",
        pattern: "legacy-term",
        replacement: "preferred-term",
        severity: defaultSeverity || "warn",
      },
    ];
    setDraftRules(next);
    setRawYaml(serializeRulesToYaml(next));
  };

  const handleSaveAndReAudit = async () => {
    setError("");
    setNotice("");
    let rulesToSave = draftRules;
    try {
      if (editorTab === "yaml") {
        rulesToSave = parseGuardrailYaml(rawYaml);
        setDraftRules(rulesToSave);
      } else {
        rulesToSave = draftRules.map((r, idx) => validateGuardrailRule(r, idx));
      }
    } catch (err) {
      setError(err.message || "Validation failed.");
      return;
    }

    setSaving(true);
    try {
      const res = await docgraphClient.saveAndReAuditGuardrails(rulesToSave, "human");
      setPendingApproval(false);
      if (onSaved) onSaved(res);
      if (onClose) onClose();
    } catch (err) {
      setError(err.message || "Failed to save and re-audit guardrails.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Update Guardrail Ruleset"
      data-testid="guardrail-drawer"
      className="fixed inset-0 z-50 bg-slate-950/60 flex justify-end"
    >
      <div className="w-full max-w-2xl bg-surface border-l border-outline h-full flex flex-col shadow-2xl">
        <div className="px-5 py-4 border-b border-outline flex items-center justify-between bg-surface-container">
          <div>
            <h3 className="text-sm font-semibold text-on-surface">
              Update Guardrail Ruleset
            </h3>
            <p className="text-xs text-on-surface-muted mt-0.5">
              Upload structured .yaml/.json rulesets or extract rules from .pdf/.md styleguides.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close guardrail drawer"
            className="dg-btn px-2.5 py-1 text-xs"
          >
            Close
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {error && (
            <div
              role="alert"
              className="px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs"
            >
              {error}
            </div>
          )}

          {notice && (
            <div
              role="status"
              className="px-3 py-2 rounded border border-primary/40 bg-primary-container/30 text-on-surface text-xs"
            >
              {notice}
            </div>
          )}

          {pendingApproval && (
            <div className="px-3 py-2 rounded border border-amber-500/40 bg-amber-500/10 text-xs text-on-surface">
              Review these extracted rules before saving. Edit any severity or pattern, then select <strong>Save &amp; Re-Audit</strong> to apply.
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <label className="block p-3 rounded border border-outline bg-surface-container cursor-pointer hover:border-primary/60">
              <div className="text-xs font-semibold text-on-surface">
                Upload .yaml / .json Ruleset
              </div>
              <div className="text-[11px] text-on-surface-muted mt-0.5">
                Validates schema (id, category, pattern, replacement, severity) client-side.
              </div>
              <input
                type="file"
                accept=".yaml,.yml,.json"
                data-testid="guardrail-ruleset-upload"
                onChange={handleRulesetUpload}
                className="mt-2 block w-full text-xs text-on-surface-muted"
              />
            </label>

            <div
              className={`p-3 rounded border border-outline bg-surface-container ${
                isOfflineRuleBased ? "opacity-75" : ""
              }`}
            >
              <div className="text-xs font-semibold text-on-surface">
                Upload .pdf / .md Styleguide
              </div>
              {isOfflineRuleBased ? (
                <div
                  data-testid="offline-styleguide-notice"
                  className="text-[11px] text-amber-400 mt-1"
                >
                  Styleguide extraction requires a connected AI model. Switch from Rule-based Offline in Settings to enable .pdf/.md uploads.
                </div>
              ) : (
                <div className="text-[11px] text-on-surface-muted mt-0.5">
                  Routes through LLM extractor ({provider}) for human review.
                </div>
              )}
              <input
                type="file"
                accept=".pdf,.md"
                disabled={isOfflineRuleBased || extracting}
                data-testid="guardrail-styleguide-upload"
                onChange={handleStyleguideUpload}
                className="mt-2 block w-full text-xs text-on-surface-muted disabled:cursor-not-allowed"
              />
            </div>
          </div>

          <div className="flex items-center justify-between border-b border-outline pb-2">
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => handleSwitchTab("visual")}
                className={`px-3 py-1.5 rounded text-xs font-medium ${
                  editorTab === "visual"
                    ? "bg-primary text-white"
                    : "bg-surface-container text-on-surface-muted"
                }`}
              >
                Visual List ({draftRules.length})
              </button>
              <button
                type="button"
                onClick={() => handleSwitchTab("yaml")}
                className={`px-3 py-1.5 rounded text-xs font-medium ${
                  editorTab === "yaml"
                    ? "bg-primary text-white"
                    : "bg-surface-container text-on-surface-muted"
                }`}
              >
                Raw YAML
              </button>
            </div>
            {editorTab === "visual" && (
              <button
                type="button"
                onClick={handleAddRule}
                className="dg-btn text-xs px-2.5 py-1"
              >
                + Add Rule
              </button>
            )}
          </div>

          {editorTab === "visual" ? (
            <div className="space-y-2.5">
              {draftRules.map((rule, idx) => (
                <div
                  key={`${rule.id}-${idx}`}
                  className="p-3 rounded border border-outline bg-surface-container space-y-2"
                >
                  <div className="grid grid-cols-3 gap-2">
                    <input
                      type="text"
                      aria-label={`Rule ${idx + 1} id`}
                      value={rule.id}
                      onChange={(e) => handleUpdateRuleField(idx, "id", e.target.value)}
                      placeholder="id"
                      className="dg-input font-mono text-xs"
                    />
                    <input
                      type="text"
                      aria-label={`Rule ${idx + 1} category`}
                      value={rule.category}
                      onChange={(e) => handleUpdateRuleField(idx, "category", e.target.value)}
                      placeholder="category"
                      className="dg-input font-mono text-xs"
                    />
                    <select
                      aria-label={`Rule ${idx + 1} severity`}
                      value={rule.severity}
                      onChange={(e) => handleUpdateRuleField(idx, "severity", e.target.value)}
                      className="dg-input font-mono text-xs"
                    >
                      <option value="block">block</option>
                      <option value="warn">warn</option>
                      <option value="off">off</option>
                    </select>
                  </div>
                  <div className="grid grid-cols-5 gap-2 items-center">
                    <input
                      type="text"
                      aria-label={`Rule ${idx + 1} pattern`}
                      value={rule.pattern}
                      onChange={(e) => handleUpdateRuleField(idx, "pattern", e.target.value)}
                      placeholder="regex pattern"
                      className="col-span-2 dg-input font-mono text-xs"
                    />
                    <input
                      type="text"
                      aria-label={`Rule ${idx + 1} replacement`}
                      value={rule.replacement ?? ""}
                      onChange={(e) => handleUpdateRuleField(idx, "replacement", e.target.value)}
                      placeholder="replacement"
                      className="col-span-2 dg-input font-mono text-xs"
                    />
                    <button
                      type="button"
                      onClick={() => handleRemoveRule(idx)}
                      className="dg-btn text-xs px-2 py-1 text-red-400"
                    >
                      Remove
                    </button>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <textarea
              aria-label="Raw YAML Ruleset"
              value={rawYaml}
              onChange={(e) => setRawYaml(e.target.value)}
              rows={16}
              className="w-full dg-input font-mono text-xs"
            />
          )}
        </div>

        <div className="px-5 py-3 border-t border-outline bg-surface-container flex items-center justify-end gap-2">
          <button type="button" onClick={onClose} className="dg-btn">
            Cancel
          </button>
          <button
            type="button"
            disabled={saving || extracting}
            onClick={handleSaveAndReAudit}
            className="dg-btn-primary"
          >
            {saving ? "Auditing..." : "Save & Re-Audit"}
          </button>
        </div>
      </div>
    </div>
  );
}
