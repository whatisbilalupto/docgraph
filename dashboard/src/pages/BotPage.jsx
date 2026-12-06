import React, { useEffect, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";

export default function BotPage() {
  const [prs, setPrs] = useState([]);
  const [selectedPr, setSelectedPr] = useState(null);
  const [role, setRole] = useState("lead");
  const [actor, setActor] = useState("bob");
  const [approveConrefs, setApproveConrefs] = useState(false);
  const [rejectTopic, setRejectTopic] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadPrs = async () => {
    setLoading(true);
    setError("");
    try {
      const res = await apiGet("/bot/prs");
      const list = res.prs || res || [];
      setPrs(list);
      if (list.length > 0 && !selectedPr) setSelectedPr(list[0]);
    } catch (err) {
      setError(err.message || "Failed to load PR bot runs");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadPrs();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleApprove = async (pr, modeLabel) => {
    if (!pr) return;
    setError("");
    setNotice("");
    try {
      const res = await apiPostJson(`/bot/prs/${pr.pr_number}/approve`, {
        provider: pr.provider,
        repo: pr.repo,
        approver: actor,
        role,
        approve_conrefs: approveConrefs,
        comment_command: modeLabel,
      });
      setNotice(`PR #${pr.pr_number} approved (${res.status || "approved"}).`);
      loadPrs();
    } catch (err) {
      setError(err.message || "Approval blocked by RBAC");
    }
  };

  const handleRejectTopic = async (e) => {
    e.preventDefault();
    if (!selectedPr || !rejectTopic.trim()) return;
    setError("");
    try {
      await apiPostJson(`/bot/prs/${selectedPr.pr_number}/reject`, {
        provider: selectedPr.provider,
        repo: selectedPr.repo,
        topic: rejectTopic.trim(),
      });
      setNotice(`Excluded '${rejectTopic.trim()}' from PR #${selectedPr.pr_number}.`);
      setRejectTopic("");
      loadPrs();
    } catch (err) {
      setError(err.message || "Failed to exclude topic");
    }
  };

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

      <div className="dg-card flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-on-surface">
            PR Bot Runs (GitHub &amp; GitLab Webhooks)
          </h2>
          <p className="text-xs text-on-surface-muted mt-0.5">
            Automated impact checklists, concurrency-queued per repository, with RBAC-gated approvals.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={`${actor}:${role}`}
            onChange={(e) => {
              const [a, r] = e.target.value.split(":");
              setActor(a);
              setRole(r);
            }}
            className="dg-select font-mono"
          >
            <option value="bob:lead">bob (lead)</option>
            <option value="carol:admin">carol (admin)</option>
            <option value="alice:writer">alice (writer)</option>
          </select>
          <label className="flex items-center gap-1.5 text-xs text-on-surface cursor-pointer">
            <input
              type="checkbox"
              checked={approveConrefs}
              onChange={(e) => setApproveConrefs(e.target.checked)}
              className="rounded border-outline text-primary"
            />
            Approve Conrefs
          </label>
          <button type="button" onClick={loadPrs} className="dg-btn">
            Refresh
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 dg-card p-0 overflow-hidden">
          <table className="dg-table">
            <thead>
              <tr>
                <th>PR</th>
                <th>Repo</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={4} className="text-center text-on-surface-subtle">
                    Loading PR bot runs...
                  </td>
                </tr>
              ) : prs.length === 0 ? (
                <tr>
                  <td colSpan={4} className="text-center text-on-surface-subtle">
                    No webhook PR runs recorded yet. Trigger POST /webhook/github or /webhook/gitlab.
                  </td>
                </tr>
              ) : (
                prs.map((pr) => (
                  <tr
                    key={`${pr.provider}-${pr.repo}-${pr.pr_number}`}
                    onClick={() => setSelectedPr(pr)}
                    className="cursor-pointer hover:bg-surface-container"
                  >
                    <td className="font-mono font-semibold text-primary">
                      #{pr.pr_number} ({pr.provider})
                    </td>
                    <td className="font-mono">{pr.repo}</td>
                    <td>
                      <span className="dg-badge bg-status-info-bg text-on-status-info-bg font-mono">
                        {pr.status}
                      </span>
                    </td>
                    <td className="space-x-2">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleApprove(pr, "dashboard");
                        }}
                        className="dg-btn-primary px-2 py-1"
                      >
                        Approve in Dashboard
                      </button>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleApprove(pr, "/docgraph approve");
                        }}
                        className="dg-btn px-2 py-1"
                      >
                        Comment /docgraph approve
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <div className="dg-card space-y-3">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-on-surface-muted">
            PR Comment Checklist Preview
          </h3>
          {selectedPr ? (
            <>
              <pre className="p-2.5 rounded bg-surface-container border border-outline font-mono text-[11px] whitespace-pre-wrap">
                {selectedPr.comment_markdown || "No checklist comment recorded."}
              </pre>
              <form onSubmit={handleRejectTopic} className="flex gap-2">
                <input
                  type="text"
                  value={rejectTopic}
                  onChange={(e) => setRejectTopic(e.target.value)}
                  placeholder="Exclude topic (/docgraph reject)..."
                  className="dg-input font-mono flex-1"
                />
                <button type="submit" className="dg-btn">
                  Exclude
                </button>
              </form>
            </>
          ) : (
            <div className="text-xs text-on-surface-subtle">
              Select a PR run to inspect its DocGraph Impact checklist.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
