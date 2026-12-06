import React, { useState } from "react";
import { createTxnSnapshot, restoreTxnSnapshot, txnIngest } from "../api.js";

export default function TxnPage() {
  const [filesText, setFilesText] = useState("");
  const [ingestResult, setIngestResult] = useState(null);
  const [label, setLabel] = useState("");
  const [restoreId, setRestoreId] = useState("");
  const [snapshots, setSnapshots] = useState([]);
  const [restoreResult, setRestoreResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const handleIngest = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    setIngestResult(null);
    const files = filesText
      .split(/[\n,]/)
      .map((s) => s.trim())
      .filter(Boolean);
    try {
      const res = await txnIngest(files.length > 0 ? { files } : {});
      setIngestResult(res);
    } catch (err) {
      if (err.data && err.data.rolled_back !== undefined) {
        setIngestResult(err.data);
      } else {
        setError(err.message || "Atomic ingest failed.");
      }
    } finally {
      setBusy(false);
    }
  };

  const handleCreateSnapshot = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    setRestoreResult(null);
    try {
      const snap = await createTxnSnapshot({ repo_id: 1, label: label.trim() });
      setSnapshots((prev) => [snap, ...prev]);
      setRestoreId(String(snap.snapshot_id));
      setLabel("");
    } catch (err) {
      setError(err.message || "Failed to create snapshot.");
    } finally {
      setBusy(false);
    }
  };

  const handleRestore = async (targetId) => {
    const sid = Number(targetId ?? restoreId);
    if (!sid) return;
    setBusy(true);
    setError("");
    try {
      const res = await restoreTxnSnapshot({ snapshot_id: sid });
      setRestoreResult(res);
    } catch (err) {
      setError(err.message || "Failed to restore snapshot.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-on-surface">Atomic TXN &amp; Snapshots</h2>
          <p className="text-sm text-on-surface-muted">
            All-or-nothing transactional DITA ingestion with automatic SQLite rollback and point-in-time graph snapshots.
          </p>
        </div>
        <span className="px-2.5 py-1 rounded-full bg-indigo-50 border border-indigo-200 text-xs font-mono text-primary font-medium">
          ACID-Safe Graph Engine
        </span>
      </div>

      {error && (
        <div className="rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <form
          onSubmit={handleIngest}
          className="bg-surface border border-border-hairline rounded-lg p-5 space-y-4"
        >
          <h3 className="text-sm font-semibold text-on-surface">Atomic Batch Ingest</h3>
          <div>
            <label className="block text-xs font-medium text-on-surface-muted mb-1">
              DITA File Paths (optional, comma or newline separated; leave blank for full repo)
            </label>
            <textarea
              rows={3}
              value={filesText}
              onChange={(e) => setFilesText(e.target.value)}
              placeholder="topics/a.dita, topics/b.dita, guides/main.ditamap"
              className="w-full rounded border border-border-hairline bg-white px-3 py-2 text-xs font-mono"
            />
          </div>
          <button
            type="submit"
            disabled={busy}
            className="px-4 py-2 rounded bg-primary text-white text-xs font-medium hover:bg-indigo-700 disabled:opacity-50"
          >
            Run Atomic Ingest
          </button>

          {ingestResult && (
            <div
              className={`rounded border p-3.5 text-xs space-y-1.5 ${
                ingestResult.committed
                  ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                  : "border-red-200 bg-red-50 text-red-800"
              }`}
            >
              <div className="font-semibold flex items-center gap-2">
                <span>{ingestResult.committed ? "COMMITTED" : "ROLLED BACK"}</span>
                {ingestResult.rolled_back && (
                  <span className="px-1.5 py-0.5 rounded bg-red-200/70 font-mono text-[10px]">
                    rolled_back=true
                  </span>
                )}
              </div>
              {ingestResult.committed ? (
                <div className="font-mono">
                  Topics: {ingestResult.topics_ingested} &middot; Maps: {ingestResult.maps_ingested} &middot; Files: {ingestResult.files_processed}
                </div>
              ) : (
                <div className="space-y-1">
                  {ingestResult.failed_file && (
                    <div className="font-mono">Failed file: {ingestResult.failed_file}</div>
                  )}
                  <div>{ingestResult.error}</div>
                </div>
              )}
            </div>
          )}
        </form>

        <div className="bg-surface border border-border-hairline rounded-lg p-5 space-y-4">
          <h3 className="text-sm font-semibold text-on-surface">Snapshot &amp; Rollback Manager</h3>
          <form onSubmit={handleCreateSnapshot} className="flex gap-2">
            <input
              type="text"
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              placeholder="Snapshot label (e.g. pre-refactor)"
              className="flex-1 rounded border border-border-hairline bg-white px-3 py-2 text-xs"
            />
            <button
              type="submit"
              disabled={busy}
              className="px-3.5 py-2 rounded bg-primary text-white text-xs font-medium hover:bg-indigo-700 disabled:opacity-50"
            >
              Create Snapshot
            </button>
          </form>

          <div className="flex gap-2 pt-2 border-t border-border-hairline">
            <input
              type="text"
              value={restoreId}
              onChange={(e) => setRestoreId(e.target.value)}
              placeholder="Snapshot ID to restore"
              className="flex-1 rounded border border-border-hairline bg-white px-3 py-2 text-xs font-mono"
            />
            <button
              type="button"
              onClick={() => handleRestore()}
              disabled={busy || !restoreId.trim()}
              className="px-3.5 py-2 rounded bg-slate-900 text-white text-xs font-medium hover:bg-slate-800 disabled:opacity-50"
            >
              Restore Snapshot
            </button>
          </div>

          {restoreResult && (
            <div className="rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
              Restored snapshot #{restoreResult.snapshot_id} ({restoreResult.topic_count} topics, {restoreResult.edge_count} edges).
            </div>
          )}

          <div>
            <h4 className="text-xs font-semibold uppercase tracking-wider text-on-surface-muted mb-2">
              Session Snapshots ({snapshots.length})
            </h4>
            {snapshots.length === 0 ? (
              <p className="text-xs text-on-surface-muted">
                No snapshots created in this session yet.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="border-b border-border-hairline text-on-surface-muted">
                      <th className="py-1.5 pr-3">ID</th>
                      <th className="py-1.5 pr-3">Label</th>
                      <th className="py-1.5 pr-3">Topics / Edges</th>
                      <th className="py-1.5">Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {snapshots.map((s) => (
                      <tr key={s.snapshot_id} className="border-b border-border-hairline/60">
                        <td className="py-1.5 pr-3 font-mono">#{s.snapshot_id}</td>
                        <td className="py-1.5 pr-3">{s.label || "—"}</td>
                        <td className="py-1.5 pr-3 font-mono">
                          {s.topic_count} / {s.edge_count}
                        </td>
                        <td className="py-1.5">
                          <button
                            type="button"
                            onClick={() => handleRestore(s.snapshot_id)}
                            disabled={busy}
                            className="px-2 py-0.5 rounded bg-primary/10 text-primary font-medium hover:bg-primary/20"
                          >
                            Restore
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
