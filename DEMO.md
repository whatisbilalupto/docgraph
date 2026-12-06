# DocGraph Demo & Run Guide (NimbusX)

This guide walks through running **DocGraph** end-to-end against the **NimbusX** 500-topic DITA demo repository (`examples/nimbusx-demo/`).

---

## 1. Prerequisites

- **Python 3.11+** (`3.12` recommended)
- **Node.js 18+** (for the React Flow dashboard)
- **Git** (used for incremental diff indexing and safe PR branch creation)
- **Ollama** (optional, for local LLM mode) — OR use **Rule-based mode** (no LLM required, 100% offline)

---

## 2. Quick Start — 5 Minutes (No LLM)

```bash
git clone <repo>
cd docgraph
pip install -e .
docgraph index --repo examples/nimbusx-demo
docgraph impact --change examples/nimbusx-demo/change-deprecate-v2.yaml --repo examples/nimbusx-demo
docgraph apply --change examples/nimbusx-demo/change-deprecate-v2.yaml --repo examples/nimbusx-demo --dry-run
```

---

## 3. Full Demo — CLI

```bash
# Demo 1: Deprecate v2 (Mode B: keep file, add warning banner, move to archive-2.0.ditamap, fix xrefs, flag conrefs)
docgraph impact --change examples/deprecate-v2.yaml --repo examples/nimbusx-demo --output impact-deprecate.json
docgraph apply --change examples/deprecate-v2.yaml --repo examples/nimbusx-demo --dry-run

# Demo 2: Command change --output -> --format
docgraph impact --change examples/command-change.yaml --repo examples/nimbusx-demo

# Demo 3: New topic placement (blocks duplicates >0.85, proposes top 2 maps + position)
docgraph placement --new-topic examples/new-topic-install-k8s.dita --repo examples/nimbusx-demo

# Demo 4: Health checks (20 intentional orphans, 5 intentional broken xrefs)
docgraph orphans --repo examples/nimbusx-demo
docgraph validate --repo examples/nimbusx-demo
```

---

## 4. Full Demo — Dashboard

```bash
# Terminal 1: API
uvicorn docgraph.api.main:app --reload --port 8000

# Terminal 2: Dashboard
cd dashboard && npm install && npm run dev
```

1. Open `http://localhost:5173`.
2. **Graph Explorer**: Search `"nimbusx deploy"` -> view 1-hop / 2-hop graph, click any node to inspect metadata/links, click any edge to see `edge_type`, `source_file`, and `line`.
3. **Changes**: Select or paste `deprecate-v2.yaml` -> view impacted topics & pie chart -> click **[Preview PR]** or **[Approve]** -> PR branch created (split at 50 files max).
4. **Health**: View **20 orphans**, **5 broken links**, **10 duplicates**, and **unused keys**.

---

## 5. Full Demo — Local LLM (Ollama)

```bash
# Install Ollama: https://ollama.com
ollama pull llama3.1:8b
ollama serve
```

- **Option A (Dashboard UI)**: Go to **Settings -> LLM** -> Provider: `Ollama`, Base URL: `http://localhost:11434/v1`, Model: `llama3.1:8b` -> click **Test Connection** -> **Save**.
- **Option B (Config file)**:

```bash
cp config/llm.yaml.example config/llm.yaml
# Edit provider: ollama (default)
```

Then in **Changes -> AI Change Assistant**, type:
`"Deprecate NimbusX v2, move to v3, EOL Dec 31"`
The agent proposes an editable `change.yaml` draft (never editing files directly) until you click **Approve**.

---

## 6. Full Demo — LM Studio / vLLM

- **LM Studio**: Start local server on `http://localhost:1234`, load a model (e.g. `qwen2.5-7b-instruct`), and set Provider to `lm-studio` in **Settings**.
- **vLLM**: Run `vllm serve <model> --port 8001`, and set Provider to `vllm` with Base URL `http://localhost:8001/v1` in **Settings**.

---

## 7. Troubleshooting

| Symptom | Resolution |
| --- | --- |
| Ollama not reachable | Check `ollama serve` is running on `11434`, or switch to **Rule-based** mode in Settings (system continues without crashing). |
| Dashboard blank | Verify FastAPI is running on port `8000` (`uvicorn docgraph.api.main:app --port 8000`) and check browser CORS/proxy logs. |
| Index slow | Re-run `docgraph index --repo <path>` without `--full` to use incremental `git diff` + 1-hop re-parsing. |
| Tests failing | Run `pytest -q -k phase10` (or `phase0`..`phase15`) to isolate the failing phase. |

---

## 8. What to Show in Demo Video

- **00:00** — Graph Explorer with 500+ NimbusX nodes (paginated `<=200` nodes/view, status colors)
- **01:00** — Impact analysis for `deprecate-v2.yaml` returning 80+ impacted topics
- **02:00** — Approve PR -> Mode B deprecation banner + `archive-2.0.ditamap` + PR batching
- **03:00** — Command change (`--output` -> `--format`) classification (`task` auto-fix, `error` keep-as-is, `screenshot`, `keydef`, `conref`)
- **04:00** — AI chat with local Ollama LLM proposing `change.yaml` draft with hallucination/approval guardrails

---

## 9. V2 Features Demo

Ready for **DocGraph V2** (Topic Split & Merge, GitHub/GitLab PR Bot, DITA-OT Build Bridge, Semantic Embeddings, Translation Impact, RBAC Approval Chains, and Multi-Repo Federation)?

See [V2_DEMO.md](V2_DEMO.md) for the complete 7-part V2 walkthrough, and [MIGRATION_V1_TO_V2.md](MIGRATION_V1_TO_V2.md) to upgrade existing V1 repositories with `docgraph migrate --from v1`.
