import React, { useEffect, useState } from "react";
import { apiGet } from "../api.js";

export default function ActivityLogPage() {
  const [activities, setActivities] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const loadActivities = async () => {
    setLoading(true);
    setError("");
    try {
      const data = await apiGet("/activity");
      const list = Array.isArray(data) ? data : data.activities || data.entries || [];
      setActivities(list);
    } catch (err) {
      setError(err.message || "Failed to load activity log");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadActivities();
  }, []);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18 }}>Activity &amp; Audit Log</h2>
          <div className="muted" style={{ fontSize: 13 }}>
            Human approvals, AI suggestions vs human overrides, map insertions, and PR actions
          </div>
        </div>
        <button type="button" className="btn btn-primary" disabled={loading} onClick={loadActivities}>
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {error && <div className="alert alert-error">{error}</div>}

      <div className="card">
        {activities.length === 0 ? (
          <p className="muted" style={{ fontSize: 13 }}>
            {loading
              ? "Loading activity log..."
              : "No activity recorded yet. Approve a change or insert a topicref to see audit entries here."}
          </p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Timestamp</th>
                  <th>Actor</th>
                  <th>Action</th>
                  <th>Change ID</th>
                  <th>Approval</th>
                  <th>AI Suggestion</th>
                  <th>Human Override</th>
                </tr>
              </thead>
              <tbody>
                {activities.map((entry, idx) => (
                  <tr key={entry.id ?? idx}>
                    <td className="mono">{entry.timestamp || entry.created_at}</td>
                    <td>{entry.actor || "human"}</td>
                    <td><span className="badge badge-blue">{entry.action}</span></td>
                    <td className="mono">{entry.change_id || "—"}</td>
                    <td>
                      {entry.approved ? (
                        <span className="badge badge-green">Approved</span>
                      ) : (
                        <span className="badge badge-red">Rejected / Override</span>
                      )}
                    </td>
                    <td>{entry.ai_suggestion || "—"}</td>
                    <td>{entry.human_override || "—"}</td>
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
