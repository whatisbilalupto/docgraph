"""v4 core parser, GraphStore schema/CRUD, migration, and Dual MCP tests."""

from __future__ import annotations

import io
import json
from pathlib import Path
import sqlite3

from lxml import etree
import pytest

from docgraph.graph import GraphStore, V4_TABLES, migrate_to_v4, migrate_v1_to_v2
from docgraph.indexer import index_repo
from docgraph.mcp import (
    AUTHORING_TOOL_DEFINITIONS,
    READER_TOOL_DEFINITIONS,
    DocGraphMCPServer,
    draft_topic,
    get_section,
    preview_impact,
    propose_change,
    search_docs,
    serve_stdio,
    validate,
)
from docgraph.parser import localname, make_secure_xml_parser
from docgraph.parser.dita_parser import (
    localname as dp_localname,
    make_secure_xml_parser as dp_make_secure_xml_parser,
)
from docgraph.placement import ApprovalRequiredError

PRUNED_TABLES = {
    "ditaval_profiles",
    "subject_schemes",
    "visual_baselines",
    "visual_diffs",
    "collab_comments",
    "collab_locks",
    "txn_snapshots",
}


def _write_sample_repo(repo: Path) -> Path:
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "install-v2.dita").write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<topic id="install_v2">
  <title>Installing NimbusX 2.0</title>
  <prolog>
    <metadata>
      <prodinfo>
        <prodname>NimbusX</prodname>
        <vrmlist><vrm version="2.0"/></vrmlist>
      </prodinfo>
      <othermeta name="status" content="published"/>
    </metadata>
  </prolog>
  <body>
    <section id="prereqs">
      <title>Prerequisites</title>
      <p>Install Python 3.12 before running nimbusx-ctl.</p>
    </section>
  </body>
</topic>
""",
        encoding="utf-8",
    )
    (repo / "install-v3.dita").write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<topic id="install_v3">
  <title>Installing NimbusX 3.0</title>
  <prolog>
    <metadata>
      <prodinfo>
        <prodname>NimbusX</prodname>
        <vrmlist><vrm version="3.0"/></vrmlist>
      </prodinfo>
      <othermeta name="status" content="published"/>
    </metadata>
  </prolog>
  <body>
    <section id="setup">
      <title>Setup Steps</title>
      <p>Run nimbusxctl init to initialize NimbusX 3.0.</p>
    </section>
  </body>
</topic>
""",
        encoding="utf-8",
    )
    (repo / "guide.ditamap").write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<map id="guide_v3">
  <title>NimbusX Guide</title>
  <topicref href="install-v2.dita"/>
  <topicref href="install-v3.dita"/>
</map>
""",
        encoding="utf-8",
    )
    (repo / "notes.md").write_text(
        "# Release Notes\n\n## Highlights\n\nFaster indexing.\n\n## Fixes\n\nMinor bug fixes.\n",
        encoding="utf-8",
    )
    index_repo(repo)
    return repo


# ---------------------------------------------------------------------------
# 1. Parser helpers moved from ditaval
# ---------------------------------------------------------------------------


def test_parser_exports_secure_xml_helpers() -> None:
    assert localname is dp_localname
    assert make_secure_xml_parser is dp_make_secure_xml_parser

    xml = b'<ns:topic xmlns:ns="http://example.com/dita" id="t1"><ns:title>Hello</ns:title></ns:topic>'
    root = etree.fromstring(xml, parser=make_secure_xml_parser())
    assert localname(root) == "topic"

    # External entity must not resolve
    xxe = b"""<?xml version="1.0"?>
<!DOCTYPE foo [ <!ENTITY ext SYSTEM "file:///etc/passwd"> ]>
<topic id="xxe"><title>&ext;</title></topic>"""
    parsed = etree.fromstring(xxe, parser=make_secure_xml_parser())
    assert "root:" not in "".join(parsed.itertext())


# ---------------------------------------------------------------------------
# 2. GraphStore v4 schema & CRUD helpers
# ---------------------------------------------------------------------------


def test_graph_store_fresh_schema_has_v4_and_omits_pruned_tables(tmp_path: Path) -> None:
    db_file = tmp_path / "fresh.db"
    with GraphStore(db_file):
        pass

    conn = sqlite3.connect(str(db_file))
    try:
        tables = {
            str(r[0])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
    finally:
        conn.close()

    assert set(V4_TABLES) <= tables
    assert tables.isdisjoint(PRUNED_TABLES)


def test_graph_store_v4_crud_helpers(tmp_path: Path) -> None:
    with GraphStore(tmp_path / "v4.db") as store:
        pv_id = store.record_page_view("guides/install.dita", product="NimbusX", version="3.0")
        assert isinstance(pv_id, int) and pv_id >= 1

        fb = store.add_feedback(
            "guides/install.dita",
            helpful=False,
            node_key="guides/install.dita|NimbusX|3.0",
            version="3.0",
            comment="Missing Windows note",
            source="in-docs",
            ticket_id="DOC-42",
        )
        assert fb["helpful"] == 0
        assert fb["ticket_id"] == "DOC-42"
        assert len(store.list_feedback(helpful=False)) == 1
        assert len(store.list_feedback(helpful=True)) == 0

        log_ok = store.log_ask_ai(
            "How do I install?",
            product="NimbusX",
            version="3.0",
            answer="Run nimbusxctl init.",
            citations=[{"file_path": "install-v3.dita"}],
            confidence=0.92,
            is_content_gap=False,
        )
        assert log_ok["citations"] == [{"file_path": "install-v3.dita"}]
        store.log_ask_ai(
            "How do I configure SAML SSO?",
            product="NimbusX",
            version="3.0",
            answer="No relevant topics found",
            confidence=0.0,
            is_content_gap=True,
        )
        gaps = store.list_content_gaps()
        assert len(gaps) == 1
        assert "SAML SSO" in gaps[0]["query"]

        assert store.get_latest_readiness_score() is None
        saved_score = store.save_readiness_score(
            overall_score=84,
            retrievability_score=80,
            structure_score=90,
            llms_coverage_score=85,
            link_health_score=88,
            freshness_score=77,
            topics_total=20,
            topics_in_llms=17,
            broken_links=1,
            stale_topics=2,
            details={"note": "baseline"},
        )
        assert saved_score["overall_score"] == 84
        latest = store.get_latest_readiness_score()
        assert latest is not None
        assert latest["details"] == {"note": "baseline"}

        spec = store.save_openapi_spec(
            "nimbus-api",
            "Nimbus API",
            '{"openapi": "3.1.0"}',
            version="3.0.0",
            spec_format="json",
            generated_files=["api/overview.dita"],
        )
        assert spec["generated_files"] == ["api/overview.dita"]
        assert len(store.list_openapi_specs()) == 1
        fetched = store.get_openapi_spec("nimbus-api")
        assert fetched is not None and fetched["title"] == "Nimbus API"
        assert store.get_openapi_spec("missing") is None


def test_migrate_to_v4_preserves_legacy_tables_and_is_idempotent(tmp_path: Path) -> None:
    repo = tmp_path / "legacy_repo"
    repo.mkdir()
    db_file = repo / ".docgraph" / "docgraph.db"
    db_file.parent.mkdir(parents=True)

    conn = sqlite3.connect(str(db_file))
    try:
        conn.executescript(
            """
            CREATE TABLE topics (
                node_key TEXT PRIMARY KEY,
                id TEXT,
                title TEXT,
                file_path TEXT NOT NULL,
                product TEXT NOT NULL DEFAULT '',
                version TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE collab_comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                body TEXT NOT NULL
            );
            INSERT INTO topics (node_key, id, title, file_path) VALUES ('a.dita||', 'a', 'A', 'a.dita');
            INSERT INTO collab_comments (body) VALUES ('legacy comment');
            """
        )
        conn.commit()
    finally:
        conn.close()

    dry = migrate_to_v4(repo, db_path=db_file, dry_run=True)
    assert dry.dry_run is True
    assert set(dry.v4_tables_created) == set(V4_TABLES)
    assert dry.ok is True

    first = migrate_to_v4(repo, db_path=db_file, dry_run=False)
    assert first.ok is True
    assert first.data_preserved is True
    assert set(first.v4_tables_created) == set(V4_TABLES)

    # Verify legacy table was NOT dropped and rows preserved
    conn = sqlite3.connect(str(db_file))
    try:
        assert conn.execute("SELECT COUNT(*) FROM topics").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM collab_comments").fetchone()[0] == 1
    finally:
        conn.close()

    # Second run is a clean idempotent no-op
    second = migrate_to_v4(repo, db_path=db_file, dry_run=False)
    assert second.ok is True
    assert second.v4_tables_created == []
    assert set(second.v4_tables_existing) == set(V4_TABLES)


def test_migrate_v1_to_v2_still_works_without_i18n_package(tmp_path: Path) -> None:
    repo = tmp_path / "v1_repo"
    repo.mkdir()
    db_file = repo / ".docgraph" / "docgraph.db"
    db_file.parent.mkdir(parents=True)
    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute(
            "CREATE TABLE topics (node_key TEXT PRIMARY KEY, file_path TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO topics VALUES ('t.dita||', 't.dita')")
        conn.commit()
    finally:
        conn.close()

    res = migrate_v1_to_v2(repo, db_path=db_file)
    assert res.target_version == "v2"
    assert res.data_preserved is True
    assert res.ok is True


# ---------------------------------------------------------------------------
# 3. Dual MCP: Reader & Authoring modes
# ---------------------------------------------------------------------------


def test_dual_mcp_tool_definitions_and_reader_enforcement(tmp_path: Path) -> None:
    repo = _write_sample_repo(tmp_path / "mcp_v4")

    reader_names = {t["name"] for t in READER_TOOL_DEFINITIONS}
    authoring_names = {t["name"] for t in AUTHORING_TOOL_DEFINITIONS}
    assert reader_names == {"search_docs", "get_section"}
    assert {"propose_change", "preview_impact", "draft_topic", "validate"} <= authoring_names
    assert {
        "find_impacted_topics",
        "get_topic_graph",
        "get_replacement",
        "find_orphans",
        "suggest_placement",
        "apply_change",
    } <= authoring_names

    reader_server = DocGraphMCPServer(mode="reader")
    listed = reader_server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert listed is not None
    assert {t["name"] for t in listed["result"]["tools"]} == {"search_docs", "get_section"}

    for forbidden in ("apply_change", "propose_change", "draft_topic", "validate", "find_orphans"):
        resp = reader_server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": forbidden, "arguments": {"repo_path": str(repo)}},
            }
        )
        assert resp is not None
        assert resp["result"]["isError"] is True

    # Stdio reader mode check
    stdio_in = io.StringIO(
        json.dumps({"jsonrpc": "2.0", "id": 10, "method": "tools/list"}) + "\n"
    )
    stdio_out = io.StringIO()
    serve_stdio(stdin=stdio_in, stdout=stdio_out, mode="reader")
    stdio_resp = json.loads(stdio_out.getvalue().strip())
    assert {t["name"] for t in stdio_resp["result"]["tools"]} == {"search_docs", "get_section"}

    with pytest.raises(ValueError):
        DocGraphMCPServer(mode="invalid")


def test_reader_tools_search_and_get_section_with_traversal_guards(tmp_path: Path) -> None:
    repo = _write_sample_repo(tmp_path / "reader_repo")

    res = search_docs("NimbusX", repo_path=repo, version="3.0")
    assert res["total"] >= 1
    assert all(item["version"] == "3.0" for item in res["results"])

    sec = get_section("install-v2.dita", section="prereqs", repo_path=repo)
    assert sec["found"] is True
    assert "Python 3.12" in sec["content"]

    sec_title = get_section("install-v3.dita", section="Setup Steps", repo_path=repo)
    assert sec_title["found"] is True
    assert "nimbusxctl" in sec_title["content"]

    md_sec = get_section("notes.md", section="Highlights", repo_path=repo)
    assert md_sec["found"] is True
    assert "Faster indexing" in md_sec["content"]
    assert "Minor bug fixes" not in md_sec["content"]

    for bad_path in ("../outside.dita", "../../etc/passwd", "C:/Windows/win.ini", "a\x00b.dita"):
        with pytest.raises(ValueError):
            get_section(bad_path, repo_path=repo)

    # Ensure JSON-RPC surface returns isError=True on traversal
    srv = DocGraphMCPServer(mode="reader")
    rpc_resp = srv.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {
                "name": "get_section",
                "arguments": {"file_path": "../secret.txt", "repo_path": str(repo)},
            },
        }
    )
    assert rpc_resp is not None
    assert rpc_resp["result"]["isError"] is True


def test_authoring_tools_preview_propose_draft_validate(tmp_path: Path) -> None:
    repo = _write_sample_repo(tmp_path / "author_repo")
    change = {
        "change_id": "CHG-V4-DEP-2",
        "type": "deprecate",
        "product": "NimbusX",
        "version": "2.0",
        "replacement_version": "3.0",
        "replacement_topic": "install-v3.dita",
        "eol_date": "2026-12-31",
        "action_mode": "mode_b",
    }

    impact = preview_impact(change, repo_path=repo)
    assert isinstance(impact, dict)

    prop = propose_change(change, repo_path=repo)
    assert prop["approval_required"] is True
    assert prop["applied"] is False

    draft = draft_topic(
        "Configuring SSO",
        topic_type="task",
        shortdesc="Enable SAML SSO.",
        body="Step 1: Open settings.",
        product="NimbusX",
        version="3.0",
    )
    assert draft["written"] is False
    assert "<task" in draft["xml"]
    assert "Enable SAML SSO." in draft["xml"]

    with pytest.raises(ApprovalRequiredError):
        draft_topic(
            "SSO",
            repo_path=repo,
            output_path="sso.dita",
            write=True,
            approval=False,
        )

    with pytest.raises(ValueError):
        draft_topic(
            "SSO",
            repo_path=repo,
            output_path="../escape.dita",
            write=True,
            approval=True,
        )

    written = draft_topic(
        "SSO Guide",
        repo_path=repo,
        output_path="guides/sso.dita",
        write=True,
        approval=True,
    )
    assert written["written"] is True
    assert (repo / "guides" / "sso.dita").is_file()

    val = validate(repo_path=repo)
    assert isinstance(val, dict)
