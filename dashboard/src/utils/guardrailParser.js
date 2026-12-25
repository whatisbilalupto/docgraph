const VALID_SEVERITIES = new Set(["block", "warn", "off"]);

function unquoteYamlValue(raw) {
  const s = String(raw ?? "").trim();
  if (
    (s.startsWith('"') && s.endsWith('"') && s.length >= 2) ||
    (s.startsWith("'") && s.endsWith("'") && s.length >= 2)
  ) {
    return s.slice(1, -1).replace(/\\"/g, '"').replace(/\\'/g, "'");
  }
  return s;
}

/**
 * Validate a single guardrail rule object against required schema fields.
 */
export function validateGuardrailRule(raw, idx = 0) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    throw new Error(`Rule #${idx + 1} must be an object.`);
  }
  const id = String(raw.id ?? "").trim();
  const category = String(raw.category ?? "").trim();
  const pattern = String(raw.pattern ?? "").trim();
  const replacement = raw.replacement === undefined || raw.replacement === null ? "" : String(raw.replacement);
  const severity = String(raw.severity ?? "").trim().toLowerCase();

  if (!id) throw new Error(`Rule #${idx + 1} is missing required field 'id'.`);
  if (!category) throw new Error(`Rule '${id}' is missing required field 'category'.`);
  if (!pattern) throw new Error(`Rule '${id}' is missing required field 'pattern'.`);
  try {
    // Validate regex syntax client-side before merging/saving.
    new RegExp(pattern);
  } catch (err) {
    throw new Error(`Rule '${id}' has invalid regex pattern '${pattern}': ${err.message}`);
  }
  if (!VALID_SEVERITIES.has(severity)) {
    throw new Error(
      `Rule '${id}' has invalid severity '${severity}'. Must be 'block', 'warn', or 'off'.`
    );
  }

  return {
    id,
    category,
    pattern,
    replacement,
    severity,
    ...(raw.description ? { description: String(raw.description).trim() } : {}),
  };
}

/**
 * Parse YAML text containing either `rules:` list or top-level `- id:` list.
 */
export function parseGuardrailYaml(text) {
  const lines = String(text || "").split(/\r?\n/);
  const items = [];
  let current = null;

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (!trimmed || trimmed.startsWith("#")) continue;
    if (/^rules\s*:\s*$/.test(trimmed)) continue;

    if (/^-\s+/.test(trimmed)) {
      if (current) items.push(current);
      current = {};
      const rest = trimmed.replace(/^-\s+/, "");
      const kv = rest.match(/^([A-Za-z0-9_]+)\s*:\s*(.*)$/);
      if (kv) {
        current[kv[1]] = unquoteYamlValue(kv[2]);
      }
      continue;
    }

    const kv = trimmed.match(/^([A-Za-z0-9_]+)\s*:\s*(.*)$/);
    if (kv && current) {
      current[kv[1]] = unquoteYamlValue(kv[2]);
    }
  }
  if (current) items.push(current);
  if (items.length === 0) {
    throw new Error("No guardrail rules found in YAML.");
  }
  return items.map((item, idx) => validateGuardrailRule(item, idx));
}

/**
 * Parse and validate a .yaml, .yml, or .json guardrail ruleset file.
 */
export function parseGuardrailFile(filename, content) {
  const lower = String(filename || "").toLowerCase();
  if (lower.endsWith(".json")) {
    let parsed;
    try {
      parsed = JSON.parse(String(content || ""));
    } catch (err) {
      throw new Error(`Invalid JSON ruleset: ${err.message}`);
    }
    const list = Array.isArray(parsed) ? parsed : parsed?.rules;
    if (!Array.isArray(list) || list.length === 0) {
      throw new Error("JSON ruleset must be a non-empty array or an object with a 'rules' array.");
    }
    return list.map((item, idx) => validateGuardrailRule(item, idx));
  }

  if (lower.endsWith(".yaml") || lower.endsWith(".yml")) {
    return parseGuardrailYaml(content);
  }

  throw new Error("Unsupported ruleset format. Upload a .yaml, .yml, or .json file.");
}

/**
 * Merge incoming rules into existing ruleset by id (update existing, append new).
 */
export function mergeGuardrailRules(existingRules = [], incomingRules = []) {
  const byId = new Map();
  const order = [];
  for (const r of existingRules) {
    byId.set(r.id, r);
    order.push(r.id);
  }
  for (const r of incomingRules) {
    if (!byId.has(r.id)) order.push(r.id);
    byId.set(r.id, r);
  }
  return order.map((id) => byId.get(id));
}

function quoteYaml(val) {
  const s = String(val ?? "");
  return `"${s.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`;
}

/**
 * Serialize validated rules into clean YAML for the Raw YAML editor tab.
 */
export function serializeRulesToYaml(rules = []) {
  const lines = ["rules:"];
  for (const r of rules) {
    lines.push(`  - id: ${quoteYaml(r.id)}`);
    lines.push(`    category: ${quoteYaml(r.category)}`);
    lines.push(`    pattern: ${quoteYaml(r.pattern)}`);
    lines.push(`    replacement: ${quoteYaml(r.replacement ?? "")}`);
    lines.push(`    severity: ${r.severity}`);
  }
  return lines.join("\n");
}
