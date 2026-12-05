# DocGraph User Guide

A complete, verified guide to installing, configuring, running, and scaling **DocGraph**—an offline-capable DITA knowledge graph, impact analyzer, validator, and safe PR governance layer.

---

## 1. Overview & Architecture

DocGraph sits alongside **DITA-OT** (which remains your publishing engine) to give large documentation teams structural visibility and safe, classification-driven change automation across DITA topics, maps, `xref`s, `@conref` reuse chains, and `@keyref`/`<keydef>` keys.

### Core Components

| Component | Module Path | Responsibility |
| --- | --- | --- |
| **DITA XML Parser** | `docgraph/parser/` | Hardened `lxml.etree` parser (`resolve_entities=False`, `no_network=True`, `load_dtd=False`) extracting metadata, `xref`, element-level `conref` (`conref_target_id`), `keyref`, `topicref`, and `keydef`. Skips malformed XML without crashing. |
| **SQLite Knowledge Graph** | `docgraph/graph/` | Stores `topics`, `maps`, `keys`, `edges`, `indexed_files`, and `index_state` in `<repo>/.docgraph/docgraph.db`. Nodes use composite key `(file_path \| product \| version)`. |
| **Incremental Indexer** | `docgraph/indexer/` | Full index on first run; subsequent runs use `git diff --name-only` (with SHA-256 fallback) to re-parse only changed files and their 1-hop neighbors. |
| **Change Intent Parser** | `docgraph/intent/` | Validates `change.yaml` and Jira JSON tickets (`deprecate`, `command_change`, `terminology_change`, `version_bump`, `product_rename`). Rejects vague inputs and detects conflicting tickets. |
| **Impact Engine** | `docgraph/impact/` | Cycle-safe transitive BFS across `CONREFS`, `XREFS`, and expanded `KEYREFS`. Protects shared `v2+v3` topics and classifies items into `auto-fixable`, `needs-review`, `keep-as-is`, and `needs-screenshot`. |
| **Safe Editors & PR Batcher** | `docgraph/editor/` | Applies Mode B deprecation, command/terminology updates, product rename, version bump, file move/rename, and unreferenced topic deletion. Never commits to `main`; splits PRs at `<= 50` files. |
| **Placement & Orphan Engine** | `docgraph/placement/` | Validates `product`/`version`/`audience`, blocks near-duplicates (`> 0.85`), ranks top-2 candidate maps, gates `<topicref>` insertion on `approved=True`, and detects orphans. |
| **Validator & Safety Guard** | `docgraph/validator/` | Checks XML well-formedness, broken `xref`s, deprecated topics in active maps, undefined `keyref`s, missing `conref` IDs, and aborts on concurrent disk edits (`ConcurrentEditError`). |
| **CLI, MCP, API, Dashboard, Agent** | `docgraph/{cli,mcp,api,agent}/`, `dashboard/` | Typer CLI (`docgraph`), JSON-RPC 2.0 stdio MCP server (`docgraph mcp`), FastAPI backend (`:8000`), React Flow Dashboard (`:5173`), and local/cloud LLM agent. |

### Prerequisites
- **Python**: `>= 3.11` (verified on `Python 3.12.16`)
- **Node.js**: `>= 18` with `npm` (for the React + Vite + React Flow dashboard)
- **Git**: Required for incremental `git diff` indexing and PR branch creation
- **LLM Runtime (Optional)**: Ollama (`http://localhost:11434/v1`), LM Studio (`http://localhost:1234/v1`), vLLM, or cloud keys (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`). **Rule-based mode** works 100% offline with zero LLM runtime.

---

## 2. Download & Installation

DocGraph is installed from source via `pip` (or `uv`). There are no separate prebuilt OS binaries; `pip install -e .` registers the `docgraph` console script on your `PATH`.

### macOS & Linux
```bash
git clone https://github.com/mdbilal1988/docgraph.git
cd docgraph
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# Install Dashboard frontend dependencies
cd dashboard && npm install && cd ..

# Verify installation
docgraph version
```

### Windows (PowerShell)
```powershell
git clone https://github.com/mdbilal1988/docgraph.git
cd docgraph
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# Install Dashboard frontend dependencies
cd dashboard; npm install; cd ..

# Verify installation
docgraph version
```

Verified output:
```text
docgraph 0.1.0
```

---

## 3. Configuration

### Environment Variables

| Variable | Default | Used By | Purpose |
| --- | --- | --- | --- |
| `DOCGRAPH_REPO` | `.` (or `examples/nimbusx-demo` if indexed) | `docgraph/api/main.py` | Default DITA repository path served by FastAPI. |
| `OPENAI_API_KEY` | `None` | `docgraph/agent/config.py` | API key when `provider: openai`. |
| `ANTHROPIC_API_KEY` | `None` | `docgraph/agent/config.py` | API key when `provider: anthropic`. |
| `GEMINI_API_KEY` | `None` | `docgraph/agent/config.py` | API key when `provider: gemini`. |

### LLM Configuration (`config/llm.yaml`)
Copy `config/llm.yaml.example` to `config/llm.yaml` to customize LLM settings (`docgraph/agent/config.py` loads `config/llm.yaml` first, then `config/llm.yaml.example`, then built-in defaults):

```yaml
# config/llm.yaml — Complete Annotated Example
# Supported providers: ollama | lm-studio | vllm | openai | anthropic | gemini | rule-based
# Aliases accepted: none, lm_studio, rule_based, llama.cpp, openai-compatible
provider: ollama

# Auto-populated per provider if omitted:
#   ollama:     http://localhost:11434/v1
#   lm-studio:  http://localhost:1234/v1
#   vllm:       http://localhost:8001/v1
#   openai:     https://api.openai.com/v1
#   anthropic:  https://api.anthropic.com/v1
#   gemini:     https://generativelanguage.googleapis.com/v1beta/openai
base_url: http://localhost:11434/v1

# Model identifier served by the provider
model: llama3.1:8b

# Optional inline key or ${ENV_VAR} reference (never hardcode secrets in git)
# api_key: ${OPENAI_API_KEY}

# Sampling & HTTP settings
temperature: 0.1
max_tokens: 2000
timeout: 60          # Also accepts 'timeout_seconds'
```

### Change Specification Schema (`change.yaml`)
All change operations use a validated `change.yaml` schema (`docgraph/intent/models.py`):

```yaml
change_id: CHG-DEPRECATE-V2
type: deprecate                      # deprecate | command_change | terminology_change | version_bump | product_rename
product: NimbusX
version: "2.0"
replacement_version: "3.0"           # Required for 'deprecate' and 'version_bump'
replacement_topic: install-guide/install-overview.dita
eol_date: "2026-12-31"
action_mode: mode_b
exclude_changelogs: true             # Excludes *changelog*, *release-notes*, *whats-new*
```

---

## 4. Core Usage Walkthrough

This walkthrough uses the included 500-topic **NimbusX** demo corpus (`examples/nimbusx-demo/`).

### Step 1: Index the Repository
```bash
docgraph index --repo examples/nimbusx-demo
```
Verified output on a clean workspace:
```text
Indexed (full) repo=...\nimbusx-demo db=...\nimbusx-demo\.docgraph\docgraph.db
Files: scanned=543 parsed=543 changed=543 neighbors=0 deleted=0 skipped=0
Graph: topics=533 maps=10 edges=1494
```

### Step 2: Analyze Change Impact
```bash
docgraph impact --change examples/nimbusx-demo/change-deprecate-v2.yaml --repo examples/nimbusx-demo
```
Verified output:
```text
Impact [CHG-DEPRECATE-V2] type=deprecate product='NimbusX' version='2.0' total_impacted=135
Summary: auto-fixable=110 needs-review=0 keep-as-is=25 needs-screenshot=0 excluded=0 key_expansions=35 impacted_keydefs=0
  - command-reference/nimbusx-cmd-001.dita (auto-fixable, action=deprecate, via=seed, hop=0) [deprecate]
  ...
  - troubleshooting-guide/error-001.dita (keep-as-is, action=keep-as-is, via=xref, hop=1)
```

For command changes (`--output` → `--format`), DocGraph classifies task `<codeph>`, screenshots, conrefs, and troubleshooting error examples separately:
```bash
docgraph impact --change examples/command-change.yaml --repo examples/nimbusx-demo
```
Verified output:
```text
Impact [CHG-CMD-OUTPUT-FORMAT] type=command_change product='NimbusX' version='2.0' total_impacted=125
Summary: auto-fixable=20 needs-review=75 keep-as-is=25 needs-screenshot=5 excluded=0 key_expansions=25 impacted_keydefs=0
  - command-reference/nimbusx-cmd-001.dita (needs-screenshot, action=retake-screenshot, via=seed, hop=0)
  ...
  - command-reference/nimbusx-cmd-006.dita (auto-fixable, action=update-command, via=seed, hop=0)
```

### Step 3: Preview (Dry-Run) and Apply Safe PR Batches
```bash
docgraph apply --change examples/nimbusx-demo/change-deprecate-v2.yaml --repo examples/nimbusx-demo --dry-run
```
Verified output (notice automatic 50-file PR splitting):
```text
Apply [CHG-DEPRECATE-V2] (DRY-RUN) type=deprecate deprecated=35 xrefs_fixed=75 keydefs_fixed=0 occurrences_fixed=0 conref_sources_fixed=0 conrefs_flagged=0 maps_cleaned=3 kept_as_is=25 needs_screenshot=0 total_files_changed=115
Archive map: maps/archive-2.0.ditamap
Report: deprecation-report.md
PR batch 1/3: docgraph/CHG-DEPRECATE-V2-part-1 <- main [50 files]
PR batch 2/3: docgraph/CHG-DEPRECATE-V2-part-2 <- main [50 files]
PR batch 3/3: docgraph/CHG-DEPRECATE-V2-part-3 <- main [15 files]
```

### Step 4: Place New Topics, Detect Orphans, and Validate
```bash
docgraph placement --new-topic examples/new-topic-install-k8s.dita --repo examples/nimbusx-demo
```
Verified output:
```text
Placement proposal for 'examples/new-topic-install-k8s.dita' (product='NimbusX', version='3.0', audience='user'):
  1. maps/v3-guide.ditamap (title='NimbusX v3 Guide', score=132.25, confidence=1.00)
     insert_after='command-reference/nimbusx-cmd-031.dita' chapter='' shared=['install', 'nimbusx', 'deploy']
  2. maps/command-reference.ditamap (title='NimbusX Command Reference', score=61.20, confidence=1.00)
     insert_after='command-reference/nimbusx-cmd-001.dita' chapter='' shared=['deploy', 'nimbusx']
```

Check orphans and validate broken links:
```bash
docgraph orphans --repo examples/nimbusx-demo
docgraph validate --repo examples/nimbusx-demo
```
Verified output (`validate` exits `1` when errors are detected):
```text
Orphan topics: 20
  - orphans/orphan-01.dita ...
  - orphans/orphan-20.dita (id='orphan_20', title='Orphan Topic 20', product='NimbusX', version='3.0', audience='user')

Validation [INVALID] repo=...\nimbusx-demo files_checked=543 errors=5 warnings=0 total_issues=5
  - [ERROR] broken_xref at troubleshooting-guide/troubleshoot-deploy-01.dita:19 (target=../install-guide/nonexistent-01.dita): Broken xref '../install-guide/nonexistent-01.dita': target file 'install-guide/nonexistent-01.dita' does not exist.
  ...
```

### Step 5: Launch the Web Dashboard
Start the FastAPI backend and Vite frontend in two terminals:
```bash
# Terminal 1 (API on :8000)
DOCGRAPH_REPO=examples/nimbusx-demo uvicorn docgraph.api.main:app --reload --port 8000

# Terminal 2 (Dashboard on :5173)
cd dashboard && npm run dev
```

Open `http://localhost:5173/` to explore the live graph, analyze changes, and inspect repository health:

![DocGraph Graph Explorer](./assets/01-graph-explorer.png)

![DocGraph Changes Impact Analysis](./assets/02-changes-impact.png)

![DocGraph Repository Health](./assets/03-health-page.png)

---

## 5. Scaling Use Cases

### Use Case 1: Large Multi-Guide / Monorepo Documentation Sets
When indexing 500+ topic repositories or monorepos:
- Scope indexing directly to the DITA root (`--repo docs/nimbusx`) and store the SQLite DB on fast local SSD (`--db /var/cache/docgraph/nimbusx.db`).
- `docgraph/api/main.py` enforces `limit <= 200` with `offset` pagination on `GET /api/graph` and `GET /api/topics` so React Flow renders 500+ node graphs smoothly (`Page 1 / 3` in Graph Explorer).
- `create_pr_batches` (`docgraph/editor/git_pr.py`) automatically chunks large edits into `<= 50`-file PR branches (`part-1`, `part-2`, ...) so reviewers are never overwhelmed by 300-file diffs.

### Use Case 2: Incremental Updates & CI/CD Pipeline Integration
After the initial full index, subsequent `docgraph index` runs use `git diff --name-only` and only re-parse changed files plus their 1-hop graph neighbors.

Verified incremental run after editing `shared/shared-warning.dita` in the 543-file NimbusX repo:
```text
Indexed (incremental) repo=...\nimbusx-demo db=...\nimbusx-demo\.docgraph\docgraph.db in 1256.75ms
Files: scanned=543 parsed=45 changed=1 neighbors=44 deleted=0 skipped=0
Graph: topics=533 maps=10 edges=1494
```
Only **45 of 543** files were re-parsed (`1` changed + `44` 1-hop neighbors) in **1.26 seconds**.

Example CI validation step (exits `1` on broken `xref`s, missing `conref` IDs, undefined `keyref`s, invalid XML, or deprecated topics in active maps):
```bash
docgraph index --repo ./docs
docgraph validate --repo ./docs --json > validation-report.json
```

### Use Case 3: Performance Tuning & Local LLM Configuration
- **SQLite Indexing**: `GraphStore` (`docgraph/graph/store.py`) creates B-tree indexes on `topics(file_path)`, `topics(product, version)`, `maps(product, version)`, `keys(key_name)`, and `edges(source|target|edge_type)`.
- **Local LLM Throughput**: For offline teams, point `config/llm.yaml` to a dedicated vLLM or Ollama GPU host:
  ```yaml
  provider: vllm
  base_url: http://gpu-llm.internal:8001/v1
  model: meta-llama/Llama-3.1-8B-Instruct
  temperature: 0.1
  max_tokens: 2000
  timeout: 60
  ```
- **Zero-Latency Offline Fallback**: Set `provider: rule-based` (or leave local LLM stopped); `DocGraphAgent` falls back cleanly to deterministic parsing and classification without crashing.

### Use Case 4: Multi-Agent / MCP Server Integration at Scale
Expose DocGraph's 6 governed tools (`find_impacted_topics`, `get_topic_graph`, `get_replacement`, `find_orphans`, `suggest_placement`, `apply_change`) over stdio JSON-RPC 2.0 to IDE agents or orchestration pipelines:
```bash
docgraph mcp
```
All mutations via MCP `apply_change` strictly enforce boolean `approval: true` (rejecting `false`, `"false"`, `1`, or unapproved `dry_run`), ensuring autonomous agents can propose and inspect impact safely while humans retain final merge/apply authority.

---

## 6. Troubleshooting & FAQ

| Issue | Cause | Fix |
| --- | --- | --- |
| `Local LLM not reachable at http://localhost:11434` | Ollama is not running or `base_url` is misconfigured. | Start `ollama serve` (and `ollama pull llama3.1:8b`), or switch **Provider** to `rule-based` in Dashboard **Settings**. |
| `Graph database not found at '<repo>/.docgraph/docgraph.db'` | Querying CLI/API/MCP before indexing. | Run `docgraph index --repo <path>` first (or pass `--db <path>`). |
| Dashboard shows empty state or API `404`/`500` | FastAPI backend is not running on port `8000`. | Start `uvicorn docgraph.api.main:app --port 8000` with `DOCGRAPH_REPO` set to your indexed repo. |
| `ApprovalRequiredError` or HTTP `403` | Mutation attempted without explicit approval flag. | Pass `approval=true` in `/api/apply` or MCP `apply_change`, or `--approve` on CLI `placement --insert`. |
| `ConcurrentEditError` during `apply` | Target file SHA-256 changed on disk mid-operation. | Re-run `docgraph index --repo <path>` and `docgraph impact` before retrying `apply`. |
| `docgraph validate` exits `1` on `examples/nimbusx-demo` | Expected behavior: the demo corpus includes 5 intentional broken `xref`s for validator testing. | Inspect the `broken_xref` paths printed by `docgraph validate` to verify validator detection. |
