import React, { useEffect, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";
import { isOfflineProvider } from "../api/docgraphClient.ts";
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

export default function SettingsPage() {
  const { setLlmStatus } = useDocGraph();
  const [subTab, setSubTab] = useState("LLM");

  // LLM state
  const [provider, setProvider] = useState("ollama");
  const [baseUrl, setBaseUrl] = useState("http://localhost:11434/v1");
  const [model, setModel] = useState("llama3.1:8b");
  const [temperature, setTemperature] = useState(0.1);
  const [apiKey, setApiKey] = useState("");

  // Embeddings state
  const [embProvider, setEmbProvider] = useState("ollama");
  const [embBaseUrl, setEmbBaseUrl] = useState("http://localhost:11434");
  const [embModel, setEmbModel] = useState("nomic-embed-text");
  const [embThreshold, setEmbThreshold] = useState(0.85);

  // RBAC, Bot, DITA-OT state
  const [rbacUsersText, setRbacUsersText] = useState("alice: writer\nbob: lead\ncarol: admin");
  const [blockSelfApproval, setBlockSelfApproval] = useState(true);
  const [botConfig, setBotConfig] = useState({ max_pr_files: 50, timeout_seconds: 120, dashboard_base_url: "http://localhost:5173" });
  const [ditaOtConfig, setDitaOtConfig] = useState({ dita_ot_path: "${DITA_OT_HOME}", default_format: "html5", timeout_seconds: 300, max_parallel_builds: 2 });

  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  useEffect(() => {
    apiGet("/settings/llm")
      .then((d) => {
        if (d.provider) setProvider(isOfflineProvider(d.provider) ? "rule-based" : d.provider);
        if (d.base_url !== undefined) setBaseUrl(d.base_url);
        if (d.model !== undefined) setModel(d.model);
        if (d.temperature !== undefined) setTemperature(Number(d.temperature));
      })
      .catch(() => {});

    apiGet("/settings/embeddings")
      .then((d) => {
        if (d.provider) setEmbProvider(d.provider);
        if (d.base_url !== undefined) setEmbBaseUrl(d.base_url);
        if (d.model !== undefined) setEmbModel(d.model);
        if (d.threshold !== undefined) setEmbThreshold(Number(d.threshold));
      })
      .catch(() => {});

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

    apiGet("/settings/bot").then((d) => setBotConfig(d)).catch(() => {});
    apiGet("/settings/dita-ot").then((d) => setDitaOtConfig(d)).catch(() => {});
  }, []);

  const clearFeedback = () => {
    setStatusMsg("");
    setErrorMsg("");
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
      setErrorMsg(err.message || "Failed to save LLM settings");
    } finally {
      setBusy(false);
    }
  };

  const handleTestLlm = async () => {
    setBusy(true);
    clearFeedback();
    try {
      const res = await apiPostJson("/settings/llm/test", { provider, base_url: baseUrl, model, api_key: apiKey });
      if (res.ok) setStatusMsg(res.message || "LLM connection succeeded.");
      else setErrorMsg(res.message || "LLM connection failed.");
    } catch (err) {
      setErrorMsg(err.message || "Connection test failed");
    } finally {
      setBusy(false);
    }
  };

  const handleReindexEmbeddings = async () => {
    setBusy(true);
    clearFeedback();
    try {
      await apiPostJson("/settings/embeddings", {
        provider: embProvider,
        base_url: embBaseUrl,
        model: embModel,
        threshold: Number(embThreshold),
      });
      const res = await apiPostJson("/embed/reindex", {});
      setStatusMsg(res.message || `Re-indexed ${res.indexed ?? 0} topic embeddings.`);
    } catch (err) {
      setErrorMsg(err.message || "Re-index failed");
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
      setStatusMsg("RBAC rules saved to config/rbac.yaml.");
    } catch (err) {
      setErrorMsg(err.message || "Failed to save RBAC rules");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveBot = async () => {
    setBusy(true);
    clearFeedback();
    try {
      await apiPostJson("/settings/bot", botConfig);
      setStatusMsg("Bot non-secret settings saved.");
    } catch (err) {
      setErrorMsg(err.message || "Failed to save Bot settings");
    } finally {
      setBusy(false);
    }
  };

  const handleTestBuild = async () => {
    setBusy(true);
    clearFeedback();
    try {
      await apiPostJson("/settings/dita-ot", ditaOtConfig);
      const res = await apiPostJson("/build", { rebuild_impacted: true, format: ditaOtConfig.default_format || "html5" });
      setStatusMsg(res.message || `DITA-OT test build status: ${res.status || "ok"}`);
    } catch (err) {
      setErrorMsg(err.message || "DITA-OT test build failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="max-w-3xl space-y-4">
      <div className="dg-card flex flex-wrap gap-2" role="tablist" aria-label="Settings sections">
        {["LLM", "Embeddings", "RBAC", "Bot", "DITA-OT"].map((t) => (
          <button
            key={t}
            type="button"
            role="tab"
            aria-selected={subTab === t}
            onClick={() => {
              setSubTab(t);
              clearFeedback();
            }}
            className={subTab === t ? "dg-btn-primary" : "dg-btn"}
          >
            {t}
          </button>
        ))}
      </div>

      {statusMsg && (
        <div className="px-3 py-2 rounded border border-status-active/40 bg-status-active-bg text-on-status-active-bg text-xs">
          {statusMsg}
        </div>
      )}
      {errorMsg && (
        <div className="px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs">
          {errorMsg}
        </div>
      )}

      {subTab === "LLM" && (
        <form onSubmit={handleSaveLlm} className="dg-card space-y-3">
          <h2 className="text-sm font-semibold text-on-surface">LLM Configuration</h2>
          <label className="block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Provider</span>
            <select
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
            <div className="px-3 py-2 rounded border border-outline bg-surface-container text-xs text-on-surface-muted">
              Offline mode active. DocGraph uses local graph search and rule-based checks without calling an external LLM.
            </div>
          )}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Base URL</span>
              <input type="text" value={baseUrl} disabled={isOfflineProvider(provider)} onChange={(e) => setBaseUrl(e.target.value)} className="dg-input font-mono disabled:opacity-50" />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Model</span>
              <input type="text" value={model} disabled={isOfflineProvider(provider)} onChange={(e) => setModel(e.target.value)} className="dg-input font-mono disabled:opacity-50" />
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
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">API Key (optional runtime override)</span>
              <input type="password" value={apiKey} onChange={(e) => setApiKey(e.target.value)} className="dg-input font-mono" />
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

      {subTab === "Embeddings" && (
        <div className="dg-card space-y-3">
          <h2 className="text-sm font-semibold text-on-surface">Embeddings</h2>
          <p className="text-xs text-on-surface-muted font-mono">
            Local setup: ollama pull nomic-embed-text · ollama pull llama3.1:8b
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Provider</span>
              <select value={embProvider} onChange={(e) => setEmbProvider(e.target.value)} className="dg-select w-full">
                <option value="ollama">Ollama (nomic-embed-text)</option>
                <option value="lm_studio">LM Studio</option>
                <option value="openai">OpenAI (OPENAI_API_KEY env)</option>
              </select>
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Model</span>
              <input type="text" value={embModel} onChange={(e) => setEmbModel(e.target.value)} className="dg-input font-mono" />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Base URL</span>
              <input type="text" value={embBaseUrl} onChange={(e) => setEmbBaseUrl(e.target.value)} className="dg-input font-mono" />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Threshold</span>
              <input type="number" step="0.01" min="0.5" max="0.99" value={embThreshold} onChange={(e) => setEmbThreshold(Number(e.target.value))} className="dg-input font-mono" />
            </label>
          </div>
          <div className="flex gap-2">
            <button type="button" onClick={handleReindexEmbeddings} disabled={busy} className="dg-btn-primary">
              Re-index Embeddings
            </button>
          </div>
        </div>
      )}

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
            <textarea rows={4} value={rbacUsersText} onChange={(e) => setRbacUsersText(e.target.value)} className="dg-input font-mono" />
          </label>
          <button type="button" onClick={handleSaveRbac} disabled={busy} className="dg-btn-primary">
            Save RBAC Config
          </button>
        </div>
      )}

      {subTab === "Bot" && (
        <div className="dg-card space-y-3">
          <h2 className="text-sm font-semibold text-on-surface">PR Bot</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Max PR Files</span>
              <input type="number" value={botConfig.max_pr_files ?? 50} onChange={(e) => setBotConfig({ ...botConfig, max_pr_files: Number(e.target.value) })} className="dg-input font-mono" />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Timeout (sec)</span>
              <input type="number" value={botConfig.timeout_seconds ?? 120} onChange={(e) => setBotConfig({ ...botConfig, timeout_seconds: Number(e.target.value) })} className="dg-input font-mono" />
            </label>
          </div>
          <button type="button" onClick={handleSaveBot} disabled={busy} className="dg-btn-primary">
            Save Bot Config
          </button>
        </div>
      )}

      {subTab === "DITA-OT" && (
        <div className="dg-card space-y-3">
          <h2 className="text-sm font-semibold text-on-surface">DITA-OT Publishing Bridge</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">DITA-OT Home</span>
              <input type="text" value={ditaOtConfig.dita_ot_path || ""} onChange={(e) => setDitaOtConfig({ ...ditaOtConfig, dita_ot_path: e.target.value })} className="dg-input font-mono" />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Default Format</span>
              <select value={ditaOtConfig.default_format || "html5"} onChange={(e) => setDitaOtConfig({ ...ditaOtConfig, default_format: e.target.value })} className="dg-select w-full">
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
    </div>
  );
}
