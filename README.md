# DocGraph

**DocGraph** is an offline-capable, graph-native DITA knowledge graph, impact analyzer, validator, and safe change-governance layer for large technical documentation teams. **DITA-OT remains the publisher**; DocGraph provides the structural understanding, dependency-aware impact classification, human-approved editing, and PR batching layer on top.

---

## 1. Project Overview

### What It Solves
Large DITA repositories rely on cross-references (`<xref>`), content reuse (`@conref`), map-scoped keys (`<keydef>` / `@keyref`), and multi-version shared topics. Blind find-and-replace across XML files breaks reuse chains, corrupts troubleshooting error examples or code-block variables, and accidentally deprecates topics shared across active versions.

### Core Features
- **Composite Version-Aware Graph**: Nodes are keyed by `(file_path + product + version)` (`make_node_key`), so a shared topic used in both `2.0` and `3.0` maps creates two distinct nodes and is never accidentally deprecated.
- **Hardened DITA XML Parsing**: Uses `lxml.etree` with external entity resolution and network access disabled. Malformed XML files are skipped and reported without crashing indexing or validation.
- **Incremental Git-Diff Indexing**: Full index on first run; subsequent runs use `git diff --name-only` (plus SHA-256 hash fallback) to re-parse only changed files and their 1-hop neighbors.
- **Transitive Impact Analysis & Classification**: Traverses `CONREFS` chains transitively (`A -> B -> C`), expands `KEYREFS`, handles circular references without looping, and classifies every impacted item into `auto-fixable`, `needs-review`, `keep-as-is`, or `needs-screenshot`.
- **Safe, Human-Approved Editors & PR Batching**:
  - **Deprecation Mode B**: Keeps `.dita` files on disk, sets `status="deprecated"` and `<prolog>` metadata (`deprecated-version`, `replaced-by`, `eol-date`), inserts a `<note type="warning">` banner with a replacement `<xref>`, cleans active maps, populates `archive-{version}.ditamap`, updates eligible `xref`s, flags `conref`s for human review, and generates `deprecation-report.md`.
  - **Command & Terminology Changes**: Fixes `<keydef>` once, updates `<task>` `<codeph>` and active prose safely, preserves troubleshooting error examples, code-block variables (`<codeblock>`, `<varname>`, `<parmname>`, `<apiname>`), and screenshot `<image alt="...">`, and never auto-fixes `conref` consumers.
  - **Placement, Duplicate & Orphan Detection**: Validates `product`, `version`, and `audience`, blocks near-duplicates (`similarity > 0.85`) with `xref`/`conref` reuse suggestions, ranks top-2 candidate maps + `insert_after` topic, requires explicit approval before inserting `<topicref>`, and detects orphan topics.
  - **PR Safety**: Never commits directly to `main`; splits PRs at `<= 50` files (`part-1`, `part-2`, ...) and aborts on concurrent external edits (`ConcurrentEditError`).
- **Four Interfaces**: Typer CLI (`docgraph`), stdio JSON-RPC 2.0 MCP server (`docgraph mcp`), FastAPI REST backend (`docgraph.api.main:app`), and a 6-page React + Vite + React Flow dashboard (`dashboard/`).
- **Local & Cloud LLM Agent (`docgraph/agent/`)**: Supports Ollama (default), LM Studio, vLLM, OpenAI, Anthropic, Google Gemini, or 100% offline **Rule-based** mode with automatic fallback when a local LLM is unreachable.

---

## 2. Architecture & How It Works

### Repository Structure
```text
docgraph/
├── config/
│   └── llm.yaml.example          # Default Ollama LLM configuration template
├── dashboard/                    # React 18 + Vite + React Flow (@xyflow/react) UI
│   ├── package.json
│   ├── vite.config.js            # Dev server on :5173 with /api -> :8000 proxy
│   └── src/
│       ├── App.jsx               # Navigation shell wrapped in ReactFlowProvider
│       ├── api.js                # Fetch helpers for /api/*
│       └── pages/
│           ├── GraphExplorer.jsx # <=200-node paginated graph, 1/2-hop, node/edge panels
│           ├── ChangesPage.jsx   # AI assistant, impact donut chart, Preview PR / Approve
│           ├── PlacementPage.jsx # .dita upload, duplicate check, map insertion
│           ├── HealthPage.jsx    # Orphans, broken links, duplicates, unused keys
│           ├── ActivityLogPage.jsx
│           └── SettingsPage.jsx  # LLM provider config & connection test
├── docgraph/
│   ├── parser/                   # lxml DITA topic & map parser (dita_parser.py, models.py)
│   ├── graph/                    # SQLite store & cycle-safe BFS traversal (store.py, models.py)
│   ├── indexer/                  # Full + git-diff 1-hop incremental indexer (indexer.py, git_diff.py)
│   ├── intent/                   # YAML & Jira ChangeIntent parser + conflict detection
│   ├── impact/                   # Transitive BFS impact engine & 4-way classifier
│   ├── editor/                   # Mode B, command/term, hardening, and <=50-file git PR batching
│   ├── placement/                # Placement scoring, >0.85 duplicate blocking, orphan detection
│   ├── validator/                # XML, xref, active-map, keyref, conref, and hash safety checks
│   ├── mcp/                      # JSON-RPC 2.0 stdio MCP server & 6 graph tools
│   ├── cli/main.py               # Typer CLI entrypoint (11 commands)
│   ├── api/main.py               # FastAPI backend (17 /api/* endpoints)
│   └── agent/                    # Local/cloud LLM service, guardrails, rule-based fallback
├── examples/
│   ├── nimbusx-demo/             # 500-topic NimbusX demo corpus (5 guides x 100 + shared/orphans/maps)
│   ├── deprecate-v2.yaml
│   ├── command-change.yaml
│   ├── command-change-output-to-format.yaml
│   ├── terminology-dashboard-to-console.yaml
│   ├── new-topic-example.yaml
│   └── new-topic-install-k8s.dita
├── scripts/
│   └── generate_nimbusx_demo.py  # Programmatic generator for examples/nimbusx-demo/
├── tests/                        # Phase 0–15 test suite (167 tests)
├── DEMO.md                       # Step-by-step demo & video walkthrough
├── V2_ROADMAP.md                 # Planned V2 capabilities
├── docker-compose.yml            # Optional Compose stack (api + dashboard + ollama)
├── pyproject.toml                # Python >=3.11 packaging & dependencies
└── pytest.ini                    # Pytest configuration (testpaths = tests)
```

### End-to-End Data Flow
1. **Parse & Index**: `docgraph/indexer/indexer.py` discovers `.dita`, `.ditamap`, and `.bookmap` files, parses them safely with `docgraph/parser/dita_parser.py`, and persists nodes (`topics`, `maps`, `keys`), `edges`, `indexed_files` (SHA-256), and `index_state` into `<repo>/.docgraph/docgraph.db` (`docgraph/graph/store.py`).
2. **Intent & Impact**: `docgraph/intent/parser.py` validates `change.yaml` or Jira JSON (halting with clarifying questions on missing scope or missing deprecation replacement). `docgraph/impact/engine.py` queries `GraphStore` via cycle-safe BFS, expands keyrefs, protects shared multi-version topics, inspects XML element contexts, and produces an `ImpactReport`.
3. **Propose & Approve**: Either a human runs CLI/Dashboard directly or `DocGraphAgent` (`docgraph/agent/service.py`) drafts `change.yaml` and previews impact via `docgraph/mcp/tools.py` without modifying files.
4. **Safe Edit & Validate**: On explicit approval, `docgraph/editor/` snapshots file SHA-256 hashes (`docgraph/validator/safety.py`), applies scoped XML updates, generates a Markdown report, and commits `<= 50`-file PR branches (`docgraph/editor/git_pr.py`). `docgraph/validator/validator.py` verifies the repository post-edit.

---

## 3. Prerequisites

Verified against `pyproject.toml`, `dashboard/package.json`, and `docker-compose.yml`:
- **Python**: `>= 3.11` (tested with `Python 3.12.16`)
- **Node.js**: `>= 18` with `npm` (required for `dashboard/` using `vite@^5.4.0` and `react@^18.3.1`)
- **Git**: Required for incremental `git diff --name-only` indexing and PR branch creation
- **SQLite**: Uses Python standard library `sqlite3` (no external DB server needed)
- **LLM Runtime (Optional)**:
  - **Ollama** (`http://localhost:11434/v1`, default `llama3.1:8b`), **LM Studio** (`http://localhost:1234/v1`), or **vLLM** (`http://localhost:8001/v1`)
  - Or run in **Rule-based** mode (`provider: rule-based`) with zero LLM dependencies

---

## 4. Installation

### 1. Clone and Install Python Package
```powershell
git clone https://github.com/mdbilal1988/docgraph.git
cd docgraph
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```
*(On macOS/Linux, activate with `source .venv/bin/activate`.)*

Verify CLI installation:
```powershell
docgraph version
docgraph --help
```

### 2. Install Dashboard Dependencies
```powershell
cd dashboard
npm install
cd ..
```

---

## 5. Configuration

### Environment Variables
| Variable | Default | Controlled Component | Description |
| --- | --- | --- | --- |
| `DOCGRAPH_REPO` | `.` (or `examples/nimbusx-demo` if indexed) | `docgraph/api/main.py` | Default DITA repository root served by FastAPI. |
| `OPENAI_API_KEY` | `None` | `docgraph/agent/config.py` | API key used when `provider: openai`. |
| `ANTHROPIC_API_KEY` | `None` | `docgraph/agent/config.py` | API key used when `provider: anthropic`. |
| `GEMINI_API_KEY` | `None` | `docgraph/agent/config.py` | API key used when `provider: gemini`. |

### LLM Configuration (`config/llm.yaml`)
`docgraph/agent/config.py` loads `config/llm.yaml` if present, otherwise falls back to `config/llm.yaml.example`, or defaults to Ollama:

```powershell
Copy-Item config\llm.yaml.example config\llm.yaml
```

Settings in `config/llm.yaml`:
| Key | Default (`config/llm.yaml.example`) | Description |
| --- | --- | --- |
| `provider` | `ollama` | One of `ollama`, `lm-studio`, `vllm`, `openai`, `anthropic`, `gemini`, `rule-based` (aliases: `none`, `lm_studio`, `rule_based`, `llama.cpp`, `openai-compatible`). |
| `base_url` | `http://localhost:11434/v1` | OpenAI-compatible or Anthropic base URL. Auto-populated per provider if omitted. |
| `model` | `llama3.1:8b` | Model identifier (e.g. `llama3.1:8b`, `qwen2.5:7b-instruct`, `gpt-4o-mini`). |
| `api_key` | `None` | Optional inline key or `${ENV_VAR}` reference; never hardcoded. |
| `temperature` | `0.1` | Sampling temperature. |
| `max_tokens` | `2000` | Maximum completion tokens. |
| `timeout` | `60` | HTTP timeout in seconds (also accepts `timeout_seconds`). |

### Graph Database Location
By default, `docgraph index --repo <path>` writes the SQLite database to `<repo>/.docgraph/docgraph.db` (configurable via `--db`).

---

## 6. Usage

### CLI Workflow (`docgraph`)
```powershell
# 1. Index the 500-topic NimbusX demo repository
docgraph index --repo examples/nimbusx-demo

# 2. Validate a change specification YAML (or Jira JSON with --jira)
docgraph intent examples/deprecate-v2.yaml --json

# 3. Run impact analysis and export JSON
docgraph impact --change examples/deprecate-v2.yaml --repo examples/nimbusx-demo --output impact.json

# 4. Preview (dry-run) or apply changes safely on a PR branch
docgraph apply --change examples/deprecate-v2.yaml --repo examples/nimbusx-demo --dry-run
docgraph apply --change examples/command-change.yaml --repo examples/nimbusx-demo --approve --approve-conrefs

# 5. Placement, orphan detection, validation, and graph inspection
docgraph placement --new-topic examples/new-topic-install-k8s.dita --repo examples/nimbusx-demo
docgraph orphans --repo examples/nimbusx-demo
docgraph validate --repo examples/nimbusx-demo
docgraph graph --topic install-guide/install-overview.dita --repo examples/nimbusx-demo --hops 2

# 6. Parse a single DITA file or start the stdio MCP server
docgraph parse examples/nimbusx-demo/install-guide/install-overview.dita --summary
docgraph mcp
```

### FastAPI Server & Endpoints
Start the API server:
```powershell
$env:DOCGRAPH_REPO = "examples/nimbusx-demo"
uvicorn docgraph.api.main:app --reload --port 8000
```

Key endpoints (`docgraph/api/main.py`):
- `GET /api/topics?product=NimbusX&version=2.0&status=active&limit=200&offset=0`
- `GET /api/graph?topic_id=install-guide/install-overview.dita&hops=2` (or omit `topic_id` for `<=200`-node paginated graph)
- `POST /api/impact` (body: `{"change_yaml": "<yaml>"}` or `{"change": {...}}`) & `GET /api/impact?change_id=CHG-DEPRECATE-V2`
- `POST /api/apply` (requires `"approval": true`; returns HTTP `403` otherwise):
  ```json
  {
    "change_yaml": "change_id: CHG-01\ntype: deprecate\nproduct: NimbusX\nversion: '2.0'\nreplacement_version: '3.0'",
    "approval": true,
    "dry_run": true,
    "rejected_files": []
  }
  ```
- `GET /api/health` — returns `orphans`, `broken_links`, `duplicates`, `unused_keys`, and `counts`
- `GET /api/placement?new_topic=examples/new-topic-install-k8s.dita`, `POST /api/placement/upload`, `POST /api/placement/insert` (`"approval": true` required)
- `GET /api/activity`, `POST /api/activity`
- `GET /api/settings/llm`, `POST /api/settings/llm`, `POST /api/settings/llm/test`
- `POST /api/agent/propose` (`{"prompt": "Deprecate NimbusX v2, move to v3, EOL Dec 31"}`) & `POST /api/agent/classify`

### Dashboard UI
In a second terminal:
```powershell
cd dashboard
npm run dev
```
Open `http://localhost:5173` to use **Graph Explorer**, **Changes** (AI Change Assistant + impact donut chart + PR preview/approval), **Placement**, **Health**, **Activity Log**, and **Settings**.

### Running Tests
```powershell
# Run the full test suite (167 tests across Phases 0–15)
pytest -q

# Run a specific phase
pytest -v tests/test_phase10_demo_data.py
```

---

## 7. Scaling & Production Deployment

### Containerized Stack (`docker-compose.yml`)
`docker-compose.yml` defines three services (`api`, `dashboard`, and `ollama`):
- `api`: runs `uvicorn docgraph.api.main:app --host 0.0.0.0 --port 8000` with `DOCGRAPH_REPO=/app/examples/nimbusx-demo` and mounted `./examples/nimbusx-demo` and `./config`. *(Add a `Dockerfile` installing `pyproject.toml` dependencies when building the `api` image.)*
- `dashboard`: `node:20-alpine` serving Vite on port `5173` (or serve the static production bundle built via `cd dashboard && npm run build` behind Nginx/reverse proxy).
- `ollama`: `ollama/ollama:latest` on port `11434` with persistent `ollama_data` volume.

### Performance & Governance Scaling
- **Incremental Indexing**: Keep `docgraph index` running incrementally (without `--full`) in CI/CD or pre-commit hooks; only `git diff --name-only` files and their 1-hop neighbors are re-parsed, keeping 500+ topic repositories sub-second on incremental edits.
- **SQLite Indexes**: `GraphStore` (`docgraph/graph/store.py`) indexes `topics(file_path)`, `topics(product, version)`, `maps(product, version)`, `keys(key_name)`, and `edges(source|target|edge_type)`. Keep `.docgraph/docgraph.db` on fast local SSD storage (avoid network-mounted SQLite files under concurrent writes).
- **Dashboard Graph Virtualization/Pagination**: `/api/graph` enforces `limit <= 200` (`offset` pagination) so repositories with 500+ topics render smoothly in `@xyflow/react` without browser memory spikes.
- **PR Size Guardrails**: `create_pr_batches` (`docgraph/editor/git_pr.py`) splits large edits into batches of `<= 50` files (`part-1`, `part-2`, ...) and `EditSafetyGuard` (`docgraph/validator/safety.py`) aborts on concurrent disk modifications.
- **V2 Scaling Path**: See [V2_ROADMAP.md](V2_ROADMAP.md) for planned multi-repo federation, DITA-OT publishing bridge, and local embedding similarity.

---

## 8. Troubleshooting

| Issue | Cause | Fix |
| --- | --- | --- |
| `Local LLM not reachable at http://localhost:11434` | Ollama is not running or wrong `base_url`. | Start `ollama serve` (and `ollama pull llama3.1:8b`), or switch **Provider** to `rule-based` in Dashboard **Settings** (system continues offline without crashing). |
| Dashboard shows blank data or `404` / `500` on `/api/*` | FastAPI backend is not running on port `8000`, or `DOCGRAPH_REPO` is unindexed. | Start `uvicorn docgraph.api.main:app --port 8000` and run `docgraph index --repo <path>` first. |
| `Graph database not found at '<repo>/.docgraph/docgraph.db'` | CLI/MCP/API queried a repo before initial indexing. | Run `docgraph index --repo <path>` (or pass `--db <path>`). |
| `ApprovalRequiredError` or HTTP `403` on apply/insert | Safety gate blocked unapproved file mutation. | Pass `approval=true` in API/MCP payloads, or `--approve` on CLI `placement --insert`. |
| `ConcurrentEditError` during `apply` | A target DITA file's SHA-256 hash changed on disk mid-edit. | Re-index (`docgraph index --repo <path>`), re-run impact analysis, and retry `apply`. |
| `Replacement required` / clarifying questions error | `deprecate` intent missing `replacement_version`, or Jira/prompt missing `product`/`version`. | Supply `product`, `version`, and `replacement_version` in `change.yaml` or prompt. |
