import React, { useEffect, useState } from "react";
import { apiGet, apiPostJson } from "../api.js";

const PROVIDERS = [
  { id: "ollama", label: "Ollama (Local)", defaultUrl: "http://localhost:11434/v1", defaultModel: "llama3.1" },
  { id: "lm_studio", label: "LM Studio (Local)", defaultUrl: "http://localhost:1234/v1", defaultModel: "local-model" },
  { id: "vllm", label: "vLLM (Local)", defaultUrl: "http://localhost:8001/v1", defaultModel: "meta-llama/Llama-3.1-8B-Instruct" },
  { id: "openai", label: "OpenAI", defaultUrl: "https://api.openai.com/v1", defaultModel: "gpt-4o-mini" },
  { id: "anthropic", label: "Anthropic", defaultUrl: "https://api.anthropic.com/v1", defaultModel: "claude-3-5-sonnet-latest" },
  { id: "gemini", label: "Google Gemini", defaultUrl: "https://generativelanguage.googleapis.com/v1beta/openai", defaultModel: "gemini-2.0-flash" },
  { id: "rule_based", label: "Rule-based only (Offline deterministic)", defaultUrl: "", defaultModel: "none" },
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

  return (
    <div style={{ maxWidth: 680 }}>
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
    </div>
  );
}
