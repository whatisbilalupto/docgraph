"""Tests for SpannerCG-inspired additions: Dual-Mode Graph Storage, Census/docgraph.json,
Cross-Graph Code-to-Doc Edges, and Zero-Friction MCP Agent Wiring."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from typer.testing import CliRunner

from docgraph.automations import run_update_from_code
from docgraph.automations.code_graph import resolve_docs_for_symbols
from docgraph.cli.main import app as cli_app
from docgraph.graph import GraphStore, RemoteGraphStore, open_graph_store
from docgraph.indexer import index_repo, load_docgraph_json, run_corpus_census
from docgraph.mcp import SUPPORTED_TARGETS, configure_mcp_clients

runner = CliRunner()


def test_dual_mode_graph_storage_sqlite_and_remote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = tmp_path / "local.db"
    with open_graph_store(db, backend="sqlite") as store:
        assert isinstance(store, GraphStore)
        assert store.get_topics() == []

    # Reject embedded credentials in remote_url
    with pytest.raises(ValueError, match="credentials"):
        RemoteGraphStore("https://user:secret@graph.example.com")

    # Postgres/Spanner DSN without optional driver gives actionable RuntimeError
    with pytest.raises(RuntimeError, match="optional driver"):
        RemoteGraphStore("postgres://graph.example.com/docgraph")

    # Unknown backend rejected
    with pytest.raises(ValueError, match="Unsupported graph backend"):
        open_graph_store(db, backend="mystery")

    # HTTP remote adapter reads bearer token ONLY from env var and proxies methods
    monkeypatch.setenv("DOCGRAPH_REMOTE_TOKEN", "ephemeral-ci-token")
    fake_client = MagicMock(spec=httpx.Client)
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"topics": [{"node_key": "a.dita|P|1", "title": "Remote Topic"}]}
    resp.raise_for_status.return_value = None
    fake_client.get.return_value = resp

    remote = RemoteGraphStore("https://graph.example.com", repo_id="nimbusx", client=fake_client)
    topics = remote.get_topics(product="NimbusX", version="v3.0")
    assert len(topics) == 1
    assert topics[0]["title"] == "Remote Topic"
    _, kwargs = fake_client.get.call_args
    assert kwargs["headers"]["Authorization"] == "Bearer ephemeral-ci-token"
    assert kwargs["params"]["repo_id"] == "nimbusx"


def test_corpus_census_writes_credential_free_docgraph_json(tmp_path: Path) -> None:
    repo = tmp_path / "my-docs"
    (repo / "topics").mkdir(parents=True)
    (repo / "topics" / "intro.dita").write_text('<topic id="i"><title>Intro</title></topic>', encoding="utf-8")
    (repo / "topics" / "_draft_wip.dita").write_text('<topic id="d"><title>Draft</title></topic>', encoding="utf-8")
    (repo / "guide.ditamap").write_text('<map id="m"><title>Guide</title></map>', encoding="utf-8")
    (repo / "notes.md").write_text("# Notes\n", encoding="utf-8")
    (repo / "api.mdx").write_text("# API\n", encoding="utf-8")
    (repo / "openapi.yaml").write_text("openapi: 3.0.0\n", encoding="utf-8")
    (repo / "node_modules" / "pkg").mkdir(parents=True)
    (repo / "node_modules" / "pkg" / "ignore.md").write_text("ignore", encoding="utf-8")

    # Refuse embedded credentials in linkedCodeRepos
    with pytest.raises(ValueError, match="credentials"):
        run_corpus_census(repo, linked_code_repos=["https://tok:pw@github.com/org/app.git"])

    # Refuse secret keys in codeGraph
    with pytest.raises(ValueError, match="secret"):
        run_corpus_census(repo, code_graph={"url": "https://cg.example.com", "api_key": "abc"})

    cli_res = runner.invoke(
        cli_app,
        [
            "census",
            "--repo",
            str(repo),
            "--write",
            "--repo-id",
            "nimbusx-docs",
            "--link-code-repo",
            "https://github.com/org/nimbusx-core",
            "--code-graph-path",
            "code-graph.json",
            "--json",
        ],
    )
    assert cli_res.exit_code == 0, cli_res.output
    data = json.loads(cli_res.output)
    cfg = data["config"]
    assert cfg["repoId"] == "nimbusx-docs"
    assert cfg["corpusCounts"]["dita"] == 1
    assert cfg["corpusCounts"]["ditamap"] == 1
    assert cfg["corpusCounts"]["markdown"] == 1
    assert cfg["corpusCounts"]["mdx"] == 1
    assert cfg["corpusCounts"]["openapi"] == 1
    assert cfg["skippedDrafts"] == 1
    assert load_docgraph_json(repo)["repoId"] == "nimbusx-docs"


def test_cross_graph_code_to_doc_edges_drive_update_from_code(tmp_path: Path) -> None:
    repo = tmp_path / "docs-repo"
    repo.mkdir()
    (repo / "auth_overview.dita").write_text(
        '<concept id="auth_ov"><title>Authentication Overview</title><conbody><p>Uses tokens.</p></conbody></concept>\n',
        encoding="utf-8",
    )
    (repo / "main.ditamap").write_text(
        '<map id="m"><title>Main</title><topicref href="auth_overview.dita"/></map>\n',
        encoding="utf-8",
    )
    (repo / "code-graph.json").write_text(
        json.dumps({"edges": {"src/auth/token_service.py": ["auth_overview.dita"]}}),
        encoding="utf-8",
    )
    (repo / "docgraph.json").write_text(
        json.dumps({"repoId": "docs-repo", "codeGraph": {"path": "code-graph.json"}}),
        encoding="utf-8",
    )
    db = repo / ".docgraph" / "docgraph.db"
    index_repo(repo, db_path=db)

    hits = resolve_docs_for_symbols(["src/auth/token_service.py"], repo)
    assert any(h["doc_path"] == "auth_overview.dita" for h in hits)

    diff = (
        "diff --git a/src/auth/token_service.py b/src/auth/token_service.py\n"
        "--- a/src/auth/token_service.py\n"
        "+++ b/src/auth/token_service.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-def issue_v1(): pass\n"
        "+def issue_v2(): pass\n"
    )
    run_res = run_update_from_code(repo, db, diff_text=diff)
    assert run_res.status == "draft_ready"
    assert run_res.approval_required is True
    assert any("auth_overview.dita" in s for s in run_res.summary_changed)

    # Path traversal in codeGraph index path blocked
    with pytest.raises(ValueError, match="escapes repository root"):
        resolve_docs_for_symbols(["foo"], repo, code_graph_config={"path": "../../etc/passwd"})


def test_mcp_installer_configures_all_four_clients_safely(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    home = tmp_path / "home"
    repo.mkdir()
    home.mkdir()

    # Pre-populate an existing MCP server to verify non-destructive merging
    ag_cfg = home / ".gemini" / "antigravity" / "mcp_config.json"
    ag_cfg.parent.mkdir(parents=True)
    ag_cfg.write_text(json.dumps({"mcpServers": {"existing": {"command": "echo"}}}), encoding="utf-8")

    # Dry-run writes nothing
    dry = configure_mcp_clients(repo, targets="all", mode="both", dry_run=True, home_dir=home)
    assert set(dry["targets"].keys()) == set(SUPPORTED_TARGETS)
    assert not (repo / ".mcp.json").exists()

    # Live install merges cleanly across antigravity, claude, cursor, codex
    res = configure_mcp_clients(
        repo,
        targets="all",
        mode="both",
        backend="remote",
        remote_url="https://graph.example.com",
        dry_run=False,
        home_dir=home,
    )
    assert res["servers"] == ["docgraph-reader", "docgraph-authoring"]

    ag_data = json.loads(ag_cfg.read_text(encoding="utf-8"))
    assert "existing" in ag_data["mcpServers"]
    assert ag_data["mcpServers"]["docgraph-reader"]["args"] == ["mcp", "--mode", "reader"]
    assert ag_data["mcpServers"]["docgraph-authoring"]["env"]["DOCGRAPH_BACKEND"] == "remote"

    claude_data = json.loads((repo / ".mcp.json").read_text(encoding="utf-8"))
    assert "docgraph-reader" in claude_data["mcpServers"]

    cursor_data = json.loads((repo / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
    assert "docgraph-authoring" in cursor_data["mcpServers"]

    codex_toml = (home / ".codex" / "config.toml").read_text(encoding="utf-8")
    assert "[mcp_servers.docgraph-reader]" in codex_toml
    assert "[mcp_servers.docgraph-authoring]" in codex_toml

    # CLI `docgraph connect --dry-run` works cleanly too
    cli_res = runner.invoke(cli_app, ["connect", "--repo", str(repo), "--target", "claude,cursor", "--dry-run", "--json"])
    assert cli_res.exit_code == 0, cli_res.output
    cli_json = json.loads(cli_res.output)
    assert set(cli_json["targets"].keys()) == {"claude", "cursor"}
