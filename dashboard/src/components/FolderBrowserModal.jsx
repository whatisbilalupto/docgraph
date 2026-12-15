import React from "react";

export default function FolderBrowserModal({
  open,
  browseData,
  highlightedFolder,
  activeModalFolder,
  connecting,
  onHighlightFolder,
  onNavigateFolder,
  onClose,
  onConfirm,
}) {
  if (!open || !browseData) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Select Local Folder"
      data-testid="local-folder-browser"
      className="fixed inset-0 z-50 bg-slate-950/60 flex items-center justify-center p-4"
    >
      <div className="w-full max-w-2xl rounded-lg border border-outline bg-surface shadow-2xl overflow-hidden flex flex-col max-h-[82vh]">
        <div className="px-4 py-3 border-b border-outline flex items-center justify-between gap-2 bg-surface-container">
          <div>
            <h3 className="text-sm font-semibold text-on-surface">
              Select Local Folder
            </h3>
            <p className="text-[11px] text-on-surface-subtle">
              Click a folder to highlight it, or double-click / click Open This Folder to select and index.
            </p>
          </div>
          <button
            type="button"
            aria-label="Close folder browser"
            onClick={onClose}
            className="dg-btn px-2 py-1 text-xs"
          >
            Cancel
          </button>
        </div>

        <div className="px-4 py-2.5 border-b border-outline bg-surface flex flex-wrap items-center gap-2">
          {browseData.parent_path && (
            <button
              type="button"
              onClick={() => onNavigateFolder(browseData.parent_path)}
              className="dg-btn px-2.5 py-1 text-xs"
            >
              Up One Level
            </button>
          )}
          {browseData.workspace_root && (
            <button
              type="button"
              onClick={() => onNavigateFolder(browseData.workspace_root)}
              className="dg-btn px-2.5 py-1 text-xs"
            >
              Workspace Root
            </button>
          )}
          {(browseData.drives || []).map((drv) => (
            <button
              key={drv}
              type="button"
              onClick={() => onNavigateFolder(drv)}
              className="dg-btn px-2 py-1 text-[11px] font-mono"
            >
              {drv}
            </button>
          ))}
        </div>

        <div className="px-4 py-2 border-b border-outline bg-surface-container/60 text-xs font-mono text-on-surface-muted truncate">
          Folder: {browseData.current_path}
        </div>

        <div className="flex-1 overflow-y-auto divide-y divide-outline">
          {(browseData.entries || []).length === 0 ? (
            <div className="p-4 text-xs text-on-surface-subtle">
              No subfolders inside this directory.
            </div>
          ) : (
            browseData.entries.map((entry) => {
              const isHighlighted = highlightedFolder === entry.path;
              return (
                <div
                  key={entry.path}
                  onClick={() => onHighlightFolder(entry.path)}
                  onDoubleClick={() => onConfirm(entry.path)}
                  className={`flex items-center justify-between gap-2 px-4 py-2 text-xs cursor-pointer transition-colors ${
                    isHighlighted
                      ? "bg-primary-container/60 text-on-surface ring-1 ring-inset ring-primary"
                      : "hover:bg-surface-container text-on-surface"
                  }`}
                >
                  <div className="flex items-center gap-2 min-w-0 flex-1 font-mono">
                    <span className="material-symbols-outlined text-[16px] text-primary shrink-0">
                      folder
                    </span>
                    <span className="truncate font-medium">{entry.name}</span>
                    {entry.has_git && (
                      <span className="px-1.5 py-0.5 rounded bg-surface-container-high text-[10px] text-on-surface-subtle">
                        git
                      </span>
                    )}
                    {entry.dita_count > 0 && (
                      <span className="px-1.5 py-0.5 rounded bg-primary-container text-[10px] text-primary">
                        {entry.dita_count} dita
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onNavigateFolder(entry.path);
                      }}
                      className="dg-btn px-2 py-0.5 text-[11px]"
                    >
                      Open &gt;
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>

        <div className="px-4 py-3 border-t border-outline bg-surface-container flex flex-wrap items-center justify-between gap-3">
          <div className="text-[11px] font-mono text-on-surface-muted truncate flex-1">
            Selected: {activeModalFolder}
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={onClose}
              className="dg-btn"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={connecting}
              onClick={() => onConfirm("")}
              className="dg-btn-primary"
            >
              Open This Folder
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
