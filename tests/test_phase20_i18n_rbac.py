"""Phase 20 tests: V2.3 Translation & Localization Impact Hooks + RBAC / Approval."""

from __future__ import annotations

import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import threading
from typing import Any
from urllib.parse import unquote

from fastapi.testclient import TestClient
from lxml import etree
import pytest

from docgraph.api import create_app
from docgraph.indexer import index_repo

FIXTURES_PHASE20 = Path(__file__).resolve().parent / "fixtures" / "phase20"
FIXTURE_REPO_DIR = FIXTURES_PHASE20 / "repo"
FIXTURE_RBAC_YAML = FIXTURES_PHASE20 / "rbac.yaml"
GITHUB_SECRET = "test-phase20-github-secret"


def _copy_phase20_repo(dest: Path, *, with_rbac: bool = True) -> Path:
    """Copy the Phase 20 DITA + XLIFF fixture repo to dest and index it."""
    shutil.copytree(FIXTURE_REPO_DIR, dest)
    if with_rbac:
        cfg_dir = dest / "config"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(FIXTURE_RBAC_YAML, cfg_dir / "rbac.yaml")
    index_repo(dest)
    return dest


def _extract_xliff_targets(xlf_path: Path) -> dict[str, bytes]:
    """Return mapping of trans-unit id -> exact serialized <target> element bytes."""
    root = etree.fromstring(xlf_path.read_bytes())
    targets: dict[str, bytes] = {}
    for tu in root.xpath(".//*[local-name()='trans-unit']"):
        tu_id = tu.attrib.get("id", "")
        target_els = tu.xpath("./*[local-name()='target']")
        if tu_id and target_els:
            targets[tu_id] = etree.tostring(target_els[0], encoding="utf-8")
    return targets


def _sign_github_payload(body_bytes: bytes, secret: str = GITHUB_SECRET) -> str:
    digest = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


class _MockGitHubServer:
    """Minimal threaded HTTP mock for GitHub PR files and comments."""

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
                            {"filename": f, "status": "modified", "additions": 1, "deletions": 1}
                            for f in files_snapshot
                        ],
                    )
                    return
                if "/issues/" in path and path.endswith("/comments"):
                    with parent._lock:
                        self._send_json(200, list(parent.posted_comments))
                    return
                self._send_json(404, {"detail": f"Unmocked GET {path}"})

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0") or 0)
                body = self.rfile.read(length) if length > 0 else b"{}"
                payload = json.loads(body.decode("utf-8"))
                path = unquote(self.path.split("?", 1)[0])
                if "/issues/" in path and path.endswith("/comments"):
                    with parent._lock:
                        comment_id = 1000 + len(parent.posted_comments)
                        record = {"id": comment_id, "body": payload.get("body", ""), "path": path}
                        parent.posted_comments.append(record)
                    self._send_json(201, record)
                    return
                self._send_json(404, {"detail": f"Unmocked POST {path}"})

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._server.server_address[1])
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=3.0)


def _init_git_repo(repo_path: Path) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=repo_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@docgraph.local"], cwd=repo_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "DocGraph Test"], cwd=repo_path, check=True, capture_output=True)
    (repo_path / ".gitignore").write_text(".docgraph/\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial Phase 20 repo"], cwd=repo_path, check=True, capture_output=True)


# ---------------------------------------------------------------------------
# 1. Translation XLIFF Parsing & Selective Invalidation
# ---------------------------------------------------------------------------


def test_xliff_loads_20_units_per_locale_as_valid(tmp_path: Path) -> None:
    """Verify 20 <trans-unit> entries each for fr-FR and de-DE load cleanly as valid."""
    from docgraph.i18n.tracking import parse_xliff_directory, sync_xliff_translations

    repo_path = _copy_phase20_repo(tmp_path / "repo")
    db_path = repo_path / ".docgraph" / "docgraph.db"

    parsed_units = parse_xliff_directory(repo_path / "translations")
    synced_units = sync_xliff_translations(repo_path, db_path)

    for units in (parsed_units, synced_units):
        for locale in ("fr-FR", "de-DE"):
            locale_units = [u for u in units if u.language == locale]
            assert len(locale_units) == 20
            expected_ids = {f"install-step-{i}" for i in range(1, 21)}
            assert {u.element_id for u in locale_units} == expected_ids
            assert all(u.status == "valid" for u in locale_units)


def test_selective_invalidation_only_marks_edited_step_and_preserves_xliff_targets(
    tmp_path: Path,
) -> None:
    """Editing only install-step-3 marks only install-step-3 invalid; 19 steps stay valid; XLIFF targets untouched."""
    from docgraph.i18n.tracking import get_translation_status, record_translation_impact

    repo_path = _copy_phase20_repo(tmp_path / "repo")
    db_path = repo_path / ".docgraph" / "docgraph.db"

    fr_xlf = repo_path / "translations" / "fr-FR" / "install-v3.xlf"
    de_xlf = repo_path / "translations" / "de-DE" / "install-v3.xlf"
    fr_bytes_before = fr_xlf.read_bytes()
    de_bytes_before = de_xlf.read_bytes()
    fr_targets_before = _extract_xliff_targets(fr_xlf)
    de_targets_before = _extract_xliff_targets(de_xlf)

    topic_path = repo_path / "install-v3.dita"
    before_xml = topic_path.read_text(encoding="utf-8")
    after_xml = before_xml.replace(
        '<step id="install-step-3"><cmd>Extract the installer package into /opt/nimbusx.</cmd></step>',
        '<step id="install-step-3"><cmd>Extract the NimbusX 3.0 installer archive into /opt/nimbusx.</cmd></step>',
    )
    assert after_xml != before_xml
    topic_path.write_text(after_xml, encoding="utf-8")

    change_id = "chg-step-3"
    impact_result = record_translation_impact(
        change_id=change_id,
        repo_path=repo_path,
        db_path=db_path,
        file_path="install-v3.dita",
        before_xml=before_xml,
        after_xml=after_xml,
    )

    assert impact_result.changed_elements == ["install-step-3"]
    assert impact_result.invalid_count == 2
    assert set(impact_result.affected_languages) == {"fr-FR", "de-DE"}

    # Check per-locale status
    status = get_translation_status(repo_path=repo_path, db_path=db_path, topic_id="install-v3")
    assert status["totals"]["invalid"] == 2
    assert status["totals"]["valid"] == 38
    for locale in ("fr-FR", "de-DE"):
        locale_entries = {
            u["element_id"]: u["status"]
            for u in status["units"]
            if u["language"] == locale
        }
        assert len(locale_entries) == 20
        assert locale_entries["install-step-3"] == "invalid"
        for i in range(1, 21):
            if i == 3:
                continue
            assert locale_entries[f"install-step-{i}"] == "valid"

    # NO auto-translation: XLIFF files and <target> elements are byte-for-byte unchanged
    assert fr_xlf.read_bytes() == fr_bytes_before
    assert de_xlf.read_bytes() == de_bytes_before
    assert _extract_xliff_targets(fr_xlf) == fr_targets_before
    assert _extract_xliff_targets(de_xlf) == de_targets_before

    # translation-report.md mentions install-step-3, fr-FR, de-DE, and invalid
    report_candidates = [
        repo_path / "translation-report.md",
        repo_path / ".docgraph" / "translation-report.md",
    ]
    report_path = next((p for p in report_candidates if p.exists()), None)
    assert report_path is not None, "Expected translation-report.md to be generated"
    report_text = report_path.read_text(encoding="utf-8")
    assert "install-step-3" in report_text
    assert "fr-FR" in report_text
    assert "de-DE" in report_text
    assert "invalid" in report_text.lower()

    # API endpoints reflect accurate valid/invalid counts
    app = create_app(repo_path=repo_path, db_path=db_path)
    client = TestClient(app)

    imp_resp = client.get(f"/api/translation-impact?change_id={change_id}")
    assert imp_resp.status_code == 200, imp_resp.text
    imp_data = imp_resp.json()
    assert imp_data["invalid_count"] == 2
    assert "install-step-3" in imp_data["changed_elements"]
    assert set(imp_data["affected_languages"]) == {"fr-FR", "de-DE"}

    st_resp = client.get("/api/translation-status?topic_id=install-v3")
    assert st_resp.status_code == 200, st_resp.text
    st_data = st_resp.json()
    assert st_data["totals"]["invalid"] == 2
    assert st_data["totals"]["valid"] == 38


# ---------------------------------------------------------------------------
# 2. RBAC Rules (POST /api/approve, POST /api/reject, POST /api/split)
# ---------------------------------------------------------------------------


def test_rbac_approval_matrix_and_multi_step_chain(tmp_path: Path) -> None:
    """Enforce writer, lead, admin, self-approval, file-count thresholds, split, and deprecate rules."""
    from docgraph.auth.rbac import load_rbac_config, resolve_user_role

    repo_path = _copy_phase20_repo(tmp_path / "repo")
    db_path = repo_path / ".docgraph" / "docgraph.db"

    rbac_map = load_rbac_config(repo_path=repo_path)
    assert rbac_map == {"alice": "writer", "dave": "writer", "bob": "lead", "carol": "admin"}
    assert resolve_user_role("alice", repo_path=repo_path) == "writer"
    assert resolve_user_role("bob", repo_path=repo_path) == "lead"
    assert resolve_user_role("carol", repo_path=repo_path) == "admin"

    app = create_app(repo_path=repo_path, db_path=db_path)
    client = TestClient(app)

    # 1) Writer (alice) tries to approve own 60-file change -> 403 blocked
    r1 = client.post(
        "/api/approve",
        json={
            "change_id": "chg-60-self",
            "actor": "alice",
            "proposer": "alice",
            "file_count": 60,
            "action_type": "edit",
        },
    )
    assert r1.status_code == 403, r1.text

    # 2) Writer (alice) tries to self-approve own 5-file change -> 403 blocked (>0 files)
    r2 = client.post(
        "/api/approve",
        json={
            "change_id": "chg-5-alice",
            "actor": "alice",
            "proposer": "alice",
            "file_count": 5,
            "action_type": "edit",
        },
    )
    assert r2.status_code == 403, r2.text

    # 3) Another Writer (dave) approves Alice's 5-file (<20 files) non-split/merge change -> 200 allowed
    r3 = client.post(
        "/api/approve",
        json={
            "change_id": "chg-5-alice",
            "actor": "dave",
            "proposer": "alice",
            "file_count": 5,
            "action_type": "edit",
        },
    )
    assert r3.status_code == 200, r3.text

    # 4) Lead (bob) approves 30-file (20-50 files) change -> 200 allowed
    r4 = client.post(
        "/api/approve",
        json={
            "change_id": "chg-30-bob",
            "actor": "bob",
            "proposer": "alice",
            "file_count": 30,
            "action_type": "edit",
        },
    )
    assert r4.status_code == 200, r4.text

    # 5) Lead (bob) alone tries to approve 60-file (>50 files) change -> 403 blocked
    #    with "Need Admin approval for >50 files" and Lead sign-off recorded as pending Admin
    r5 = client.post(
        "/api/approve",
        json={
            "change_id": "chg-60-chain",
            "actor": "bob",
            "proposer": "alice",
            "file_count": 60,
            "action_type": "edit",
        },
    )
    assert r5.status_code == 403, r5.text
    assert "Need Admin approval for >50 files" in r5.text
    r5_data = r5.json()
    assert r5_data["requires_admin"] is True
    assert any(a["approver"] == "bob" and a["role"] == "lead" for a in r5_data["approvals"])

    # 6) Admin (carol) subsequently approves that 60-file change -> 200 allowed now that Lead + Admin approved
    r6 = client.post(
        "/api/approve",
        json={
            "change_id": "chg-60-chain",
            "actor": "carol",
            "proposer": "alice",
            "file_count": 60,
            "action_type": "edit",
        },
    )
    assert r6.status_code == 200, r6.text
    r6_data = r6.json()
    assert r6_data["allowed"] is True
    assert {a["role"] for a in r6_data["approvals"]} == {"lead", "admin"}

    # 7) Split/Merge without Lead (writer) -> 403 blocked (both /api/approve action_type=split and /api/split)
    r7a = client.post(
        "/api/approve",
        json={
            "change_id": "chg-split-writer",
            "actor": "dave",
            "proposer": "alice",
            "file_count": 2,
            "action_type": "split",
        },
    )
    assert r7a.status_code == 403, r7a.text

    r7b = client.post(
        "/api/split",
        json={
            "approval": True,
            "actor": "dave",
            "role": "writer",
            "source_topic": "install-v3.dita",
            "plan": {"source_topic": "install-v3.dita", "new_topics": []},
        },
    )
    assert r7b.status_code == 403, r7b.text

    # 8) Deprecate <=50 requires Lead; Deprecate >50 requires Lead + Admin
    r8_writer_dep = client.post(
        "/api/approve",
        json={
            "change_id": "chg-dep-10",
            "actor": "dave",
            "proposer": "alice",
            "file_count": 10,
            "action_type": "deprecate",
        },
    )
    assert r8_writer_dep.status_code == 403, r8_writer_dep.text

    r8_lead_dep_10 = client.post(
        "/api/approve",
        json={
            "change_id": "chg-dep-10",
            "actor": "bob",
            "proposer": "alice",
            "file_count": 10,
            "action_type": "deprecate",
        },
    )
    assert r8_lead_dep_10.status_code == 200, r8_lead_dep_10.text

    r8_lead_dep_60 = client.post(
        "/api/approve",
        json={
            "change_id": "chg-dep-60",
            "actor": "bob",
            "proposer": "alice",
            "file_count": 60,
            "action_type": "deprecate",
        },
    )
    assert r8_lead_dep_60.status_code == 403, r8_lead_dep_60.text
    assert "Need Admin approval for >50 files" in r8_lead_dep_60.text

    r8_admin_dep_60 = client.post(
        "/api/approve",
        json={
            "change_id": "chg-dep-60",
            "actor": "carol",
            "proposer": "alice",
            "file_count": 60,
            "action_type": "deprecate",
        },
    )
    assert r8_admin_dep_60.status_code == 200, r8_admin_dep_60.text


# ---------------------------------------------------------------------------
# 3. Bot RBAC Integration
# ---------------------------------------------------------------------------


def test_bot_webhook_rbac_writer_and_lead_on_over_50_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """/docgraph approve in PR webhook: Writer blocked ('Need Lead approval'); Lead alone blocked on >50 files."""
    repo_path = _copy_phase20_repo(tmp_path / "repo")
    _init_git_repo(repo_path)
    db_path = repo_path / ".docgraph" / "docgraph.db"

    changed_60 = [f"topic_{i:02d}.dita" for i in range(1, 61)]
    forge = _MockGitHubServer(changed_files=changed_60)
    try:
        monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", GITHUB_SECRET)
        monkeypatch.setenv("GITHUB_TOKEN", "mock-token")
        monkeypatch.setenv("GITHUB_API_URL", forge.base_url)

        app = create_app(repo_path=repo_path, db_path=db_path)
        client = TestClient(app)

        # Open PR #101 with 60 files
        pr_open = {
            "action": "opened",
            "number": 101,
            "repository": {"full_name": "acme/docs"},
            "pull_request": {
                "number": 101,
                "title": "Large doc update",
                "user": {"login": "alice"},
                "head": {"ref": "feat/large", "sha": "abc1234"},
                "base": {"ref": "main"},
            },
        }
        body = json.dumps(pr_open).encode("utf-8")
        r_open = client.post(
            "/webhook/github",
            content=body,
            headers={
                "X-GitHub-Event": "pull_request",
                "X-Hub-Signature-256": _sign_github_payload(body),
                "Content-Type": "application/json",
            },
        )
        assert r_open.status_code in (200, 202), r_open.text
        forge.posted_comments.clear()

        # Lead (bob) tries /docgraph approve on >50-file PR -> blocked / prompts for Admin
        lead_comment = {
            "action": "created",
            "issue": {"number": 101, "pull_request": {"url": "http://example/pr/101"}},
            "comment": {"id": 1, "body": "/docgraph approve", "user": {"login": "bob"}},
            "sender": {"login": "bob"},
            "repository": {"full_name": "acme/docs"},
        }
        lead_body = json.dumps(lead_comment).encode("utf-8")
        r_lead = client.post(
            "/webhook/github",
            content=lead_body,
            headers={
                "X-GitHub-Event": "issue_comment",
                "X-Hub-Signature-256": _sign_github_payload(lead_body),
                "Content-Type": "application/json",
            },
        )
        assert r_lead.status_code in (200, 403), r_lead.text
        lead_data = r_lead.json()
        assert lead_data["status"] == "blocked_rbac"
        assert lead_data["requires_admin"] is True
        assert forge.posted_comments
        assert "Need Admin approval for >50 files" in forge.posted_comments[-1]["body"]
        prs = client.get("/api/bot/prs").json()
        pr_items = prs["prs"] if isinstance(prs, dict) and "prs" in prs else prs
        pr101 = next(p for p in pr_items if int(p["pr_number"]) == 101)
        assert str(pr101.get("status", "")).lower() not in ("approved", "applied")

        # Admin (carol) subsequently approves PR #101 -> succeeds
        admin_comment = {
            "action": "created",
            "issue": {"number": 101, "pull_request": {"url": "http://example/pr/101"}},
            "comment": {"id": 2, "body": "/docgraph approve", "user": {"login": "carol"}},
            "sender": {"login": "carol"},
            "repository": {"full_name": "acme/docs"},
        }
        admin_body = json.dumps(admin_comment).encode("utf-8")
        r_admin = client.post(
            "/webhook/github",
            content=admin_body,
            headers={
                "X-GitHub-Event": "issue_comment",
                "X-Hub-Signature-256": _sign_github_payload(admin_body),
                "Content-Type": "application/json",
            },
        )
        assert r_admin.status_code == 200, r_admin.text
        assert r_admin.json()["status"] == "approved"

        # Open small PR #102 (<50 files), Writer (alice) blocked with "Need Lead approval"
        forge.changed_files = ["install-v3.dita"]
        forge.posted_comments.clear()
        pr_small = {
            "action": "opened",
            "number": 102,
            "repository": {"full_name": "acme/docs"},
            "pull_request": {
                "number": 102,
                "title": "Small doc update",
                "user": {"login": "dave"},
                "head": {"ref": "feat/small", "sha": "def5678"},
                "base": {"ref": "main"},
            },
        }
        small_body = json.dumps(pr_small).encode("utf-8")
        client.post(
            "/webhook/github",
            content=small_body,
            headers={
                "X-GitHub-Event": "pull_request",
                "X-Hub-Signature-256": _sign_github_payload(small_body),
                "Content-Type": "application/json",
            },
        )
        forge.posted_comments.clear()

        writer_comment = {
            "action": "created",
            "issue": {"number": 102, "pull_request": {"url": "http://example/pr/102"}},
            "comment": {"id": 2, "body": "/docgraph approve", "user": {"login": "alice"}},
            "sender": {"login": "alice"},
            "repository": {"full_name": "acme/docs"},
        }
        writer_body = json.dumps(writer_comment).encode("utf-8")
        r_writer = client.post(
            "/webhook/github",
            content=writer_body,
            headers={
                "X-GitHub-Event": "issue_comment",
                "X-Hub-Signature-256": _sign_github_payload(writer_body),
                "Content-Type": "application/json",
            },
        )
        assert r_writer.status_code in (200, 403), r_writer.text
        assert forge.posted_comments
        assert "Need Lead approval" in forge.posted_comments[-1]["body"]
    finally:
        forge.close()


# ---------------------------------------------------------------------------
# 4. Immutable Audit Log (SQLite approvals table)
# ---------------------------------------------------------------------------


def test_immutable_approvals_audit_log_blocks_update_and_delete(tmp_path: Path) -> None:
    """Verify decisions are logged in SQLite approvals table and UPDATE/DELETE raise DatabaseError/IntegrityError."""
    repo_path = _copy_phase20_repo(tmp_path / "repo")
    db_path = repo_path / ".docgraph" / "docgraph.db"
    app = create_app(repo_path=repo_path, db_path=db_path)
    client = TestClient(app)

    r_app = client.post(
        "/api/approve",
        json={
            "change_id": "chg-audit-1",
            "actor": "bob",
            "proposer": "alice",
            "file_count": 25,
            "action_type": "edit",
        },
    )
    assert r_app.status_code == 200, r_app.text

    r_rej = client.post(
        "/api/reject",
        json={
            "change_id": "chg-audit-2",
            "actor": "bob",
            "proposer": "alice",
            "reason": "Needs technical review",
        },
    )
    assert r_rej.status_code == 200, r_rej.text

    conn = sqlite3.connect(db_path)
    try:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT change_id, approver, role, timestamp, decision FROM approvals ORDER BY id"
        ).fetchall()
        assert len(rows) >= 2
        by_change = {row["change_id"]: dict(row) for row in rows}
        assert by_change["chg-audit-1"]["approver"] == "bob"
        assert by_change["chg-audit-1"]["role"] == "lead"
        assert by_change["chg-audit-1"]["decision"] == "approved"
        assert by_change["chg-audit-1"]["timestamp"]

        assert by_change["chg-audit-2"]["approver"] == "bob"
        assert by_change["chg-audit-2"]["role"] == "lead"
        assert by_change["chg-audit-2"]["decision"] == "rejected"

        with pytest.raises((sqlite3.DatabaseError, sqlite3.IntegrityError)):
            conn.execute("DELETE FROM approvals")

        with pytest.raises((sqlite3.DatabaseError, sqlite3.IntegrityError)):
            conn.execute("UPDATE approvals SET decision = 'rejected'")
    finally:
        conn.close()
