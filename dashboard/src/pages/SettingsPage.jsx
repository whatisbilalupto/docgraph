import React, { useEffect, useRef, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";
import { isOfflineProvider } from "../api/docgraphClient.ts";
import FolderBrowserModal from "../components/FolderBrowserModal.jsx";
import ProviderConnectPanel from "../components/ProviderConnectPanel.jsx";
import { useFolderBrowser } from "../hooks/useFolderBrowser.js";
import { useOnboardingStatus } from "../hooks/useOnboardingStatus.js";
import { useDocGraph } from "../store/DocGraphContext.jsx";

const LOCAL_PROVIDERS = [
  { id: "ollama", label: "Ollama", defaultUrl: "http://localhost:11434/v1", defaultModel: "llama3.1:8b" },
  { id: "lm_studio", label: "LM Studio", defaultUrl: "http://localhost:1234/v1", defaultModel: "local-model" },
  { id: "vllm", label: "vLLM", defaultUrl: "http://localhost:8001/v1", defaultModel: "meta-llama/Llama-3.1-8B-Instruct" },
  { id: "rule-based", label: "Rule-based Offline", defaultUrl: "", defaultModel: "none" },
];

const CLOUD_PROVIDERS = [
  { id: "openai", label: "OpenAI", defaultUrl: "https://api.openai.com/v1", defaultModel: "gpt-4o-mini" },
  { id: "anthropic", label: "Anthropic", defaultUrl: "https://api.anthropic.com/v1", defaultModel: "claude-3-5-sonnet-latest" },
  { id: "gemini", label: "Gemini", defaultUrl: "https://generativelanguage.googleapis.com/v1beta/openai", defaultModel: "gemini-2.0-flash" },
];

const PROVIDERS = [...LOCAL_PROVIDERS, ...CLOUD_PROVIDERS];

const MCP_READER_CONFIG = JSON.stringify(
  {
    mcpServers: {
      "docgraph-reader": {
        command: "python",
        args: ["-m", "docgraph.mcp.server", "--profile", "reader"],
        env: {
          DOCGRAPH_MCP_MODE: "read-only",
          DOCGRAPH_REPO: ".",
        },
      },
    },
  },
  null,
  2
);

const MCP_AUTHORING_CONFIG = JSON.stringify(
  {
    mcpServers: {
      "docgraph-authoring": {
        command: "python",
        args: ["-m", "docgraph.mcp.server", "--profile", "authoring"],
        env: {
          DOCGRAPH_MCP_MODE: "authoring",
          DOCGRAPH_REQUIRE_APPROVAL: "true",
          DOCGRAPH_REPO: ".",
        },
      },
    },
  },
  null,
  2
);

const TABS = [
  { id: "Connect", label: "Repository Connect" },
  { id: "LLM", label: "LLM & Offline" },
  { id: "MCP", label: "Dual MCP Config" },
  { id: "DITA-OT", label: "DITA-OT" },
  { id: "RBAC", label: "RBAC" },
];

export default function SettingsPage({ initialTab = "LLM" }) {
  const { setLlmStatus, setRepoMeta } = useDocGraph();
  const [subTab, setSubTab] = useState(initialTab);

  useEffect(() => {
    if (initialTab && TABS.some((t) => t.id === initialTab)) {
      setSubTab(initialTab);
    }
  }, [initialTab]);

  // Connect Repo state
  const [providerMode, setProviderMode] = useState("local");
  const [panelOpen, setPanelOpen] = useState(true);
  const [repoUrl, setRepoUrl] = useState("");
  const [branch, setBranch] = useState("main");
  const [connecting, setConnecting] = useState(false);
  const [indexing, setIndexing] = useState(false);
  const [indexResult, setIndexResult] = useState(null);
  const repoUrlInputRef = useRef(null);
  const folderInputRef = useRef(null);

  // LLM state
  const [provider, setProvider] = useState("ollama");
  const [baseUrl, setBaseUrl] = useState("http://localhost:11434/v1");
  const [model, setModel] = useState("llama3.1:8b");
  const [temperature, setTemperature] = useState(0.1);
  const [apiKey, setApiKey] = useState("");

  // DITA-OT & RBAC state
  const [ditaOtConfig, setDitaOtConfig] = useState({
    dita_ot_path: "${DITA_OT_HOME}",
    default_format: "html5",
    timeout_seconds: 300,
    max_parallel_builds: 2,
  });
  const [rbacUsersText, setRbacUsersText] = useState("alice: writer\nbob: lead\ncarol: admin");
  const [blockSelfApproval, setBlockSelfApproval] = useState(true);

  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  const { status, selectedFolder, setSelectedFolder, refreshStatus } =
    useOnboardingStatus((msg) => setErrorMsg(msg));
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
  } = useFolderBrowser((msg) => setErrorMsg(msg));

  useEffect(() => {
    apiGet("/settings/llm")
      .then((d) => {
        if (d.provider) setProvider(isOfflineProvider(d.provider) ? "rule-based" : d.provider);
        if (d.base_url !== undefined) setBaseUrl(d.base_url);
        if (d.model !== undefined) setModel(d.model);
        if (d.temperature !== undefined) setTemperature(Number(d.temperature));
      })
      .catch(() => {});

    apiGet("/settings/dita-ot").then((d) => setDitaOtConfig(d)).catch(() => {});
    apiGet("/settings/rbac")
      .then((d) => {
        if (d.users) {
          setRbacUsersText(
            Object.entries(d.users)
              .map(([u, r]) => `${u}: ${r}`)
              .join("\n")
          );
        }
        if (d.block_self_approval !== undefined) setBlockSelfApproval(Boolean(d.block_self_approval));
      })
      .catch(() => {});
  }, []);

  const clearFeedback = () => {
    setStatusMsg("");
    setErrorMsg("");
  };

  const handleConnect = async ({ forceLocal = false, overrideLocalPath = "" } = {}) => {
    const pathToOpen = String(overrideLocalPath || selectedFolder).trim();
    const isLocalFlow = providerMode === "local" || forceLocal || Boolean(overrideLocalPath);
    if (isLocalFlow && !pathToOpen) {
      setErrorMsg("Choose a DITA folder path or click Browse Folders.");
      return;
    }
    if (!isLocalFlow && !repoUrl.trim()) {
      setErrorMsg(`Enter a ${providerMode === "gitlab" ? "GitLab" : "GitHub"} repository URL.`);
      return;
    }
    if (isLocalFlow) {
      setSelectedFolder(pathToOpen);
      closeModalOnConnect();
    }
    setConnecting(true);
    clearFeedback();
    try {
      const res = await apiPostJson("/onboarding/connect", {
        provider: isLocalFlow ? "local" : providerMode,
        local_path: isLocalFlow ? pathToOpen : "",
        repo_url: isLocalFlow ? "" : repoUrl.trim(),
        branch: branch.trim() || "main",
        docs_folder: "/docs",
      });
      setIndexResult(res);
      if (res?.repo_path) {
        setSelectedFolder(res.repo_path);
        const parts = String(res.repo_path).replace(/\\/g, "/").split("/").filter(Boolean);
        setRepoMeta({
          name: parts[parts.length - 1] || "docgraph",
          topics: res.topics_count ?? 0,
          maps: res.maps_count ?? 0,
          connected: true,
        });
      }
      await refreshStatus();
      setStatusMsg(
        `Connected ${String(res.provider || "local").toUpperCase()} (${res.topics_count ?? 0} topics, ${res.maps_count ?? 0} maps).`
      );
    } catch (err) {
      setErrorMsg(err?.message || "Failed to connect repository.");
    } finally {
      setConnecting(false);
    }
  };

  const handleRunIndex = async () => {
    setIndexing(true);
    clearFeedback();
    try {
      const res = await apiPostJson("/repo/index", {
        provider: providerMode,
        local_path: selectedFolder,
        branch,
        docs_folder: "/docs",
      });
      setIndexResult(res);
      await refreshStatus();
      setStatusMsg(`Indexed ${res.topics_count ?? 0} topics and ${res.maps_count ?? 0} maps.`);
    } catch (err) {
      setErrorMsg(err?.message || "Indexing failed.");
    } finally {
      setIndexing(false);
    }
  };

  const handleSaveLlm = async (e) => {
    e.preventDefault();
    setBusy(true);
    clearFeedback();
    try {
      await apiPostJson("/settings/llm", {
        provider,
        base_url: baseUrl,
        model,
        temperature: Number(temperature),
        api_key: apiKey,
      });
      setLlmStatus({ provider, baseUrl, model });
      setStatusMsg("LLM settings saved.");
    } catch (err) {
      setErrorMsg(err?.message || "Failed to save LLM settings.");
    } finally {
      setBusy(false);
    }
  };

  const handleTestLlm = async () => {
    setBusy(true);
    clearFeedback();
    try {
      const res = await apiPostJson("/settings/llm/test", {
        provider,
        base_url: baseUrl,
        model,
        api_key: apiKey,
      });
      if (res.ok) setStatusMsg(res.message || "LLM connection succeeded.");
      else setErrorMsg(res.message || "LLM connection failed.");
    } catch (err) {
      setErrorMsg(err?.message || "Connection test failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleCopy = async (label, text) => {
    clearFeedback();
    try {
      await navigator.clipboard.writeText(text);
      setStatusMsg(`Copied ${label} JSON configuration.`);
    } catch {
      setErrorMsg("Clipboard access denied.");
    }
  };

  const handleTestBuild = async () => {
    setBusy(true);
    clearFeedback();
    try {
      await apiPostJson("/settings/dita-ot", ditaOtConfig);
      const res = await apiPostJson("/build", {
        rebuild_impacted: true,
        format: ditaOtConfig.default_format || "html5",
      });
      setStatusMsg(res.message || `DITA-OT test build status: ${res.status || "ok"}`);
    } catch (err) {
      setErrorMsg(err?.message || "DITA-OT test build failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveRbac = async () => {
    setBusy(true);
    clearFeedback();
    try {
      const users = {};
      rbacUsersText.split(/\r?\n/).forEach((line) => {
        const [u, r] = line.split(":");
        if (u && r) users[u.trim()] = r.trim().toLowerCase();
      });
      await apiPostJson("/settings/rbac", { users, block_self_approval: blockSelfApproval });
      setStatusMsg("RBAC rules saved.");
    } catch (err) {
      setErrorMsg(err?.message || "Failed to save RBAC rules.");
    } finally {
      setBusy(false);
    }
  };

  const providerLabel =
    providerMode === "github"
      ? "GitHub Repository"
      : providerMode === "gitlab"
      ? "GitLab Repository"
      : "Local DITA Folder";

  return (
    <div className="max-w-4xl space-y-4 mx-auto" data-testid="settings-page">
      <div className="dg-card flex flex-wrap gap-2" role="tablist" aria-label="Settings sections">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={subTab === t.id}
            onClick={() => {
              setSubTab(t.id);
              clearFeedback();
            }}
            className={subTab === t.id ? "dg-btn-primary" : "dg-btn"}
          >
            {t.label}
          </button>
        ))}
      </div>

      {statusMsg && (
        <div role="status" className="px-3 py-2 rounded border border-status-active/40 bg-status-active-bg text-on-status-active-bg text-xs">
          {statusMsg}
        </div>
      )}
      {errorMsg && (
        <div role="alert" className="px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs">
          {errorMsg}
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
        onConfirm={(explicit) => {
          const chosen = String(explicit || highlightedFolder || browseData?.current_path || "").trim();
          if (chosen) handleConnect({ forceLocal: true, overrideLocalPath: chosen });
        }}
      />

      {/* Tab: Repository Connect */}
      {subTab === "Connect" && (
        <div className="dg-card space-y-4" data-testid="settings-connect-panel">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-on-surface">Repository Connect</h2>
              <p className="text-xs text-on-surface-muted mt-0.5">
                Connect a local DITA/MDX folder or GitHub/GitLab repository to populate the knowledge graph.
              </p>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {[
                { id: "github", label: "GitHub", icon: "code" },
                { id: "gitlab", label: "GitLab", icon: "merge_type" },
                { id: "local", label: "Local Folder", icon: "folder_open" },
              ].map((btn) => (
                <button
                  key={btn.id}
                  type="button"
                  data-provider-btn={btn.id}
                  onClick={() => {
                    setProviderMode(btn.id);
                    setPanelOpen(true);
                  }}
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
            onOpenPickerModal={() => loadBrowse(selectedFolder || "")}
          />

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-2 border-t border-outline text-center">
            {[
              ["Topics", indexResult?.topics_count ?? status?.stats?.topics ?? 0],
              ["Maps", indexResult?.maps_count ?? status?.stats?.maps ?? 0],
              ["Edges", indexResult?.edges_count ?? status?.stats?.edges ?? 0],
              ["Keys", status?.stats?.keys ?? 0],
            ].map(([label, val]) => (
              <div key={label} className="p-2 rounded border border-outline bg-surface-container">
                <div className="text-sm font-semibold font-mono tabular-nums text-on-surface">{val}</div>
                <div className="text-[10px] text-on-surface-subtle uppercase">{label}</div>
              </div>
            ))}
          </div>

          <div className="flex justify-end">
            <button type="button" disabled={indexing} onClick={handleRunIndex} className="dg-btn-primary">
              <span className="material-symbols-outlined text-[15px]">refresh</span>
              {indexing ? "Indexing..." : "Re-index Workspace"}
            </button>
          </div>
        </div>
      )}

      {/* Tab: LLM & Offline */}
      {subTab === "LLM" && (
        <form onSubmit={handleSaveLlm} className="dg-card space-y-3">
          <h2 className="text-sm font-semibold text-on-surface">LLM &amp; Offline Configuration</h2>
          <label className="block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Provider</span>
            <select
              aria-label="LLM Provider"
              value={provider}
              onChange={(e) => {
                const p = PROVIDERS.find((x) => x.id === e.target.value);
                setProvider(e.target.value);
                if (p) {
                  setBaseUrl(p.defaultUrl);
                  setModel(p.defaultModel);
                }
              }}
              className="dg-select w-full"
            >
              <optgroup label="Local &amp; Offline">
                {LOCAL_PROVIDERS.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label}
                  </option>
                ))}
              </optgroup>
              <optgroup label="Cloud">
                {CLOUD_PROVIDERS.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label}
                  </option>
                ))}
              </optgroup>
            </select>
          </label>
          {isOfflineProvider(provider) && (
            <div
              data-testid="offline-mode-banner"
              className="px-3 py-2 rounded border border-outline bg-surface-container text-xs text-on-surface-muted"
            >
              Offline mode active (<code>rule-based</code>). DocGraph uses local graph search and deterministic rule checks without calling an external LLM.
            </div>
          )}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Base URL</span>
              <input
                type="text"
                aria-label="Base URL"
                value={baseUrl}
                disabled={isOfflineProvider(provider)}
                onChange={(e) => setBaseUrl(e.target.value)}
                className="dg-input font-mono disabled:opacity-50"
              />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Model</span>
              <input
                type="text"
                aria-label="Model"
                value={model}
                disabled={isOfflineProvider(provider)}
                onChange={(e) => setModel(e.target.value)}
                className="dg-input font-mono disabled:opacity-50"
              />
            </label>
          </div>
          <label className="block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
              Temperature: {temperature}
            </span>
            <input
              type="range"
              min="0"
              max="1"
              step="0.05"
              value={temperature}
              onChange={(e) => setTemperature(Number(e.target.value))}
              className="w-full"
            />
          </label>
          {["openai", "anthropic", "gemini"].includes(provider) && (
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
                API Key (optional runtime override)
              </span>
              <input
                type="password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                className="dg-input font-mono"
              />
            </label>
          )}
          <div className="flex gap-2 pt-1">
            <button type="button" onClick={handleTestLlm} disabled={busy} className="dg-btn">
              Test Connection
            </button>
            <button type="submit" disabled={busy} className="dg-btn-primary">
              Save LLM Config
            </button>
          </div>
        </form>
      )}

      {/* Tab: Dual MCP Config */}
      {subTab === "MCP" && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4" data-testid="dual-mcp-config">
          <div className="dg-card space-y-3">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-on-surface">Reader MCP</h3>
                <p className="text-[11px] text-on-surface-muted">
                  Read-only access for agents: search, graph traversal, Ask AI, and readiness checks.
                </p>
              </div>
              <span className="dg-badge bg-status-active-bg text-on-status-active-bg text-[10px]">
                Read-Only
              </span>
            </div>
            <pre className="p-3 rounded border border-outline bg-surface-container font-mono text-[11px] overflow-x-auto text-on-surface">
              {MCP_READER_CONFIG}
            </pre>
            <button
              type="button"
              onClick={() => handleCopy("Reader MCP", MCP_READER_CONFIG)}
              className="dg-btn w-full"
            >
              Copy Reader Config
            </button>
          </div>

          <div className="dg-card space-y-3">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-on-surface">Authoring MCP</h3>
                <p className="text-[11px] text-on-surface-muted">
                  Gated authoring tools: draft edits, OpenAPI docs generation, and automation runs (approval required).
                </p>
              </div>
              <span className="dg-badge bg-status-review-bg text-on-status-review-bg text-[10px]">
                Approval Gated
              </span>
            </div>
            <pre className="p-3 rounded border border-outline bg-surface-container font-mono text-[11px] overflow-x-auto text-on-surface">
              {MCP_AUTHORING_CONFIG}
            </pre>
            <button
              type="button"
              onClick={() => handleCopy("Authoring MCP", MCP_AUTHORING_CONFIG)}
              className="dg-btn-primary w-full"
            >
              Copy Authoring Config
            </button>
          </div>
        </div>
      )}

      {/* Tab: DITA-OT */}
      {subTab === "DITA-OT" && (
        <div className="dg-card space-y-3">
          <h2 className="text-sm font-semibold text-on-surface">DITA-OT Publishing Bridge</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">DITA-OT Home</span>
              <input
                type="text"
                value={ditaOtConfig.dita_ot_path || ""}
                onChange={(e) => setDitaOtConfig({ ...ditaOtConfig, dita_ot_path: e.target.value })}
                className="dg-input font-mono"
              />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Default Format</span>
              <select
                value={ditaOtConfig.default_format || "html5"}
                onChange={(e) => setDitaOtConfig({ ...ditaOtConfig, default_format: e.target.value })}
                className="dg-select w-full"
              >
                <option value="html5">html5</option>
                <option value="pdf">pdf</option>
              </select>
            </label>
          </div>
          <button type="button" onClick={handleTestBuild} disabled={busy} className="dg-btn-primary">
            Test Build
          </button>
        </div>
      )}

      {/* Tab: RBAC */}
      {subTab === "RBAC" && (
        <div className="dg-card space-y-3">
          <h2 className="text-sm font-semibold text-on-surface">RBAC &amp; Approval Rules</h2>
          <label className="flex items-center gap-2 text-xs text-on-surface cursor-pointer">
            <input
              type="checkbox"
              checked={blockSelfApproval}
              onChange={(e) => setBlockSelfApproval(e.target.checked)}
              className="rounded border-outline text-primary"
            />
            Block self-approval
          </label>
          <label className="block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">
              User Role Assignments (config/rbac.yaml)
            </span>
            <textarea
              rows={4}
              value={rbacUsersText}
              onChange={(e) => setRbacUsersText(e.target.value)}
              className="dg-input font-mono"
            />
          </label>
          <button type="button" onClick={handleSaveRbac} disabled={busy} className="dg-btn-primary">
            Save RBAC Config
          </button>
        </div>
      )}
    </div>
  );
}
