"""Phase 17 tests: V2.0 GitHub / GitLab Webhook PR Bot, RBAC, Guardrails, Concurrency & Dashboard API."""

from __future__ import annotations

from collections.abc import Callable
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import subprocess
import threading
import time
from typing import Any
from urllib.parse import unquote

from fastapi.testclient import TestClient
import pytest

from docgraph.api import create_app
from docgraph.graph.store import GraphStore
from docgraph.indexer.indexer import index_repo
from docgraph.validator.validator import DitaValidator

FIXTURES_PHASE17 = Path(__file__).resolve().parent / "fixtures" / "phase17"
FIXTURE_REPO_DIR = FIXTURES_PHASE17 / "repo"
FIXTURE_WEBHOOKS_DIR = FIXTURES_PHASE17 / "webhooks"

GITHUB_SECRET = "test-github-webhook-secret"
GITLAB_TOKEN = "test-gitlab-webhook-token"


def _load_webhook_fixture(name: str) -> dict[str, Any]:
    """Load a JSON webhook payload fixture from tests/fixtures/phase17/webhooks/."""
    return json.loads((FIXTURE_WEBHOOKS_DIR / name).read_text(encoding="utf-8"))


def _sign_github_payload(body_bytes: bytes, secret: str = GITHUB_SECRET) -> str:
    """Compute valid X-Hub-Signature-256 header value."""
    digest = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _snapshot_tree_hashes(repo_path: Path) -> dict[str, str]:
    """Capture SHA-256 hex digests for all non-git/non-db files in repo_path."""
    hashes: dict[str, str] = {}
    for path in sorted(repo_path.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(repo_path).as_posix()
        if rel.startswith(".git/") or rel.startswith(".docgraph/"):
            continue
        hashes[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def _init_git_repo(repo_path: Path) -> None:
    """Initialize a git repo on branch 'main' with local user config."""
    subprocess.run(["git", "init", "-b", "main"], cwd=repo_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "bot-test@docgraph.local"], cwd=repo_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "DocGraph Bot Test"], cwd=repo_path, check=True, capture_output=True)
    gitignore = repo_path / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(".docgraph/\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial Phase 17 DITA corpus"], cwd=repo_path, check=True, capture_output=True)


class MockForgeServer:
    """Threaded local HTTP mock server implementing GitHub & GitLab PR/MR files and comment endpoints."""

    def __init__(
        self,
        changed_files: list[str] | None = None,
    ) -> None:
        self.changed_files: list[str] = (
            list(changed_files)
            if changed_files is not None
            else ["topic_shared.dita", "topic_install.dita", "topic_quickstart.dita"]
        )
        self.requests: list[dict[str, Any]] = []
        self.posted_comments: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def _send_json(self, status: int, payload: Any) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:  # noqa: N802
                path = unquote(self.path.split("?", 1)[0])
                with parent._lock:
                    parent.requests.append({"method": "GET", "path": path})
                    files_snapshot = list(parent.changed_files)

                # GitHub: /repos/{owner}/{repo}/pulls/{n}/files
                if "/pulls/" in path and path.endswith("/files"):
                    payload = [
                        {"filename": f, "status": "modified", "additions": 3, "deletions": 1}
                        for f in files_snapshot
                    ]
                    self._send_json(200, payload)
                    return

                # GitLab: /projects/{id}/merge_requests/{iid}/changes
                if "/merge_requests/" in path and path.endswith("/changes"):
                    payload = {
                        "id": 17,
                        "iid": 17,
                        "changes": [
                            {
                                "old_path": f,
                                "new_path": f,
                                "new_file": False,
                                "deleted_file": False,
                            }
                            for f in files_snapshot
                        ],
                    }
                    self._send_json(200, payload)
                    return

                # GitHub PR metadata fallback if queried: /repos/{owner}/{repo}/pulls/{n}
                if "/repos/" in path and "/pulls/" in path:
                    pr_num = int(path.rstrip("/").split("/")[-1])
                    self._send_json(200, {"number": pr_num, "state": "open", "title": "Mock PR"})
                    return

                self._send_json(404, {"detail": f"Unhandled GET path: {path}"})

            def do_POST(self) -> None:  # noqa: N802
                path = unquote(self.path.split("?", 1)[0])
                length = int(self.headers.get("Content-Length", "0"))
                raw_body = self.rfile.read(length).decode("utf-8", errors="replace")
                body = json.loads(raw_body) if raw_body else {}

                with parent._lock:
                    parent.requests.append({"method": "POST", "path": path, "body": body})

                # GitHub PR/issue comment or GitLab MR note
                if path.endswith("/comments") or path.endswith("/notes"):
                    comment_text = str(body.get("body") or body.get("note") or "")
                    with parent._lock:
                        parent.posted_comments.append(
                            {"path": path, "body": comment_text, "payload": body}
                        )
                    self._send_json(201, {"id": len(parent.posted_comments), "body": comment_text})
                    return

                self._send_json(404, {"detail": f"Unhandled POST path: {path}"})

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
            allow_reuse_address = True

        self._server = _ReusableThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._server.server_address[1])
        self.github_api_url = f"http://127.0.0.1:{self.port}"
        self.gitlab_api_url = f"http://127.0.0.1:{self.port}/api/v4"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> MockForgeServer:
        self._thread.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)


def _extract_prs_list(data: Any) -> list[dict[str, Any]]:
    """Normalize GET /api/bot/prs response whether returned as list or {'prs': [...]}."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if isinstance(data.get("prs"), list):
            return data["prs"]
        if isinstance(data.get("items"), list):
            return data["items"]
    raise AssertionError(f"Unexpected /api/bot/prs response shape: {data!r}")


@pytest.fixture()
def bot_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Provision an indexed temp DITA repo, mock GitHub/GitLab API server, and FastAPI TestClient."""
    repo_path = tmp_path / "phase17-repo"
    shutil.copytree(FIXTURE_REPO_DIR, repo_path)
    _init_git_repo(repo_path)

    db_path = repo_path / ".docgraph" / "docgraph.db"
    index_repo(repo_path, db_path=db_path)

    with MockForgeServer() as forge:
        monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", GITHUB_SECRET)
        monkeypatch.setenv("GITHUB_TOKEN", "ghp_mock_token")
        monkeypatch.setenv("GITHUB_API_URL", forge.github_api_url)
        monkeypatch.setenv("GITLAB_TOKEN", GITLAB_TOKEN)
        monkeypatch.setenv("GITLAB_API_URL", forge.gitlab_api_url)
        monkeypatch.setenv(
            "DOCGRAPH_BOT_ROLES",
            json.dumps(
                {
                    "alice-writer": "writer",
                    "bob-lead": "lead",
                    "carol-admin": "admin",
                }
            ),
        )

        app = create_app(repo_path=repo_path, db_path=db_path)
        client = TestClient(app)
        yield {
            "repo_path": repo_path,
            "db_path": db_path,
            "forge": forge,
            "app": app,
            "client": client,
        }


def _post_github_webhook(
    client: TestClient,
    event: str,
    payload: dict[str, Any],
    *,
    signature: str | None = None,
    omit_signature: bool = False,
) -> Any:
    """Send a signed (or custom-signature) GitHub webhook request."""
    raw = json.dumps(payload).encode("utf-8")
    headers: dict[str, str] = {
        "Content-Type": "application/json",
        "X-GitHub-Event": event,
    }
    if not omit_signature:
        headers["X-Hub-Signature-256"] = (
            signature if signature is not None else _sign_github_payload(raw)
        )
    return client.post("/webhook/github", content=raw, headers=headers)


def _post_gitlab_webhook(
    client: TestClient,
    event: str,
    payload: dict[str, Any],
    *,
    token: str | None = GITLAB_TOKEN,
    omit_token: bool = False,
) -> Any:
    """Send a GitLab webhook request."""
    raw = json.dumps(payload).encode("utf-8")
    headers: dict[str, str] = {
        "Content-Type": "application/json",
        "X-Gitlab-Event": event,
    }
    if not omit_token and token is not None:
        headers["X-Gitlab-Token"] = token
    return client.post("/webhook/gitlab", content=raw, headers=headers)


# ---------------------------------------------------------------------------
# 1. Valid GitHub PR webhook (opened & synchronize)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fixture_name", ["github_pr_opened.json", "github_pr_synchronize.json"])
def test_valid_github_pr_webhook_posts_impact_and_checklist_without_auto_apply(
    bot_env: dict[str, Any],
    fixture_name: str,
) -> None:
    """Valid GitHub PR webhook runs impact + validate, posts full Markdown checklist, never auto-applies."""
    client: TestClient = bot_env["client"]
    forge: MockForgeServer = bot_env["forge"]
    repo_path: Path = bot_env["repo_path"]

    before_hashes = _snapshot_tree_hashes(repo_path)
    payload = _load_webhook_fixture(fixture_name)

    resp = _post_github_webhook(client, "pull_request", payload)
    assert resp.status_code in (200, 202), resp.text

    # Verify changed files API was queried and PR comment was posted
    assert any(r["method"] == "GET" and "/pulls/42/files" in r["path"] for r in forge.requests)
    assert len(forge.posted_comments) == 1
    comment_body = forge.posted_comments[0]["body"]

    for expected_snippet in (
        "DocGraph Impact",
        "Impacted:",
        "Broken links:",
        "Deprecated in active map:",
        "Conrefs need review:",
        "- [ ] Approve Impact",
        "- [ ] Approve Conrefs",
        "View Graph in Dashboard",
    ):
        assert expected_snippet in comment_body, f"Missing '{expected_snippet}' in:\n{comment_body}"

    # Must NEVER auto-apply changes to DITA files without approval
    assert _snapshot_tree_hashes(repo_path) == before_hashes

    # PR record should appear in Dashboard API
    prs_resp = client.get("/api/bot/prs")
    assert prs_resp.status_code == 200
    prs = _extract_prs_list(prs_resp.json())
    assert any(int(p["pr_number"]) == 42 for p in prs)


# ---------------------------------------------------------------------------
# 2. Invalid / missing signatures -> 401, NO action
# ---------------------------------------------------------------------------


def test_invalid_or_missing_github_signature_returns_401_no_action(
    bot_env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Invalid or missing X-Hub-Signature-256 returns 401 with zero API calls, impact runs, or DB rows."""
    client: TestClient = bot_env["client"]
    forge: MockForgeServer = bot_env["forge"]
    payload = _load_webhook_fixture("github_pr_opened.json")

    spy_calls: list[str] = []
    orig_validate = DitaValidator.validate
    orig_traverse = GraphStore.traverse

    def _spy_validate(self: DitaValidator, *args: Any, **kwargs: Any) -> Any:
        spy_calls.append("validate")
        return orig_validate(self, *args, **kwargs)

    def _spy_traverse(self: GraphStore, *args: Any, **kwargs: Any) -> Any:
        spy_calls.append("traverse")
        return orig_traverse(self, *args, **kwargs)

    monkeypatch.setattr(DitaValidator, "validate", _spy_validate)
    monkeypatch.setattr(GraphStore, "traverse", _spy_traverse)

    # Invalid signature
    resp_bad = _post_github_webhook(
        client,
        "pull_request",
        payload,
        signature="sha256=" + ("0" * 64),
    )
    assert resp_bad.status_code == 401

    # Missing signature
    resp_missing = _post_github_webhook(
        client,
        "pull_request",
        payload,
        omit_signature=True,
    )
    assert resp_missing.status_code == 401

    assert spy_calls == []
    assert forge.requests == []
    assert forge.posted_comments == []
    assert _extract_prs_list(client.get("/api/bot/prs").json()) == []


def test_invalid_or_missing_gitlab_token_returns_401_no_action(
    bot_env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Invalid or missing X-Gitlab-Token returns 401 with zero API calls, impact runs, or DB rows."""
    client: TestClient = bot_env["client"]
    forge: MockForgeServer = bot_env["forge"]
    payload = _load_webhook_fixture("gitlab_mr_open.json")

    spy_calls: list[str] = []
    orig_validate = DitaValidator.validate
    orig_traverse = GraphStore.traverse

    def _spy_validate(self: DitaValidator, *args: Any, **kwargs: Any) -> Any:
        spy_calls.append("validate")
        return orig_validate(self, *args, **kwargs)

    def _spy_traverse(self: GraphStore, *args: Any, **kwargs: Any) -> Any:
        spy_calls.append("traverse")
        return orig_traverse(self, *args, **kwargs)

    monkeypatch.setattr(DitaValidator, "validate", _spy_validate)
    monkeypatch.setattr(GraphStore, "traverse", _spy_traverse)

    resp_bad = _post_gitlab_webhook(client, "Merge Request Hook", payload, token="wrong-token")
    assert resp_bad.status_code == 401

    resp_missing = _post_gitlab_webhook(client, "Merge Request Hook", payload, omit_token=True)
    assert resp_missing.status_code == 401

    assert spy_calls == []
    assert forge.requests == []
    assert forge.posted_comments == []
    assert _extract_prs_list(client.get("/api/bot/prs").json()) == []


# ---------------------------------------------------------------------------
# 3. Valid GitLab MR webhook
# ---------------------------------------------------------------------------


def test_valid_gitlab_mr_webhook_runs_impact_and_posts_comment(
    bot_env: dict[str, Any],
) -> None:
    """Valid GitLab MR webhook queries /changes, runs impact + validate, and posts formatted note."""
    client: TestClient = bot_env["client"]
    forge: MockForgeServer = bot_env["forge"]
    repo_path: Path = bot_env["repo_path"]

    before_hashes = _snapshot_tree_hashes(repo_path)
    payload = _load_webhook_fixture("gitlab_mr_open.json")

    resp = _post_gitlab_webhook(client, "Merge Request Hook", payload)
    assert resp.status_code in (200, 202), resp.text

    assert any(r["method"] == "GET" and "/merge_requests/17/changes" in r["path"] for r in forge.requests)
    assert any(r["method"] == "POST" and "/merge_requests/17/notes" in r["path"] for r in forge.requests)
    assert len(forge.posted_comments) == 1

    note_body = forge.posted_comments[0]["body"]
    for expected_snippet in (
        "DocGraph Impact",
        "Impacted:",
        "Broken links:",
        "Deprecated in active map:",
        "Conrefs need review:",
        "- [ ] Approve Impact",
        "- [ ] Approve Conrefs",
        "View Graph in Dashboard",
    ):
        assert expected_snippet in note_body, f"Missing '{expected_snippet}' in:\n{note_body}"

    assert _snapshot_tree_hashes(repo_path) == before_hashes


# ---------------------------------------------------------------------------
# 4. Interactive /docgraph approve with insufficient RBAC -> Blocked
# ---------------------------------------------------------------------------


def test_docgraph_approve_by_writer_is_blocked_and_posts_need_lead_approval(
    bot_env: dict[str, Any],
) -> None:
    """/docgraph approve by a writer user is blocked, does not apply, and posts 'Need Lead approval'."""
    client: TestClient = bot_env["client"]
    forge: MockForgeServer = bot_env["forge"]
    repo_path: Path = bot_env["repo_path"]

    # Open PR #42 first
    open_resp = _post_github_webhook(
        client, "pull_request", _load_webhook_fixture("github_pr_opened.json")
    )
    assert open_resp.status_code in (200, 202)
    forge.posted_comments.clear()
    before_hashes = _snapshot_tree_hashes(repo_path)

    # Writer tries to approve
    comment_payload = _load_webhook_fixture("github_comment_approve.json")
    comment_payload["comment"]["user"]["login"] = "alice-writer"
    comment_payload["sender"]["login"] = "alice-writer"

    resp = _post_github_webhook(client, "issue_comment", comment_payload)
    assert resp.status_code in (200, 202, 403), resp.text

    # Comment must inform user that Lead approval is required
    assert len(forge.posted_comments) >= 1
    assert "Need Lead approval" in forge.posted_comments[-1]["body"]

    # Repo untouched and PR must NOT be marked approved/applied
    assert _snapshot_tree_hashes(repo_path) == before_hashes
    prs = _extract_prs_list(client.get("/api/bot/prs").json())
    pr42 = next(p for p in prs if int(p["pr_number"]) == 42)
    assert str(pr42.get("status", "")).lower() not in ("approved", "applied")


# ---------------------------------------------------------------------------
# 5. Interactive /docgraph approve with Lead/Admin RBAC -> Approved
# ---------------------------------------------------------------------------


def test_docgraph_approve_by_lead_succeeds_and_marks_approved(
    bot_env: dict[str, Any],
) -> None:
    """/docgraph approve by a lead user succeeds and marks PR approved/applied."""
    client: TestClient = bot_env["client"]
    forge: MockForgeServer = bot_env["forge"]

    open_resp = _post_github_webhook(
        client, "pull_request", _load_webhook_fixture("github_pr_opened.json")
    )
    assert open_resp.status_code in (200, 202)
    forge.posted_comments.clear()

    comment_payload = _load_webhook_fixture("github_comment_approve.json")
    resp = _post_github_webhook(client, "issue_comment", comment_payload)
    assert resp.status_code in (200, 202), resp.text

    prs = _extract_prs_list(client.get("/api/bot/prs").json())
    pr42 = next(p for p in prs if int(p["pr_number"]) == 42)
    assert str(pr42.get("status", "")).lower() in ("approved", "applied")


# ---------------------------------------------------------------------------
# 6. Interactive /docgraph reject <topic>
# ---------------------------------------------------------------------------


def test_docgraph_reject_excludes_topic_and_records_in_excluded_topics(
    bot_env: dict[str, Any],
) -> None:
    """/docgraph reject <topic> excludes the topic from the PR run and records it in excluded_topics."""
    client: TestClient = bot_env["client"]
    forge: MockForgeServer = bot_env["forge"]

    open_resp = _post_github_webhook(
        client, "pull_request", _load_webhook_fixture("github_pr_opened.json")
    )
    assert open_resp.status_code in (200, 202)
    forge.posted_comments.clear()

    reject_payload = _load_webhook_fixture("github_comment_reject.json")
    resp = _post_github_webhook(client, "issue_comment", reject_payload)
    assert resp.status_code in (200, 202), resp.text

    prs = _extract_prs_list(client.get("/api/bot/prs").json())
    pr42 = next(p for p in prs if int(p["pr_number"]) == 42)
    excluded = pr42.get("excluded_topics") or []
    assert any("topic_troubleshoot.dita" in str(item) for item in excluded), (
        f"Expected topic_troubleshoot.dita in excluded_topics, got: {excluded!r}"
    )

    # Subsequent synchronize re-run must keep topic_troubleshoot.dita excluded
    sync_payload = _load_webhook_fixture("github_pr_synchronize.json")
    sync_resp = _post_github_webhook(client, "pull_request", sync_payload)
    assert sync_resp.status_code in (200, 202), sync_resp.text

    prs_after = _extract_prs_list(client.get("/api/bot/prs").json())
    pr42_after = next(p for p in prs_after if int(p["pr_number"]) == 42)
    excluded_after = pr42_after.get("excluded_topics") or []
    assert any("topic_troubleshoot.dita" in str(item) for item in excluded_after)


# ---------------------------------------------------------------------------
# 7. Huge PR (300 files) -> "Too large, split PR", no impact run
# ---------------------------------------------------------------------------


def test_huge_pr_300_files_posts_too_large_and_skips_impact(
    bot_env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PR with 300 changed files posts 'Too large, split PR' and does NOT run impact engine."""
    client: TestClient = bot_env["client"]
    forge: MockForgeServer = bot_env["forge"]
    forge.changed_files = [f"topics/topic_{i:03d}.dita" for i in range(300)]

    impact_calls: list[str] = []
    orig_validate = DitaValidator.validate
    orig_traverse = GraphStore.traverse

    def _spy_validate(self: DitaValidator, *args: Any, **kwargs: Any) -> Any:
        impact_calls.append("validate")
        return orig_validate(self, *args, **kwargs)

    def _spy_traverse(self: GraphStore, *args: Any, **kwargs: Any) -> Any:
        impact_calls.append("traverse")
        return orig_traverse(self, *args, **kwargs)

    monkeypatch.setattr(DitaValidator, "validate", _spy_validate)
    monkeypatch.setattr(GraphStore, "traverse", _spy_traverse)

    payload = _load_webhook_fixture("github_pr_opened.json")
    resp = _post_github_webhook(client, "pull_request", payload)
    assert resp.status_code in (200, 202), resp.text

    assert impact_calls == []
    assert len(forge.posted_comments) == 1
    assert "Too large, split PR" in forge.posted_comments[0]["body"]


# ---------------------------------------------------------------------------
# 8. Concurrency (per-repo serialization) & Timeout (120s default)
# ---------------------------------------------------------------------------


def test_per_repo_concurrency_serialization(
    bot_env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two concurrent webhooks for the same repo serialize execution without overlapping."""
    app = bot_env["app"]

    state_lock = threading.Lock()
    active_count = 0
    max_active_count = 0
    entered_count = 0
    both_started_or_done = threading.Event()
    orig_validate = DitaValidator.validate

    def _serialized_probe_validate(self: DitaValidator, *args: Any, **kwargs: Any) -> Any:
        nonlocal active_count, max_active_count, entered_count
        with state_lock:
            active_count += 1
            entered_count += 1
            if active_count > max_active_count:
                max_active_count = active_count
        try:
            time.sleep(0.15)
            return orig_validate(self, *args, **kwargs)
        finally:
            with state_lock:
                active_count -= 1
                if entered_count >= 2:
                    both_started_or_done.set()

    monkeypatch.setattr(DitaValidator, "validate", _serialized_probe_validate)

    payload_1 = _load_webhook_fixture("github_pr_opened.json")
    payload_2 = _load_webhook_fixture("github_pr_opened.json")
    payload_2["number"] = 43
    payload_2["pull_request"]["number"] = 43

    results: list[int] = []
    results_lock = threading.Lock()
    barrier = threading.Barrier(2)

    def _send(p: dict[str, Any]) -> None:
        local_client = TestClient(app)
        barrier.wait(timeout=5)
        r = _post_github_webhook(local_client, "pull_request", p)
        with results_lock:
            results.append(r.status_code)

    t1 = threading.Thread(target=_send, args=(payload_1,))
    t2 = threading.Thread(target=_send, args=(payload_2,))
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert len(results) == 2
    assert all(code in (200, 202) for code in results), f"Unexpected status codes: {results}"
    assert entered_count == 2
    assert max_active_count == 1, f"Expected serialized per-repo execution, observed max_active={max_active_count}"


def test_impact_timeout_posts_manual_run_comment(
    bot_env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When impact analysis exceeds configured timeout (default 120s), posts 'Impact too large, run manually'."""
    forge: MockForgeServer = bot_env["forge"]
    repo_path: Path = bot_env["repo_path"]
    db_path: Path = bot_env["db_path"]

    monkeypatch.setenv("DOCGRAPH_BOT_TIMEOUT_SECONDS", "0.1")
    app = create_app(repo_path=repo_path, db_path=db_path)
    client = TestClient(app)

    orig_validate = DitaValidator.validate

    def _slow_validate(self: DitaValidator, *args: Any, **kwargs: Any) -> Any:
        time.sleep(0.5)
        return orig_validate(self, *args, **kwargs)

    monkeypatch.setattr(DitaValidator, "validate", _slow_validate)

    payload = _load_webhook_fixture("github_pr_opened.json")
    resp = _post_github_webhook(client, "pull_request", payload)
    assert resp.status_code in (200, 202, 504), resp.text

    assert len(forge.posted_comments) >= 1
    assert "Impact too large, run manually" in forge.posted_comments[-1]["body"]


# ---------------------------------------------------------------------------
# 9. Dashboard API (GET /api/bot/prs & POST /api/bot/prs/{n}/approve)
# ---------------------------------------------------------------------------


def test_dashboard_bot_prs_list_and_approve_rbac(
    bot_env: dict[str, Any],
) -> None:
    """GET /api/bot/prs returns recent PRs and POST /api/bot/prs/{n}/approve enforces RBAC."""
    client: TestClient = bot_env["client"]

    # Create PR #42 via valid webhook
    open_resp = _post_github_webhook(
        client, "pull_request", _load_webhook_fixture("github_pr_opened.json")
    )
    assert open_resp.status_code in (200, 202)

    list_resp = client.get("/api/bot/prs")
    assert list_resp.status_code == 200
    prs = _extract_prs_list(list_resp.json())
    assert len(prs) >= 1
    pr42 = next(p for p in prs if int(p["pr_number"]) == 42)
    assert pr42.get("provider") in ("github", "GitHub")

    # Writer role -> 403 Forbidden
    writer_resp = client.post(
        "/api/bot/prs/42/approve",
        json={"role": "writer", "actor": "alice-writer"},
        headers={"x-docgraph-role": "writer"},
    )
    assert writer_resp.status_code == 403

    prs_mid = _extract_prs_list(client.get("/api/bot/prs").json())
    pr42_mid = next(p for p in prs_mid if int(p["pr_number"]) == 42)
    assert str(pr42_mid.get("status", "")).lower() not in ("approved", "applied")

    # Lead role -> 200 OK and marks PR approved/applied
    lead_resp = client.post(
        "/api/bot/prs/42/approve",
        json={"role": "lead", "actor": "bob-lead"},
        headers={"x-docgraph-role": "lead"},
    )
    assert lead_resp.status_code == 200, lead_resp.text

    prs_after = _extract_prs_list(client.get("/api/bot/prs").json())
    pr42_after = next(p for p in prs_after if int(p["pr_number"]) == 42)
    assert str(pr42_after.get("status", "")).lower() in ("approved", "applied")
