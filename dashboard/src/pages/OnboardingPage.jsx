import React, { useEffect, useRef, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";

export default function OnboardingPage({ onNavigate }) {
  const [providerMode, setProviderMode] = useState("local");
  const [panelOpen, setPanelOpen] = useState(true);
  const [repoUrl, setRepoUrl] = useState("");
  const [selectedFolder, setSelectedFolder] = useState("");
  const [repoSearch, setRepoSearch] = useState("");
  const [selectedRepo, setSelectedRepo] = useState("active-workspace");
  const [branch, setBranch] = useState("main");
  const [docsFolder, setDocsFolder] = useState("/docs");
  const [enableBot, setEnableBot] = useState(true);
  const [enableDitaOt, setEnableDitaOt] = useState(false);
  const [ditaOtPath, setDitaOtPath] = useState("/opt/dita-ot");
  const [enableFederation, setEnableFederation] = useState(false);
  const [secondRepo, setSecondRepo] = useState("");
  const [showSecondRepo, setShowSecondRepo] = useState(false);
  const [enableEmbeddings, setEnableEmbeddings] = useState(true);

  const [browseOpen, setBrowseOpen] = useState(false);
  const [browseLoading, setBrowseLoading] = useState(false);
  const [browseData, setBrowseData] = useState(null);
  const [highlightedFolder, setHighlightedFolder] = useState("");

  const [status, setStatus] = useState(null);
  const [connecting, setConnecting] = useState(false);
  const [indexing, setIndexing] = useState(false);
  const [indexResult, setIndexResult] = useState(null);
  const [error, setError] = useState("");
  const [toast, setToast] = useState(null);

  const repoUrlInputRef = useRef(null);
  const folderInputRef = useRef(null);
  const browseReqIdRef = useRef(0);
  const connectingRef = useRef(false);

  const showToast = (type, message) => {
    setToast({ type, message });
    if (type === "error") {
      setError(message);
    } else if (type === "warning") {
      setError(message);
    } else {
      setError("");
    }
  };

  useEffect(() => {
    apiGet("/onboarding/status")
      .then((res) => {
        setStatus(res);
        if (res?.repo_path) {
          setSelectedFolder((prev) => prev || res.repo_path);
        }
      })
      .catch((err) => {
        showToast("error", err?.message || "Failed to load workspace onboarding status.");
      });
  }, []);

  const loadBrowse = async (targetPath = "") => {
    const reqId = ++browseReqIdRef.current;
    setBrowseLoading(true);
    try {
      const startPath = String(targetPath ?? "").trim();
      const data = await apiGet(
        "/onboarding/browse",
        startPath ? { path: startPath } : {}
      );
      if (reqId !== browseReqIdRef.current) return;
      setBrowseData(data);
      setHighlightedFolder("");
      setBrowseOpen(true);
    } catch (err) {
      if (reqId !== browseReqIdRef.current) return;
      showToast("error", err?.message || "Failed to browse local folders.");
    } finally {
      if (reqId === browseReqIdRef.current) {
        setBrowseLoading(false);
      }
    }
  };

  const handleOpenPickerModal = () => {
    loadBrowse(selectedFolder || "");
  };

  const handleClosePickerModal = () => {
    browseReqIdRef.current += 1;
    setBrowseLoading(false);
    setBrowseOpen(false);
    setHighlightedFolder("");
  };

  const handleSelectProvider = (mode) => {
    setProviderMode(mode);
    setPanelOpen(true);
    setError("");
    if (mode === "local") {
      setTimeout(() => folderInputRef.current?.focus(), 60);
    } else {
      setTimeout(() => repoUrlInputRef.current?.focus(), 60);
    }
  };

  const handleConnect = async ({ forceLocal = false, overrideLocalPath = "" } = {}) => {
    if (connectingRef.current) return;
    const pathToOpen = String(overrideLocalPath || selectedFolder).trim();
    const isLocalFlow = providerMode === "local" || forceLocal || Boolean(overrideLocalPath);
    if (isLocalFlow && !pathToOpen) {
      showToast("error", "Select a folder first — enter a local path or click Browse Folders.");
      folderInputRef.current?.focus();
      return;
    }
    if (!isLocalFlow && !repoUrl.trim()) {
      showToast(
        "error",
        `Enter a ${providerMode === "gitlab" ? "GitLab" : "GitHub"} repository URL (or owner/repo), or click Open from local.`
      );
      repoUrlInputRef.current?.focus();
      return;
    }

    connectingRef.current = true;
    if (isLocalFlow) {
      setSelectedFolder(pathToOpen);
      setBrowseOpen(false);
      setHighlightedFolder("");
      showToast("info", `Selected ${pathToOpen} — indexing...`);
    }

    setConnecting(true);
    setError("");
    try {
      const res = await apiPostJson("/onboarding/connect", {
        provider: isLocalFlow ? "local" : providerMode,
        local_path: isLocalFlow ? pathToOpen : "",
        repo_url: isLocalFlow ? "" : repoUrl.trim(),
        branch: branch.trim() || "main",
        docs_folder: docsFolder,
      });

      if (res?.empty_dita || res?.connected === false) {
        setIndexResult(res);
        showToast(
          "warning",
          res?.warning || `No DITA files found in ${pathToOpen}. Choose a folder containing .dita or .ditamap files.`
        );
        return;
      }

      setIndexResult(res);
      if (res?.repo_path) {
        setSelectedFolder(res.repo_path);
        setSelectedRepo("active-workspace");
      }
      const updated = await apiGet("/onboarding/status").catch(() => null);
      if (updated) setStatus(updated);
      showToast(
        "success",
        `Connected ${res.provider?.toUpperCase() || "LOCAL"} (${res.topics_count ?? 0} topics, ${res.maps_count ?? 0} maps)`
      );
    } catch (err) {
      showToast("error", err?.message || "Failed to connect repository.");
    } finally {
      connectingRef.current = false;
      setConnecting(false);
    }
  };

  const handleConfirmBrowseSelection = (explicitFolder = "") => {
    if (connectingRef.current) return;
    const chosen = String(
      explicitFolder || highlightedFolder || browseData?.current_path || ""
    ).trim();
    if (!chosen) {
      showToast("error", "Select a folder before clicking Open This Folder.");
      return;
    }
    handleConnect({ forceLocal: true, overrideLocalPath: chosen });
  };

  const repoChoices = [
    {
      id: "active-workspace",
      label: status?.repo_path || "examples/nimbusx-demo",
      meta: `${status?.stats?.topics ?? 0} topics · ${status?.stats?.maps ?? 0} maps`,
      pathValue: status?.repo_path || "examples/nimbusx-demo",
    },
    {
      id: "examples/federation-demo/docs-components",
      label: "examples/federation-demo/docs-components",
      meta: "Shared DITA components",
      pathValue: "examples/federation-demo/docs-components",
    },
  ].filter(
    (r) =>
      !repoSearch.trim() ||
      r.label.toLowerCase().includes(repoSearch.toLowerCase())
  );

  const handleRunIndex = async () => {
    setIndexing(true);
    setError("");
    try {
      const chosen = repoChoices.find((r) => r.id === selectedRepo);
      const res = await apiPostJson("/repo/index", {
        provider: providerMode,
        repo: selectedRepo,
        local_path:
          selectedRepo === "active-workspace"
            ? selectedFolder
            : chosen?.pathValue || selectedRepo,
        branch,
        docs_folder: docsFolder,
        enable_pr_bot: enableBot,
        enable_dita_ot: enableDitaOt,
        dita_ot_path: ditaOtPath,
        enable_federation: enableFederation,
        second_repo: secondRepo,
        enable_embeddings: enableEmbeddings,
      });
      setIndexResult(res);
      if (res?.repo_path) {
        setSelectedFolder(res.repo_path);
      }
      const updated = await apiGet("/onboarding/status").catch(() => null);
      if (updated) setStatus(updated);
      showToast(
        "success",
        `Indexed ${res.topics_count ?? 0} topics and ${res.maps_count ?? 0} maps.`
      );
    } catch (err) {
      showToast("error", err?.message || "Indexing failed");
    } finally {
      setIndexing(false);
    }
  };

  const providerLabel =
    providerMode === "github"
      ? "GitHub Repository"
      : providerMode === "gitlab"
      ? "GitLab Repository"
      : "Local DITA Folder";

  const activeModalFolder = highlightedFolder || browseData?.current_path || "";

  return (
    <div className="max-w-5xl mx-auto space-y-5">
      {toast && (
        <div
          role={toast.type === "error" || toast.type === "warning" ? "alert" : "status"}
          className={`fixed bottom-5 right-5 z-[60] max-w-md px-4 py-3 rounded-lg shadow-lg border flex items-start gap-2.5 text-xs ${
            toast.type === "error" || toast.type === "warning"
              ? "border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg"
              : toast.type === "info"
              ? "border-primary/40 bg-surface text-on-surface"
              : "border-status-active/40 bg-surface text-on-surface"
          }`}
        >
          <span className="material-symbols-outlined text-[16px] shrink-0 mt-0.5">
            {toast.type === "error" || toast.type === "warning"
              ? "warning"
              : toast.type === "info"
              ? "sync"
              : "check_circle"}
          </span>
          <span className="flex-1">{toast.message}</span>
          <button
            type="button"
            aria-label="Dismiss notification"
            onClick={() => setToast(null)}
            className="text-on-surface-subtle hover:text-on-surface"
          >
            ✕
          </button>
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs"
        >
          {error}
        </div>
      )}

      {/* Folder Browser Modal */}
      {browseOpen && browseData && (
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
                onClick={handleClosePickerModal}
                className="dg-btn px-2 py-1 text-xs"
              >
                Cancel
              </button>
            </div>

            <div className="px-4 py-2.5 border-b border-outline bg-surface flex flex-wrap items-center gap-2">
              {browseData.parent_path && (
                <button
                  type="button"
                  onClick={() => loadBrowse(browseData.parent_path)}
                  className="dg-btn px-2.5 py-1 text-xs"
                >
                  Up One Level
                </button>
              )}
              {browseData.workspace_root && (
                <button
                  type="button"
                  onClick={() => loadBrowse(browseData.workspace_root)}
                  className="dg-btn px-2.5 py-1 text-xs"
                >
                  Workspace Root
                </button>
              )}
              {(browseData.drives || []).map((drv) => (
                <button
                  key={drv}
                  type="button"
                  onClick={() => loadBrowse(drv)}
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
                      onClick={() => setHighlightedFolder(entry.path)}
                      onDoubleClick={() => handleConfirmBrowseSelection(entry.path)}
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
                            loadBrowse(entry.path);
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
                  onClick={handleClosePickerModal}
                  className="dg-btn"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={connecting}
                  onClick={() => handleConfirmBrowseSelection("")}
                  className="dg-btn-primary"
                >
                  Open This Folder
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 0A. Welcome */}
      <section className="dg-card space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <span className="text-[11px] font-mono font-semibold uppercase tracking-wider text-primary">
              Onboarding · Step 0A
            </span>
            <h2 className="text-base font-semibold text-on-surface mt-1">
              0A. Welcome to DocGraph
            </h2>
            <p className="text-xs text-on-surface-muted mt-1 max-w-2xl">
              Connect a GitHub/GitLab repository or local DITA folder to build your incremental SQLite knowledge graph.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {[
              { id: "github", label: "Connect GitHub", icon: "code" },
              { id: "gitlab", label: "Connect GitLab", icon: "merge_type" },
              { id: "local", label: "Use Local Folder", icon: "folder_open" },
            ].map((btn) => (
              <button
                key={btn.id}
                type="button"
                data-provider-btn={btn.id}
                onClick={() => handleSelectProvider(btn.id)}
                className={providerMode === btn.id ? "dg-btn-primary" : "dg-btn"}
              >
                <span className="material-symbols-outlined text-[15px]">{btn.icon}</span>
                {btn.label}
              </button>
            ))}
          </div>
        </div>

        {panelOpen && (
          <div
            data-testid="provider-connect-panel"
            className="p-4 rounded border border-outline bg-surface-container space-y-3"
          >
            <div className="flex items-center justify-between gap-2">
              <div className="text-xs font-semibold text-on-surface">{providerLabel} Setup</div>
              <button
                type="button"
                onClick={() => setPanelOpen(false)}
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
                      onChange={(e) => setRepoUrl(e.target.value)}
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
                      onChange={(e) => setBranch(e.target.value)}
                      placeholder="main"
                      className="dg-input font-mono w-full"
                    />
                  </label>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={connecting}
                    onClick={() => handleConnect({ forceLocal: false })}
                    className="dg-btn-primary"
                  >
                    <span className="material-symbols-outlined text-[15px]">cloud_download</span>
                    {connecting ? "Connecting..." : "Clone & Open"}
                  </button>
                  <button
                    type="button"
                    disabled={browseLoading || connecting}
                    onClick={handleOpenPickerModal}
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
                      onChange={(e) => setSelectedFolder(e.target.value)}
                      placeholder="examples/nimbusx-demo or D:\path\to\dita-docs"
                      className="dg-input font-mono w-full"
                    />
                  </label>
                  <button
                    type="button"
                    disabled={connecting}
                    onClick={() => handleConnect({ forceLocal: true })}
                    className="dg-btn-primary"
                  >
                    <span className="material-symbols-outlined text-[15px]">folder_open</span>
                    {connecting ? "Opening..." : "Open Local Folder"}
                  </button>
                  <button
                    type="button"
                    disabled={browseLoading}
                    onClick={handleOpenPickerModal}
                    className="dg-btn"
                  >
                    {browseLoading ? "Opening..." : "Browse Folders"}
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      {/* 0B. Select Repository & Capabilities */}
      <section className="dg-card space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-on-surface">0B. Select Repository</h2>
          <span className="text-[11px] font-mono text-on-surface-subtle">
            Mode: {providerMode}
          </span>
        </div>

        <input
          type="search"
          value={repoSearch}
          onChange={(e) => setRepoSearch(e.target.value)}
          placeholder="Search repos..."
          className="dg-input max-w-sm"
        />

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {repoChoices.map((repo) => (
            <div
              key={repo.id}
              className={`flex items-start justify-between gap-2.5 p-3 rounded border transition-colors ${
                selectedRepo === repo.id
                  ? "border-primary bg-primary-container/40"
                  : "border-outline bg-surface-container hover:bg-surface-container-high"
              }`}
            >
              <label className="flex items-start gap-2.5 cursor-pointer min-w-0 flex-1">
                <input
                  type="radio"
                  name="repoChoice"
                  checked={selectedRepo === repo.id}
                  onChange={() => setSelectedRepo(repo.id)}
                  className="mt-0.5 text-primary focus:ring-primary"
                />
                <div className="min-w-0">
                  <div className="text-xs font-mono font-medium text-on-surface truncate">
                    {repo.label}
                  </div>
                  <div className="text-[11px] text-on-surface-subtle mt-0.5">{repo.meta}</div>
                </div>
              </label>
              <button
                type="button"
                disabled={connecting}
                onClick={() => {
                  setSelectedRepo(repo.id);
                  handleConnect({ forceLocal: true, overrideLocalPath: repo.pathValue });
                }}
                className="dg-btn px-2 py-1 text-[11px] shrink-0"
              >
                Open
              </button>
            </div>
          ))}
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <label className="block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
              Branch
            </span>
            <select
              value={branch}
              onChange={(e) => setBranch(e.target.value)}
              className="dg-select w-full"
            >
              <option value="main">main</option>
              <option value="develop">develop</option>
            </select>
          </label>
          <label className="block sm:col-span-2">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
              Docs folder
            </span>
            <input
              type="text"
              value={docsFolder}
              onChange={(e) => setDocsFolder(e.target.value)}
              className="dg-input font-mono"
            />
          </label>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-2 border-t border-outline">
          <label className="flex items-center gap-2 text-xs text-on-surface cursor-pointer">
            <input
              type="checkbox"
              checked={enableBot}
              onChange={(e) => setEnableBot(e.target.checked)}
              className="rounded border-outline text-primary focus:ring-primary"
            />
            Enable PR Bot
          </label>

          <label className="flex items-center gap-2 text-xs text-on-surface cursor-pointer">
            <input
              type="checkbox"
              checked={enableEmbeddings}
              onChange={(e) => setEnableEmbeddings(e.target.checked)}
              className="rounded border-outline text-primary focus:ring-primary"
            />
            Enable Semantic Embeddings (Ollama nomic-embed-text)
          </label>

          <div className="flex items-center gap-2">
            <label className="flex items-center gap-2 text-xs text-on-surface cursor-pointer shrink-0">
              <input
                type="checkbox"
                checked={enableDitaOt}
                onChange={(e) => setEnableDitaOt(e.target.checked)}
                className="rounded border-outline text-primary focus:ring-primary"
              />
              Enable DITA-OT Build Check
            </label>
            <input
              type="text"
              value={ditaOtPath}
              onChange={(e) => setDitaOtPath(e.target.value)}
              placeholder="/opt/dita-ot"
              className="dg-input font-mono"
            />
          </div>

          <div className="flex items-center justify-between gap-2">
            <label className="flex items-center gap-2 text-xs text-on-surface cursor-pointer">
              <input
                type="checkbox"
                checked={enableFederation}
                onChange={(e) => setEnableFederation(e.target.checked)}
                className="rounded border-outline text-primary focus:ring-primary"
              />
              Enable Federation
            </label>
            <button
              type="button"
              className="dg-btn"
              onClick={() => setShowSecondRepo((v) => !v)}
            >
              + Add second repo
            </button>
          </div>
        </div>

        {showSecondRepo && (
          <div className="p-3 rounded border border-outline bg-surface-container">
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
                Secondary Federated Repository Path
              </span>
              <input
                type="text"
                value={secondRepo}
                onChange={(e) => setSecondRepo(e.target.value)}
                placeholder="../docs-components"
                className="dg-input font-mono"
              />
            </label>
          </div>
        )}

        <div className="flex justify-end pt-2">
          <button
            type="button"
            className="dg-btn-primary"
            onClick={handleRunIndex}
            disabled={indexing}
          >
            <span className="material-symbols-outlined text-[16px]">play_arrow</span>
            {indexing ? "Indexing Repository..." : "Index Workspace Now"}
          </button>
        </div>
      </section>

      {/* 0C & 0D. Progress & Summary */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <section className="dg-card">
          <h2 className="text-sm font-semibold text-on-surface">0C. Indexing Progress</h2>
          <p className="text-xs text-on-surface-muted mt-1">
            {indexing || connecting
              ? "Parsing DITA topics, maps, xrefs, conrefs, and keyrefs..."
              : indexResult?.empty_dita
              ? indexResult.warning || "Selected folder contains 0 DITA topics/maps."
              : indexResult
              ? `Completed full index (${indexResult.files_scanned} files scanned).`
              : status?.indexed
              ? "Active workspace database is already indexed and ready."
              : "Click Index Workspace Now to populate .docgraph/docgraph.db."}
          </p>
          <div className="mt-3 h-2 rounded-full bg-surface-container-high overflow-hidden">
            <div
              className={`h-full transition-all ${
                indexing || connecting
                  ? "w-2/3 bg-primary animate-pulse"
                  : indexResult?.empty_dita
                  ? "w-1/4 bg-status-deprecated"
                  : indexResult || status?.indexed
                  ? "w-full bg-status-active"
                  : "w-1/6 bg-outline-variant"
              }`}
            />
          </div>
        </section>

        <section className="dg-card flex flex-col justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-on-surface">
              0D. Indexed! Here&apos;s what we found
            </h2>
            <div className="grid grid-cols-4 gap-2 mt-3 text-center">
              <div className="p-2 rounded bg-surface-container border border-outline">
                <div className="text-sm font-semibold font-mono tabular-nums text-on-surface">
                  {indexResult?.topics_count ?? status?.stats?.topics ?? 0}
                </div>
                <div className="text-[10px] text-on-surface-subtle uppercase">Topics</div>
              </div>
              <div className="p-2 rounded bg-surface-container border border-outline">
                <div className="text-sm font-semibold font-mono tabular-nums text-on-surface">
                  {indexResult?.maps_count ?? status?.stats?.maps ?? 0}
                </div>
                <div className="text-[10px] text-on-surface-subtle uppercase">Maps</div>
              </div>
              <div className="p-2 rounded bg-surface-container border border-outline">
                <div className="text-sm font-semibold font-mono tabular-nums text-on-surface">
                  {indexResult?.edges_count ?? status?.stats?.edges ?? 0}
                </div>
                <div className="text-[10px] text-on-surface-subtle uppercase">Edges</div>
              </div>
              <div className="p-2 rounded bg-surface-container border border-outline">
                <div className="text-sm font-semibold font-mono tabular-nums text-on-surface">
                  {status?.stats?.keys ?? 0}
                </div>
                <div className="text-[10px] text-on-surface-subtle uppercase">Keys</div>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => onNavigate && onNavigate("GraphExplorer")}
              className="dg-btn-primary"
            >
              Go to Graph Explorer
            </button>
            <button
              type="button"
              onClick={() => onNavigate && onNavigate("HealthPage")}
              className="dg-btn"
            >
              Go to Health
            </button>
          </div>
        </section>
      </div>
    </div>
  );
}
