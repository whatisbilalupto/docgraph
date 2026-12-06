import React, { useEffect, useMemo, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";

const DEFAULT_CHANGE_YAML = `change_id: CHG-DEPRECATE-V2
type: deprecate
product: NimbusX
version: "2.0"
replacement_version: "3.0"
replacement_topic: install-guide/install-overview.dita
eol_date: "2026-12-31"
action_mode: mode_b
description: Deprecate NimbusX 2.0 installation and command topics in favor of 3.0.`;

const BUCKETS = [
  { key: "auto-fixable", label: "Auto-fixable", color: "#22c55e" },
  { key: "needs-review", label: "Needs Review", color: "#eab308" },
  { key: "keep-as-is", label: "Keep As-Is", color: "#94a3b8" },
  { key: "needs-screenshot", label: "Needs Screenshot", color: "#3b82f6" },
];

const DEFAULT_RBAC_USERS = [
  { user: "alice", role: "writer", label: "alice (writer)" },
  { user: "bob", role: "lead", label: "bob (lead)" },
  { user: "carol", role: "admin", label: "carol (admin)" },
];

function extractYamlField(yamlText, key) {
  const re = new RegExp(`^\\s*${key}\\s*:\\s*["']?([^"'\\r\\n#]+)["']?`, "m");
  const m = String(yamlText || "").match(re);
  return m ? m[1].trim() : "";
}

function WorkflowBadge({ status }) {
  const norm = String(status || "draft").toLowerCase();
  const cls =
    norm === "approved" || norm === "applied" || norm === "merged"
      ? "badge-green"
      : norm === "rejected"
      ? "badge-red"
      : norm === "pending-review"
      ? "badge-yellow"
      : "badge-grey";
  return <span className={`badge ${cls}`}>{norm}</span>;
}

function ClassificationBadge({ value }) {
  const cls =
    value === "auto-fixable"
      ? "badge-green"
      : value === "needs-review"
      ? "badge-yellow"
      : value === "needs-screenshot"
      ? "badge-blue"
      : "badge-grey";
  return <span className={`badge ${cls}`}>{value}</span>;
}

function SvgDonutChart({ summary = {} }) {
  const counts = BUCKETS.map((b) => ({
    ...b,
    value: Number(summary[b.key] || 0),
  }));
  const total = counts.reduce((acc, c) => acc + c.value, 0);
  const radius = 56;
  const circumference = 2 * Math.PI * radius;

  let cumulative = 0;
  const segments = counts.map((c) => {
    const fraction = total > 0 ? c.value / total : 0;
    const dash = fraction * circumference;
    const offset = -cumulative * circumference;
    cumulative += fraction;
    return { ...c, dash, offset };
  });

  return (
    <div style={{ display: "flex", alignItems: "center", gap: 20 }}>
      <svg width="150" height="150" viewBox="0 0 150 150" aria-label="Impact classification breakdown">
        <circle cx="75" cy="75" r={radius} fill="none" stroke="#e2e8f0" strokeWidth="22" />
        {total > 0 &&
          segments.map(
            (seg) =>
              seg.value > 0 && (
                <circle
                  key={seg.key}
                  cx="75"
                  cy="75"
                  r={radius}
                  fill="none"
                  stroke={seg.color}
                  strokeWidth="22"
                  strokeDasharray={`${seg.dash} ${circumference}`}
                  strokeDashoffset={seg.offset}
                  transform="rotate(-90 75 75)"
                />
              )
          )}
        <text x="75" y="72" textAnchor="middle" fontSize="20" fontWeight="700" fill="#0f172a">
          {total}
        </text>
        <text x="75" y="90" textAnchor="middle" fontSize="11" fill="#475569">
          Impacted
        </text>
      </svg>

      <div style={{ display: "flex", flexDirection: "column", gap: 6, fontSize: 13 }}>
        {counts.map((c) => (
          <div key={c.key} style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <span
              style={{
                width: 11,
                height: 11,
                borderRadius: 3,
                background: c.color,
                display: "inline-block",
              }}
            />
            <span style={{ minWidth: 130 }}>{c.label}</span>
            <strong>{c.value}</strong>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function ChangesPage({ onOpenTopic }) {
  const [presets, setPresets] = useState([]);
  const [yamlText, setYamlText] = useState(DEFAULT_CHANGE_YAML);
  const [impact, setImpact] = useState(null);
  const [applyResult, setApplyResult] = useState(null);
  const [selectedKeys, setSelectedKeys] = useState(new Set());
  const [rejectedKeys, setRejectedKeys] = useState(new Set());
  const [loading, setLoading] = useState(false);
  const [aiPrompt, setAiPrompt] = useState("");
  const [aiLoading, setAiLoading] = useState(false);
  const [aiProposal, setAiProposal] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [rbacUsers, setRbacUsers] = useState(DEFAULT_RBAC_USERS);
  const [selectedUser, setSelectedUser] = useState("alice");
  const [proposer, setProposer] = useState("alice");
  const [approvalInfo, setApprovalInfo] = useState(null);

  const currentUserObj = useMemo(
    () => rbacUsers.find((u) => u.user === selectedUser) || { user: selectedUser, role: "writer" },
    [rbacUsers, selectedUser]
  );

  const currentChangeId = useMemo(
    () => impact?.change_id || extractYamlField(yamlText, "change_id") || "CHG-DRAFT",
    [impact, yamlText]
  );
  const currentActionType = useMemo(
    () => impact?.change_type || extractYamlField(yamlText, "type") || "edit",
    [impact, yamlText]
  );
  const currentFileCount = useMemo(
    () => Number(impact?.total_impacted ?? 0),
    [impact]
  );

  const loadApprovals = async (cid) => {
    try {
      const res = await apiGet("/approvals", cid ? { change_id: cid } : {});
      if (cid) {
        setApprovalInfo(res);
      }
      if (res.rbac_users && typeof res.rbac_users === "object") {
        const list = Object.entries(res.rbac_users).map(([user, role]) => ({
          user,
          role,
          label: `${user} (${role})`,
        }));
        if (list.length > 0) setRbacUsers(list);
      }
    } catch {
      // ignore initial load errors
    }
  };

  useEffect(() => {
    apiGet("/changes/presets")
      .then((res) => setPresets(res.presets || []))
      .catch(() => {});
    loadApprovals("");
  }, []);

  useEffect(() => {
    if (currentChangeId) {
      loadApprovals(currentChangeId);
    }
  }, [currentChangeId]);

  const roleInsufficientWarning = useMemo(() => {
    const role = currentUserObj.role;
    if (role === "writer" && proposer && currentUserObj.user === proposer && currentFileCount > 0) {
      return "Writers cannot approve their own changes.";
    }
    if (currentFileCount > 50 && role !== "admin") {
      return role === "writer"
        ? "Need Lead + Admin approval for >50 files."
        : "Lead can record first approval; Admin approval also required for >50 files.";
    }
    if (currentFileCount >= 20 && role === "writer") {
      return "Lead approval required for 20-50 files.";
    }
    if (["split", "merge", "deprecate"].includes(currentActionType) && role === "writer") {
      return `Lead approval required for ${currentActionType}.`;
    }
    return "";
  }, [currentUserObj, proposer, currentFileCount, currentActionType]);

  const impactedTopics = useMemo(() => impact?.impacted_topics || [], [impact]);

  const handleAnalyze = async () => {
    setLoading(true);
    setError("");
    setNotice("");
    setApplyResult(null);
    setSelectedKeys(new Set());
    setRejectedKeys(new Set());
    try {
      const data = await apiPostJson("/impact", { yaml: yamlText });
      setImpact(data);
      await loadApprovals(data.change_id);
    } catch (err) {
      setError(err.message || "Impact analysis failed");
    } finally {
      setLoading(false);
    }
  };

  const handlePreviewPR = async () => {
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const data = await apiPostJson("/apply", {
        yaml: yamlText,
        dry_run: true,
        approval: true,
      });
      setApplyResult(data);
      setNotice("Dry-run PR preview generated (no files modified).");
    } catch (err) {
      setError(err.message || "Preview PR failed");
    } finally {
      setLoading(false);
    }
  };

  const handleRbacApprove = async () => {
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const data = await apiPostJson("/approve", {
        change_id: currentChangeId,
        approver: currentUserObj.user,
        role: currentUserObj.role,
        proposer,
        action_type: currentActionType,
        file_count: currentFileCount,
      });
      setApprovalInfo(data);
      setNotice(`Approved ${data.change_id} by ${data.approver} (${data.role}). Chain: ${data.chain}`);
    } catch (err) {
      if (err.data && (err.data.chain || err.data.approvals)) {
        setApprovalInfo(err.data);
      }
      setError(err.message || "Approval blocked by RBAC policy");
    } finally {
      setLoading(false);
    }
  };

  const handleRbacReject = async () => {
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const data = await apiPostJson("/reject", {
        change_id: currentChangeId,
        approver: currentUserObj.user,
        role: currentUserObj.role,
        proposer,
        action_type: currentActionType,
        file_count: currentFileCount,
        reason: `Rejected in Dashboard by ${currentUserObj.user} (${currentUserObj.role})`,
      });
      setApprovalInfo(data);
      setNotice(`Rejected ${data.change_id}. Status set to ${data.status}.`);
    } catch (err) {
      setError(err.message || "Rejection failed");
    } finally {
      setLoading(false);
    }
  };

  const handleApproveApply = async () => {
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const overrideText =
        rejectedKeys.size > 0
          ? `Human excluded ${rejectedKeys.size} topic(s): ${Array.from(rejectedKeys).slice(0, 5).join(", ")}`
          : "";
      const data = await apiPostJson("/apply", {
        yaml: yamlText,
        dry_run: false,
        approval: true,
        actor: currentUserObj.user,
        role: currentUserObj.role,
        human_override: overrideText,
      });
      setApplyResult(data);
      await loadApprovals(data.change_id || currentChangeId);
      setNotice(`Applied change ${data.change_id}. Created ${data.prs?.length || 0} PR branch(es).`);
    } catch (err) {
      setError(err.message || "Apply failed");
    } finally {
      setLoading(false);
    }
  };

  const handleRejectSelected = async () => {
    if (selectedKeys.size === 0) return;
    const keysArr = Array.from(selectedKeys);
    const nextRejected = new Set(rejectedKeys);
    keysArr.forEach((k) => nextRejected.add(k));
    setRejectedKeys(nextRejected);
    setSelectedKeys(new Set());

    try {
      await apiPostJson("/activity", {
        action: "reject_topics",
        change_id: impact?.change_id || "",
        actor: "human",
        approved: false,
        ai_suggestion: `Modify ${keysArr.length} impacted topic(s)`,
        human_override: `Rejected ${keysArr.length} topic(s): ${keysArr.slice(0, 5).join(", ")}`,
        details: { rejected_keys: keysArr },
      });
      setNotice(`Recorded human override: rejected ${keysArr.length} topic(s) in activity log.`);
    } catch (err) {
      setError(err.message || "Failed to log rejection");
    }
  };

  const handleAiPropose = async (e) => {
    if (e) e.preventDefault();
    if (!aiPrompt.trim()) return;
    setAiLoading(true);
    setError("");
    setNotice("");
    setAiProposal(null);
    try {
      const proposal = await apiPostJson("/agent/propose", { prompt: aiPrompt });
      setAiProposal(proposal);
      if (proposal.status === "proposed" && proposal.change_yaml_draft) {
        setYamlText(proposal.change_yaml_draft);
        setNotice(
          `AI proposed change draft (${proposal.mode}${proposal.fallback_used ? " fallback" : ""}). Review & click Analyze Impact.`
        );
      } else if (proposal.status === "blocked_hallucination") {
        setError(proposal.error || "Proposal blocked due to unverified topic.");
      } else if (proposal.status === "needs_clarification") {
        setNotice("AI needs clarification before generating change.yaml.");
      }
    } catch (err) {
      setError(err.message || "AI proposal failed");
    } finally {
      setAiLoading(false);
    }
  };

  const toggleSelect = (key) => {
    const next = new Set(selectedKeys);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    setSelectedKeys(next);
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* Compact AI Assistant Input */}
      <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h2 style={{ margin: 0, fontSize: 15 }}>AI Change Assistant (Proposes change.yaml only)</h2>
          {aiProposal && (
            <span className="badge badge-grey">
              mode: {aiProposal.mode}
              {aiProposal.fallback_used ? " (fallback)" : ""} • conf: {Number(aiProposal.confidence ?? 1).toFixed(2)}
            </span>
          )}
        </div>
        <form onSubmit={handleAiPropose} style={{ display: "flex", gap: 8 }}>
          <input
            type="text"
            className="input"
            style={{ flex: 1 }}
            placeholder="Describe change in plain English, e.g. 'Deprecate NimbusX v2, move to v3, EOL Dec 31'"
            value={aiPrompt}
            onChange={(e) => setAiPrompt(e.target.value)}
          />
          <button type="submit" className="btn btn-primary" disabled={aiLoading || !aiPrompt.trim()}>
            {aiLoading ? "Drafting..." : "Draft change.yaml"}
          </button>
        </form>
        {aiProposal?.questions?.length > 0 && (
          <div className="alert alert-warning" style={{ margin: 0 }}>
            <strong>Clarifying questions:</strong>
            <ul style={{ margin: "6px 0 0 18px", padding: 0 }}>
              {aiProposal.questions.map((q, idx) => (
                <li key={idx}>{q}</li>
              ))}
            </ul>
          </div>
        )}
        {aiProposal?.warnings?.length > 0 && (
          <div className="alert alert-warning" style={{ margin: 0 }}>
            <strong>Warnings:</strong>
            <ul style={{ margin: "6px 0 0 18px", padding: 0 }}>
              {aiProposal.warnings.map((w, idx) => (
                <li key={idx}>{w}</li>
              ))}
            </ul>
          </div>
        )}
      </div>

      <div className="grid-2">
        {/* Left: Change YAML Input */}
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h2 style={{ margin: 0, fontSize: 16 }}>Change Intent (change.yaml)</h2>
            {presets.length > 0 && (
              <select
                className="select"
                defaultValue=""
                onChange={(e) => {
                  const found = presets.find((p) => p.change_id === e.target.value);
                  if (found) setYamlText(found.yaml);
                }}
              >
                <option value="" disabled>
                  Load Preset...
                </option>
                {presets.map((p) => (
                  <option key={p.change_id} value={p.change_id}>
                    {p.change_id} ({p.type})
                  </option>
                ))}
              </select>
            )}
          </div>
          <textarea
            className="textarea"
            rows={9}
            value={yamlText}
            onChange={(e) => setYamlText(e.target.value)}
          />
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
            <label style={{ fontSize: 12, fontWeight: 600 }} htmlFor="rbac-user-select">
              Reviewer:
            </label>
            <select
              id="rbac-user-select"
              className="select"
              value={selectedUser}
              onChange={(e) => setSelectedUser(e.target.value)}
            >
              {rbacUsers.map((u) => (
                <option key={u.user} value={u.user}>
                  {u.label}
                </option>
              ))}
            </select>
            <label style={{ fontSize: 12, fontWeight: 600 }} htmlFor="rbac-proposer-select">
              Proposer:
            </label>
            <select
              id="rbac-proposer-select"
              className="select"
              value={proposer}
              onChange={(e) => setProposer(e.target.value)}
            >
              {rbacUsers.map((u) => (
                <option key={u.user} value={u.user}>
                  {u.user}
                </option>
              ))}
            </select>
          </div>
          {roleInsufficientWarning && (
            <div className="alert alert-info" style={{ margin: 0 }}>
              RBAC policy note ({currentUserObj.user} / {currentUserObj.role}): {roleInsufficientWarning}
            </div>
          )}
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            <button type="button" className="btn btn-primary" disabled={loading} onClick={handleAnalyze}>
              {loading ? "Analyzing..." : "Analyze Impact"}
            </button>
            <button type="button" className="btn" disabled={loading} onClick={handlePreviewPR}>
              Preview PR
            </button>
            <button type="button" className="btn btn-success" disabled={loading} onClick={handleRbacApprove}>
              Approve
            </button>
            <button type="button" className="btn btn-danger" disabled={loading} onClick={handleRbacReject}>
              Reject
            </button>
            <button
              type="button"
              className="btn"
              disabled={loading || approvalInfo?.status !== "approved"}
              onClick={handleApproveApply}
              title={approvalInfo?.status !== "approved" ? "Requires approved workflow status first" : "Apply approved change"}
            >
              Apply Change
            </button>
            <button
              type="button"
              className="btn btn-danger"
              disabled={loading || selectedKeys.size === 0}
              onClick={handleRejectSelected}
            >
              Reject Selected ({selectedKeys.size})
            </button>
          </div>
        </div>

        {/* Right: Impact Summary + SVG Donut */}
        <div className="card" style={{ display: "flex", flexDirection: "column", justifyContent: "center" }}>
          <h2 style={{ marginTop: 0, marginBottom: 12, fontSize: 16 }}>Impact Classification Breakdown</h2>
          {impact ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <SvgDonutChart summary={impact.summary} />
              <div style={{ fontSize: 13 }} className="muted">
                Change <strong>{impact.change_id}</strong> ({impact.change_type}) •{" "}
                {impact.product} {impact.version} •{" "}
                <strong>{impact.total_impacted}</strong> impacted topics
                {rejectedKeys.size > 0 && (
                  <span> • <strong style={{ color: "#dc2626" }}>{rejectedKeys.size} rejected by human</strong></span>
                )}
              </div>
            </div>
          ) : (
            <p className="muted" style={{ fontSize: 13 }}>
              Paste or select a <code>change.yaml</code> and click <strong>Analyze Impact</strong> to inspect
              blast radius, classification breakdown, and PR batches.
            </p>
          )}
        </div>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {notice && <div className="alert alert-success">{notice}</div>}

      {/* RBAC Approval Chain Panel */}
      <div className="card" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
          <h3 style={{ margin: 0, fontSize: 15 }}>
            Approval Chain — <span className="mono">{currentChangeId}</span>
          </h3>
          <WorkflowBadge status={approvalInfo?.status || "draft"} />
        </div>
        <div style={{ fontSize: 13 }}>
          <strong>Chain:</strong>{" "}
          {approvalInfo?.chain ? (
            <span>{approvalInfo.chain}</span>
          ) : (
            <span className="muted">
              {proposer ? `${proposer} proposed` : "Draft"} (awaiting review)
            </span>
          )}
        </div>
        {(approvalInfo?.approvals || []).length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Reviewer</th>
                  <th>Role</th>
                  <th>Decision</th>
                  <th>Reason</th>
                  <th>Timestamp</th>
                </tr>
              </thead>
              <tbody>
                {approvalInfo.approvals.map((rec, idx) => (
                  <tr key={rec.id || idx}>
                    <td>{rec.approver}</td>
                    <td>{rec.role}</td>
                    <td>
                      <span className={`badge ${rec.decision === "approved" ? "badge-green" : "badge-red"}`}>
                        {rec.decision}
                      </span>
                    </td>
                    <td>{rec.reason || "—"}</td>
                    <td className="mono muted">{rec.timestamp}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* PR Preview / Apply Output */}
      {applyResult && (
        <div className="card">
          <h3 style={{ marginTop: 0, fontSize: 15 }}>
            {applyResult.dry_run ? "Dry-Run PR Preview" : "Applied PR Batches"} ({applyResult.prs?.length || 0})
          </h3>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 12, marginBottom: 12, fontSize: 13 }}>
            <span>Deprecated: <strong>{applyResult.counts?.deprecated ?? 0}</strong></span>
            <span>Xrefs Fixed: <strong>{applyResult.counts?.xrefs_fixed ?? 0}</strong></span>
            <span>Conrefs Flagged: <strong>{applyResult.counts?.conrefs_flagged ?? 0}</strong></span>
            <span>Maps Cleaned: <strong>{applyResult.counts?.maps_cleaned ?? 0}</strong></span>
            <span>Files Changed: <strong>{applyResult.counts?.total_files_changed ?? 0}</strong></span>
          </div>
          {(applyResult.prs || []).map((pr) => (
            <div
              key={pr.branch_name}
              style={{
                border: "1px solid #e2e8f0",
                borderRadius: 8,
                padding: 10,
                marginBottom: 8,
                background: "#f8fafc",
              }}
            >
              <div style={{ fontWeight: 600, fontSize: 13 }}>
                Part {pr.part}/{pr.total_parts}: {pr.title}
              </div>
              <div className="mono muted" style={{ marginTop: 4 }}>
                Branch: {pr.branch_name} • Files: {pr.files?.length || 0}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Impacted Topics Table */}
      {impact && (
        <div className="card">
          <h3 style={{ marginTop: 0, fontSize: 15 }}>
            Impacted Topics ({impactedTopics.length})
          </h3>
          <div className="table-wrap" style={{ maxHeight: 420, overflowY: "auto" }}>
            <table>
              <thead>
                <tr>
                  <th>Select</th>
                  <th>File Path</th>
                  <th>Title</th>
                  <th>Classification</th>
                  <th>Hop</th>
                  <th>Reason</th>
                  <th>State</th>
                </tr>
              </thead>
              <tbody>
                {impactedTopics.map((t) => {
                  const isRejected = rejectedKeys.has(t.node_key);
                  return (
                    <tr key={t.node_key} style={{ opacity: isRejected ? 0.55 : 1 }}>
                      <td>
                        <input
                          type="checkbox"
                          checked={selectedKeys.has(t.node_key)}
                          onChange={() => toggleSelect(t.node_key)}
                        />
                      </td>
                      <td className="mono">
                        <button
                          type="button"
                          onClick={() => onOpenTopic && onOpenTopic(t.file_path)}
                          style={{
                            background: "none",
                            border: "none",
                            color: "#2563eb",
                            cursor: "pointer",
                            padding: 0,
                            font: "inherit",
                            textDecoration: "underline",
                          }}
                        >
                          {t.file_path}
                        </button>
                      </td>
                      <td>{t.title || "—"}</td>
                      <td>
                        <ClassificationBadge value={t.classification} />
                      </td>
                      <td>{t.hop_distance}</td>
                      <td>{t.reason}</td>
                      <td>
                        {isRejected ? (
                          <span className="badge badge-red">Rejected</span>
                        ) : t.conref_flagged ? (
                          <span className="badge badge-yellow">Conref Flagged</span>
                        ) : (
                          <span className="muted">Pending</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
