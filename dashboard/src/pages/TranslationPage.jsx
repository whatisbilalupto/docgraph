import React, { useCallback, useEffect, useState } from "react";
import { apiGet } from "../api.js";

function StatusBadge({ status }) {
  const norm = String(status || "valid").toLowerCase();
  const cls =
    norm === "valid"
      ? "badge-green"
      : norm === "invalid"
      ? "badge-red"
      : "badge-yellow";
  return <span className={`badge ${cls}`}>{norm}</span>;
}

export default function TranslationPage({ onOpenTopic }) {
  const [topicFilter, setTopicFilter] = useState("");
  const [langFilter, setLangFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [data, setData] = useState({
    languages: [],
    units: [],
    totals: { valid: 0, invalid: 0, needs_review: 0, total: 0 },
  });
  const [impacts, setImpacts] = useState({ change_ids: [], impacts_by_change: {} });
  const [loading, setLoading] = useState(false);
  const [exportPreview, setExportPreview] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadTranslationData = useCallback(async (tid = "") => {
    setLoading(true);
    setError("");
    try {
      const [statusRes, impactRes] = await Promise.all([
        apiGet("/translation-status", tid ? { topic_id: tid } : {}),
        apiGet("/translation-impact"),
      ]);
      setData(statusRes);
      setImpacts(impactRes);
    } catch (err) {
      setError(err.message || "Failed to load translation status");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadTranslationData("");
  }, [loadTranslationData]);

  const handleFilterSubmit = (e) => {
    e.preventDefault();
    loadTranslationData(topicFilter.trim());
  };

  const handleExportXliffList = async () => {
    setError("");
    setNotice("");
    try {
      const exported = await apiGet("/translation-export", {
        language: langFilter !== "all" ? langFilter : "",
      });
      setExportPreview(exported);
      const xmlContent = exported.xml || JSON.stringify(exported, null, 2);
      const blob = new Blob([xmlContent], { type: "application/xml;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "docgraph-xliff-invalidation-list.xml";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      setNotice(
        `Exported ${exported.total ?? 0} invalid/needs-review translation unit(s) across ${
          (exported.languages || []).length
        } language(s).`
      );
    } catch (err) {
      setError(err.message || "Failed to export XLIFF list");
    }
  };

  const filteredUnits = (data.units || []).filter((u) => {
    if (langFilter !== "all" && u.language !== langFilter) return false;
    if (statusFilter !== "all" && u.status !== statusFilter) return false;
    return true;
  });

  const totals = data.totals || { valid: 0, invalid: 0, needs_review: 0, total: 0 };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 16 }}>Translation &amp; Localization Impact</h2>
            <p className="muted" style={{ margin: "4px 0 0", fontSize: 13 }}>
              Element-level XLIFF 1.2 / 2.0 tracking. DocGraph flags stale segments without modifying target translations.
            </p>
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <button type="button" className="btn" onClick={() => loadTranslationData(topicFilter.trim())} disabled={loading}>
              {loading ? "Syncing..." : "Sync XLIFF"}
            </button>
            <button type="button" className="btn btn-primary" onClick={handleExportXliffList}>
              Export XLIFF list
            </button>
          </div>
        </div>

        <form onSubmit={handleFilterSubmit} style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
          <input
            type="text"
            className="input"
            placeholder="Filter by topic_id or file path..."
            value={topicFilter}
            onChange={(e) => setTopicFilter(e.target.value)}
            style={{ minWidth: 240 }}
          />
          <select className="select" value={langFilter} onChange={(e) => setLangFilter(e.target.value)}>
            <option value="all">All Languages</option>
            {(data.languages || []).map((l) => (
              <option key={l.language} value={l.language}>
                {l.language}
              </option>
            ))}
          </select>
          <select className="select" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
            <option value="all">All Statuses</option>
            <option value="valid">valid</option>
            <option value="invalid">invalid</option>
            <option value="needs-review">needs-review</option>
          </select>
          <button type="submit" className="btn">
            Apply Filter
          </button>
        </form>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {notice && <div className="alert alert-success">{notice}</div>}

      {/* Summary by Language */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
          <h3 style={{ margin: 0, fontSize: 15 }}>Status by Language</h3>
          <div style={{ display: "flex", gap: 10, fontSize: 12 }}>
            <span className="badge badge-green">Valid: {totals.valid}</span>
            <span className="badge badge-red">Invalid: {totals.invalid}</span>
            <span className="badge badge-yellow">Needs Review: {totals.needs_review}</span>
          </div>
        </div>

        {(data.languages || []).length === 0 ? (
          <p className="muted" style={{ fontSize: 13, margin: 0 }}>
            No XLIFF files found under <code>translations/</code> yet.
          </p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Language</th>
                  <th>Valid</th>
                  <th>Invalid</th>
                  <th>Needs Review</th>
                  <th>Total Elements</th>
                </tr>
              </thead>
              <tbody>
                {data.languages.map((row) => (
                  <tr key={row.language}>
                    <td>
                      <strong>{row.language}</strong>
                    </td>
                    <td>
                      <span className="badge badge-green">{row.valid}</span>
                    </td>
                    <td>
                      <span className={`badge ${row.invalid > 0 ? "badge-red" : "badge-grey"}`}>
                        {row.invalid}
                      </span>
                    </td>
                    <td>
                      <span className={`badge ${row.needs_review > 0 ? "badge-yellow" : "badge-grey"}`}>
                        {row.needs_review}
                      </span>
                    </td>
                    <td>{row.total}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Element-level Translation Status Table */}
      <div className="card">
        <h3 style={{ marginTop: 0, fontSize: 15 }}>
          Tracked Translation Elements ({filteredUnits.length})
        </h3>
        {filteredUnits.length === 0 ? (
          <p className="muted" style={{ fontSize: 13, margin: 0 }}>
            No translation elements match the current filters.
          </p>
        ) : (
          <div className="table-wrap" style={{ maxHeight: 420, overflowY: "auto" }}>
            <table>
              <thead>
                <tr>
                  <th>Element ID</th>
                  <th>Topic ID</th>
                  <th>Language</th>
                  <th>Status</th>
                  <th>Last Change ID</th>
                  <th>Source File</th>
                </tr>
              </thead>
              <tbody>
                {filteredUnits.map((u) => (
                  <tr key={`${u.element_id}::${u.language}`}>
                    <td className="mono">{u.element_id}</td>
                    <td>
                      <button
                        type="button"
                        onClick={() => onOpenTopic && onOpenTopic(u.file_path || u.topic_id)}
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
                        {u.topic_id || u.file_path || "—"}
                      </button>
                    </td>
                    <td>{u.language}</td>
                    <td>
                      <StatusBadge status={u.status} />
                    </td>
                    <td className="mono">{u.last_change_id || "—"}</td>
                    <td className="mono muted">{u.file_path || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Recent Translation Impact Events & Export Preview */}
      {(impacts.change_ids || []).length > 0 && (
        <div className="card">
          <h3 style={{ marginTop: 0, fontSize: 15 }}>Recorded Translation Impact Events</h3>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {impacts.change_ids.map((cid) => (
              <div
                key={cid}
                style={{
                  border: "1px solid #e2e8f0",
                  borderRadius: 8,
                  padding: 10,
                  background: "#f8fafc",
                }}
              >
                <div style={{ fontWeight: 600, fontSize: 13 }}>Change {cid}</div>
                <ul style={{ margin: "6px 0 0 18px", padding: 0, fontSize: 13 }}>
                  {(impacts.impacts_by_change?.[cid] || []).map((item) => (
                    <li key={`${cid}-${item.element_id}`}>
                      Element <code>{item.element_id}</code> changed in <code>{cid}</code>,{" "}
                      {(item.languages || []).join(", ") || "none"} invalid, needs re-translation
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      )}

      {exportPreview && (
        <div className="card">
          <h3 style={{ marginTop: 0, fontSize: 15 }}>
            Exported XLIFF Invalidation List ({exportPreview.total} unit(s))
          </h3>
          <pre
            className="textarea"
            style={{ margin: 0, maxHeight: 240, overflow: "auto", whiteSpace: "pre-wrap" }}
          >
            {exportPreview.xml || JSON.stringify(exportPreview.units, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}
