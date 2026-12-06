# Appendix A: API reference

All FastAPI routes exposed by `docgraph/api/main.py` and `docgraph/bot/webhook.py`, grouped by functional module.

## Graph, topics, and onboarding

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/topics` | List indexed topics with pagination |
| `GET` | `/api/graph` | Return nodes and filtered edges for React Flow |
| `GET` | `/api/topic/content` | Read raw DITA XML for a repo-confined file |
| `PUT` | `/api/topic` | Validate XML and save edits (`approval=true` required) |
| `GET` | `/api/onboarding/status` | Check workspace indexing and configuration readiness |
| `POST` | `/api/repo/index` | Index or re-index repository DITA files |

## Impact, changes, and refactoring

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `POST` | `/api/impact` | Compute transitive impact (supports `?ditaval_profile_id=`) |
| `GET` | `/api/impact` | Retrieve cached or repo YAML impact reports |
| `GET` | `/api/changes/presets` | List preset `change*.yaml` specs |
| `POST` | `/api/apply` | Preview (`dry_run=true`) or apply approved changes (`approval=true`) |
| `POST` | `/api/split` | Preview or execute AST topic split |
| `POST` | `/api/merge` | Preview or execute canonical topic merge |

## Health, placement, and builds

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Orphans, broken links, unused keys, and duplicates |
| `POST` | `/api/health` | Per-deliverable link health (`?ditaval_profile_id=`) |
| `GET` | `/api/duplicates` | Semantic cosine or lexical duplicate pairs |
| `POST` | `/api/embed/reindex` | Rebuild local embedding vectors |
| `GET` | `/api/placement` | Suggest compatible maps for a topic |
| `POST` | `/api/placement/upload` | Upload a draft `.dita` topic for placement analysis |
| `POST` | `/api/placement/insert` | Insert `<topicref>` into target map |
| `POST` | `/api/build` | Targeted DITA-OT build (`?ditaval_profile_id=` passes `--filter=`) |
| `GET` | `/api/build/{build_id}` | Fetch single build report |
| `GET` | `/api/builds` | List recent build reports |

## DITAVAL, taxonomy, and visual diff

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `POST` | `/api/ditaval/parse` | Parse `.ditaval` XML and persist profile in SQLite |
| `GET` | `/api/ditaval/profiles` | List saved DITAVAL profiles (`?repo_id=1`) |
| `POST` | `/api/taxonomy/validate` | Validate topic attributes against `subjectScheme` (`difflib` suggestions) |
| `POST` | `/api/diff/baseline` | Save PNG visual baseline per repo, topic, and viewport |
| `GET` | `/api/diff/baselines` | List stored baselines |
| `POST` | `/api/diff/compare` | Compare PNG against baseline (`no_baseline` when missing) |
| `GET` | `/api/diff/results` | List visual diff runs |
| `POST` | `/api/diff/approve` | Approve an intentional visual diff |

## Auto-Fix, collaboration, TXN, GraphRAG, and Smart Review

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `POST` | `/api/autofix/preview` | Preview broken-link repair (`>= 0.85`) and XML normalization |
| `POST` | `/api/autofix/apply` | Apply gated fixes and log to `autofix_log` |
| `GET` | `/api/autofix/history` | List audited auto-fix records |
| `POST` | `/api/collab/comments` | Create element-anchored review comment |
| `GET` | `/api/collab/comments` | List review comments |
| `POST` | `/api/collab/comments/resolve` | Mark comment resolved |
| `GET` | `/api/collab/presence` | Read or broadcast in-memory presence |
| `POST` | `/api/collab/lock` | Acquire 15-minute topic edit lock |
| `POST` | `/api/collab/unlock` | Release topic edit lock |
| `POST` | `/api/txn/ingest` | All-or-nothing SQLite transaction ingest |
| `POST` | `/api/txn/snapshot` | Capture full graph SQLite snapshot |
| `POST` | `/api/txn/restore` | Restore graph tables from snapshot |
| `POST` | `/api/rag/index` | Index topics into SQLite FTS5 (`LIKE` fallback) |
| `GET` | `/api/rag/search` | Search GraphRAG index with 1-hop edges |
| `POST` | `/api/rag/ask` | Extractive grounded Q&A (`No relevant topics found` if unmatched) |
| `GET` | `/api/review/readability` | Pure-Python Flesch Reading Ease & Grade Level scores |
| `GET` | `/api/review/stale` | Flag topics older than `days` (default `180`) |
| `GET` | `/api/review/duplicates` | Detect `difflib` lexical duplicates |
| `GET` | `/api/review/suggestions` | Combined broken-link, stale, and readability fixes |

## Governance, federation, translation, bot, and settings

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/translation-impact` | Inspect element-level XLIFF invalidations |
| `GET` | `/api/translation-status` | Per-locale translation unit status |
| `POST` | `/api/translation-impact/record` | Record translation invalidation diff |
| `GET` | `/api/translation-export` | Export invalidated translation items |
| `POST` | `/api/approve` | Submit RBAC approval step |
| `POST` | `/api/reject` | Reject change request |
| `GET` | `/api/approvals` | List approval workflows |
| `GET` | `/api/federation/repos` | List federated repositories |
| `GET` | `/api/federation/graph` | Unified cross-repo graph |
| `POST` | `/api/federation/plan` | Plan ordered cross-repo PRs |
| `POST` | `/api/federation/execute` | Execute next federated PR step |
| `GET` / `POST` | `/api/activity` | Read or append audited activity entries |
| `POST` | `/api/agent/propose` | Propose `change.yaml` from natural language |
| `POST` | `/api/agent/classify` | Classify topic impact with LLM or rule fallback |
| `GET` / `POST` | `/api/settings/llm`, `/test` | Configure and test LLM connection |
| `GET` / `POST` | `/api/settings/embeddings`, `/test` | Configure and test embedding model |
| `GET` / `POST` | `/api/settings/rbac` | Manage role rules (`config/rbac.yaml`) |
| `GET` / `POST` | `/api/settings/bot` | Configure PR Bot non-secret options |
| `GET` / `POST` | `/api/settings/dita-ot` | Configure DITA-OT binary path and defaults |
| `POST` | `/webhook/github`, `/webhook/gitlab` | Receive repository PR/MR webhooks |
| `GET` / `POST` | `/api/bot/prs`, `/approve`, `/reject` | Inspect and approve/reject bot PR runs |
