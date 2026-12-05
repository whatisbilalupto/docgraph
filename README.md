# DocGraph

**DocGraph** is an offline-capable, graph-native DITA knowledge graph and change-impact governance layer for large documentation teams. **DITA-OT remains the publisher**; DocGraph is the understanding, impact-analysis, validation, and safe-PR layer on top.

## Key Capabilities

- **DITA XML Parser (`docgraph/parser/`)**: Hardened `lxml` parser extracting metadata (`product`, `version`, `audience`, `status`), `xref`, element-level `conref` (`conref_target_id`), `keyref`, `topicref`, and `keydef`. Malformed XML files are skipped and reported without crashing.
- **SQLite Knowledge Graph (`docgraph/graph/`)**: Canonical node keys `(file_path + product + version)` so shared topics across versions create distinct nodes. Supports `INCLUDES`, `XREFS`, `CONREFS`, `KEYREFS`, and `REPLACED_BY` edges with cycle-safe BFS traversal.
- **Incremental Indexer (`docgraph/indexer/`)**: Full index on first run, then `git diff --name-only` + 1-hop neighbor re-parsing with SHA-256 hash tracking.
- **Change Intent & Impact Engine (`docgraph/intent/`, `docgraph/impact/`)**: Parses `change.yaml` or Jira tickets (stopping with clarifying questions on missing scope or missing replacement), runs transitive BFS through `conref` chains, expands `keyref`s, protects shared `v2+v3` topics, and classifies into `auto-fixable`, `needs-review`, `keep-as-is`, and `needs-screenshot`.
- **Safe Editors & PR Batching (`docgraph/editor/`)**:
  - **Deprecation Mode B**: Keeps file, adds `status="deprecated"` + `<prolog>` metadata + `<note type="warning">` banner, cleans active maps, populates `archive-{version}.ditamap`, updates eligible `xref`s, flags `conref`s, and splits PRs at `<= 50` files (never committing to `main`).
  - **Command / Terminology Change**: Fixes `<keydef>` once, updates `<task>` `<codeph>` safely, leaves troubleshooting error examples and code-block variables untouched, flags `needs-screenshot`, and never auto-fixes `conref`s.
  - **Placement, Duplicate & Orphan Detection (`docgraph/placement/`)**: Blocks near-duplicates (`> 0.85`), scores candidate maps, requires human approval before `<topicref>` insertion, and detects orphans.
- **Validator & Safety Guard (`docgraph/validator/`)**: Checks XML well-formedness, broken `xref`s, deprecated topics in active maps, undefined `keyref`s, missing `conref` IDs, and aborts on concurrent file hash changes.
- **MCP Server, FastAPI, Dashboard & Local LLM (`docgraph/mcp/`, `docgraph/api/`, `dashboard/`, `docgraph/agent/`)**: Stdio JSON-RPC 2.0 MCP server, FastAPI backend, React + Vite + React Flow 6-page dashboard, and local/cloud LLM agent (`Ollama`, `LM Studio`, `vLLM`, `OpenAI`, `Anthropic`, `Gemini`, or `Rule-based` fallback).

## Documentation

- [DEMO.md](DEMO.md) — Quick Start, CLI/Dashboard/Ollama run instructions, and demo script
- [V2_ROADMAP.md](V2_ROADMAP.md) — Planned V2 capabilities (topic split/merge, DITA-OT bridge, multi-repo federation)
- [config/llm.yaml.example](config/llm.yaml.example) — Example local LLM configuration
