import React, { useEffect, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";

export default function MultiRepoPage() {
  const [repos, setRepos] = useState([]);
  const [sourceRepo, setSourceRepo] = useState("docs-components");
  const [filePath, setFilePath] = useState("shared-warning.dita");
  const [plan, setPlan] = useState(null);
  const [stepResults, setStepResults] = useState({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    apiGet("/federation/repos")
      .then((res) => {
        const list = res.repos || [];
        setRepos(list);
        if (list[1]?.name) setSourceRepo(list[1].name);
      })
      .catch(() => {});
  }, []);

  const handlePlan = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError("");
    setNotice("");
    setStepResults({});
    try {
      const res = await apiPostJson("/federation/plan", {
        repo: sourceRepo,
        file_path: filePath,
      });
      setPlan(res);
      setNotice("Multi-repo dependency plan generated.");
    } catch (err) {
      setError(err.message || "Failed to plan multi-repo PRs");
    } finally {
      setLoading(false);
    }
  };

  const handleCreatePR = async (repoName) => {
    if (!plan) return;
    setLoading(true);
    setError("");
    try {
      const res = await apiPostJson("/federation/execute", {
        plan_id: plan.plan_id,
        plan,
        repo_name: repoName,
        approval: true,
        dry_run: true,
      });
      setStepResults((prev) => ({ ...prev, [repoName]: res }));
      if (res.partial_failure) {
        setError(res.warning || "PR failed - manual rollback needed");
      } else {
        setNotice(`Prepared PR step for ${repoName} (${res.file_count} files).`);
      }
    } catch (err) {
      setError(err.message || `PR step failed for ${repoName}`);
    } finally {
      setLoading(false);
    }
  };

  const order = plan?.order || ["docs-components", "docs-core"];

  return (
    <div className="space-y-4">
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

      {/* Multi-Repo Change Input */}
      <form onSubmit={handlePlan} className="dg-card space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-on-surface">
              Federation &amp; Coordinated Multi-Repo PRs
            </h2>
            <p className="text-xs text-on-surface-muted mt-0.5">
              Plan dependency-ordered PRs across {repos.length || 2} configured repositories.
            </p>
          </div>
          <span className="dg-badge bg-status-review-bg text-on-status-review-bg">
            {plan?.warning || "Atomic multi-repo merge not supported in V2.4, merge in order shown"}
          </span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3 items-end">
          <label className="block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
              Source Shared Repo
            </span>
            <input
              type="text"
              value={sourceRepo}
              onChange={(e) => setSourceRepo(e.target.value)}
              className="dg-input font-mono"
            />
          </label>
          <label className="block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
              Changed Topic File
            </span>
            <input
              type="text"
              value={filePath}
              onChange={(e) => setFilePath(e.target.value)}
              className="dg-input font-mono"
            />
          </label>
          <button type="submit" disabled={loading} className="dg-btn-primary">
            {loading ? "Planning..." : "Plan Multi-Repo PRs"}
          </button>
        </div>
      </form>

      {/* Dependency-Ordered PR Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {order.map((repoName, idx) => {
          const count = plan?.repo_counts?.[repoName] ?? 0;
          const files = plan?.repo_files?.[repoName] || [];
          const res = stepResults[repoName];
          return (
            <div key={repoName} className="dg-card space-y-2.5">
              <div className="flex items-center justify-between">
                <div className="text-xs font-semibold text-on-surface font-mono">
                  #{idx + 1} · {repoName}
                </div>
                <span className="dg-badge bg-primary-container text-on-primary-container font-mono">
                  {count} files
                </span>
              </div>
              <div className="text-xs text-on-surface-muted">
                {idx === 0 ? "Shared component repo (merge first)" : "Dependent consumer repo (merge second)"}
              </div>
              {files.length > 0 && (
                <div className="max-h-28 overflow-y-auto text-[11px] font-mono text-on-surface-subtle space-y-0.5">
                  {files.map((f) => (
                    <div key={f}>{f}</div>
                  ))}
                </div>
              )}
              <div className="flex items-center justify-between pt-1">
                <button
                  type="button"
                  onClick={() => handleCreatePR(repoName)}
                  disabled={loading || !plan}
                  className="dg-btn-primary"
                >
                  Create PR {idx + 1}
                </button>
                {res && (
                  <span className="dg-badge bg-status-active-bg text-on-status-active-bg font-mono">
                    {res.status}
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
