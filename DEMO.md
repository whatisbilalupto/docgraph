# DocGraph v4 — Documentation.AI Workbench Demo Walkthrough

This guide walks through the streamlined **DocGraph v4** platform end to end with the bundled `examples/nimbusx-demo/` corpus (zero external API keys required — works 100% offline).

---

## 1. Prerequisites

- Python `3.11+` with DocGraph dependencies installed (`pip install -r requirements.txt`)
- Node.js `20+` for the React workbench (`cd dashboard && npm install`)
- Optional: Ollama (`llama3.1:8b`), LM Studio, vLLM, or Rust (`cargo`) for `crates/docgraph-core/`

---

## 2. Quick Start

```bash
# 1. Index the NimbusX demo repository
docgraph index --repo examples/nimbusx-demo

# 2. Start the FastAPI backend (:8000) with mock DITA-OT enabled
DITA_OT_MOCK=true uvicorn docgraph.api.main:app --port 8000

# 3. In a second terminal, start the React workbench (:5173)
cd dashboard && npm run dev
```

Open **http://localhost:5173**.

---

## 3. Full Demo — CLI

```bash
docgraph index --repo examples/nimbusx-demo
docgraph readiness --repo examples/nimbusx-demo --json
docgraph impact --repo examples/nimbusx-demo --change examples/nimbusx-demo/change-deprecate-v2.yaml
docgraph apply --repo examples/nimbusx-demo --change examples/nimbusx-demo/change-deprecate-v2.yaml --dry-run
docgraph placement examples/new-topic-install-k8s.dita --repo examples/nimbusx-demo
docgraph orphans --repo examples/nimbusx-demo
docgraph validate --repo examples/nimbusx-demo

# Dual MCP modes
docgraph mcp --mode reader      # read-only search_docs + get_section
docgraph mcp --mode authoring   # full propose/impact/draft/validate tools
```

---

## 4. Full Demo — Dashboard (7-Page Documentation.AI Workbench)

### A. Workbench — Slash-Command Block Editor & In-Editor AI (`/`)
1. Pick any `.dita` topic from the left tree.
2. Type `/` to open the slash-command menu (`/callout`, `/codegroup`, `/steps`, `/api`, `/conref`, `/heading`, `/note`).
3. Toggle **Edit / Split / Preview** for live safe rendering.
4. Run an **In-Editor AI** action (`Draft`, `Rewrite`, `Generate from code`, `Review`) — uses Ollama if reachable, or deterministic `rule-based` fallback offline.
5. Click **Save** (sends explicit `approval: true` to `PUT /api/topic`).

### B. Knowledge Graph (`/graph`)
- Switch between **OWL Graph** (VOWL SVG + violet orphan ring), **Globe** (3D canvas projection), and **2D Flat** (`@xyflow/react`).

### C. Automations & Approval Inbox (`/automations`)
- Create triggers (`cron`, `webhook`, `feedback`, `changelog`), run manually with a code diff or ticket list, review **Changed / Already Covered / Why**, and click **Accept & Approve** (`approval: true`) or **Reject**.

### D. OpenAPI Import & Interactive Playground (`/playground`)
- Import `openapi.yaml` / `openapi.json`, generate DITA `<reference>` or MDX docs (`approval: true`), and run live **Try It** requests (SSRF-guarded by default unless `DOCGRAPH_ALLOW_LOCAL_PLAYGROUND=true`).

### E. Insights, Agent Readiness & `llms.txt` (`/insights`)
- Click **Compute Score** for the **Agent Readiness Score (0–100)** across 5 dimensions.
- Preview, copy, or download **`llms.txt`** and **`llms-full.txt`**.
- Review page views, helpfulness ratings, low-confidence **Ask AI** content gaps, and audit activity.

### F. Guardrails (`/guardrails`) & Settings (`/settings`)
- Manage Styleguide, Accessibility, and Inclusiveness policies (`Warn | Block`) and upload YAML/JSON/MD rulesets.
- Connect repos, configure LLM providers (canonical **`rule-based`** offline mode), and copy **Dual MCP** JSON snippets.

---

## 5. Local LLM (Ollama)

```bash
ollama pull llama3.1:8b
ollama pull nomic-embed-text
```

Select **Ollama** in **Settings** (`http://localhost:11434/v1`, model `llama3.1:8b`) or leave in **`rule-based`** offline mode.

## 6. LM Studio / vLLM

Switch Provider in **Settings** to **LM Studio** (`http://localhost:1234/v1`) or **vLLM** (`http://localhost:8001/v1`).

---

## 7. Hybrid Rust Core (`crates/docgraph-core/`)

When built with Cargo (`cargo build --release --manifest-path crates/docgraph-core/Cargo.toml`):

```bash
docgraph-mcp-rs mcp --mode reader --db examples/nimbusx-demo/.docgraph/docgraph.db
docgraph-mcp-rs scan --repo examples/nimbusx-demo
docgraph-mcp-rs llms --db examples/nimbusx-demo/.docgraph/docgraph.db
```

When `docgraph-mcp-rs` is not on `PATH`, DocGraph transparently falls back to pure Python.

---

## 8. Troubleshooting

- **Database not found:** Run `docgraph index --repo examples/nimbusx-demo` first.
- **LLM unreachable:** DocGraph automatically falls back to deterministic `rule-based` mode with an inline banner.
- **Playwright SSRF guard:** Localhost targets in `/api/openapi/try` require `DOCGRAPH_ALLOW_LOCAL_PLAYGROUND=true`.

## 9. Demo Video

See the [DocGraph Admin Guide & 4K Video Tutorials](https://whatisbilalupto.github.io/docgraph/).
