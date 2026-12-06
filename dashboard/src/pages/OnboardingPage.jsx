import React, { useEffect, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";

export default function OnboardingPage({ onNavigate }) {
  const [providerMode, setProviderMode] = useState("local");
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

  const [status, setStatus] = useState(null);
  const [indexing, setIndexing] = useState(false);
  const [indexResult, setIndexResult] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    apiGet("/onboarding/status")
      .then((res) => setStatus(res))
      .catch(() => {});
  }, []);

  const repoChoices = [
    {
      id: "active-workspace",
      label: status?.repo_path || "examples/nimbusx-demo",
      meta: `${status?.stats?.topics ?? 0} topics · ${status?.stats?.maps ?? 0} maps`,
    },
    {
      id: "docs-components",
      label: "examples/federation-demo/docs-components",
      meta: "Shared DITA components",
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
      const res = await apiPostJson("/repo/index", {
        provider: providerMode,
        repo: selectedRepo,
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
      const updated = await apiGet("/onboarding/status").catch(() => null);
      if (updated) setStatus(updated);
    } catch (err) {
      setError(err.message || "Indexing failed");
    } finally {
      setIndexing(false);
    }
  };

  return (
    <div className="max-w-5xl mx-auto space-y-5">
      {error && (
        <div className="px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs">
          {error}
        </div>
      )}

      {/* 0A. Welcome */}
      <section className="dg-card">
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
                onClick={() => setProviderMode(btn.id)}
                className={providerMode === btn.id ? "dg-btn-primary" : "dg-btn"}
              >
                <span className="material-symbols-outlined text-[15px]">{btn.icon}</span>
                {btn.label}
              </button>
            ))}
          </div>
        </div>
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
            <label
              key={repo.id}
              className={`flex items-start gap-2.5 p-3 rounded border cursor-pointer transition-colors ${
                selectedRepo === repo.id
                  ? "border-primary bg-primary-container/40"
                  : "border-outline bg-surface-container hover:bg-surface-container-high"
              }`}
            >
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
            {indexing
              ? "Parsing DITA topics, maps, xrefs, conrefs, and keyrefs..."
              : indexResult
              ? `Completed full index (${indexResult.files_scanned} files scanned).`
              : status?.indexed
              ? "Active workspace database is already indexed and ready."
              : "Click Index Workspace Now to populate .docgraph/docgraph.db."}
          </p>
          <div className="mt-3 h-2 rounded-full bg-surface-container-high overflow-hidden">
            <div
              className={`h-full transition-all ${
                indexing
                  ? "w-2/3 bg-primary animate-pulse"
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
