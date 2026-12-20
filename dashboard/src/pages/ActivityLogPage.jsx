import React, { useEffect, useMemo, useState } from "react";
import { apiGet } from "../api.js";

export default function ActivityLogPage() {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [overridesOnly, setOverridesOnly] = useState(false);
  const [searchText, setSearchText] = useState("");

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

  const filtered = useMemo(() => {
    const q = searchText.trim().toLowerCase();
    return items.filter((it) => {
      if (overridesOnly && !it.human_override) return false;
      if (q) {
        const hay = `${it.action} ${it.actor} ${it.change_id} ${it.ai_suggestion} ${it.human_override}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [items, overridesOnly, searchText]);

  const handleExportCsv = () => {
    const header = "timestamp,actor,action,change_id,approved,ai_suggestion,human_override";
    const rows = filtered.map((r) =>
      [r.timestamp, r.actor, r.action, r.change_id, r.approved, r.ai_suggestion, r.human_override]
        .map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`)
        .join(",")
    );
    const blob = new Blob([[header, ...rows].join("\n")], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "docgraph-activity-log.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-4">
      {error && (
        <div className="px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs">
          {error}
        </div>
      )}

      <div className="dg-card flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-on-surface">Governance Activity Log</h2>
          <p className="text-xs text-on-surface-muted mt-0.5">
            Immutable record of change impacts, approvals, guardrail policies, and human overrides.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            placeholder="Filter events..."
            className="dg-input w-44"
          />
          <label className="flex items-center gap-1.5 text-xs text-on-surface-muted cursor-pointer">
            <input
              type="checkbox"
              checked={overridesOnly}
              onChange={(e) => setOverridesOnly(e.target.checked)}
            />
            Human Overrides Only
          </label>
          <button type="button" onClick={handleExportCsv} className="dg-btn">
            Export CSV
          </button>
          <button type="button" onClick={loadActivity} className="dg-btn">
            Refresh
          </button>
        </div>
      </div>

      <div className="dg-card p-0 overflow-hidden">
        <table className="dg-table">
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
            {loading ? (
              <tr>
                <td colSpan={7} className="text-center text-on-surface-subtle py-6">
                  Loading activity log...
                </td>
              </tr>
            ) : filtered.length === 0 ? (
              <tr>
                <td colSpan={7} className="text-center text-on-surface-subtle py-6">
                  No matching audit events recorded yet.
                </td>
              </tr>
            ) : (
              filtered.map((item) => (
                <tr key={item.id}>
                  <td className="font-mono text-on-surface-subtle whitespace-nowrap">
                    {item.timestamp}
                  </td>
                  <td className="font-mono">{item.actor || "system"}</td>
                  <td className="font-medium">{item.action}</td>
                  <td className="font-mono text-primary">{item.change_id || "-"}</td>
                  <td>
                    <span
                      className={`dg-badge ${
                        item.approved
                          ? "bg-status-active-bg text-on-status-active-bg"
                          : "bg-status-archived-bg text-on-status-archived-bg"
                      }`}
                    >
                      {item.approved ? "Approved" : "Pending"}
                    </span>
                  </td>
                  <td className="text-on-surface-muted">{item.ai_suggestion || "-"}</td>
                  <td
                    className={
                      item.human_override
                        ? "font-mono text-status-review font-medium"
                        : "text-on-surface-subtle"
                    }
                  >
                    {item.human_override || "—"}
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
