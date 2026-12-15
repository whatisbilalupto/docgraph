import React from "react";

export default function ProviderConnectPanel({
  open,
  providerMode,
  providerLabel,
  repoUrl,
  onChangeRepoUrl,
  branch,
  onChangeBranch,
  selectedFolder,
  onChangeSelectedFolder,
  connecting,
  browseLoading,
  repoUrlInputRef,
  folderInputRef,
  onHide,
  onConnect,
  onOpenPickerModal,
}) {
  if (!open) return null;

  return (
    <div
      data-testid="provider-connect-panel"
      className="p-4 rounded border border-outline bg-surface-container space-y-3"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="text-xs font-semibold text-on-surface">{providerLabel} Setup</div>
        <button
          type="button"
          onClick={onHide}
          className="text-[11px] text-on-surface-subtle hover:text-on-surface"
        >
          Hide
        </button>
      </div>

      {providerMode === "github" || providerMode === "gitlab" ? (
        <div className="space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <label className="block sm:col-span-2">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
                {providerMode === "gitlab"
                  ? "GitLab Repository URL or group/repo"
                  : "GitHub Repository URL or owner/repo"}
              </span>
              <input
                ref={repoUrlInputRef}
                type="text"
                value={repoUrl}
                onChange={(e) => onChangeRepoUrl(e.target.value)}
                placeholder={
                  providerMode === "gitlab"
                    ? "https://gitlab.com/org/dita-docs.git"
                    : "https://github.com/whatisbilalupto/docgraph.git"
                }
                className="dg-input font-mono w-full"
              />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
                Branch
              </span>
              <input
                type="text"
                value={branch}
                onChange={(e) => onChangeBranch(e.target.value)}
                placeholder="main"
                className="dg-input font-mono w-full"
              />
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={connecting}
              onClick={() => onConnect({ forceLocal: false })}
              className="dg-btn-primary"
            >
              <span className="material-symbols-outlined text-[15px]">cloud_download</span>
              {connecting ? "Connecting..." : "Clone & Open"}
            </button>
            <button
              type="button"
              disabled={browseLoading || connecting}
              onClick={onOpenPickerModal}
              className="dg-btn"
            >
              <span className="material-symbols-outlined text-[15px]">folder_open</span>
              {browseLoading ? "Loading Folders..." : "Open from local"}
            </button>
          </div>
        </div>
      ) : (
        <div className="space-y-3">
          <div className="flex flex-wrap items-end gap-2">
            <label className="block flex-1 min-w-[240px]">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
                Local Folder Path
              </span>
              <input
                ref={folderInputRef}
                type="text"
                value={selectedFolder}
                onChange={(e) => onChangeSelectedFolder(e.target.value)}
                placeholder="examples/nimbusx-demo or D:\path\to\dita-docs"
                className="dg-input font-mono w-full"
              />
            </label>
            <button
              type="button"
              disabled={connecting}
              onClick={() => onConnect({ forceLocal: true })}
              className="dg-btn-primary"
            >
              <span className="material-symbols-outlined text-[15px]">folder_open</span>
              {connecting ? "Opening..." : "Open Local Folder"}
            </button>
            <button
              type="button"
              disabled={browseLoading}
              onClick={onOpenPickerModal}
              className="dg-btn"
            >
              {browseLoading ? "Opening..." : "Browse Folders"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
