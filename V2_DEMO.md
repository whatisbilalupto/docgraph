# DocGraph V2 Demo Guide

This guide walks through all **7 DocGraph V2 capabilities** using verified CLI commands, FastAPI endpoints, fixtures, and Dashboard pages.

> For the V1 NimbusX core demo (indexing, Mode B deprecation, command/terminology changes, basic placement, and local LLM), see [DEMO.md](DEMO.md).

---

## 1. Prerequisites

- **DocGraph V2 installed**:
  ```powershell
  pip install -e ".[dev]"
  cd dashboard && npm install && cd ..
  ```
- **Local Ollama Models (Recommended for AI + Semantic V2 features)**:
  ```powershell
  ollama pull nomic-embed-text
  ollama pull llama3.1:8b
  ollama serve
  ```
- **Configuration Files**:
  - `config/embeddings.yaml` (defaults to `provider: ollama`, `model: nomic-embed-text`, `base_url: http://localhost:11434`, `threshold: 0.85`)
  - `config/llm.yaml` (copy from `config/llm.yaml.example` for `llama3.1:8b` at `http://localhost:11434/v1`)
  ```powershell
  Copy-Item config\llm.yaml.example config\llm.yaml
  ```
- **Start Backend & Dashboard**:
  ```powershell
  # Terminal 1: FastAPI backend
  $env:DOCGRAPH_REPO = "examples/nimbusx-demo"
  docgraph index --repo examples/nimbusx-demo
  uvicorn docgraph.api.main:app --reload --port 8000

  # Terminal 2: React Flow Dashboard
  cd dashboard
  npm run dev
  ```
- **Verify Connections in Dashboard Settings**:
  1. Open `http://localhost:5173` -> **Settings**.
  2. Under **LLM Provider Settings**, verify `ollama` / `http://localhost:11434/v1` / `llama3.1:8b` and click **Test Connection** (`POST /api/settings/llm/test`).
  3. Under **Embeddings Provider Settings (V2)**, verify `ollama` / `http://localhost:11434` / `nomic-embed-text` / `threshold: 0.85` and click **Test Connection** (`POST /api/settings/embeddings/test`).
  4. If Ollama is offline, DocGraph degrades gracefully (Rule-based LLM fallback and lexical similarity fallback) without crashing.

---

## 2. V2 Demo 1: Split & Merge Topic

AST-aware DITA topic refactoring that preserves `<prolog>` metadata, updates `<topicref>` entries in maps, rewrites incoming `<xref>`s, handles `<conref>`s safely, and writes `split-report.md` / `merge-report.md`.

### CLI (using `tests/fixtures/phase16/` on a temporary copy)
```powershell
# Copy Phase 16 split fixture repo to a scratch directory
Copy-Item -Recurse tests\fixtures\phase16\split _demo_split
docgraph index --repo _demo_split

# 1. Dry-run split preview
docgraph split --plan _demo_split/split-plan.yaml --repo _demo_split --dry-run

# 2. Apply split with explicit approval (--no-pr skips git branch creation if not a git repo)
docgraph split --plan _demo_split/split-plan.yaml --repo _demo_split --approve --no-pr
# Inspect generated _demo_split/split-report.md and new target topics (topic-A.dita, topic-B.dita)

# 3. Merge duplicate topics on Phase 16 merge fixture
Copy-Item -Recurse tests\fixtures\phase16\merge _demo_merge
docgraph index --repo _demo_merge
docgraph merge --plan _demo_merge/merge-plan.yaml --repo _demo_merge --dry-run
docgraph merge --plan _demo_merge/merge-plan.yaml --repo _demo_merge --approve --no-pr
```

### API & Dashboard (**Refactor** page)
- Open **Graph Explorer** to inspect a large topic before refactoring.
- Open **Refactor** (`POST /api/split`, `POST /api/merge`):
  - **Split Topic** tab: select `source_topic`, paste or edit the split YAML plan, click **Preview Split (Dry Run)**, review the before/after target topics and `split-report.md` preview, then select role `lead` or `admin` and click **Approve & Apply Split**.
  - **Merge Topics** tab: specify `canonical_topic` and `deprecated_topics` (or jump directly from the **Duplicates** page via **Suggest Merge**), preview, and approve.
  - Refresh **Graph Explorer** to compare the before/after topic nodes and edges.

---

## 3. V2 Demo 2: PR Bot (GitHub & GitLab Webhooks)

Runs targeted `docgraph` impact + validation on incoming PRs/MRs, stores runs in SQLite `bot_runs`, and posts/updates a `DocGraph Impact` checklist comment.

### Webhook Simulation (`tests/fixtures/phase17/webhooks/`)
> Note: `POST /webhook/github` unconditionally requires `GITHUB_WEBHOOK_SECRET` and a valid `X-Hub-Signature-256: sha256=<hex>` HMAC-SHA256 header over the raw body (returning `401` if either is missing or invalid). `POST /webhook/gitlab` likewise requires `GITLAB_TOKEN` and `X-Gitlab-Token`.

```powershell
# Ensure GITHUB_WEBHOOK_SECRET matches the running API server environment
$env:GITHUB_WEBHOOK_SECRET = "demo-secret"

# Compute X-Hub-Signature-256 HMAC-SHA256 over the exact raw file bytes and POST pull_request
$sigPr = .\.venv\Scripts\python.exe -c "import hmac,hashlib,os,pathlib; print('sha256=' + hmac.new(os.environ['GITHUB_WEBHOOK_SECRET'].encode(), pathlib.Path('tests/fixtures/phase17/webhooks/github_pr_opened.json').read_bytes(), hashlib.sha256).hexdigest())"
curl -X POST http://localhost:8000/webhook/github `
  -H "Content-Type: application/json" `
  -H "X-GitHub-Event: pull_request" `
  -H "X-Hub-Signature-256: $sigPr" `
  --data-binary "@tests/fixtures/phase17/webhooks/github_pr_opened.json"

# Simulate /docgraph approve or /docgraph reject comment commands with HMAC signature
$sigComment = .\.venv\Scripts\python.exe -c "import hmac,hashlib,os,pathlib; print('sha256=' + hmac.new(os.environ['GITHUB_WEBHOOK_SECRET'].encode(), pathlib.Path('tests/fixtures/phase17/webhooks/github_comment_approve.json').read_bytes(), hashlib.sha256).hexdigest())"
curl -X POST http://localhost:8000/webhook/github `
  -H "Content-Type: application/json" `
  -H "X-GitHub-Event: issue_comment" `
  -H "X-Hub-Signature-256: $sigComment" `
  --data-binary "@tests/fixtures/phase17/webhooks/github_comment_approve.json"

# List tracked PR bot runs
curl http://localhost:8000/api/bot/prs
```
GitLab MR and note fixtures are also available at `tests/fixtures/phase17/webhooks/gitlab_mr_open.json`, `gitlab_note_approve.json`, and `gitlab_note_reject.json` (`POST /webhook/gitlab`).

### Expected `DocGraph Impact` Checklist Comment
```markdown
DocGraph Impact
- Impacted: <N> topics, <M> links
- Broken links: <B>
- Deprecated in active map: <D>
- Conrefs need review: <C>
- [ ] Approve Impact
- [ ] Approve Conrefs
[View Graph in Dashboard](http://localhost:5173/?pr=42)
```

### Dashboard (**PR Bot** page)
- Open **PR Bot** (`GET /api/bot/prs`) to inspect each PR's changed files, `DocGraph Impact` checklist, excluded topics, and status badge (`analyzed`, `approved`, `blocked_rbac`).
- Select a role (`writer`, `lead`, or `admin`), optionally check **Approve Conrefs** or enter a topic path to exclude, and click **Approve** (`POST /api/bot/prs/{pr_number}/approve`) or **Exclude Topic** (`POST /api/bot/prs/{pr_number}/reject`).

---

## 4. V2 Demo 3: DITA-OT Publishing Bridge

Computes the `INCLUDES` closure of impacted maps (`*.ditamap` / `*.bookmap`), triggers targeted DITA-OT HTML5/PDF builds, parses DITA-OT diagnostic codes (`DOTX031E`, `DOTJ047I`, etc.), and persists results in SQLite `build_reports`.

### Environment Setup (Real DITA-OT or Mock Mode)
```powershell
# Option A: Point to a local DITA-OT installation
$env:DITA_OT_HOME = "C:\dita-ot-4.2"

# Option B: Use deterministic mock builds for offline demos
$env:DITA_OT_MOCK = "true"
```
Configuration is stored in `config/dita_ot.yaml` (`default_format: html5`, `formats: [html5]`, `optional_formats: [pdf]`, `timeout_seconds: 300`, `max_parallel_builds: 2`).

### API & Dashboard (**Health** page)
```powershell
# Trigger a targeted build for a specific map
curl -X POST http://localhost:8000/api/build `
  -H "Content-Type: application/json" `
  -d '{"map": "maps/install-guide.ditamap", "format": "html5", "mock": true}'

# Or rebuild all maps impacted by changed files
curl -X POST http://localhost:8000/api/build `
  -H "Content-Type: application/json" `
  -d '{"changed_files": ["install-guide/install-overview.dita"], "format": "html5", "mock": true}'

# Fetch persisted build reports
curl http://localhost:8000/api/builds
```
- Open **Health** in the Dashboard to view the **DITA-OT Build Reports** section, click **Rebuild Impacted Maps**, and inspect build status, duration, and parsed build warnings/broken links/missing keys.

---

## 5. V2 Demo 4: Semantic Duplicates & Placement

Indexes topic embeddings into SQLite `topic_embeddings` (using `nomic-embed-text` via Ollama by default, with automatic lexical fallback when offline) and blends semantic cosine similarity with lexical entity scoring.

### CLI
```powershell
# 1. Re-index semantic embeddings for all topics in the repository
docgraph embed --reindex --repo examples/nimbusx-demo

# 2. Check embedding status
docgraph embed --repo examples/nimbusx-demo

# 3. Detect near-duplicate topics using semantic embeddings
docgraph duplicates --semantic --repo examples/nimbusx-demo --threshold 0.85
```

### API & Dashboard (**Duplicates** & **Placement** pages)
```powershell
# Re-index via API
curl -X POST http://localhost:8000/api/embed/reindex

# Query semantic duplicates
curl "http://localhost:8000/api/duplicates?mode=semantic&threshold=0.85"

# Query semantic placement suggestions for a new topic
curl "http://localhost:8000/api/placement?new_topic=examples/new-topic-install-k8s.dita&mode=semantic"
```
- Open **Duplicates** in the Dashboard: toggle between **Semantic** and **Lexical** modes, click **Re-index Embeddings**, adjust the threshold, and click **Suggest Merge** on any detected pair to jump straight to the **Refactor** page.
- Open **Placement** in the Dashboard: upload a `.dita` topic (for example `tests/fixtures/phase19/new-k8s-topic.dita` or `examples/new-topic-install-k8s.dita`) and compare **Semantic** vs **Lexical** ranked map suggestions.

---

## 6. V2 Demo 5: Translation & Localization Impact

Tracks XLIFF 1.2 / 2.0 translation units in `translation_status` and `translation_impacts` by diffing DITA XML element IDs (`<step id="...">`, `<p id="...">`, etc.) without ever modifying `<target>` translations.

### API & Fixtures (`tests/fixtures/phase20/repo/`)
```powershell
# Run API against the Phase 20 i18n fixture repository (has translations/fr-FR & translations/de-DE)
$env:DOCGRAPH_REPO = "tests/fixtures/phase20/repo"
docgraph index --repo tests/fixtures/phase20/repo
uvicorn docgraph.api.main:app --reload --port 8000
```
```powershell
# 1. Inspect current XLIFF translation status across languages (fr-FR, de-DE)
curl http://localhost:8000/api/translation-status

# 2. Record an element-level modification to install-step-3 in install-v3.dita
curl -X POST http://localhost:8000/api/translation-impact/record `
  -H "Content-Type: application/json" `
  -d '{"change_id": "CHG-I18N-STEP3", "topic_id": "install-v3", "file_path": "install-v3.dita", "changed_elements": ["install-step-3"]}'

# 3. Inspect invalidated translation impacts (fr-FR and de-DE marked invalid for install-step-3)
curl http://localhost:8000/api/translation-impact

# 4. Export invalid/needs-review XLIFF unit list for localization vendors
curl "http://localhost:8000/api/translation-export?status=invalid"
```

### Dashboard (**Translation** page)
- Open **Translation** in the Dashboard to view per-language counts (`valid`, `invalid`, `needs_review`), filter by `topic_id`, language, or status, inspect `install-step-3` marked `invalid` in `fr-FR` and `de-DE`, and click **Export XLIFF list**.

---

## 7. V2 Demo 6: RBAC & Approval Chain

Enforces role-based approvals configured in `config/rbac.yaml` (`alice: writer`, `bob: lead`, `carol: admin`) and writes an append-only audit trail protected by SQLite `BEFORE UPDATE` / `BEFORE DELETE` triggers on `approvals`.

### Policy Walkthrough (`POST /api/approve`)
1. **Writer self-approval blocked (`403 Forbidden`)**:
   ```powershell
   curl -X POST http://localhost:8000/api/approve `
     -H "Content-Type: application/json" `
     -d '{"change_id": "CHG-RBAC-01", "approver": "alice", "proposer": "alice", "action_type": "edit", "file_count": 5}'
   ```
   -> Blocked: writers cannot approve their own changes (`status: 403`).

2. **Large change (`> 50` files) requires Lead + Admin**:
   ```powershell
   # Step A: Bob (Lead) approves 65 files -> workflow moves to pending-review (Admin still required)
   curl -X POST http://localhost:8000/api/approve `
     -H "Content-Type: application/json" `
     -d '{"change_id": "CHG-RBAC-LARGE", "approver": "bob", "proposer": "alice", "action_type": "deprecate", "file_count": 65}'

   # Step B: Carol (Admin) completes the chain -> workflow status becomes approved
   curl -X POST http://localhost:8000/api/approve `
     -H "Content-Type: application/json" `
     -d '{"change_id": "CHG-RBAC-LARGE", "approver": "carol", "proposer": "alice", "action_type": "deprecate", "file_count": 65}'

   # Inspect immutable approval chain
   curl "http://localhost:8000/api/approvals?change_id=CHG-RBAC-LARGE"
   ```

### Dashboard (**Changes** page)
- Open **Changes** in the Dashboard, run impact analysis, switch the active reviewer in the RBAC Approval Panel between `alice (writer)`, `bob (lead)`, and `carol (admin)`, and observe the live approval chain status (`Alice proposed, Bob (Lead) approved, Carol (Admin) pending`).

---

## 8. V2 Demo 7: Multi-Repo Federation

Links shared DITA component repositories alongside core documentation repositories via canonical `(repo, file_path, product, version)` keys configured in `examples/federation-demo/repos.yaml` (`docs-core` + `docs-components`).

### API (`examples/federation-demo/repos.yaml`)
```powershell
# Point federation config to the built-in multi-repo demo (used automatically if config/repos.yaml targets don't exist)
$env:DOCGRAPH_REPOS_CONFIG = "examples/federation-demo/repos.yaml"

# 1. List federated repositories
curl http://localhost:8000/api/federation/repos

# 2. Fetch cross-repo federated knowledge graph (docs-core -> docs-components conref edges)
curl "http://localhost:8000/api/federation/graph?topic_id=shared-warning.dita&depth=2"

# 3. Generate a dependency-ordered multi-repo PR plan
curl -X POST http://localhost:8000/api/federation/plan `
  -H "Content-Type: application/json" `
  -d '{"target_topic": "shared-warning.dita", "repo": "docs-components", "type": "content_update", "change_id": "fed-update-security-note"}'
```

### Dashboard (**Multi-Repo** page)
- Open **Multi-Repo** in the Dashboard to view registered repositories (`docs-core`, `docs-components`), generate a coordinated **Multi-Repo PR Plan**, and step through ordered PR creation (`PR 1` on `docs-components` before dependent `PR 2` on `docs-core`) with partial-failure rollback guidance.
