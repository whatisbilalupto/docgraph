import React, { useEffect, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";

const PROVIDERS = [
  { id: "ollama", label: "Ollama (Local)", defaultUrl: "http://localhost:11434/v1", defaultModel: "llama3.1:8b" },
  { id: "lm_studio", label: "LM Studio (Local)", defaultUrl: "http://localhost:1234/v1", defaultModel: "local-model" },
  { id: "vllm", label: "vLLM (Local)", defaultUrl: "http://localhost:8001/v1", defaultModel: "meta-llama/Llama-3.1-8B-Instruct" },
  { id: "openai", label: "OpenAI", defaultUrl: "https://api.openai.com/v1", defaultModel: "gpt-4o-mini" },
  { id: "anthropic", label: "Anthropic", defaultUrl: "https://api.anthropic.com/v1", defaultModel: "claude-3-5-sonnet-latest" },
  { id: "gemini", label: "Google Gemini", defaultUrl: "https://generativelanguage.googleapis.com/v1beta/openai", defaultModel: "gemini-2.0-flash" },
  { id: "rule_based", label: "Rule-based only (Offline deterministic)", defaultUrl: "", defaultModel: "none" },
];

const EMBEDDING_PROVIDERS = [
  { id: "ollama", label: "Ollama (Local)", defaultUrl: "http://localhost:11434", defaultModel: "nomic-embed-text" },
  { id: "lm_studio", label: "LM Studio (Local)", defaultUrl: "http://localhost:1234", defaultModel: "nomic-embed-text" },
  { id: "openai", label: "OpenAI (via OPENAI_API_KEY)", defaultUrl: "https://api.openai.com/v1", defaultModel: "text-embedding-3-small" },
];

export default function SettingsPage() {
  const [provider, setProvider] = useState("ollama");
  const [baseUrl, setBaseUrl] = useState("http://localhost:11434/v1");
  const [model, setModel] = useState("llama3.1");
  const [temperature, setTemperature] = useState(0.1);
  const [apiKey, setApiKey] = useState("");
  const [statusMsg, setStatusMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);

  // V2 Embeddings settings state
  const [embProvider, setEmbProvider] = useState("ollama");
  const [embBaseUrl, setEmbBaseUrl] = useState("http://localhost:11434");
  const [embModel, setEmbModel] = useState("nomic-embed-text");
  const [embThreshold, setEmbThreshold] = useState(0.85);
  const [embApiKeyEnv, setEmbApiKeyEnv] = useState("OPENAI_API_KEY");
  const [embApiKeyConfigured, setEmbApiKeyConfigured] = useState(false);
  const [embStatusMsg, setEmbStatusMsg] = useState("");
  const [embErrorMsg, setEmbErrorMsg] = useState("");
  const [embTesting, setEmbTesting] = useState(false);
  const [embSaving, setEmbSaving] = useState(false);

  useEffect(() => {
    apiGet("/settings/llm")
      .then((data) => {
        if (data.provider) setProvider(data.provider);
        if (data.base_url !== undefined) setBaseUrl(data.base_url);
        if (data.model !== undefined) setModel(data.model);
        if (data.temperature !== undefined) setTemperature(Number(data.temperature));
        if (data.api_key !== undefined) setApiKey(data.api_key);
      })
      .catch(() => {});

    apiGet("/settings/embeddings")
      .then((data) => {
        if (data.provider) setEmbProvider(data.provider);
        if (data.base_url !== undefined) setEmbBaseUrl(data.base_url);
        if (data.model !== undefined) setEmbModel(data.model);
        if (data.threshold !== undefined) setEmbThreshold(Number(data.threshold));
        if (data.openai_api_key_env !== undefined) setEmbApiKeyEnv(data.openai_api_key_env);
        if (data.api_key_configured !== undefined) setEmbApiKeyConfigured(Boolean(data.api_key_configured));
      })
      .catch(() => {});
  }, []);

  const handleProviderChange = (nextProvider) => {
    setProvider(nextProvider);
    const meta = PROVIDERS.find((p) => p.id === nextProvider);
    if (meta) {
      setBaseUrl(meta.defaultUrl);
      setModel(meta.defaultModel);
    }
    setStatusMsg("");
    setErrorMsg("");
  };

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setStatusMsg("");
    setErrorMsg("");
    try {
      await apiPostJson("/settings/llm", {
        provider,
        base_url: baseUrl,
        model,
        temperature: Number(temperature),
        api_key: apiKey,
      });
      setStatusMsg("LLM settings saved.");
    } catch (err) {
      setErrorMsg(err.message || "Failed to save settings");
    } finally {
      setSaving(false);
    }
  };

  const handleTestConnection = async () => {
    setTesting(true);
    setStatusMsg("");
    setErrorMsg("");
    try {
      const res = await apiPostJson("/settings/llm/test", {
        provider,
        base_url: baseUrl,
        model,
        api_key: apiKey,
      });
      if (res.ok) {
        setStatusMsg(res.message || "Connection succeeded.");
      } else {
        setErrorMsg(res.message || "Connection failed.");
      }
    } catch (err) {
      setErrorMsg(err.message || "Connection test failed");
    } finally {
      setTesting(false);
    }
  };

  const handleEmbProviderChange = (nextProvider) => {
    setEmbProvider(nextProvider);
    const meta = EMBEDDING_PROVIDERS.find((p) => p.id === nextProvider);
    if (meta) {
      setEmbBaseUrl(meta.defaultUrl);
      setEmbModel(meta.defaultModel);
    }
    setEmbStatusMsg("");
    setEmbErrorMsg("");
  };

  const handleEmbSave = async (e) => {
    e.preventDefault();
    setEmbSaving(true);
    setEmbStatusMsg("");
    setEmbErrorMsg("");
    try {
      const res = await apiPostJson("/settings/embeddings", {
        provider: embProvider,
        base_url: embBaseUrl,
        model: embModel,
        threshold: Number(embThreshold),
        openai_api_key_env: embApiKeyEnv.trim() || "OPENAI_API_KEY",
      });
      if (res?.settings?.api_key_configured !== undefined) {
        setEmbApiKeyConfigured(Boolean(res.settings.api_key_configured));
      }
      setEmbStatusMsg("Embeddings settings saved to config/embeddings.yaml.");
    } catch (err) {
      setEmbErrorMsg(err.message || "Failed to save embeddings settings");
    } finally {
      setEmbSaving(false);
    }
  };

  const handleEmbTestConnection = async () => {
    setEmbTesting(true);
    setEmbStatusMsg("");
    setEmbErrorMsg("");
    try {
      const res = await apiPostJson("/settings/embeddings/test", {
        provider: embProvider,
        base_url: embBaseUrl,
        model: embModel,
        threshold: Number(embThreshold),
        openai_api_key_env: embApiKeyEnv.trim() || "OPENAI_API_KEY",
      });
      if (res.ok) {
        setEmbStatusMsg(res.message || "Embeddings connection succeeded.");
      } else {
        setEmbErrorMsg(res.message || "Embeddings connection failed.");
      }
    } catch (err) {
      setEmbErrorMsg(err.message || "Embeddings connection test failed");
    } finally {
      setEmbTesting(false);
    }
  };

  return (
    <div style={{ maxWidth: 680, display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card">
        <h2 style={{ marginTop: 0, marginBottom: 6, fontSize: 18 }}>LLM Provider Settings</h2>
        <p className="muted" style={{ fontSize: 13, marginTop: 0 }}>
          DocGraph follows <strong>LLM proposes, Graph validates, Human approves</strong>. Configure a
          local OpenAI-compatible runtime (Ollama, LM Studio, vLLM), cloud provider, or deterministic rule-based mode.
        </p>

        <form onSubmit={handleSave} style={{ display: "flex", flexDirection: "column", gap: 14, marginTop: 16 }}>
          <div>
            <label style={{ display: "block", fontSize: 13, fontWeight: 600, marginBottom: 5 }}>
              Provider
            </label>
            <select
              className="select"
              style={{ width: "100%" }}
              value={provider}
              onChange={(e) => handleProviderChange(e.target.value)}
            >
              {PROVIDERS.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
            </select>
          </div>

          {provider !== "rule_based" && (
            <>
              <div>
                <label style={{ display: "block", fontSize: 13, fontWeight: 600, marginBottom: 5 }}>
                  Base URL
                </label>
                <input
                  className="input mono"
                  style={{ width: "100%" }}
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  placeholder="http://localhost:11434/v1"
                />
              </div>

              <div className="grid-2">
                <div>
                  <label style={{ display: "block", fontSize: 13, fontWeight: 600, marginBottom: 5 }}>
                    Model Name
                  </label>
                  <input
                    className="input mono"
                    style={{ width: "100%" }}
                    value={model}
                    onChange={(e) => setModel(e.target.value)}
                    placeholder="llama3.1"
                  />
                </div>
                <div>
                  <label style={{ display: "block", fontSize: 13, fontWeight: 600, marginBottom: 5 }}>
                    Temperature ({temperature})
                  </label>
                  <input
                    type="range"
                    min="0"
                    max="1"
                    step="0.05"
                    value={temperature}
                    onChange={(e) => setTemperature(Number(e.target.value))}
                    style={{ width: "100%" }}
                  />
                </div>
              </div>

              <div>
                <label style={{ display: "block", fontSize: 13, fontWeight: 600, marginBottom: 5 }}>
                  API Key (optional for local providers)
                </label>
                <input
                  type="password"
                  className="input mono"
                  style={{ width: "100%" }}
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                  placeholder="Leave blank for Ollama / LM Studio / vLLM"
                />
              </div>
            </>
          )}

          {statusMsg && <div className="alert alert-success" style={{ marginBottom: 0 }}>{statusMsg}</div>}
          {errorMsg && <div className="alert alert-error" style={{ marginBottom: 0 }}>{errorMsg}</div>}

          <div style={{ display: "flex", gap: 10 }}>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving ? "Saving..." : "Save Settings"}
            </button>
            <button type="button" className="btn" disabled={testing} onClick={handleTestConnection}>
              {testing ? "Testing..." : "Test Connection"}
            </button>
          </div>
        </form>
      </div>

      <div className="card">
        <h2 style={{ marginTop: 0, marginBottom: 6, fontSize: 18 }}>
          Embeddings Provider Settings (V2)
        </h2>
        <p className="muted" style={{ fontSize: 13, marginTop: 0 }}>
          Configure local or OpenAI embeddings for semantic duplicate detection and topic placement
          (persisted to <code className="mono">config/embeddings.yaml</code>). Falls back gracefully
          to lexical similarity if offline.
        </p>

        <div
          style={{
            background: "#f1f5f9",
            border: "1px solid #cbd5e1",
            borderRadius: 8,
            padding: "10px 12px",
            fontSize: 12,
            marginBottom: 14,
          }}
        >
          <strong>Ollama Quick Setup:</strong> Pull the default V2 models before testing:
          <div className="mono" style={{ marginTop: 6 }}>
            ollama pull nomic-embed-text
          </div>
          <div className="mono" style={{ marginTop: 2 }}>
            ollama pull llama3.1:8b
          </div>
        </div>

        <form onSubmit={handleEmbSave} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div>
            <label style={{ display: "block", fontSize: 13, fontWeight: 600, marginBottom: 5 }}>
              Embeddings Provider
            </label>
            <select
              className="select"
              style={{ width: "100%" }}
              value={embProvider}
              onChange={(e) => handleEmbProviderChange(e.target.value)}
            >
              {EMBEDDING_PROVIDERS.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label style={{ display: "block", fontSize: 13, fontWeight: 600, marginBottom: 5 }}>
              Base URL
            </label>
            <input
              className="input mono"
              style={{ width: "100%" }}
              value={embBaseUrl}
              onChange={(e) => setEmbBaseUrl(e.target.value)}
              placeholder="http://localhost:11434"
            />
          </div>

          <div className="grid-2">
            <div>
              <label style={{ display: "block", fontSize: 13, fontWeight: 600, marginBottom: 5 }}>
                Embedding Model
              </label>
              <input
                className="input mono"
                style={{ width: "100%" }}
                value={embModel}
                onChange={(e) => setEmbModel(e.target.value)}
                placeholder="nomic-embed-text"
              />
            </div>
            <div>
              <label style={{ display: "block", fontSize: 13, fontWeight: 600, marginBottom: 5 }}>
                Similarity Threshold ({embThreshold})
              </label>
              <input
                type="number"
                min="0"
                max="1"
                step="0.05"
                className="input mono"
                style={{ width: "100%" }}
                value={embThreshold}
                onChange={(e) => setEmbThreshold(Number(e.target.value))}
              />
            </div>
          </div>

          {embProvider === "openai" && (
            <div>
              <label style={{ display: "block", fontSize: 13, fontWeight: 600, marginBottom: 5 }}>
                API Key Environment Variable
              </label>
              <input
                className="input mono"
                style={{ width: "100%" }}
                value={embApiKeyEnv}
                onChange={(e) => setEmbApiKeyEnv(e.target.value)}
                placeholder="OPENAI_API_KEY"
              />
              <p className="muted" style={{ fontSize: 12, margin: "6px 0 0" }}>
                Secrets are read strictly from environment variables (never stored in YAML or returned by the API).{" "}
                Status: <strong>{embApiKeyConfigured ? "Detected in environment" : "Not set in environment"}</strong>.
              </p>
            </div>
          )}

          {embStatusMsg && (
            <div className="alert alert-success" style={{ marginBottom: 0 }}>
              {embStatusMsg}
            </div>
          )}
          {embErrorMsg && (
            <div className="alert alert-error" style={{ marginBottom: 0 }}>
              {embErrorMsg}
            </div>
          )}

          <div style={{ display: "flex", gap: 10 }}>
            <button type="submit" className="btn btn-primary" disabled={embSaving}>
              {embSaving ? "Saving..." : "Save"}
            </button>
            <button
              type="button"
              className="btn"
              disabled={embTesting}
              onClick={handleEmbTestConnection}
            >
              {embTesting ? "Testing..." : "Test Connection"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
