const API_BASE = "/api";

async function handleResponse(resp) {
  const text = await resp.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { detail: text };
  }
  if (!resp.ok) {
    const msg =
      (data && (data.detail || data.message)) ||
      `HTTP ${resp.status} ${resp.statusText}`;
    const err = new Error(msg);
    err.status = resp.status;
    err.data = data;
    throw err;
  }
  return data;
}

export async function apiGet(path, params = {}) {
  const url = new URL(`${API_BASE}${path}`, window.location.origin);
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && String(v).trim() !== "") {
      url.searchParams.set(k, String(v));
    }
  });
  const resp = await fetch(url.pathname + url.search);
  return handleResponse(resp);
}

export async function apiPostJson(path, body = {}) {
  const resp = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return handleResponse(resp);
}

export async function apiPutJson(path, body = {}) {
  const resp = await fetch(`${API_BASE}${path}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return handleResponse(resp);
}

export async function apiUploadFile(path, file) {
  const formData = new FormData();
  formData.append("file", file);
  const resp = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    body: formData,
  });
  return handleResponse(resp);
}

// DITAVAL & Taxonomy APIs
export async function parseDitaval(repoId = 1, filePath, name) {
  return apiPostJson("/ditaval/parse", {
    repo_id: repoId,
    file_path: filePath,
    ...(name ? { name } : {}),
  });
}

export async function listDitavalProfiles(repoId = 1) {
  return apiGet("/ditaval/profiles", { repo_id: repoId });
}

export async function validateTaxonomy(repoId = 1) {
  return apiPostJson("/taxonomy/validate", { repo_id: repoId });
}

export async function runProfileHealth(ditavalProfileId) {
  return apiPostJson(`/health?ditaval_profile_id=${encodeURIComponent(ditavalProfileId)}`, {});
}

export async function runProfileImpact(changePayload, ditavalProfileId) {
  const query = ditavalProfileId ? `?ditaval_profile_id=${encodeURIComponent(ditavalProfileId)}` : "";
  return apiPostJson(`/impact${query}`, changePayload);
}

// Visual Diff APIs
export async function saveDiffBaseline(payload) {
  return apiPostJson("/diff/baseline", payload);
}

export async function listDiffBaselines(params = {}) {
  return apiGet("/diff/baselines", params);
}

export async function compareDiff(payload) {
  return apiPostJson("/diff/compare", payload);
}

export async function listDiffResults(params = {}) {
  return apiGet("/diff/results", params);
}

export async function approveDiff(payload) {
  return apiPostJson("/diff/approve", payload);
}
