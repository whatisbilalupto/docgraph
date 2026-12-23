"""Tests for DocGraph v4 self-updating automations, self-heal, cron scheduler, and editor AI."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import socket
import sqlite3
import threading
from typing import Any
import xml.etree.ElementTree as ET

import pytest
import yaml

from docgraph.agent import LLMConfig, run_editor_ai
from docgraph.automations import (
    ApprovalRequiredError,
    AutomationConfig,
    AutomationStore,
    approve_automation_run,
    execute_automation,
    get_due_automations,
    matches_cron,
    reject_automation_run,
    run_changelog_generation,
    run_self_heal_from_feedback,
    run_update_from_code,
)
from docgraph.indexer import index_repo
from docgraph.intent import parse_change_dict


def _snapshot_hashes(repo_path: Path) -> dict[str, str]:
    snap: dict[str, str] = {}
    for path in sorted(repo_path.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(repo_path).as_posix()
        if rel.startswith((".git/", ".docgraph/")):
            continue
        snap[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snap


def _closed_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _write_dita_topic(
    path: Path,
    topic_id: str,
    title: str,
    body_xml: str,
    *,
    product: str = "NimbusX",
    version: str = "2.0",
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE concept PUBLIC "-//OASIS//DTD DITA Concept//EN" "concept.dtd">\n'
        f'<concept id="{topic_id}">\n'
        f"  <title>{title}</title>\n"
        "  <prolog><metadata><prodinfo>"
        f'<prodname>{product}</prodname><vrmlist><vrm version="{version}"/></vrmlist>'
        "</prodinfo></metadata></prolog>\n"
        f"  <conbody>{body_xml}</conbody>\n"
        "</concept>\n",
        encoding="utf-8",
    )


def _build_repo(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    _write_dita_topic(
        repo / "topics" / "cli_init.dita",
        "cli_init",
        "Initialize Workspace",
        "<p>Run <codeph>nimbusx --legacy-init</codeph> to initialize the workspace.</p>",
    )
    _write_dita_topic(
        repo / "topics" / "cli_modern.dita",
        "cli_modern",
        "Modern Bootstrap",
        "<p>Run <codeph>nimbusx --bootstrap</codeph> to initialize the workspace.</p>",
    )
    _write_dita_topic(
        repo / "changelog" / "release-notes-1.0.dita",
        "release_notes_1_0",
        "Release Notes 1.0",
        "<p>Historical mention of <codeph>nimbusx --legacy-init</codeph>.</p>",
    )
    _write_dita_topic(
        repo / "topics" / "install.dita",
        "install",
        "Install NimbusX",
        "<p>Install the package and verify your configuration.</p>",
    )
    (repo / "docs.ditamap").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE map PUBLIC "-//OASIS//DTD DITA Map//EN" "map.dtd">\n'
        "<map><title>Docs</title>"
        '<topicref href="topics/cli_init.dita"/>'
        '<topicref href="topics/cli_modern.dita"/>'
        '<topicref href="topics/install.dita"/>'
        "</map>\n",
        encoding="utf-8",
    )
    index_repo(repo)
    db_path = repo / ".docgraph" / "docgraph.db"
    return repo, db_path


class _MockLLMServer:
    def __init__(self, reply_text: str) -> None:
        self._reply = reply_text

        class _Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                body = json.dumps(
                    {
                        "id": "chatcmpl-v4-mock",
                        "object": "chat.completion",
                        "model": "mock",
                        "choices": [
                            {
                                "index": 0,
                                "message": {"role": "assistant", "content": reply_text},
                                "finish_reason": "stop",
                            }
                        ],
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        self._server = HTTPServer(("127.0.0.1", 0), _Handler)
        self.base_url = f"http://127.0.0.1:{self._server.server_address[1]}/v1"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> _MockLLMServer:
        self._thread.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)


# ---------------------------------------------------------------------------
# 1. Schema & CRUD
# ---------------------------------------------------------------------------


def test_frozen_v4_schema_and_store_crud(tmp_path: Path) -> None:
    db_path = tmp_path / "docgraph.db"
    store = AutomationStore(db_path)

    with sqlite3.connect(str(db_path)) as conn:
        auto_cols = [r[1] for r in conn.execute("PRAGMA table_info(automations)").fetchall()]
        run_cols = [r[1] for r in conn.execute("PRAGMA table_info(automation_runs)").fetchall()]
        fb_cols = [r[1] for r in conn.execute("PRAGMA table_info(feedback)").fetchall()]

    assert auto_cols == [
        "id",
        "name",
        "trigger_type",
        "schedule",
        "source_repo",
        "config_json",
        "enabled",
        "last_run_at",
        "created_at",
    ]
    assert run_cols == [
        "id",
        "automation_id",
        "trigger_type",
        "status",
        "summary_changed",
        "summary_covered",
        "summary_reason",
        "draft_diff",
        "change_yaml",
        "target_files_json",
        "approval_required",
        "approved_by",
        "mode",
        "created_at",
        "resolved_at",
    ]
    assert fb_cols == [
        "id",
        "node_key",
        "file_path",
        "version",
        "helpful",
        "comment",
        "source",
        "ticket_id",
        "status",
        "created_at",
    ]

    created = store.create_automation(
        AutomationConfig(
            name="CLI Sync",
            trigger_type="webhook",
            source_repo="org/nimbusx",
            config={"branch": "main"},
        )
    )
    assert created.id
    assert store.get_automation(created.id) is not None
    assert len(store.list_automations()) == 1

    run = store.create_run(
        {
            "automation_id": created.id,
            "trigger_type": "webhook",
            "status": "draft_ready",
            "summary_changed": ["topics/cli_init.dita"],
            "target_files": ["topics/cli_init.dita"],
        }
    )
    assert store.get_run(run.id) is not None
    assert len(store.list_runs(automation_id=created.id)) == 1

    resolved = store.resolve_run(run.id, status="approved", approved_by="alice")
    assert resolved.status == "approved"
    assert resolved.approved_by == "alice"
    assert resolved.resolved_at

    assert store.delete_automation(created.id) is True
    assert store.get_automation(created.id) is None


# ---------------------------------------------------------------------------
# 2. Update from code pipeline
# ---------------------------------------------------------------------------


def test_run_update_from_code_distinguishes_changed_covered_and_no_disk_edits(tmp_path: Path) -> None:
    repo, db_path = _build_repo(tmp_path)
    before = _snapshot_hashes(repo)

    diff = """\
diff --git a/src/cli.py b/src/cli.py
--- a/src/cli.py
+++ b/src/cli.py
@@ -10,2 +10,2 @@
-parser.add_argument("--legacy-init", action="store_true")
+parser.add_argument("--bootstrap", action="store_true")
"""
    res = run_update_from_code(
        repo,
        db_path,
        diff_text=diff,
        pr_payload={"pull_request": {"title": "Replace --legacy-init with --bootstrap"}},
    )
    assert res.status == "draft_ready"
    assert res.approval_required is True
    assert res.mode == "rule-based"
    assert "topics/cli_init.dita" in res.target_files
    assert any("topics/cli_modern.dita" in s for s in res.summary_covered)
    assert any("changelog/release-notes-1.0.dita" in s for s in res.summary_covered)
    assert "--legacy-init" in res.draft_diff
    assert "--bootstrap" in res.draft_diff
    assert "Replace --legacy-init with --bootstrap" in res.summary_reason

    parsed_intent = parse_change_dict(yaml.safe_load(res.change_yaml))
    assert parsed_intent.old_command == "--legacy-init"
    assert parsed_intent.new_command == "--bootstrap"
    assert _snapshot_hashes(repo) == before


def test_run_update_from_code_noop_when_nothing_matches(tmp_path: Path) -> None:
    repo, db_path = _build_repo(tmp_path)
    diff = """\
diff --git a/src/completely_unrelated.py b/src/completely_unrelated.py
--- a/src/completely_unrelated.py
+++ b/src/completely_unrelated.py
@@ -1 +1 @@
-xyzzy_old_symbol = 1
+xyzzy_new_symbol = 2
"""
    res = run_update_from_code(repo, db_path, diff_text=diff)
    assert res.status == "noop"
    assert res.target_files == []
    assert res.approval_required is True


# ---------------------------------------------------------------------------
# 3. Self-heal from feedback pipeline + path traversal blocking
# ---------------------------------------------------------------------------


def test_run_self_heal_from_feedback_blocks_traversal_and_never_mutates(tmp_path: Path) -> None:
    repo, db_path = _build_repo(tmp_path)
    before = _snapshot_hashes(repo)

    AutomationStore(db_path)
    with sqlite3.connect(str(db_path)) as conn:
        conn.executemany(
            """
            INSERT INTO feedback (node_key, file_path, version, helpful, comment, source, ticket_id, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("", "topics/install.dita", "2.0", 0, "Missing pip command", "in-docs", "", "open", "2026-12-01T00:00:00Z"),
                ("", "topics/install.dita", "2.0", 1, "Great page!", "in-docs", "", "open", "2026-12-01T00:01:00Z"),
                ("", "topics/cli_init.dita", "2.0", 0, "Already closed", "in-docs", "", "closed", "2026-12-01T00:02:00Z"),
                ("", "../../etc/passwd", "2.0", 0, "Attempt traversal", "in-docs", "EVIL-1", "open", "2026-12-01T00:03:00Z"),
            ],
        )

    res = run_self_heal_from_feedback(
        repo,
        db_path,
        tickets=[
            {"id": "SUP-42", "file_path": "/etc/shadow", "summary": "Absolute traversal"},
            {"id": "SUP-43", "file_path": "topics/install.dita", "summary": "Clarify Python version"},
        ],
    )
    assert res.status == "draft_ready"
    assert res.approval_required is True
    assert res.target_files == ["topics/install.dita"]
    assert "Missing pip command" in res.draft_diff
    assert "Clarify Python version" in res.draft_diff
    assert "Already closed" not in res.draft_diff
    assert "../../etc/passwd" not in res.target_files
    assert "/etc/shadow" not in res.target_files
    assert "Blocked unsafe path" in res.summary_reason
    assert _snapshot_hashes(repo) == before


# ---------------------------------------------------------------------------
# 4. Changelog generation (DITA XML + Markdown) & approval gate
# ---------------------------------------------------------------------------


def test_run_changelog_generation_dita_and_md_and_approval_gate(tmp_path: Path) -> None:
    repo, db_path = _build_repo(tmp_path)
    before = _snapshot_hashes(repo)

    pr_payload = {
        "prs": [
            {"number": 101, "title": "Add SSO & SAML <support>", "body": "Enterprise login now ready."},
            {"number": 102, "title": "Fix export timeout", "body": "Increased batch size."},
        ]
    }
    dita_res = run_changelog_generation(repo, db_path, pr_payload=pr_payload, version="3.1.0", fmt="dita")
    assert dita_res.status == "draft_ready"
    assert dita_res.approval_required is True
    assert dita_res.target_files == ["changelog/release-notes-3.1.0.dita"]
    assert _snapshot_hashes(repo) == before

    # Extract added content from draft_diff and ensure it is well-formed DITA XML
    added_xml = "".join(
        line[1:] for line in dita_res.draft_diff.splitlines(keepends=True) if line.startswith("+") and not line.startswith("+++")
    )
    # Strip DOCTYPE for stdlib ElementTree validation
    xml_no_doctype = "\n".join(ln for ln in added_xml.splitlines() if not ln.startswith("<!DOCTYPE"))
    root = ET.fromstring(xml_no_doctype)
    assert root.tag == "concept"
    assert "3.1.0" in added_xml

    md_res = run_changelog_generation(repo, db_path, pr_payload=pr_payload, version="../../3.2.0", fmt="mdx")
    assert md_res.status == "draft_ready"
    assert md_res.target_files[0].startswith("changelog/release-notes-")
    assert ".." not in md_res.target_files[0]
    assert md_res.target_files[0].endswith(".mdx")
    assert 'version: "../../3.2.0"' in md_res.draft_diff

    # Persist via execute_automation and test strict approval gate
    store = AutomationStore(db_path)
    auto = store.create_automation(
        AutomationConfig(
            name="Release Notes",
            trigger_type="changelog",
            config={"version": "3.1.0", "format": "dita"},
        )
    )
    persisted = execute_automation(auto.id, repo, db_path, pr_payload=pr_payload)
    assert persisted.automation_id == auto.id
    assert store.get_automation(auto.id).last_run_at != ""  # type: ignore[union-attr]

    # approval=False, None, or truthy non-bool MUST raise ApprovalRequiredError (ValueError)
    for bad_flag in (False, None, 1, "true"):
        with pytest.raises(ApprovalRequiredError):
            approve_automation_run(persisted.id, repo, db_path, approval=bad_flag)  # type: ignore[arg-type]

    assert not (repo / "changelog" / "release-notes-3.1.0.dita").exists()

    approved = approve_automation_run(persisted.id, repo, db_path, approval=True, actor="lead-writer")
    assert approved.status == "approved"
    assert approved.approved_by == "lead-writer"
    assert approved.resolved_at
    assert (repo / "changelog" / "release-notes-3.1.0.dita").is_file()


def test_approve_blocks_path_traversal_and_reject_marks_status(tmp_path: Path) -> None:
    repo, db_path = _build_repo(tmp_path)
    store = AutomationStore(db_path)
    evil_run = store.create_run(
        {
            "automation_id": "auto-evil",
            "trigger_type": "changelog",
            "status": "draft_ready",
            "target_files": ["../escape.dita"],
            "draft_diff": "--- /dev/null\n+++ b/../escape.dita\n@@ -0,0 +1 @@\n+<concept/>",
        }
    )
    with pytest.raises(ValueError, match="Path traversal blocked"):
        approve_automation_run(evil_run.id, repo, db_path, approval=True, actor="admin")
    assert not (tmp_path / "escape.dita").exists()

    rejected = reject_automation_run(evil_run.id, db_path, actor="reviewer", reason="Unsafe target path")
    assert rejected.status == "rejected"
    assert rejected.approved_by == "reviewer"
    assert "Unsafe target path" in rejected.summary_reason


# ---------------------------------------------------------------------------
# 5. Cron scheduler
# ---------------------------------------------------------------------------


def test_matches_cron_and_get_due_automations(tmp_path: Path) -> None:
    # 2026-12-27 is a Sunday (Python weekday 6 -> cron dow 0 and 7)
    sun = datetime(2026, 12, 27, 9, 30, tzinfo=timezone.utc)
    mon = datetime(2026, 12, 28, 9, 30, tzinfo=timezone.utc)

    assert matches_cron("* * * * *", sun) is True
    assert matches_cron("*/15 9 * * *", sun) is True
    assert matches_cron("*/20 9 * * *", sun) is False
    assert matches_cron("30 9 27 12 0", sun) is True
    assert matches_cron("30 9 * * 7", sun) is True
    assert matches_cron("30 9 * * 1-5", mon) is True
    assert matches_cron("30 9 * * 1-5", sun) is False
    assert matches_cron("0,30 8-10 * * *", sun) is True
    assert matches_cron("@daily", datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)) is True
    assert matches_cron("@daily", sun) is False
    with pytest.raises(ValueError):
        matches_cron("bad cron", sun)

    store = AutomationStore(tmp_path / "sched.db")
    due_auto = store.create_automation(
        AutomationConfig(name="Morning Sync", trigger_type="cron", schedule="30 9 * * *")
    )
    store.create_automation(
        AutomationConfig(
            name="Already Ran",
            trigger_type="cron",
            schedule="30 9 * * *",
            last_run_at="2026-12-27T09:30:05+00:00",
        )
    )
    store.create_automation(
        AutomationConfig(name="Disabled", trigger_type="cron", schedule="30 9 * * *", enabled=False)
    )
    store.create_automation(
        AutomationConfig(name="Webhook", trigger_type="webhook", schedule="30 9 * * *")
    )

    due = get_due_automations(store, now=sun)
    assert [a.id for a in due] == [due_auto.id]


# ---------------------------------------------------------------------------
# 6. In-Editor AI helper (offline fallback + mock LLM + citations)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("action", ["draft", "rewrite", "from_code", "review"])
def test_run_editor_ai_offline_fallback_all_actions(tmp_path: Path, action: str) -> None:
    _, db_path = _build_repo(tmp_path)
    unreachable = LLMConfig(
        provider="ollama",
        base_url=f"http://127.0.0.1:{_closed_port()}/v1",
        model="llama3.1",
        timeout_seconds=1.0,
    )
    res = run_editor_ai(
        action,
        "<concept id='cli_init'><title>Initialize Workspace</title><body><p>TODO very   old</p></body></concept>",
        file_path="topics/cli_init.dita",
        code_diff="+def bootstrap_workspace(): pass\n",
        instructions="Keep concise",
        llm_config=unreachable,
        db_path=db_path,
    )
    assert res["ok"] is True
    assert res["mode"] == "rule-based"
    assert isinstance(res["result_content"], str) and res["result_content"].strip()
    assert isinstance(res["summary"], str) and res["summary"].strip()
    assert any(c["file_path"] == "topics/cli_init.dita" for c in res["citations"])


def test_run_editor_ai_mock_llm_and_invalid_action() -> None:
    with _MockLLMServer("Polished technical documentation.") as server:
        cfg = LLMConfig(provider="ollama", base_url=server.base_url, model="llama3.1")
        res = run_editor_ai("rewrite", "Raw draft text.", llm_config=cfg)
        assert res["ok"] is True
        assert res["mode"] == "llm"
        assert res["result_content"] == "Polished technical documentation."

    with pytest.raises(ValueError, match="Unsupported editor AI action"):
        run_editor_ai("delete_everything", "content")
