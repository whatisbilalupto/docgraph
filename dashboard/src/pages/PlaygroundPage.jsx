import React, { useCallback, useEffect, useMemo, useState } from "react";
import { docgraphClient } from "../api/docgraphClient.ts";

const SAMPLE_OPENAPI = `openapi: 3.1.0
info:
  title: NimbusX API
  version: 3.0.0
paths:
  /v1/clusters:
    get:
      summary: List active clusters
      operationId: listClusters
  /v1/clusters/{id}/verify:
    post:
      summary: Verify cluster health
      operationId: verifyCluster
`;

const METHOD_BADGES = {
  GET: "bg-status-active-bg text-on-status-active-bg",
  POST: "bg-primary-container text-on-primary-container",
  PUT: "bg-status-review-bg text-on-status-review-bg",
  PATCH: "bg-status-review-bg text-on-status-review-bg",
  DELETE: "bg-status-deprecated-bg text-on-status-deprecated-bg",
};

function normalizeSpecs(res) {
  if (Array.isArray(res)) return res;
  if (Array.isArray(res?.specs)) return res.specs;
  if (Array.isArray(res?.items)) return res.items;
  return [];
}

export default function PlaygroundPage() {
  const [specs, setSpecs] = useState([]);
  const [activeSpecId, setActiveSpecId] = useState("");
  const [activeEndpoint, setActiveEndpoint] = useState(null);

  // Import state
  const [specName, setSpecName] = useState("nimbusx-api.yaml");
  const [specContent, setSpecContent] = useState(SAMPLE_OPENAPI);
  const [specFormat, setSpecFormat] = useState("yaml");
  const [importing, setImporting] = useState(false);

  // Generate Docs state
  const [docFormat, setDocFormat] = useState("dita"); // dita | mdx
  const [generating, setGenerating] = useState(false);
  const [generatedPreview, setGeneratedPreview] = useState(null);

  // Try It state
  const [reqMethod, setReqMethod] = useState("GET");
  const [reqUrl, setReqUrl] = useState("http://127.0.0.1:8000/api/health");
  const [reqHeaders, setReqHeaders] = useState('{\n  "Accept": "application/json"\n}');
  const [reqBody, setReqBody] = useState("");
  const [sending, setSending] = useState(false);
  const [tryResponse, setTryResponse] = useState(null);
  const [tryError, setTryError] = useState("");

  const [notice, setNotice] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  const loadSpecs = useCallback(async () => {
    try {
      const res = await docgraphClient.listOpenApiSpecs();
      const list = normalizeSpecs(res);
      setSpecs(list);
      if (list.length > 0 && !activeSpecId) {
        setActiveSpecId(list[0].id);
        setActiveEndpoint(list[0].endpoints?.[0] || null);
      }
    } catch {
      setSpecs([]);
    }
  }, [activeSpecId]);

  useEffect(() => {
    loadSpecs();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const activeSpec = useMemo(
    () => specs.find((s) => s.id === activeSpecId) || specs[0] || null,
    [specs, activeSpecId]
  );

  const handleFileUpload = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const text = await file.text();
    setSpecName(file.name);
    setSpecFormat(file.name.toLowerCase().endsWith(".json") ? "json" : "yaml");
    setSpecContent(text);
  };

  const handleImportSpec = async (e) => {
    e.preventDefault();
    if (!specContent.trim()) return;
    setImporting(true);
    setErrorMsg("");
    setNotice("");
    try {
      const res = await docgraphClient.importOpenApiSpec({
        name: specName.trim() || "openapi-spec",
        content: specContent,
        format: specFormat,
      });
      const imported = res?.spec || res;
      setNotice(`Imported OpenAPI spec "${imported?.name || specName}".`);
      await loadSpecs();
      if (imported?.id) {
        setActiveSpecId(imported.id);
        setActiveEndpoint(imported.endpoints?.[0] || null);
      }
    } catch (err) {
      setErrorMsg(err?.message || "Failed to import OpenAPI spec.");
    } finally {
      setImporting(false);
    }
  };

  const handleGenerateDocs = async () => {
    if (!activeSpec?.id) return;
    setGenerating(true);
    setErrorMsg("");
    setNotice("");
    setGeneratedPreview(null);
    try {
      const res = await docgraphClient.generateOpenApiDocs(activeSpec.id, {
        format: docFormat,
        endpoint_ids: activeEndpoint?.id ? [activeEndpoint.id] : undefined,
        approval: true,
        actor: "human",
      });
      setGeneratedPreview(res);
      setNotice(
        res?.message || `Generated ${docFormat.toUpperCase()} docs for ${activeSpec.name} (approval=true).`
      );
    } catch (err) {
      setErrorMsg(err?.message || "Failed to generate API docs.");
    } finally {
      setGenerating(false);
    }
  };

  const handleSendTryRequest = async (e) => {
    e.preventDefault();
    setSending(true);
    setTryError("");
    setTryResponse(null);
    let parsedHeaders = {};
    try {
      parsedHeaders = reqHeaders.trim() ? JSON.parse(reqHeaders) : {};
    } catch {
      setTryError("Headers must be valid JSON.");
      setSending(false);
      return;
    }

    let parsedBody = reqBody.trim() || undefined;
    if (parsedBody) {
      try {
        parsedBody = JSON.parse(parsedBody);
      } catch {
        // send as raw string
      }
    }

    try {
      const res = await docgraphClient.tryOpenApiRequest({
        method: reqMethod,
        url: reqUrl.trim(),
        headers: parsedHeaders,
        body: parsedBody,
      });
      if (res?.error) {
        setTryError(res.error);
      } else {
        setTryResponse(res);
      }
    } catch (err) {
      setTryError(err?.message || "Request blocked or failed.");
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="space-y-4 max-w-6xl mx-auto" data-testid="playground-page">
      <div className="dg-card flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-on-surface">
            API Playground &amp; OpenAPI Importer
          </h2>
          <p className="text-xs text-on-surface-muted mt-0.5">
            Import OpenAPI YAML/JSON specs, generate DITA &lt;reference&gt; or MDX docs with approval, and run live SSRF-guarded Try It requests.
          </p>
        </div>
        <div className="flex items-center gap-2 text-[11px] font-mono text-on-surface-subtle">
          <span className="dg-badge bg-status-active-bg text-on-status-active-bg">
            {specs.length} specs imported
          </span>
        </div>
      </div>

      {notice && (
        <div role="status" className="px-3 py-2 rounded border border-status-active/40 bg-status-active-bg text-on-status-active-bg text-xs">
          {notice}
        </div>
      )}
      {errorMsg && (
        <div role="alert" className="px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs">
          {errorMsg}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* Left: Import OpenAPI + Parsed Endpoints */}
        <div className="space-y-4">
          <form onSubmit={handleImportSpec} className="dg-card space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-on-surface">Import OpenAPI Spec</h3>
              <label className="dg-btn px-2 py-1 text-[11px] cursor-pointer">
                Upload File
                <input
                  type="file"
                  accept=".yaml,.yml,.json"
                  onChange={handleFileUpload}
                  className="hidden"
                />
              </label>
            </div>
            <div className="grid grid-cols-3 gap-2">
              <input
                type="text"
                aria-label="Spec name"
                value={specName}
                onChange={(e) => setSpecName(e.target.value)}
                placeholder="openapi.yaml"
                className="dg-input col-span-2 font-mono"
              />
              <select
                aria-label="Spec format"
                value={specFormat}
                onChange={(e) => setSpecFormat(e.target.value)}
                className="dg-select"
              >
                <option value="yaml">YAML</option>
                <option value="json">JSON</option>
              </select>
            </div>
            <textarea
              aria-label="OpenAPI specification content"
              rows={7}
              value={specContent}
              onChange={(e) => setSpecContent(e.target.value)}
              className="dg-input font-mono text-[11px]"
            />
            <div className="flex justify-end">
              <button type="submit" disabled={importing} className="dg-btn-primary">
                {importing ? "Importing..." : "Import Spec"}
              </button>
            </div>
          </form>

          {/* Parsed Endpoints & Doc Generator */}
          <div className="dg-card space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-on-surface">Parsed Endpoints</h3>
              {specs.length > 0 && (
                <select
                  aria-label="Select imported spec"
                  value={activeSpec?.id || ""}
                  onChange={(e) => {
                    const next = specs.find((s) => s.id === e.target.value);
                    setActiveSpecId(e.target.value);
                    setActiveEndpoint(next?.endpoints?.[0] || null);
                  }}
                  className="dg-select font-mono text-[11px]"
                >
                  {specs.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} ({s.endpoints?.length ?? s.endpoints_count ?? 0})
                    </option>
                  ))}
                </select>
              )}
            </div>

            {!activeSpec || !(activeSpec.endpoints || []).length ? (
              <p className="text-xs text-on-surface-muted">
                Import an OpenAPI spec above to inspect its endpoints and generate documentation.
              </p>
            ) : (
              <div className="space-y-1.5 max-h-60 overflow-y-auto">
                {(activeSpec.endpoints || []).map((ep, idx) => {
                  const method = String(ep.method || "GET").toUpperCase();
                  const isSel = activeEndpoint?.path === ep.path && activeEndpoint?.method === ep.method;
                  return (
                    <button
                      key={`${method}-${ep.path}-${idx}`}
                      type="button"
                      onClick={() => {
                        setActiveEndpoint(ep);
                        setReqMethod(method);
                        if (activeSpec.base_url) {
                          setReqUrl(`${activeSpec.base_url.replace(/\/+$/, "")}${ep.path}`);
                        }
                      }}
                      className={`w-full text-left px-3 py-2 rounded border flex items-center gap-2.5 text-xs transition-colors ${
                        isSel
                          ? "border-primary bg-primary-container/30"
                          : "border-outline bg-surface-container hover:bg-surface-container-high"
                      }`}
                    >
                      <span className={`dg-badge font-mono text-[10px] font-bold ${METHOD_BADGES[method] || "bg-surface-container-high"}`}>
                        {method}
                      </span>
                      <span className="font-mono text-on-surface truncate">{ep.path}</span>
                      <span className="text-[11px] text-on-surface-subtle truncate ml-auto">
                        {ep.summary || ep.operation_id || ""}
                      </span>
                    </button>
                  );
                })}
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-outline">
              <div className="flex items-center gap-2 text-xs">
                <span className="text-on-surface-muted">Output:</span>
                <select
                  aria-label="Generated doc format"
                  value={docFormat}
                  onChange={(e) => setDocFormat(e.target.value)}
                  className="dg-select font-mono text-[11px]"
                >
                  <option value="dita">DITA &lt;reference&gt;</option>
                  <option value="mdx">MDX</option>
                </select>
              </div>
              <button
                type="button"
                data-testid="generate-openapi-docs-btn"
                disabled={!activeSpec || generating}
                onClick={handleGenerateDocs}
                className="dg-btn-primary text-xs"
              >
                {generating ? "Generating..." : "Approve & Generate Docs"}
              </button>
            </div>

            {generatedPreview && (
              <pre className="p-2.5 rounded border border-outline bg-surface-container font-mono text-[11px] max-h-36 overflow-y-auto text-on-surface">
                {generatedPreview.preview || JSON.stringify(generatedPreview.files || generatedPreview, null, 2)}
              </pre>
            )}
          </div>
        </div>

        {/* Right: Live Try It Runner */}
        <form onSubmit={handleSendTryRequest} data-testid="openapi-try-panel" className="dg-card space-y-3 h-fit">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-on-surface">Try It — Live HTTP Runner</h3>
            <span className="text-[10px] font-mono text-on-surface-subtle">SSRF-guarded proxy</span>
          </div>

          <div className="flex gap-2">
            <select
              aria-label="HTTP method"
              value={reqMethod}
              onChange={(e) => setReqMethod(e.target.value)}
              className="dg-select font-mono w-28"
            >
              {["GET", "POST", "PUT", "PATCH", "DELETE"].map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
            <input
              type="text"
              required
              aria-label="Request URL"
              value={reqUrl}
              onChange={(e) => setReqUrl(e.target.value)}
              placeholder="https://api.example.com/v1/status"
              className="dg-input flex-1 font-mono"
            />
            <button type="submit" disabled={sending} className="dg-btn-primary shrink-0">
              {sending ? "Sending..." : "Send"}
            </button>
          </div>

          <label className="block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Headers (JSON)</span>
            <textarea
              rows={3}
              value={reqHeaders}
              onChange={(e) => setReqHeaders(e.target.value)}
              className="dg-input font-mono text-[11px]"
            />
          </label>

          <label className="block">
            <span className="text-[11px] font-medium text-on-surface-muted block mb-1">Body (JSON / Raw)</span>
            <textarea
              rows={4}
              value={reqBody}
              onChange={(e) => setReqBody(e.target.value)}
              placeholder='{"key": "value"}'
              className="dg-input font-mono text-[11px]"
            />
          </label>

          {tryError && (
            <div
              role="alert"
              data-testid="try-it-error"
              className="px-3 py-2 rounded border border-status-deprecated/40 bg-status-deprecated-bg text-on-status-deprecated-bg text-xs font-mono"
            >
              {tryError}
            </div>
          )}

          <div className="space-y-1.5 pt-2 border-t border-outline">
            <div className="flex items-center justify-between text-[11px]">
              <span className="font-semibold uppercase tracking-wider text-on-surface-subtle">Response</span>
              {tryResponse && (
                <div className="flex items-center gap-2 font-mono">
                  <span
                    className={`dg-badge ${
                      (tryResponse.status_code ?? tryResponse.status ?? 200) < 400
                        ? "bg-status-active-bg text-on-status-active-bg"
                        : "bg-status-deprecated-bg text-on-status-deprecated-bg"
                    }`}
                  >
                    HTTP {tryResponse.status_code ?? tryResponse.status ?? "—"}
                  </span>
                  {tryResponse.elapsed_ms !== undefined && (
                    <span className="text-on-surface-subtle">{tryResponse.elapsed_ms}ms</span>
                  )}
                </div>
              )}
            </div>
            <pre
              data-testid="try-it-response"
              className="p-3 rounded border border-outline bg-surface-container font-mono text-[11px] max-h-64 overflow-auto text-on-surface"
            >
              {tryResponse
                ? typeof tryResponse.body === "string"
                  ? tryResponse.body
                  : JSON.stringify(tryResponse.body ?? tryResponse, null, 2)
                : "Send a request to inspect the live response."}
            </pre>
          </div>
        </form>
      </div>
    </div>
  );
}
