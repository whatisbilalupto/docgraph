# Upgrading DocGraph from V1 to V2

DocGraph V2 adds automated topic split/merge, GitHub/GitLab webhook PR bot, targeted DITA-OT builds, local semantic embeddings, XLIFF translation impact tracking, RBAC approval chains, and multi-repo federation — **while keeping 100% backward compatibility with all V1 graphs, CLI commands, and `change.yaml` files**.

---

## 1. Upgrade Steps

### Step 1: Update & Install DocGraph V2
```powershell
git pull origin main
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# Rebuild Dashboard dependencies if using the React UI
cd dashboard
npm install
cd ..
```

### Step 2: Migrate Existing V1 SQLite Databases (`docgraph migrate`)
Run `docgraph migrate --from v1` against each indexed DITA repository. First preview with `--dry-run`:

```powershell
# Preview migration without modifying docgraph.db
docgraph migrate --from v1 --repo examples/nimbusx-demo --dry-run

# Apply migration idempotently
docgraph migrate --from v1 --repo examples/nimbusx-demo
```

What `docgraph migrate --from v1` does:
1. Opens `<repo>/.docgraph/docgraph.db` **without dropping or altering any existing V1 rows** (`topics`, `maps`, `keys`, `edges`, `indexed_files`, `index_state`, `activity_log`). Row counts before and after are verified to guarantee zero data loss.
2. Idempotently creates all V2 SQLite tables, indexes, and triggers if missing:
   - `topic_embeddings` (semantic vectors)
   - `bot_runs` (PR bot webhook history)
   - `build_reports` (DITA-OT build diagnostics)
   - `translation_status` & `translation_impacts` (XLIFF 1.2/2.0 element tracking)
   - `change_workflows` & `approvals` + immutable `prevent_approvals_update` / `prevent_approvals_delete` triggers (RBAC audit log)
3. Validates all existing `change*.yaml` files in the repository with `parse_change_yaml` to confirm V1 intent compatibility.
4. Audits V2 configuration files (`config/llm.yaml`, `config/embeddings.yaml`, `config/rbac.yaml`, `config/bot.yaml.example`, `config/dita_ot.yaml`, `config/repos.yaml`).

*(Pass `--json` for machine-readable output in CI/CD pipelines, or `--db <path>` for custom database locations.)*

---

## 2. Configure V2 Features

### A. Semantic Embeddings (`config/embeddings.yaml`)
Pull the default local embedding and chat models in Ollama:
```powershell
ollama pull nomic-embed-text
ollama pull llama3.1:8b
```
Review `config/embeddings.yaml`:
```yaml
provider: ollama
model: nomic-embed-text
base_url: http://localhost:11434
threshold: 0.85
timeout: 10
max_chunk_tokens: 2000
openai_api_key_env: OPENAI_API_KEY
```
Then build the initial vector index:
```powershell
docgraph embed --reindex --repo examples/nimbusx-demo
```
You can also manage and test embeddings connectivity from the Dashboard under **Settings -> Embeddings Provider Settings (V2)** (`GET/POST /api/settings/embeddings`, `POST /api/settings/embeddings/test`). If Ollama is offline or `OPENAI_API_KEY` is unset, DocGraph falls back automatically to lexical similarity.

### B. RBAC & Approval Chains (`config/rbac.yaml`)
Configure user roles (`writer`, `lead`, `admin`) in `config/rbac.yaml`:
```yaml
users:
  alice: writer
  bob: lead
  carol: admin
```
- `writer`: may propose changes; cannot self-approve.
- `lead`: required for split/merge refactoring and normal approvals.
- `lead` + `admin`: both required whenever a change affects `> 50` files.
- All decisions are written to the append-only `approvals` table enforced by SQLite triggers.

### C. GitHub / GitLab PR Bot (`config/bot.yaml.example`)
Copy the template to `config/bot.yaml` and supply all secrets strictly through environment variables (never commit raw tokens):
```powershell
Copy-Item config\bot.yaml.example config\bot.yaml
$env:GITHUB_WEBHOOK_SECRET = "<your-webhook-secret>"
$env:GITHUB_TOKEN = "<your-github-token>"
# Or for GitLab:
$env:GITLAB_TOKEN = "<your-gitlab-token>"
```
Webhook endpoints exposed by `docgraph.api.main:app`:
- `POST /webhook/github`
- `POST /webhook/gitlab`

### D. DITA-OT Publishing Bridge (`config/dita_ot.yaml`)
Point `DITA_OT_HOME` to your local DITA-OT installation (or set `DITA_OT_MOCK=true` for offline dry-run testing):
```powershell
$env:DITA_OT_HOME = "C:\dita-ot-4.2"
```
`config/dita_ot.yaml` controls allowed output formats (`html5` default, `pdf` optional), `timeout_seconds`, and `max_parallel_builds`.

### E. Multi-Repo Federation (`config/repos.yaml`)
Define related DITA repositories in `config/repos.yaml` (or try the built-in `examples/federation-demo/repos.yaml`):
```yaml
repos:
  - name: docs-core
    path: ../docs-core
    url: https://github.com/org/docs-core
    dashboard_url: http://localhost:5173
  - name: docs-components
    path: ../docs-components
    url: https://github.com/org/docs-components
    dashboard_url: http://localhost:5174
```
Override the config path anytime with `DOCGRAPH_REPOS_CONFIG`.

### F. Translation & Localization Impact (`translations/`)
Place XLIFF 1.2 or 2.0 files under `<repo>/translations/<lang>/*.xlf` (for example `translations/fr-FR/install-v3.xlf`). DocGraph automatically tracks element-level source deltas on `apply`, `split`, and `merge` operations and flags stale target segments without modifying `<target>` translation text.

---

## 3. V1 Backward Compatibility Notes

- **V1 `change.yaml` files**: All V1 change types (`deprecate`, `command_change`, `terminology_change`, `version_bump`, `product_rename`) and `change*.yaml` schemas remain 100% supported. `docgraph migrate --from v1` validates existing `change*.yaml` files automatically.
- **V1 CLI commands**: `docgraph parse`, `index`, `intent`, `impact`, `apply`, `orphans`, `placement`, `validate`, `graph`, and `mcp` behave identically to V1.
- **V1 SQLite schema**: `topics`, `maps`, `keys`, `edges`, `indexed_files`, `index_state`, and `activity_log` are preserved untouched; V2 features only add new tables and triggers.
- **Zero-LLM / Offline operation**: Every V2 feature works offline (`Rule-based` LLM fallback, lexical duplicate/placement fallback, `DITA_OT_MOCK=true` or clean skip when DITA-OT is absent).
