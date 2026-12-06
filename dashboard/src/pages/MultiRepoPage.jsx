import React, { useEffect, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";

const CHANGE_TYPES = [
  "content_update",
  "deprecation",
  "command_change",
  "terminology_change",
  "split",
  "merge",
];

function statusBadgeClass(status) {
  const s = String(status || "").toLowerCase();
  if (s === "merged" || s === "created") return "badge-green";
  if (s === "failed") return "badge-red";
  return "badge-grey";
}

export default function MultiRepoPage() {
  const [repos, setRepos] = useState([]);
  const [targetTopic, setTargetTopic] = useState("shared-warning.dita");
  const [targetRepo, setTargetRepo] = useState("docs-components");
  const [changeType, setChangeType] = useState("content_update");
  const [changeId, setChangeId] = useState("fed-update-security-note");
  const [dryRun, setDryRun] = useState(false);

  const [plan, setPlan] = useState(null);
  const [stepResults, setStepResults] = useState({});
  const [partialFailureBanner, setPartialFailureBanner] = useState(null);
  const [loading, setLoading] = useState(false);
  const [executingRepo, setExecutingRepo] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    apiGet("/federation/repos")
      .then((res) => {
        if (Array.isArray(res?.repos)) {
          setRepos(res.repos);
        }
      })
      .catch(() => {});
  }, []);

  const handlePlan = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError("");
    setNotice("");
    setPartialFailureBanner(null);
    setStepResults({});
    try {
      const payload = {
        target_topic: targetTopic.trim(),
        repo: targetRepo.trim(),
        type: changeType,
        change_id: changeId.trim() || undefined,
      };
      const data = await apiPostJson("/federation/plan", payload);
      setPlan(data);
      const count = data.total_prs ?? (data.pr_steps || []).length;
      setNotice(`Multi-repo plan ready: ${count} PRs needed.`);
    } catch (err) {
      setError(err.message || "Failed to plan multi-repo change");
    } finally {
      setLoading(false);
    }
  };

  const handleExecuteStep = async (step, opts = {}) => {
    if (!plan) return;
    setExecutingRepo(step.repo);
    setError("");
    setNotice("");
    try {
      const data = await apiPostJson("/federation/execute", {
        plan_id: plan.plan_id,
        plan,
        repo_name: step.repo,
        approval: true,
        dry_run: dryRun,
        mark_merged: Boolean(opts.markMerged),
        simulate_failure: Boolean(opts.simulateFailure),
      });

      setStepResults((prev) => ({ ...prev, [step.repo]: data }));
      setPlan((prev) => {
        if (!prev) return prev;
        const nextSteps = (prev.pr_steps || []).map((s) =>
          s.repo === step.repo
            ? {
                ...s,
                status: data.status,
                branch_name: data.branch_name || s.branch_name,
                pr_url: data.pr_url || s.pr_url,
                error: data.error || "",
              }
            : s
        );
        return {
          ...prev,
          pr_steps: nextSteps,
          step_statuses: data.step_statuses || prev.step_statuses,
        };
      });

      if (data.partial_failure || data.status === "failed") {
        setPartialFailureBanner({
          warning: data.warning || "PR 1 merged, PR 2 failed - manual rollback needed",
          error: data.error || "Step execution failed",
          rollback_steps: data.rollback_steps || [],
        });
      } else {
        setNotice(`PR ${step.step_number} (${step.repo}) ${data.status}.`);
      }
    } catch (err) {
      setError(err.message || `Failed to execute PR step for ${step.repo}`);
    } finally {
      setExecutingRepo("");
    }
  };

  const prSteps = plan?.pr_steps || [];
  const totalPrs = plan?.total_prs ?? prSteps.length;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>Multi-Repo Federation &amp; Coordinated PRs</h2>
            <p className="muted" style={{ margin: "4px 0 0", fontSize: 13 }}>
              Plan cross-repo documentation changes and execute non-atomic PRs in dependency order.
            </p>
          </div>
          <span className="badge badge-blue">{repos.length} Configured Repos</span>
        </div>

        {repos.length > 0 && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 14 }}>
            {repos.map((r) => (
              <div
                key={r.name}
                style={{
                  border: "1px solid #e2e8f0",
                  borderRadius: 6,
                  padding: "6px 10px",
                  fontSize: 12,
                  background: "#f8fafc",
                }}
              >
                <strong>{r.name}</strong>
                {r.dashboard_url && (
                  <>
                    {" "}
                    ·{" "}
                    <a href={r.dashboard_url} target="_blank" rel="noreferrer" style={{ color: "#2563eb" }}>
                      Dashboard
                    </a>
                  </>
                )}
              </div>
            ))}
          </div>
        )}

        <form onSubmit={handlePlan} style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 10, alignItems: "end" }}>
          <div>
            <label className="muted" style={{ display: "block", fontSize: 11, marginBottom: 4 }}>
              TARGET TOPIC / FILE
            </label>
            <input
              className="input"
              style={{ width: "100%" }}
              value={targetTopic}
              onChange={(e) => setTargetTopic(e.target.value)}
              placeholder="shared-warning.dita"
              required
            />
          </div>
          <div>
            <label className="muted" style={{ display: "block", fontSize: 11, marginBottom: 4 }}>
              SOURCE REPO
            </label>
            <input
              className="input"
              style={{ width: "100%" }}
              value={targetRepo}
              onChange={(e) => setTargetRepo(e.target.value)}
              placeholder="docs-components"
            />
          </div>
          <div>
            <label className="muted" style={{ display: "block", fontSize: 11, marginBottom: 4 }}>
              CHANGE TYPE
            </label>
            <select
              className="select"
              style={{ width: "100%" }}
              value={changeType}
              onChange={(e) => setChangeType(e.target.value)}
            >
              {CHANGE_TYPES.map((ct) => (
                <option key={ct} value={ct}>
                  {ct}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="muted" style={{ display: "block", fontSize: 11, marginBottom: 4 }}>
              CHANGE ID
            </label>
            <input
              className="input"
              style={{ width: "100%" }}
              value={changeId}
              onChange={(e) => setChangeId(e.target.value)}
              placeholder="fed-change-1"
            />
          </div>
          <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
            <label style={{ display: "inline-flex", gap: 6, alignItems: "center", fontSize: 13 }}>
              <input
                type="checkbox"
                checked={dryRun}
                onChange={(e) => setDryRun(e.target.checked)}
              />
              Dry Run
            </label>
            <button type="submit" className="btn btn-primary" disabled={loading}>
              {loading ? "Planning..." : "Plan Multi-Repo Change"}
            </button>
          </div>
        </form>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {notice && <div className="alert alert-success">{notice}</div>}

      {partialFailureBanner && (
        <div
          className="alert alert-error"
          role="alert"
          style={{ borderWidth: 2, background: "#fef2f2" }}
        >
          <div style={{ fontWeight: 700, marginBottom: 6 }}>
            {partialFailureBanner.warning}
          </div>
          <div style={{ fontSize: 13, marginBottom: 8 }}>{partialFailureBanner.error}</div>
          {partialFailureBanner.rollback_steps.length > 0 && (
            <div>
              <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>
                Manual Rollback Steps:
              </div>
              <ol style={{ margin: 0, paddingLeft: 20, fontSize: 12 }}>
                {partialFailureBanner.rollback_steps.map((stepText, idx) => (
                  <li key={idx} style={{ marginBottom: 2 }}>
                    {stepText}
                  </li>
                ))}
              </ol>
            </div>
          )}
        </div>
      )}

      {plan && (
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div
            className="alert alert-info"
            style={{
              background: "#fffbeb",
              borderColor: "#fde68a",
              color: "#92400e",
              marginBottom: 0,
              fontWeight: 600,
            }}
          >
            {plan.warning || "Atomic multi-repo merge not supported in V2.4, merge in order shown"}
          </div>

          <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center", justifyContent: "space-between" }}>
            <div>
              <strong style={{ fontSize: 16 }}>{totalPrs} PRs needed</strong>
              <span className="muted" style={{ marginLeft: 10, fontSize: 13 }}>
                Dependency order: {(plan.order || []).join(" → ")}
              </span>
            </div>
            <span className="mono muted">Plan ID: {plan.plan_id}</span>
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {prSteps.map((step) => {
              const stepRes = stepResults[step.repo];
              return (
                <div
                  key={step.repo}
                  style={{
                    border: "1px solid #e2e8f0",
                    borderRadius: 8,
                    padding: 14,
                    background: "#f8fafc",
                    display: "flex",
                    flexDirection: "column",
                    gap: 8,
                  }}
                >
                  <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <span className="badge badge-blue">Step {step.step_number}</span>
                      <strong>{step.repo}</strong>
                      <span className={`badge ${statusBadgeClass(step.status)}`}>
                        {step.status || "pending"}
                      </span>
                      <span className="muted" style={{ fontSize: 12 }}>
                        ({step.file_count} file{step.file_count === 1 ? "" : "s"})
                      </span>
                    </div>
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                      <button
                        type="button"
                        className="btn btn-primary"
                        disabled={Boolean(executingRepo)}
                        onClick={() => handleExecuteStep(step)}
                      >
                        {executingRepo === step.repo ? "Executing..." : `Create PR ${step.step_number}`}
                      </button>
                      <button
                        type="button"
                        className="btn btn-success"
                        disabled={Boolean(executingRepo)}
                        onClick={() => handleExecuteStep(step, { markMerged: true })}
                      >
                        Mark PR {step.step_number} Merged
                      </button>
                    </div>
                  </div>

                  {step.depends_on && step.depends_on.length > 0 && (
                    <div className="muted" style={{ fontSize: 12 }}>
                      Depends on: {step.depends_on.join(", ")} (merge those first)
                    </div>
                  )}

                  <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12 }} className="mono">
                    {(step.files || []).map((f) => (
                      <li key={f}>{f}</li>
                    ))}
                  </ul>

                  {stepRes && (
                    <div style={{ fontSize: 12, color: "#334155" }}>
                      Branch: <span className="mono">{stepRes.branch_name}</span>
                      {stepRes.pr_url && (
                        <>
                          {" "}
                          ·{" "}
                          <a href={stepRes.pr_url} target="_blank" rel="noreferrer" style={{ color: "#2563eb" }}>
                            {stepRes.pr_url}
                          </a>
                        </>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
