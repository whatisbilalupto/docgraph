import React, { useEffect, useState } from "react";
import { apiGet, apiPutJson } from "../api.js";

export default function TopicContentModal({
  filePath,
  initialMode = "view",
  onClose,
  onSaved,
}) {
  const [mode, setMode] = useState(initialMode);
  const [content, setContent] = useState("");
  const [originalContent, setOriginalContent] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    setMode(initialMode);
  }, [initialMode]);

  useEffect(() => {
    if (!filePath) return;
    setLoading(true);
    setError("");
    setNotice("");
    apiGet("/topic/content", { file_path: filePath })
      .then((res) => {
        setContent(res.content || "");
        setOriginalContent(res.content || "");
      })
      .catch((err) => {
        setError(err.message || "Failed to load topic XML");
      })
      .finally(() => setLoading(false));
  }, [filePath]);

  const handleSave = async () => {
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const res = await apiPutJson("/topic", {
        file_path: filePath,
        content,
        approval: true,
        actor: "human",
      });
      setOriginalContent(content);
      setNotice(`Saved & re-indexed ${res.file_path}`);
      setMode("view");
      if (onSaved) onSaved(res);
    } catch (err) {
      setError(err.message || "Failed to save topic XML");
    } finally {
      setSaving(false);
    }
  };

  if (!filePath) return null;

  return (
    <div
      className="fixed inset-0 bg-slate-900/40 z-50 flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-4xl bg-surface border border-outline rounded-md shadow-xl flex flex-col max-h-[88vh]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-4 py-3 border-b border-outline flex items-center justify-between gap-3">
          <div className="min-w-0">
            <div className="text-xs font-semibold text-on-surface">
              {mode === "edit" ? "Edit DITA Topic Source" : "DITA Topic Source"}
            </div>
            <div className="text-[11px] font-mono text-on-surface-subtle truncate">
              {filePath}
            </div>
          </div>
          <div className="flex items-center gap-2">
            {mode === "view" ? (
              <button
                type="button"
                className="dg-btn"
                onClick={() => setMode("edit")}
                disabled={loading || !!error}
              >
                <span className="material-symbols-outlined text-[15px]">edit</span>
                Edit
              </button>
            ) : (
              <>
                <button
                  type="button"
                  className="dg-btn"
                  onClick={() => {
                    setContent(originalContent);
                    setMode("view");
                    setError("");
                  }}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className="dg-btn-primary"
                  onClick={handleSave}
                  disabled={saving || content === originalContent}
                >
                  {saving ? "Validating & Saving..." : "Approve & Save"}
                </button>
              </>
            )}
            <button
              type="button"
              aria-label="Close modal"
              onClick={onClose}
              className="w-7 h-7 inline-flex items-center justify-center rounded border border-outline text-on-surface-muted hover:bg-surface-container-high"
            >
              <span className="material-symbols-outlined text-[16px]">close</span>
            </button>
          </div>
        </div>

        {error && (
          <div className="mx-4 mt-3 px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs">
            {error}
          </div>
        )}
        {notice && (
          <div className="mx-4 mt-3 px-3 py-2 rounded border border-status-active/40 bg-status-active-bg text-on-status-active-bg text-xs">
            {notice}
          </div>
        )}

        <div className="p-4 flex-1 overflow-auto">
          {loading ? (
            <div className="text-xs text-on-surface-subtle">Loading DITA XML...</div>
          ) : mode === "edit" ? (
            <textarea
              value={content}
              onChange={(e) => setContent(e.target.value)}
              rows={22}
              className="w-full h-full min-h-[420px] p-3 rounded border border-outline bg-surface-container font-mono text-xs text-on-surface focus:outline-none focus:border-primary"
            />
          ) : (
            <pre className="p-3 rounded border border-outline bg-surface-container font-mono text-xs text-on-surface overflow-x-auto whitespace-pre-wrap leading-relaxed">
              {content}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
}
