"""Phase 18 tests: V2.1 DITA-OT Publishing Bridge, INCLUDES closure, API & PR bot integration."""

from __future__ import annotations

import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from typing import Any
from urllib.parse import unquote

from fastapi.testclient import TestClient
import pytest

from docgraph.api import create_app
from docgraph.indexer.indexer import index_repo
from docgraph.publish import (
    BuildReportStore,
    build_impacted_maps,
    compute_includes_closure,
    load_dita_ot_config,
    parse_dita_ot_log,
    resolve_dita_ot_executable,
    run_dita_ot_build,
)

FIXTURES_PHASE18 = Path(__file__).resolve().parent / "fixtures" / "phase18"
FIXTURE_REPO_DIR = FIXTURES_PHASE18 / "repo"
MOCK_DITA_OT_HOME = FIXTURES_PHASE18 / "mock_dita_ot"
FIXTURE_WEBHOOK_PATH = FIXTURES_PHASE18 / "webhooks" / "github_pr_opened.json"

GITHUB_SECRET = "phase18-github-webhook-secret"


def _init_git_repo(repo_path: Path) -> None:
    """Initialize a git repo on branch 'main' with local user config."""
    subprocess.run(["git", "init", "-b", "main"], cwd=repo_path, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "phase18-test@docgraph.local"],
        cwd=repo_path,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "DocGraph Phase 18 Test"],
        cwd=repo_path,
        check=True,
        capture_output=True,
    )
    gitignore = repo_path / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(".docgraph/\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo_path, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "Initial Phase 18 DITA corpus"],
        cwd=repo_path,
        check=True,
        capture_output=True,
    )


def _read_mock_invocations(log_path: Path) -> list[dict[str, Any]]:
    """Load recorded mock DITA-OT invocations from JSONL log file."""
    if not log_path.exists():
        return []
    entries: list[dict[str, Any]] = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            entries.append(json.loads(line))
    return entries


def _sign_github_payload(body_bytes: bytes, secret: str = GITHUB_SECRET) -> str:
    digest = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


class _MockGitHubForge:
    """Minimal local HTTP server mocking GitHub PR files and comment endpoints."""

    def __init__(self, changed_files: list[str]) -> None:
        self.changed_files = list(changed_files)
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
                if "/pulls/" in path and path.endswith("/files"):
                    with parent._lock:
                        files_snapshot = list(parent.changed_files)
                    self._send_json(
                        200,
                        [
                            {"filename": f, "status": "modified", "additions": 2, "deletions": 1}
                            for f in files_snapshot
                        ],
                    )
                    return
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
                if path.endswith("/comments"):
                    comment_text = str(body.get("body") or "")
                    with parent._lock:
                        parent.posted_comments.append({"path": path, "body": comment_text})
                    self._send_json(201, {"id": len(parent.posted_comments), "body": comment_text})
                    return
                self._send_json(404, {"detail": f"Unhandled POST path: {path}"})

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        class _ReusableServer(ThreadingHTTPServer):
            allow_reuse_address = True

        self._server = _ReusableServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._server.server_address[1])
        self.api_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> _MockGitHubForge:
        self._thread.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)


@pytest.fixture()
def indexed_repo(tmp_path: Path) -> dict[str, Path]:
    """Copy the Phase 18 DITA fixture repo to tmp_path and index it."""
    repo_path = tmp_path / "dita-repo"
    shutil.copytree(FIXTURE_REPO_DIR, repo_path)
    db_path = repo_path / ".docgraph" / "docgraph.db"
    result = index_repo(repo_path, db_path=db_path)
    assert result.errors == []
    return {"repo_path": repo_path, "db_path": db_path}


@pytest.fixture()
def mock_dita_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Configure DITA_OT_HOME to point to our cross-platform mock DITA-OT installation."""
    log_file = tmp_path / "mock_dita_invocations.jsonl"
    monkeypatch.setenv("DITA_OT_HOME", str(MOCK_DITA_OT_HOME))
    monkeypatch.setenv("DITA_OT_MOCK", "false")
    monkeypatch.setenv("MOCK_DITA_PYTHON", sys.executable)
    monkeypatch.setenv("MOCK_DITA_LOG", str(log_file))
    monkeypatch.delenv("MOCK_DITA_MODE", raising=False)
    monkeypatch.delenv("MOCK_DITA_SLEEP_SECONDS", raising=False)
    return log_file


def test_includes_closure_and_targeted_build_excludes_unrelated_maps(
    indexed_repo: dict[str, Path],
    mock_dita_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INCLUDES/CONREF closure builds only impacted maps and never builds unrelated admin-guide.ditamap."""
    repo_path = indexed_repo["repo_path"]
    db_path = indexed_repo["db_path"]

    # Direct inclusion in install-guide-v3.ditamap only
    assert compute_includes_closure(["prereqs.dita"], db_path, repo_path=repo_path) == [
        "install-guide-v3.ditamap"
    ]

    # Transitive CONREF closure: shared-warning.dita <- prereqs.dita <- install-guide-v3.ditamap
    assert compute_includes_closure(["shared-warning.dita"], db_path, repo_path=repo_path) == [
        "install-guide-v3.ditamap"
    ]

    # Cross-map CONREF closure: install-v3.dita is included by install-guide-v3.ditamap
    # and conref'd by cloud-setup.dita (included by cloud-guide.ditamap), NEVER admin-guide.ditamap
    impacted_for_install = compute_includes_closure(
        ["install-v3.dita"], db_path, repo_path=repo_path
    )
    assert impacted_for_install == ["cloud-guide.ditamap", "install-guide-v3.ditamap"]
    assert "admin-guide.ditamap" not in impacted_for_install

    # Verify build_impacted_maps executes mock DITA-OT ONLY on impacted map(s)
    monkeypatch.setenv("MOCK_DITA_MODE", "success")
    batch = build_impacted_maps(
        ["prereqs.dita"],
        db_path,
        repo_path=repo_path,
        output_format="html5",
    )
    assert batch.impacted_maps == ["install-guide-v3.ditamap"]
    assert batch.total_maps == 1
    assert batch.status == "success"
    assert "1 map built" in batch.summary

    invocations = _read_mock_invocations(mock_dita_env)
    assert len(invocations) == 1
    invoked_maps = [Path(item["input"]).name for item in invocations]
    assert invoked_maps == ["install-guide-v3.ditamap"]
    assert "admin-guide.ditamap" not in invoked_maps
    assert "cloud-guide.ditamap" not in invoked_maps

    # Now test changing install-v3.dita -> builds install-guide-v3 & cloud-guide, never admin-guide
    mock_dita_env.unlink(missing_ok=True)
    batch_multi = build_impacted_maps(
        ["install-v3.dita"],
        db_path,
        repo_path=repo_path,
        output_format="html5",
    )
    assert batch_multi.impacted_maps == ["cloud-guide.ditamap", "install-guide-v3.ditamap"]
    assert batch_multi.total_maps == 2
    assert batch_multi.status == "success"

    invocations_multi = _read_mock_invocations(mock_dita_env)
    invoked_multi_names = sorted(Path(item["input"]).name for item in invocations_multi)
    assert invoked_multi_names == ["cloud-guide.ditamap", "install-guide-v3.ditamap"]
    assert "admin-guide.ditamap" not in invoked_multi_names


def test_non_dita_file_produces_empty_closure(
    indexed_repo: dict[str, Path],
    mock_dita_env: Path,
) -> None:
    """Changing non-DITA files triggers zero builds."""
    batch = build_impacted_maps(
        ["README.md"],
        indexed_repo["db_path"],
        repo_path=indexed_repo["repo_path"],
    )
    assert batch.impacted_maps == []
    assert batch.total_maps == 0
    assert batch.status == "skipped"
    assert _read_mock_invocations(mock_dita_env) == []


def test_log_parsing_warnings_errors_broken_links_and_missing_keys(
    indexed_repo: dict[str, Path],
    mock_dita_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Warnings, errors, broken links, and missing keys from mock DITA-OT are accurately parsed."""
    repo_path = indexed_repo["repo_path"]
    db_path = indexed_repo["db_path"]

    # 1. Warning mode -> status='warning', warnings + broken_links + missing_keys populated
    monkeypatch.setenv("MOCK_DITA_MODE", "warning")
    warn_report = run_dita_ot_build(
        "install-guide-v3.ditamap",
        repo_path=repo_path,
        db_path=db_path,
        output_format="html5",
    )
    assert warn_report.status == "warning"
    assert warn_report.errors == []
    assert len(warn_report.warnings) >= 3
    assert any("DOTX031W" in w for w in warn_report.warnings)
    assert any("missing-guide.dita" in bl for bl in warn_report.broken_links)
    assert any("missing-api-key" in mk for mk in warn_report.missing_keys)
    assert warn_report.duration >= 0.0
    assert (Path(warn_report.output_dir) / "index.html").is_file()

    # 2. Fail mode -> status='failed', errors populated alongside warnings/broken_links
    monkeypatch.setenv("MOCK_DITA_MODE", "fail")
    fail_report = run_dita_ot_build(
        "install-guide-v3.ditamap",
        repo_path=repo_path,
        db_path=db_path,
        output_format="html5",
    )
    assert fail_report.status == "failed"
    assert len(fail_report.errors) >= 2
    assert any("DOTX010E" in e for e in fail_report.errors)
    assert any("DOTJ012F" in e for e in fail_report.errors)
    assert len(fail_report.warnings) >= 1
    assert len(fail_report.broken_links) >= 1
    assert fail_report.duration >= 0.0

    # 3. Direct parse_dita_ot_log verification for topic_path & line extraction
    sample_log = (
        "[WARN] [DOTX031W]: prereqs.dita:18 The file missing-file.dita is not available.\n"
        "[WARN] [DOTJ047I]: install-v3.dita line 22 Key 'missing-key-x' is not defined.\n"
        "[ERROR] [DOTX044E]: Unresolved xref in cloud-setup.dita:19\n"
    )
    parsed = parse_dita_ot_log(sample_log, repo_path=repo_path)
    assert len(parsed["warnings"]) == 2
    assert len(parsed["errors"]) == 1
    assert len(parsed["broken_links"]) == 2
    assert len(parsed["missing_keys"]) == 1
    assert parsed["warning_details"][0]["topic_path"] == "prereqs.dita"
    assert parsed["warning_details"][0]["line"] == 18
    assert parsed["warning_details"][0]["code"] == "DOTX031W"
    assert parsed["warning_details"][1]["topic_path"] == "install-v3.dita"
    assert parsed["warning_details"][1]["line"] == 22


def test_missing_dita_ot_home_returns_skipped_without_crash(
    indexed_repo: dict[str, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When DITA_OT_HOME does not exist and DITA_OT_MOCK is false, return status='skipped' cleanly."""
    missing_home = tmp_path / "nonexistent-dita-ot-4.2"
    monkeypatch.setenv("DITA_OT_HOME", str(missing_home))
    monkeypatch.setenv("DITA_OT_MOCK", "false")

    cfg = load_dita_ot_config(repo_path=indexed_repo["repo_path"])
    assert resolve_dita_ot_executable(cfg) is None

    report = run_dita_ot_build(
        "install-guide-v3.ditamap",
        repo_path=indexed_repo["repo_path"],
        db_path=indexed_repo["db_path"],
    )
    assert report.status == "skipped"
    assert "DITA-OT not found" in report.message
    assert "DITA_OT_HOME" in report.message
    assert report.errors == []

    batch = build_impacted_maps(
        ["prereqs.dita"],
        indexed_repo["db_path"],
        repo_path=indexed_repo["repo_path"],
    )
    assert batch.status == "skipped"
    assert batch.impacted_maps == ["install-guide-v3.ditamap"]
    assert "skipped" in batch.summary.lower()
    assert "DITA_OT_HOME" in batch.summary


def test_dita_ot_mock_env_true_succeeds_without_binary(
    indexed_repo: dict[str, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DITA_OT_MOCK=true simulates a clean build without any installed DITA-OT binary."""
    monkeypatch.setenv("DITA_OT_HOME", str(tmp_path / "missing-dita-ot"))
    monkeypatch.setenv("DITA_OT_MOCK", "true")

    report = run_dita_ot_build(
        "install-guide-v3.ditamap",
        repo_path=indexed_repo["repo_path"],
        db_path=indexed_repo["db_path"],
        output_format="html5",
    )
    assert report.status == "success"
    assert report.map == "install-guide-v3.ditamap"
    assert report.format == "html5"
    assert report.errors == []
    assert Path(report.output_dir).is_dir()
    assert "Simulated" in report.message


def test_build_timeout_returns_failed_with_timeout_error(
    indexed_repo: dict[str, Path],
    mock_dita_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mock script sleeping past timeout_seconds returns status='failed' with timeout error."""
    monkeypatch.setenv("MOCK_DITA_MODE", "sleep")
    monkeypatch.setenv("MOCK_DITA_SLEEP_SECONDS", "2.5")

    report = run_dita_ot_build(
        "install-guide-v3.ditamap",
        repo_path=indexed_repo["repo_path"],
        db_path=indexed_repo["db_path"],
        timeout_seconds=0.6,
    )
    assert report.status == "failed"
    assert "timed out" in report.message.lower()
    assert any("timed out" in err.lower() for err in report.errors)


def test_api_build_endpoints_persist_and_retrieve_reports(
    indexed_repo: dict[str, Path],
    mock_dita_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POST /api/build (by map and changed_files) and GET /api/build/{build_id} work and persist."""
    monkeypatch.setenv("MOCK_DITA_MODE", "warning")
    app = create_app(
        repo_path=indexed_repo["repo_path"],
        db_path=indexed_repo["db_path"],
    )
    client = TestClient(app)

    # 1. POST /api/build by explicit map
    resp_map = client.post(
        "/api/build",
        json={"map": "install-guide-v3.ditamap", "format": "html5"},
    )
    assert resp_map.status_code == 200
    body_map = resp_map.json()
    build_id_1 = body_map["build_id"]
    assert build_id_1
    assert body_map["map"] == "install-guide-v3.ditamap"
    assert body_map["format"] == "html5"
    assert body_map["status"] == "warning"
    assert len(body_map["warnings"]) >= 3
    assert len(body_map["broken_links"]) >= 1
    assert len(body_map["missing_keys"]) >= 1

    # 2. GET /api/build/{build_id} returns persisted BuildReport
    resp_get = client.get(f"/api/build/{build_id_1}")
    assert resp_get.status_code == 200
    fetched = resp_get.json()
    assert fetched["build_id"] == build_id_1
    assert fetched["map"] == "install-guide-v3.ditamap"
    assert fetched["status"] == "warning"
    assert fetched["warnings"] == body_map["warnings"]
    assert fetched["broken_links"] == body_map["broken_links"]
    assert fetched["missing_keys"] == body_map["missing_keys"]

    # Verify SQLite persistence directly via BuildReportStore
    stored = BuildReportStore(indexed_repo["db_path"]).get_report(build_id_1)
    assert stored is not None
    assert stored.build_id == build_id_1

    # 3. Unknown build_id -> 404
    resp_missing = client.get("/api/build/does-not-exist-999")
    assert resp_missing.status_code == 404

    # 4. POST /api/build by changed_files runs closure only on impacted maps
    mock_dita_env.unlink(missing_ok=True)
    monkeypatch.setenv("MOCK_DITA_MODE", "success")
    resp_changed = client.post(
        "/api/build",
        json={"changed_files": ["install-v3.dita"], "format": "html5"},
    )
    assert resp_changed.status_code == 200
    body_changed = resp_changed.json()
    assert body_changed["impacted_maps"] == ["cloud-guide.ditamap", "install-guide-v3.ditamap"]
    assert len(body_changed["builds"]) == 2
    assert body_changed["status"] == "success"
    assert "DITA-OT HTML5:" in body_changed["summary"]

    invoked = sorted(Path(entry["input"]).name for entry in _read_mock_invocations(mock_dita_env))
    assert invoked == ["cloud-guide.ditamap", "install-guide-v3.ditamap"]

    # 5. GET /api/builds lists all persisted reports
    resp_list = client.get("/api/builds")
    assert resp_list.status_code == 200
    list_body = resp_list.json()
    assert list_body["total"] >= 3
    ids = {b["build_id"] for b in list_body["builds"]}
    assert build_id_1 in ids
    for b in body_changed["builds"]:
        assert b["build_id"] in ids
        assert client.get(f"/api/build/{b['build_id']}").status_code == 200

    # 6. Error handling for unknown map or invalid format
    assert client.post("/api/build", json={"map": "missing-map.ditamap"}).status_code == 404
    assert (
        client.post(
            "/api/build",
            json={"map": "install-guide-v3.ditamap", "format": "docx"},
        ).status_code
        == 400
    )


def test_github_pr_webhook_comment_includes_dita_ot_html5_status(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GitHub PR webhook posts a Markdown comment containing the 'DITA-OT HTML5:' status line."""
    repo_path = tmp_path / "bot-phase18-repo"
    shutil.copytree(FIXTURE_REPO_DIR, repo_path)
    _init_git_repo(repo_path)
    db_path = repo_path / ".docgraph" / "docgraph.db"
    index_repo(repo_path, db_path=db_path)

    webhook_payload = json.loads(FIXTURE_WEBHOOK_PATH.read_text(encoding="utf-8"))

    with _MockGitHubForge(changed_files=["install-v3.dita"]) as forge:
        monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", GITHUB_SECRET)
        monkeypatch.setenv("GITHUB_TOKEN", "ghp_phase18_mock_token")
        monkeypatch.setenv("GITHUB_API_URL", forge.api_url)
        monkeypatch.setenv("DITA_OT_MOCK", "true")

        app = create_app(repo_path=repo_path, db_path=db_path)
        client = TestClient(app)

        raw_body = json.dumps(webhook_payload).encode("utf-8")
        resp = client.post(
            "/webhook/github",
            content=raw_body,
            headers={
                "Content-Type": "application/json",
                "X-GitHub-Event": "pull_request",
                "X-Hub-Signature-256": _sign_github_payload(raw_body),
            },
        )
        assert resp.status_code == 200
        assert len(forge.posted_comments) == 1
        comment_body = forge.posted_comments[0]["body"]
        assert "DocGraph Impact" in comment_body
        assert "DITA-OT HTML5:" in comment_body
        assert "2 maps built" in comment_body

        # Now run with real mock DITA-OT binary in warning mode & verify targeted closure
        log_file = tmp_path / "bot_mock_dita.jsonl"
        monkeypatch.setenv("DITA_OT_MOCK", "false")
        monkeypatch.setenv("DITA_OT_HOME", str(MOCK_DITA_OT_HOME))
        monkeypatch.setenv("MOCK_DITA_PYTHON", sys.executable)
        monkeypatch.setenv("MOCK_DITA_LOG", str(log_file))
        monkeypatch.setenv("MOCK_DITA_MODE", "warning")

        sync_payload = dict(webhook_payload)
        sync_payload["action"] = "synchronize"
        raw_sync = json.dumps(sync_payload).encode("utf-8")
        resp_sync = client.post(
            "/webhook/github",
            content=raw_sync,
            headers={
                "Content-Type": "application/json",
                "X-GitHub-Event": "pull_request",
                "X-Hub-Signature-256": _sign_github_payload(raw_sync),
            },
        )
        assert resp_sync.status_code == 200
        assert len(forge.posted_comments) == 2
        sync_comment = forge.posted_comments[1]["body"]
        assert "DITA-OT HTML5:" in sync_comment
        assert "2 maps built" in sync_comment
        assert "warning" in sync_comment.lower()

        invoked_maps = sorted(
            Path(entry["input"]).name for entry in _read_mock_invocations(log_file)
        )
        assert invoked_maps == ["cloud-guide.ditamap", "install-guide-v3.ditamap"]
        assert "admin-guide.ditamap" not in invoked_maps
