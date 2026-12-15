import React, { useRef, useState } from "react";
import { apiPostJson } from "../api.js";
import FolderBrowserModal from "../components/FolderBrowserModal.jsx";
import ProviderConnectPanel from "../components/ProviderConnectPanel.jsx";
import { useFolderBrowser } from "../hooks/useFolderBrowser.js";
import { useOnboardingStatus } from "../hooks/useOnboardingStatus.js";

export default function OnboardingPage({ onNavigate }) {
  const [providerMode, setProviderMode] = useState("local");
  const [panelOpen, setPanelOpen] = useState(true);
  const [repoUrl, setRepoUrl] = useState("");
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

  const [connecting, setConnecting] = useState(false);
  const [indexing, setIndexing] = useState(false);
  const [indexResult, setIndexResult] = useState(null);
  const [error, setError] = useState("");
  const [toast, setToast] = useState(null);

  const repoUrlInputRef = useRef(null);
  const folderInputRef = useRef(null);
  const connectingRef = useRef(false);

  const showToast = (type, message) => {
    setToast({ type, message });
    if (type === "error" || type === "warning") {
      setError(message);
    } else {
      setError("");
    }
  };

  const {
    status,
    selectedFolder,
    setSelectedFolder,
    refreshStatus,
  } = useOnboardingStatus((msg) => showToast("error", msg));

  const {
    browseOpen,
    browseLoading,
    browseData,
    highlightedFolder,
    setHighlightedFolder,
    activeModalFolder,
    loadBrowse,
    closePickerModal,
    closeModalOnConnect,
  } = useFolderBrowser((msg) => showToast("error", msg));

  const handleOpenPickerModal = () => {
    loadBrowse(selectedFolder || "");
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
      closeModalOnConnect();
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
      await refreshStatus();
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
      await refreshStatus();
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

      <FolderBrowserModal
        open={browseOpen}
        browseData={browseData}
        highlightedFolder={highlightedFolder}
        activeModalFolder={activeModalFolder}
        connecting={connecting}
        onHighlightFolder={setHighlightedFolder}
        onNavigateFolder={loadBrowse}
        onClose={closePickerModal}
        onConfirm={handleConfirmBrowseSelection}
      />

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

        <ProviderConnectPanel
          open={panelOpen}
          providerMode={providerMode}
          providerLabel={providerLabel}
          repoUrl={repoUrl}
          onChangeRepoUrl={setRepoUrl}
          branch={branch}
          onChangeBranch={setBranch}
          selectedFolder={selectedFolder}
          onChangeSelectedFolder={setSelectedFolder}
          connecting={connecting}
          browseLoading={browseLoading}
          repoUrlInputRef={repoUrlInputRef}
          folderInputRef={folderInputRef}
          onHide={() => setPanelOpen(false)}
          onConnect={handleConnect}
          onOpenPickerModal={handleOpenPickerModal}
        />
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
