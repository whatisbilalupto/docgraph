import React, { useEffect, useState } from "react";
import { apiGet } from "../api.js";

export default function ActivityLogPage() {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadActivity = async () => {
    setLoading(true);
    setError("");
    try {
      const res = await apiGet("/activity", { limit: 200 });
      setItems(res.activities || res.items || res.activity || []);
    } catch (err) {
      setError(err.message || "Failed to load activity log");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadActivity();
  }, []);

  return (
    <div className="space-y-4">
      {error && (
        <div className="px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs">
          {error}
        </div>
      )}

      <div className="dg-card flex items-center justify-between">
        <div>
          <h2 className="text-sm font-semibold text-on-surface">Governance Activity Log</h2>
          <p className="text-xs text-on-surface-muted mt-0.5">
            Immutable record of change impacts, approvals, edits, refactors, and builds.
          </p>
        </div>
        <button type="button" onClick={loadActivity} className="dg-btn">
          Refresh
        </button>
      </div>

      <div className="dg-card p-0 overflow-hidden">
        <table className="dg-table">
          <thead>
            <tr>
              <th>Timestamp</th>
              <th>Action</th>
              <th>Actor</th>
              <th>Change ID</th>
              <th>Summary</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr>
                <td colSpan={5} className="text-center text-on-surface-subtle">
                  Loading audit log...
                </td>
              </tr>
            ) : items.length === 0 ? (
              <tr>
                <td colSpan={5} className="text-center text-on-surface-subtle">
                  No governance events logged yet.
                </td>
              </tr>
            ) : (
              items.map((item, idx) => (
                <tr key={item.id || idx}>
                  <td className="font-mono text-[11px] text-on-surface-subtle whitespace-nowrap">
                    {item.timestamp || item.created_at || "—"}
                  </td>
                  <td className="font-mono font-semibold text-on-surface">{item.action}</td>
                  <td className="font-mono">{item.actor || "system"}</td>
                  <td className="font-mono text-primary">{item.change_id || "—"}</td>
                  <td className="text-on-surface-muted">
                    {item.ai_suggestion || item.human_override || "—"}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
