export type TopicHealth = "healthy" | "warning" | "critical" | "orphan" | "archived";
export type OwlClass = "dita:Map" | "dita:Task" | "dita:Concept" | "dita:Reference";
export type EdgeKind = "INCLUDES" | "XREFS" | "CONREFS" | "KEYREFS";
export type GuardrailSeverity = "block" | "warn" | "off";

export interface TopicNode {
  node_key: string;
  id: string;
  title: string;
  file_path: string;
  guide: string;
  product: string;
  version: string;
  status: string;
  health: TopicHealth;
  health_score: number;
  owl_class: OwlClass;
  xml_snippet?: string;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  edge_type: EdgeKind;
  owl_property: "dita:includedIn" | "dita:xrefs" | "dita:conrefs" | "dita:usesKey";
}

export interface OwlTriple {
  subject: string;
  predicate: string;
  object: string;
  target_key?: string;
}

export interface GraphSnapshot {
  repo_name: string;
  topics_count: number;
  maps_count: number;
  guides: { id: string; label: string; count: number; color: string }[];
  nodes: TopicNode[];
  edges: GraphEdge[];
}

export interface GuardrailRule {
  id: string;
  category: string;
  pattern: string;
  replacement: string;
  severity: GuardrailSeverity;
  description?: string;
}

export interface GuardrailFinding {
  rule_id: string;
  category: string;
  severity: GuardrailSeverity;
  file_path: string;
  line: number;
  match: string;
  replacement: string;
}

export interface GuardrailAudit {
  topics_scanned: number;
  files_scanned: number;
  rules_active: number;
  rules_total: number;
  block_count: number;
  warn_count: number;
  pr_gate_status: "passed" | "warning" | "blocked";
  findings: GuardrailFinding[];
}

export interface LlmSettings {
  provider: string;
  base_url: string;
  model: string;
  temperature: number;
  api_key?: string;
}

export interface CopilotCitation {
  topic_id: string;
  file_path: string;
  node_key?: string;
}

export interface CopilotMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  fallbackNotice?: string;
  citations?: CopilotCitation[];
  handoff?: {
    type: "graph" | "changes";
    node_key?: string;
    hops?: "1-hop" | "2-hop";
    yaml?: string;
  };
}

export interface CopilotContextInput {
  provider?: string;
  baseUrl?: string;
  model?: string;
  activeNode?: TopicNode | null;
  changeYaml?: string;
}

const API_BASE = "/api";

export const OFFLINE_PROVIDER_ID = "rule-based";

export function isOfflineProvider(provider?: string | null): boolean {
  const norm = String(provider || "").trim().toLowerCase();
  return norm === "rule-based" || norm === "rule-based-offline" || norm === "rule_based";
}

const GUIDE_DEFS: { id: string; count: number; color: string }[] = [
  { id: "install-guide", count: 112, color: "#3B82F6" },
  { id: "admin-guide", count: 148, color: "#22C55E" },
  { id: "command-reference", count: 96, color: "#F59E0B" },
  { id: "configuration-guide", count: 104, color: "#8B5CF6" },
  { id: "troubleshooting-guide", count: 73, color: "#EF4444" },
];

const OWL_CLASSES: OwlClass[] = ["dita:Task", "dita:Concept", "dita:Reference", "dita:Map"];

export function createNimbusXMockSnapshot(): GraphSnapshot {
  const nodes: TopicNode[] = [];
  const edges: GraphEdge[] = [];

  let idx = 0;
  for (const g of GUIDE_DEFS) {
    const mapKey = `maps/${g.id}.ditamap|NimbusX|v3.0`;
    nodes.push({
      node_key: mapKey,
      id: g.id.replace(/-/g, "_"),
      title: `${g.id.replace(/-/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())} Map`,
      file_path: `maps/${g.id}.ditamap`,
      guide: g.id,
      product: "NimbusX",
      version: "v3.0",
      status: "active",
      health: "healthy",
      health_score: 98,
      owl_class: "dita:Map",
    });

    for (let k = 0; k < g.count; k += 1) {
      idx += 1;
      const isOrphan = idx > 513; // 20 violet orphans (514..533)
      const health: TopicHealth = isOrphan
        ? "orphan"
        : idx % 23 === 0
        ? "critical"
        : idx % 11 === 0
        ? "warning"
        : idx % 37 === 0
        ? "archived"
        : "healthy";

      const nameSlug =
        idx === 1
          ? "install_prerequisites"
          : idx === 2
          ? "cluster_setup"
          : `${g.id.split("-")[0]}_topic_${String(k + 1).padStart(3, "0")}`;
      const filePath = `topics/${g.id}/${nameSlug}.dita`;
      const nodeKey = `${filePath}|NimbusX|v3.0`;

      nodes.push({
        node_key: nodeKey,
        id: nameSlug,
        title:
          idx === 1
            ? "Installation Prerequisites"
            : idx === 2
            ? "Cluster Setup & Bootstrap"
            : `${g.id.split("-")[0].toUpperCase()} Topic ${k + 1}`,
        file_path: filePath,
        guide: g.id,
        product: "NimbusX",
        version: "v3.0",
        status: health === "critical" ? "deprecated" : health === "warning" ? "needs-review" : "active",
        health,
        health_score: health === "healthy" ? 96 : health === "warning" ? 72 : health === "critical" ? 38 : 54,
        owl_class: OWL_CLASSES[k % 3],
        xml_snippet: `<concept id="${nameSlug}">\n  <title>${idx === 1 ? "Installation Prerequisites" : nameSlug}</title>\n  <shortdesc>NimbusX v3.0 governance topic in ${g.id}.</shortdesc>\n  <conbody>\n    <p conref="shared/sys_requirements.dita#req_mem"/>\n  </conbody>\n</concept>`,
      });

      if (!isOrphan) {
        edges.push({
          id: `inc-${idx}`,
          source: mapKey,
          target: nodeKey,
          edge_type: "INCLUDES",
          owl_property: "dita:includedIn",
        });
      }
      if (k > 0 && k % 4 === 0) {
        const prev = nodes[nodes.length - 2];
        edges.push({
          id: `rel-${idx}`,
          source: nodeKey,
          target: prev.node_key,
          edge_type: k % 8 === 0 ? "CONREFS" : "XREFS",
          owl_property: k % 8 === 0 ? "dita:conrefs" : "dita:xrefs",
        });
      }
    }
  }

  return {
    repo_name: "NimbusX",
    topics_count: 533,
    maps_count: 10,
    guides: GUIDE_DEFS.map((g) => ({
      id: g.id,
      label: g.id,
      count: g.count,
      color: g.color,
    })),
    nodes,
    edges,
  };
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE}${path}`, init);
  const text = await resp.text();
  let data: unknown = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { detail: text };
  }
  if (!resp.ok) {
    const errObj = data as { detail?: string; message?: string };
    throw new Error(errObj?.detail || errObj?.message || `HTTP ${resp.status}`);
  }
  return data as T;
}

export const docgraphClient = {
  async getGraph(params: Record<string, string | number> = {}): Promise<{ nodes: unknown[]; edges: unknown[]; counts?: Record<string, number> }> {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && String(v).trim() !== "") {
        qs.set(k, String(v));
      }
    });
    return requestJson(`/graph${qs.toString() ? `?${qs.toString()}` : ""}`);
  },

  async getHealth(includeDuplicates = true): Promise<Record<string, unknown>> {
    return requestJson(`/health?include_duplicates=${includeDuplicates ? "true" : "false"}`);
  },

  async getGuardrails(): Promise<{ rules: GuardrailRule[]; audit: GuardrailAudit; provider: string }> {
    return requestJson("/guardrails");
  },

  async saveAndReAuditGuardrails(
    rules: GuardrailRule[],
    actor = "human"
  ): Promise<{ saved: boolean; rules: GuardrailRule[]; audit: GuardrailAudit; pr_gate_status: string }> {
    return requestJson("/guardrails/save-audit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rules, actor }),
    });
  },

  async extractRulesFromDoc(
    file: File
  ): Promise<{ rules: GuardrailRule[]; source_file: string; provider: string; requires_approval: boolean }> {
    const formData = new FormData();
    formData.append("file", file);
    return requestJson("/guardrails/extract", {
      method: "POST",
      body: formData,
    });
  },

  async getLlmSettings(): Promise<LlmSettings> {
    return requestJson("/settings/llm");
  },

  async saveLlmSettings(settings: LlmSettings): Promise<{ saved: boolean; settings: LlmSettings }> {
    return requestJson("/settings/llm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(settings),
    });
  },

  async testLlmSettings(settings: LlmSettings): Promise<{ ok: boolean; status?: string; message?: string }> {
    return requestJson("/settings/llm/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(settings),
    });
  },

  async recordActivity(payload: {
    action: string;
    change_id?: string;
    actor?: string;
    approved?: boolean;
    ai_suggestion?: string;
    human_override?: string;
    details?: Record<string, unknown>;
  }): Promise<Record<string, unknown>> {
    return requestJson("/activity", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  },

  async askCopilot(query: string, ctxInput: string | CopilotContextInput = "ollama"): Promise<CopilotMessage> {
    const ctx: CopilotContextInput =
      typeof ctxInput === "string" ? { provider: ctxInput } : ctxInput || {};
    let provider = (ctx.provider || "ollama").toLowerCase();
    let baseUrl = ctx.baseUrl || "http://localhost:11434/v1";
    let model = ctx.model || "llama3.1:8b";

    if (!ctx.baseUrl && !isOfflineProvider(provider)) {
      try {
        const live = await this.getLlmSettings();
        if (live?.provider) provider = live.provider.toLowerCase();
        if (live?.base_url) baseUrl = live.base_url;
        if (live?.model) model = live.model;
      } catch {
        // Keep defaults if settings endpoint is unavailable offline.
      }
    }

    const snap = createNimbusXMockSnapshot();
    const conrefEdges = snap.edges.filter((e) => e.edge_type === "CONREFS");
    const activeNode =
      ctx.activeNode ||
      snap.nodes.find((n) => n.id === "install_prerequisites") ||
      snap.nodes[1];

    const buildGroundedFallback = (fallbackNotice?: string): CopilotMessage => {
      const lower = query.toLowerCase();
      const isChangeIntent =
        lower.includes("draft") ||
        lower.includes("yaml") ||
        lower.includes("deprecate") ||
        lower.includes("change");
      const isConref = lower.includes("conref") || lower.includes("lock") || lower.includes("blast");

      const draftedYaml = `change_id: CHG-CONREF-AUDIT-01\ntype: deprecate\nproduct: NimbusX\nversion: "2.0"\nreplacement_version: "3.0"\nreplacement_topic: ${activeNode?.file_path || "topics/install-guide/install_prerequisites.dita"}\ndescription: Grounded update touching ${conrefEdges.length} CONREFS dependencies across ${snap.topics_count} topics.`;

      return {
        id: `a-${Date.now()}`,
        role: "assistant",
        fallbackNotice,
        content: isConref
          ? `Grounded analysis (${snap.topics_count} topics, ${conrefEdges.length} CONREFS edges): ${activeNode?.id || "install_prerequisites"} has 2-hop CONREFS dependencies that lock auto-approval until a human reviewer verifies reused content.`
          : `Grounded graph summary for "${query}": ${snap.topics_count} topics across ${snap.maps_count} maps (${conrefEdges.length} CONREFS, 20 violet orphans). Focus node: ${activeNode?.file_path}.`,
        citations: [
          {
            topic_id: activeNode?.id || "install_prerequisites",
            file_path: `${activeNode?.file_path || "topics/install-guide/install_prerequisites.dita"}:42`,
            node_key: activeNode?.node_key,
          },
          {
            topic_id: "cluster_setup",
            file_path: "topics/install-guide/cluster_setup.dita:18",
            node_key: "topics/install-guide/cluster_setup.dita|NimbusX|v3.0",
          },
        ],
        handoff: isChangeIntent
          ? {
              type: "changes",
              yaml: draftedYaml,
            }
          : {
              type: "graph",
              node_key: activeNode?.node_key,
              hops: "2-hop",
              yaml: draftedYaml,
            },
      };
    };

    if (isOfflineProvider(provider)) {
      return buildGroundedFallback();
    }

    if (provider === "ollama") {
      const ollamaHost = baseUrl.replace(/\/v1\/?$/, "").replace(/\/+$/, "") || "http://localhost:11434";
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 5000);
      try {
        const resp = await fetch(`${ollamaHost}/api/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: controller.signal,
          body: JSON.stringify({
            model,
            stream: false,
            messages: [
              {
                role: "system",
                content: `You are DocGraph Copilot. Active node: ${activeNode?.file_path || "none"}. Change YAML: ${ctx.changeYaml || "none"}.`,
              },
              { role: "user", content: query },
            ],
          }),
        });
        if (!resp.ok) {
          throw new Error(`HTTP ${resp.status}`);
        }
        const data = (await resp.json()) as { message?: { content?: string }; response?: string };
        const replyText = data?.message?.content || data?.response;
        if (!replyText) {
          throw new Error("Empty Ollama response");
        }
        const base = buildGroundedFallback();
        return {
          ...base,
          content: replyText,
        };
      } catch {
        return buildGroundedFallback("Ollama unreachable — using local deterministic fallback");
      } finally {
        clearTimeout(timer);
      }
    }

    try {
      const res = await requestJson<{ answer?: string; sources?: { topic_id?: string; file_path?: string; node_key?: string }[] }>("/rag/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query, top_k: 4 }),
      });
      return {
        id: String(Date.now()),
        role: "assistant",
        content: res.answer || `Grounded analysis for "${query}".`,
        citations: (res.sources || []).map((s) => ({
          topic_id: s.topic_id || "topic",
          file_path: s.file_path || "",
          node_key: s.node_key,
        })),
        handoff: {
          type: "graph",
          node_key: res.sources?.[0]?.node_key || activeNode?.node_key,
          hops: "2-hop",
        },
      };
    } catch {
      return buildGroundedFallback("LLM backend unreachable — using local deterministic fallback");
    }
  },
};
