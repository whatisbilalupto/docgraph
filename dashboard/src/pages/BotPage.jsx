import React, { useEffect, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";

const ROLE_PRESETS = {
  writer: "alice",
  lead: "bob",
  admin: "carol",
};

function statusBadgeClass(status) {
  switch ((status || "").toLowerCase()) {
    case "approved":
      return "badge badge-green";
    case "analyzed":
      return "badge badge-blue";
    case "blocked_rbac":
    case "too_large":
    case "timeout":
    case "rejected":
    case "error":
      return "badge badge-red";
    default:
      return "badge badge-grey";
  }
}

export default function BotPage({ initialPrNumber = "" }) {
  const [prs, setPrs] = useState([]);
  const [loading, setLoading] = useState(false);
  const [busyPr, setBusyPr] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [role, setRole] = useState("lead");
  const [actor, setActor] = useState("bob");
  const [approveConrefsMap, setApproveConrefsMap] = useState({});
  const [rejectTopicMap, setRejectTopicMap] = useState({});
  const [filterPr, setFilterPr] = useState(initialPrNumber ? String(initialPrNumber) : "");

  const loadPrs = async () => {
    setLoading(true);
    setError("");
    try {
      const data = await apiGet("/bot/prs", { limit: 100 });
      setPrs(Array.isArray(data?.prs) ? data.prs : []);
    } catch (err) {
      setError(err.message || "Failed to load PR bot runs");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadPrs();
  }, []);

  useEffect(() => {
    if (initialPrNumber) {
      setFilterPr(String(initialPrNumber));
    }
  }, [initialPrNumber]);

  const handleRoleChange = (nextRole) => {
    setRole(nextRole);
    setActor(ROLE_PRESETS[nextRole] || "");
  };

  const handleApprove = async (pr) => {
    setBusyPr(pr.pr_number);
    setError("");
    setNotice("");
    try {
      const res = await apiPostJson(`/bot/prs/${pr.pr_number}/approve`, {
        provider: pr.provider,
        repo: pr.repo,
        role,
        actor: actor.trim() || undefined,
        approve_conrefs: Boolean(approveConrefsMap[pr.pr_number]),
      });
      setNotice(
        `PR #${pr.pr_number} (${pr.repo}) approved as ${res.role || role}.`
      );
      await loadPrs();
    } catch (err) {
      setError(err.message || `Failed to approve PR #${pr.pr_number}`);
    } finally {
      setBusyPr(null);
    }
  };

  const handleRejectTopic = async (pr) => {
    const topic = (rejectTopicMap[pr.pr_number] || "").trim();
    if (!topic) {
      setError("Enter a topic path or ID to exclude.");
      return;
    }
    setBusyPr(pr.pr_number);
    setError("");
    setNotice("");
    try {
      await apiPostJson(`/bot/prs/${pr.pr_number}/reject`, {
        provider: pr.provider,
        repo: pr.repo,
        topic,
        actor: actor.trim() || role,
      });
      setRejectTopicMap((prev) => ({ ...prev, [pr.pr_number]: "" }));
      setNotice(`Excluded '${topic}' from PR #${pr.pr_number}.`);
      await loadPrs();
    } catch (err) {
      setError(err.message || `Failed to exclude topic on PR #${pr.pr_number}`);
    } finally {
      setBusyPr(null);
    }
  };

  const visiblePrs = filterPr.trim()
    ? prs.filter((p) => String(p.pr_number) === filterPr.trim())
    : prs;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card">
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 12,
          }}
        >
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>PR Bot Governance</h2>
            <div className="muted" style={{ fontSize: 13, marginTop: 2 }}>
              GitHub &amp; GitLab webhook impact checks, RBAC approval gate, and topic exclusions
            </div>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <label style={{ fontSize: 12, fontWeight: 600 }}>
              Role:{" "}
              <select
                className="select"
                value={role}
                onChange={(e) => handleRoleChange(e.target.value)}
                aria-label="RBAC Role"
              >
                <option value="writer">writer (Blocked)</option>
                <option value="lead">lead (Approve &le;50)</option>
                <option value="admin">admin (All PRs)</option>
              </select>
            </label>

            <label style={{ fontSize: 12, fontWeight: 600 }}>
              Actor:{" "}
              <input
                type="text"
                className="input"
                style={{ width: 120 }}
                value={actor}
                onChange={(e) => setActor(e.target.value)}
                placeholder="username"
              />
            </label>

            <label style={{ fontSize: 12, fontWeight: 600 }}>
              PR #:{" "}
              <input
                type="text"
                className="input"
                style={{ width: 80 }}
                value={filterPr}
                onChange={(e) => setFilterPr(e.target.value)}
                placeholder="All"
              />
            </label>

            <button
              type="button"
              className="btn btn-primary"
              disabled={loading}
              onClick={loadPrs}
            >
              {loading ? "Refreshing..." : "Refresh"}
            </button>
          </div>
        </div>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {notice && <div className="alert alert-success">{notice}</div>}

      {visiblePrs.length === 0 ? (
        <div className="card">
          <p className="muted" style={{ fontSize: 13, margin: 0 }}>
            {loading
              ? "Loading PR bot runs..."
              : "No PR webhook runs recorded yet. Send a GitHub/GitLab webhook to /webhook/github or /webhook/gitlab."}
          </p>
        </div>
      ) : (
        visiblePrs.map((pr) => {
          const summary = pr.impact_summary || {};
          const excluded = Array.isArray(pr.excluded_topics) ? pr.excluded_topics : [];
          const changed = Array.isArray(pr.changed_files) ? pr.changed_files : [];
          const isBusy = busyPr === pr.pr_number;

          return (
            <div className="card" key={`${pr.provider}-${pr.repo}-${pr.pr_number}-${pr.id}`}>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "flex-start",
                  flexWrap: "wrap",
                  gap: 12,
                  marginBottom: 12,
                }}
              >
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <span className="badge badge-grey">{pr.provider}</span>
                    <span className="mono" style={{ fontWeight: 700 }}>
                      {pr.repo} #{pr.pr_number}
                    </span>
                    <span className={statusBadgeClass(pr.status)}>{pr.status}</span>
                  </div>
                  <div style={{ fontWeight: 600, fontSize: 15, marginTop: 6 }}>
                    {pr.title || `Pull Request #${pr.pr_number}`}
                  </div>
                  <div className="muted" style={{ fontSize: 12, marginTop: 2 }}>
                    Author: <span className="mono">{pr.author || "unknown"}</span> &middot; Changed
                    files: <strong>{changed.length}</strong> &middot; Updated:{" "}
                    <span className="mono">{pr.updated_at || pr.created_at || "—"}</span>
                  </div>
                </div>

                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <label style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 4 }}>
                    <input
                      type="checkbox"
                      checked={Boolean(approveConrefsMap[pr.pr_number])}
                      onChange={(e) =>
                        setApproveConrefsMap((prev) => ({
                          ...prev,
                          [pr.pr_number]: e.target.checked,
                        }))
                      }
                    />
                    Approve Conrefs
                  </label>
                  <button
                    type="button"
                    className="btn btn-success"
                    disabled={isBusy}
                    onClick={() => handleApprove(pr)}
                  >
                    {isBusy ? "Working..." : "Approve in Dashboard"}
                  </button>
                </div>
              </div>

              <div className="grid-4" style={{ marginBottom: 12 }}>
                <div className="card" style={{ padding: 10, background: "#f8fafc" }}>
                  <div className="muted" style={{ fontSize: 11 }}>Impacted Topics / Links</div>
                  <div style={{ fontSize: 16, fontWeight: 700, marginTop: 2 }}>
                    {summary.impacted_topics ?? 0} topics / {summary.impacted_links ?? 0} links
                  </div>
                </div>
                <div className="card" style={{ padding: 10, background: "#f8fafc" }}>
                  <div className="muted" style={{ fontSize: 11 }}>Broken Links</div>
                  <div style={{ fontSize: 16, fontWeight: 700, marginTop: 2 }}>
                    {summary.broken_links ?? 0}
                  </div>
                </div>
                <div className="card" style={{ padding: 10, background: "#f8fafc" }}>
                  <div className="muted" style={{ fontSize: 11 }}>Deprecated in Active Map</div>
                  <div style={{ fontSize: 16, fontWeight: 700, marginTop: 2 }}>
                    {summary.deprecated_in_active_map ?? 0}
                  </div>
                </div>
                <div className="card" style={{ padding: 10, background: "#f8fafc" }}>
                  <div className="muted" style={{ fontSize: 11 }}>Conrefs Need Review</div>
                  <div style={{ fontSize: 16, fontWeight: 700, marginTop: 2 }}>
                    {summary.conrefs_need_review ?? 0}
                  </div>
                </div>
              </div>

              <div className="grid-2" style={{ gap: 12 }}>
                <div>
                  <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
                    PR Comment Preview
                  </div>
                  <pre
                    className="mono"
                    style={{
                      margin: 0,
                      padding: 10,
                      borderRadius: 6,
                      border: "1px solid var(--border)",
                      background: "#f8fafc",
                      whiteSpace: "pre-wrap",
                    }}
                  >
                    {pr.comment_markdown || "No comment generated."}
                  </pre>
                </div>

                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  <div>
                    <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
                      Excluded Topics ({excluded.length})
                    </div>
                    {excluded.length === 0 ? (
                      <div className="muted" style={{ fontSize: 12 }}>
                        None excluded.
                      </div>
                    ) : (
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        {excluded.map((t) => (
                          <span key={t} className="badge badge-yellow mono">
                            {t}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 4 }}>
                    <input
                      type="text"
                      className="input mono"
                      style={{ flex: 1 }}
                      placeholder="topics/exclude-me.dita"
                      value={rejectTopicMap[pr.pr_number] || ""}
                      onChange={(e) =>
                        setRejectTopicMap((prev) => ({
                          ...prev,
                          [pr.pr_number]: e.target.value,
                        }))
                      }
                    />
                    <button
                      type="button"
                      className="btn btn-danger"
                      disabled={isBusy}
                      onClick={() => handleRejectTopic(pr)}
                    >
                      Reject / Exclude Topic
                    </button>
                  </div>
                </div>
              </div>
            </div>
          );
        })
      )}
    </div>
  );
}
