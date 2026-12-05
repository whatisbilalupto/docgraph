"""Phase 9 MCP server, JSON-RPC stdio, CLI graph/parity, and full E2E pipeline tests."""

from __future__ import annotations

import hashlib
import inspect
import io
import json
from pathlib import Path
import subprocess
from typing import Any

from lxml import etree
import pytest
from typer.testing import CliRunner


EXPECTED_MCP_TOOLS = {
    "find_impacted_topics",
    "get_topic_graph",
    "get_replacement",
    "find_orphans",
    "suggest_placement",
    "apply_change",
}


def _run_git(repo_path: Path, *args: str) -> str:
    """Run a git command in repo_path and return stripped stdout."""
    proc = subprocess.run(
        ["git", *args],
        cwd=repo_path,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.stdout.strip()


def _init_git_repo(repo_path: Path) -> None:
    """Initialize a git repository on branch 'main' with local user config."""
    repo_path.mkdir(parents=True, exist_ok=True)
    _run_git(repo_path, "init")
    _run_git(repo_path, "branch", "-M", "main")
    _run_git(repo_path, "config", "user.email", "docgraph-test@example.com")
    _run_git(repo_path, "config", "user.name", "DocGraph Test")
    (repo_path / ".gitignore").write_text(".docgraph/\n", encoding="utf-8")


def _commit_all(repo_path: Path, message: str = "Initial corpus") -> str:
    """Stage all files, commit, and return the resulting HEAD SHA."""
    _run_git(repo_path, "add", "-A")
    _run_git(repo_path, "commit", "-m", message)
    return _run_git(repo_path, "rev-parse", "main")


def _snapshot_tree_hashes(repo_path: Path) -> dict[str, str]:
    """Capture SHA-256 hex digests for all non-git/non-db files in repo_path."""
    snapshot: dict[str, str] = {}
    for path in sorted(repo_path.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(repo_path).as_posix()
        if rel.startswith(".git/") or rel.startswith(".docgraph/"):
            continue
        snapshot[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snapshot


def _write_topic(
    path: Path,
    *,
    topic_id: str,
    title: str,
    body_xml: str,
    product: str = "NimbusX",
    version: str = "3.0",
    audience: str = "developer",
    status: str = "published",
) -> Path:
    """Write a well-formed DITA topic file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<topic id="{topic_id}">
  <title>{title}</title>
  <prolog>
    <metadata>
      <prodinfo>
        <prodname>{product}</prodname>
        <vrmlist><vrm version="{version}"/></vrmlist>
      </prodinfo>
      <audience type="{audience}"/>
      <othermeta name="status" content="{status}"/>
    </metadata>
  </prolog>
  <body>
    {body_xml}
  </body>
</topic>
""",
        encoding="utf-8",
    )
    return path


def _write_map(
    path: Path,
    *,
    map_id: str,
    title: str,
    topic_hrefs: list[str],
    product: str = "NimbusX",
    version: str = "3.0",
    audience: str = "developer",
) -> Path:
    """Write a well-formed DITA map file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    refs_xml = "\n  ".join(f'<topicref href="{href}"/>' for href in topic_hrefs)
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<map id="{map_id}" title="{title}">
  <title>{title}</title>
  <topicmeta>
    <prodinfo>
      <prodname>{product}</prodname>
      <vrmlist><vrm version="{version}"/></vrmlist>
    </prodinfo>
    <audience type="{audience}"/>
  </topicmeta>
  {refs_xml}
</map>
""",
        encoding="utf-8",
    )
    return path


def _write_deprecate_yaml(path: Path) -> Path:
    """Write a valid Mode B deprecation change YAML targeting NimbusX 2.0 -> install-v3.dita."""
    path.write_text(
        """change_id: CHG-NIMBUS-DEP-20
type: deprecate
product: NimbusX
version: "2.0"
replacement_version: "3.0"
replacement_topic: install-v3.dita
eol_date: "2026-12-31"
action_mode: mode_b
""",
        encoding="utf-8",
    )
    return path


def _setup_nimbusx_repo(
    repo: Path,
    *,
    include_orphan: bool = True,
    index: bool = True,
) -> tuple[Path, str]:
    """Create a realistic NimbusX git repo on 'main' and optionally index it."""
    _init_git_repo(repo)

    _write_topic(
        repo / "install-v2.dita",
        topic_id="install_v2",
        title="Installing NimbusX 2.0",
        product="NimbusX",
        version="2.0",
        body_xml="<p>Follow these legacy steps to install NimbusX 2.0 using <codeph>nimbusx-ctl init</codeph>.</p>",
    )
    _write_topic(
        repo / "install-v3.dita",
        topic_id="install_v3",
        title="Installing NimbusX 3.0",
        product="NimbusX",
        version="3.0",
        body_xml="<p>Follow these steps to install NimbusX 3.0 using <codeph>nimbusxctl init</codeph>.</p>",
    )
    _write_topic(
        repo / "quickstart.dita",
        topic_id="quickstart",
        title="NimbusX 3.0 Quickstart",
        product="NimbusX",
        version="3.0",
        body_xml='<p>First complete <xref href="install-v2.dita">Installing NimbusX 2.0</xref>.</p>',
    )
    if include_orphan:
        _write_topic(
            repo / "orphan.dita",
            topic_id="orphan_topic",
            title="NimbusX 3.0 Diagnostic Notes",
            product="NimbusX",
            version="3.0",
            body_xml="<p>Unreferenced diagnostic notes for NimbusX 3.0 operators.</p>",
        )

    _write_map(
        repo / "map_v2.ditamap",
        map_id="map_v2",
        title="NimbusX 2.0 Guide",
        product="NimbusX",
        version="2.0",
        topic_hrefs=["install-v2.dita"],
    )
    _write_map(
        repo / "map_v3.ditamap",
        map_id="map_v3",
        title="NimbusX 3.0 Guide",
        product="NimbusX",
        version="3.0",
        topic_hrefs=["install-v3.dita", "quickstart.dita"],
    )

    main_sha = _commit_all(repo, "Initial NimbusX v2/v3 DITA corpus")

    if index:
        from docgraph.indexer import index_repo

        index_repo(repo)

    return repo, main_sha


def _parse_xml(path: Path) -> etree._Element:
    """Parse an XML file using a hardened lxml parser."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    return etree.parse(str(path), parser).getroot()


def _localname(el: etree._Element) -> str:
    """Return local XML tag name without namespace prefix."""
    return etree.QName(el.tag).localname


def _extract_mcp_text_payload(response: dict[str, Any]) -> dict[str, Any]:
    """Decode JSON payload from an MCP tools/call response."""
    result = response["result"]
    assert isinstance(result, dict)
    content = result["content"]
    assert isinstance(content, list) and len(content) >= 1
    first = content[0]
    assert first["type"] == "text"
    return json.loads(first["text"])


def _invoke_serve_stdio(stdin_text: str, server: Any | None = None) -> str:
    """Invoke docgraph.mcp.serve_stdio compatibly with stream parameter names."""
    from docgraph.mcp import serve_stdio

    in_stream = io.StringIO(stdin_text)
    out_stream = io.StringIO()
    sig = inspect.signature(serve_stdio)
    params = sig.parameters
    kwargs: dict[str, Any] = {}

    if "stdin" in params:
        kwargs["stdin"] = in_stream
    elif "input_stream" in params:
        kwargs["input_stream"] = in_stream

    if "stdout" in params:
        kwargs["stdout"] = out_stream
    elif "output_stream" in params:
        kwargs["output_stream"] = out_stream

    if server is not None and "server" in params:
        kwargs["server"] = server

    if kwargs:
        serve_stdio(**kwargs)
    else:
        serve_stdio(in_stream, out_stream)

    return out_stream.getvalue()


# ---------------------------------------------------------------------------
# 0. Exports contract
# ---------------------------------------------------------------------------


def test_mcp_package_exports() -> None:
    """docgraph.mcp must export all Phase 9 server, tool, and stdio symbols."""
    import docgraph.mcp as mcp

    expected_exports = (
        "DocGraphMCPServer",
        "TOOL_DEFINITIONS",
        "call_tool",
        "find_impacted_topics",
        "get_topic_graph",
        "get_replacement",
        "find_orphans",
        "suggest_placement",
        "apply_change",
        "serve_stdio",
    )
    for symbol in expected_exports:
        assert hasattr(mcp, symbol), f"docgraph.mcp missing expected export: {symbol}"


# ---------------------------------------------------------------------------
# 1. MCP Server protocol & tool registry
# ---------------------------------------------------------------------------


def test_mcp_tool_definitions_contain_all_six_tools() -> None:
    """TOOL_DEFINITIONS must register all 6 required tools with valid MCP schemas."""
    from docgraph.mcp import TOOL_DEFINITIONS

    if isinstance(TOOL_DEFINITIONS, dict):
        tools = list(TOOL_DEFINITIONS.values())
    else:
        tools = list(TOOL_DEFINITIONS)

    tool_names = {tool["name"] for tool in tools}
    assert tool_names == EXPECTED_MCP_TOOLS

    for tool in tools:
        assert isinstance(tool.get("description"), str) and tool["description"].strip()
        schema = tool.get("inputSchema")
        assert isinstance(schema, dict)
        assert schema.get("type") == "object"
        assert isinstance(schema.get("properties"), dict)

    by_name = {tool["name"]: tool for tool in tools}
    apply_props = by_name["apply_change"]["inputSchema"]["properties"]
    assert "approval" in apply_props


def test_mcp_server_handle_request_protocol_and_tools_call(tmp_path: Path) -> None:
    """DocGraphMCPServer.handle_request handles initialize, tools/list, tools/call, and unknown methods."""
    from docgraph.mcp import DocGraphMCPServer, call_tool

    repo, _ = _setup_nimbusx_repo(tmp_path / "mcp_repo")
    server = DocGraphMCPServer()

    # 1. initialize
    init_resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "1.0"},
            },
        }
    )
    assert init_resp is not None
    assert init_resp["jsonrpc"] == "2.0"
    assert init_resp["id"] == 1
    assert "result" in init_resp
    assert "protocolVersion" in init_resp["result"]
    assert "capabilities" in init_resp["result"]
    assert "serverInfo" in init_resp["result"]

    # 2. tools/list
    list_resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/list",
            "params": {},
        }
    )
    assert list_resp is not None
    assert list_resp["jsonrpc"] == "2.0"
    assert list_resp["id"] == 2
    listed_tools = list_resp["result"]["tools"]
    assert {t["name"] for t in listed_tools} == EXPECTED_MCP_TOOLS

    # 3. tools/call
    call_resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "find_orphans",
                "arguments": {"repo_path": str(repo)},
            },
        }
    )
    assert call_resp is not None
    assert call_resp["jsonrpc"] == "2.0"
    assert call_resp["id"] == 3
    assert call_resp["result"].get("isError", False) is False
    payload = _extract_mcp_text_payload(call_resp)
    assert payload["total"] == 1
    assert [item["file_path"] for item in payload["orphans"]] == ["orphan.dita"]

    # Direct call_tool helper returns matching result
    direct_res = call_tool("find_orphans", {"repo_path": str(repo)})
    if isinstance(direct_res, dict) and "content" in direct_res:
        direct_payload = json.loads(direct_res["content"][0]["text"])
    else:
        direct_payload = direct_res
    assert direct_payload["total"] == 1
    assert [item["file_path"] for item in direct_payload["orphans"]] == ["orphan.dita"]

    # 4. Unknown method returns JSON-RPC error
    err_resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "nonexistent/method",
            "params": {},
        }
    )
    assert err_resp is not None
    assert err_resp["jsonrpc"] == "2.0"
    assert err_resp["id"] == 4
    assert "error" in err_resp


def test_mcp_serve_stdio_with_stringio_no_hanging(tmp_path: Path) -> None:
    """serve_stdio processes NDJSON requests from io.StringIO and exits cleanly on EOF."""
    from docgraph.mcp import DocGraphMCPServer

    repo, _ = _setup_nimbusx_repo(tmp_path / "stdio_repo")
    requests = [
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {}},
        },
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/list",
            "params": {},
        },
        {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {
                "name": "find_orphans",
                "arguments": {"repo_path": str(repo)},
            },
        },
    ]
    stdin_payload = "\n".join(json.dumps(req) for req in requests) + "\n"
    raw_output = _invoke_serve_stdio(stdin_payload, server=DocGraphMCPServer())

    lines = [line for line in raw_output.splitlines() if line.strip()]
    assert len(lines) == 3

    responses = [json.loads(line) for line in lines]
    assert [r["id"] for r in responses] == [10, 11, 12]
    assert {t["name"] for t in responses[1]["result"]["tools"]} == EXPECTED_MCP_TOOLS

    orphans_payload = _extract_mcp_text_payload(responses[2])
    assert orphans_payload["total"] == 1
    assert [item["file_path"] for item in orphans_payload["orphans"]] == ["orphan.dita"]


# ---------------------------------------------------------------------------
# 2. MCP returns same as CLI
# ---------------------------------------------------------------------------


def test_mcp_tools_parity_with_cli_json(tmp_path: Path) -> None:
    """MCP tools return exact parity with CLI --json outputs on a NimbusX git repo."""
    from docgraph.cli.main import app
    from docgraph.editor import apply_change as editor_apply_change
    from docgraph.graph import EdgeType, GraphStore
    from docgraph.impact import analyze_impact
    from docgraph.indexer import index_repo
    from docgraph.intent import parse_change_yaml
    from docgraph.mcp import (
        find_impacted_topics,
        find_orphans,
        get_replacement,
        get_topic_graph,
        suggest_placement,
    )

    repo, _ = _setup_nimbusx_repo(tmp_path / "parity_repo")
    change_yaml = _write_deprecate_yaml(tmp_path / "deprecate.yaml")
    runner = CliRunner()

    # 1. find_impacted_topics vs `docgraph impact --json`
    cli_impact_res = runner.invoke(
        app,
        ["impact", "--change", str(change_yaml), "--repo", str(repo), "--json"],
    )
    assert cli_impact_res.exit_code == 0, cli_impact_res.output
    cli_impact = json.loads(cli_impact_res.stdout)
    mcp_impact = find_impacted_topics(change=str(change_yaml), repo_path=str(repo))

    assert mcp_impact["change_id"] == cli_impact["change_id"]
    assert mcp_impact["total_impacted"] == cli_impact["total_impacted"]
    assert mcp_impact["summary"] == cli_impact["summary"]
    assert [
        (t["file_path"], t["classification"]) for t in mcp_impact["impacted_topics"]
    ] == [
        (t["file_path"], t["classification"]) for t in cli_impact["impacted_topics"]
    ]

    # 2. find_orphans vs `docgraph orphans --json`
    cli_orphans_res = runner.invoke(
        app,
        ["orphans", "--repo", str(repo), "--json"],
    )
    assert cli_orphans_res.exit_code == 0, cli_orphans_res.output
    cli_orphans = json.loads(cli_orphans_res.stdout)
    mcp_orphans = find_orphans(repo_path=str(repo))

    assert mcp_orphans["total"] == cli_orphans["total"] == 1
    assert [item["file_path"] for item in mcp_orphans["orphans"]] == [
        item["file_path"] for item in cli_orphans["orphans"]
    ] == ["orphan.dita"]

    # 3. suggest_placement vs `docgraph placement --json`
    cli_place_res = runner.invoke(
        app,
        [
            "placement",
            "--new-topic",
            str(repo / "orphan.dita"),
            "--repo",
            str(repo),
            "--json",
        ],
    )
    assert cli_place_res.exit_code == 0, cli_place_res.output
    cli_place = json.loads(cli_place_res.stdout)
    mcp_place = suggest_placement(
        new_topic_path=str(repo / "orphan.dita"),
        repo_path=str(repo),
    )

    assert mcp_place["status"] == cli_place["status"]
    assert [s["map_file_path"] for s in mcp_place["suggestions"]] == [
        s["map_file_path"] for s in cli_place["suggestions"]
    ]
    assert "map_v3.ditamap" in [s["map_file_path"] for s in mcp_place["suggestions"]]

    # 4. get_topic_graph vs `docgraph graph --json`
    cli_graph_res = runner.invoke(
        app,
        ["graph", "--topic", "quickstart.dita", "--repo", str(repo), "--json"],
    )
    assert cli_graph_res.exit_code == 0, cli_graph_res.output
    cli_graph = json.loads(cli_graph_res.stdout)
    mcp_graph = get_topic_graph(topic_id="quickstart.dita", repo_path=str(repo))

    assert mcp_graph["visited_keys"] == cli_graph["visited_keys"]
    assert mcp_graph["edges"] == cli_graph["edges"]
    assert any("install-v2.dita" in k for k in mcp_graph["visited_keys"])

    # 5a. get_replacement finds install-v3.dita via active counterpart before deprecation
    rep_before = get_replacement(topic="install-v2.dita", repo_path=str(repo))
    assert "install-v3.dita" in json.dumps(rep_before)
    assert rep_before.get("found", True) is True

    # 5b. get_replacement finds install-v3.dita via `replaced-by` after Mode B deprecation
    intent = parse_change_yaml(change_yaml)
    with GraphStore(repo / ".docgraph" / "docgraph.db") as store:
        report = analyze_impact(store, intent, repo_path=repo)
    editor_apply_change(repo_path=repo, intent=intent, report=report, dry_run=False, create_pr=False)
    index_repo(repo)

    rep_after_meta = get_replacement(topic="install-v2.dita", repo_path=str(repo))
    assert "install-v3.dita" in json.dumps(rep_after_meta)
    assert rep_after_meta.get("found", True) is True

    # 5c. get_replacement finds install-v3.dita via explicit REPLACED_BY edge in GraphStore
    with GraphStore(repo / ".docgraph" / "docgraph.db") as store:
        v2_nodes = store.get_topics(file_path="install-v2.dita")
        v3_nodes = store.get_topics(file_path="install-v3.dita")
        assert v2_nodes and v3_nodes
        store.add_edge(
            source=v2_nodes[0]["node_key"],
            target=v3_nodes[0]["node_key"],
            edge_type=EdgeType.REPLACED_BY,
            source_file="install-v2.dita",
        )
    rep_via_edge = get_replacement(topic="install-v2.dita", repo_path=str(repo))
    assert "install-v3.dita" in json.dumps(rep_via_edge)
    assert rep_via_edge.get("found", True) is True


# ---------------------------------------------------------------------------
# 3. `apply_change` MCP tool requires `approval=True`
# ---------------------------------------------------------------------------


def test_mcp_apply_change_requires_approval_direct_and_server(tmp_path: Path) -> None:
    """apply_change rejects approval=False/omitted without modifying files or git state."""
    import docgraph.mcp as mcp
    from docgraph.mcp import DocGraphMCPServer
    from docgraph.placement import ApprovalRequiredError as PlacementApprovalRequiredError

    ApprovalErr = getattr(mcp, "ApprovalRequiredError", PlacementApprovalRequiredError)

    repo, initial_sha = _setup_nimbusx_repo(tmp_path / "approval_gate_repo")
    change_yaml = _write_deprecate_yaml(tmp_path / "deprecate.yaml")
    before_snapshot = _snapshot_tree_hashes(repo)

    # 1. Direct Python call with approval=False (and default)
    with pytest.raises(ApprovalErr) as exc_info:
        mcp.apply_change(change=str(change_yaml), repo_path=str(repo), approval=False)
    assert "approval" in str(exc_info.value).lower()
    assert _snapshot_tree_hashes(repo) == before_snapshot
    assert _run_git(repo, "rev-parse", "HEAD") == initial_sha
    assert _run_git(repo, "symbolic-ref", "--short", "HEAD") == "main"
    assert _run_git(repo, "status", "--porcelain") == ""

    with pytest.raises(ApprovalErr):
        mcp.apply_change(change=str(change_yaml), repo_path=str(repo))
    assert _snapshot_tree_hashes(repo) == before_snapshot

    # 2. MCP tools/call without approval or with approval=False returns isError=True
    server = DocGraphMCPServer()
    for extra_args in ({}, {"approval": False}):
        resp = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {
                    "name": "apply_change",
                    "arguments": {
                        "change": str(change_yaml),
                        "repo_path": str(repo),
                        **extra_args,
                    },
                },
            }
        )
        assert resp is not None
        assert resp["result"]["isError"] is True
        err_text = resp["result"]["content"][0]["text"].lower()
        assert "approval" in err_text
        assert _snapshot_tree_hashes(repo) == before_snapshot
        assert _run_git(repo, "rev-parse", "HEAD") == initial_sha
        assert _run_git(repo, "symbolic-ref", "--short", "HEAD") == "main"
        assert _run_git(repo, "status", "--porcelain") == ""


def test_mcp_apply_change_rejects_string_approval_and_unapproved_dry_run(tmp_path: Path) -> None:
    """apply_change rejects non-boolean truthy approval='false' and dry_run=True without approval=True."""
    import docgraph.mcp as mcp
    from docgraph.mcp import DocGraphMCPServer
    from docgraph.placement import ApprovalRequiredError as PlacementApprovalRequiredError

    ApprovalErr = getattr(mcp, "ApprovalRequiredError", PlacementApprovalRequiredError)

    repo, initial_sha = _setup_nimbusx_repo(tmp_path / "approval_regression_repo")
    change_yaml = _write_deprecate_yaml(tmp_path / "deprecate.yaml")
    before_snapshot = _snapshot_tree_hashes(repo)

    # 1. Direct Python calls with approval="false" and with dry_run=True without approval=True
    for call_kwargs in (
        {"approval": "false"},
        {"dry_run": True},
        {"approval": False, "dry_run": True},
        {"approval": "false", "dry_run": True},
    ):
        with pytest.raises(ApprovalErr) as exc_info:
            mcp.apply_change(
                change=str(change_yaml),
                repo_path=str(repo),
                **call_kwargs,  # type: ignore[arg-type]
            )
        assert "approval" in str(exc_info.value).lower()
        assert _snapshot_tree_hashes(repo) == before_snapshot
        assert _run_git(repo, "rev-parse", "HEAD") == initial_sha
        assert _run_git(repo, "symbolic-ref", "--short", "HEAD") == "main"
        assert _run_git(repo, "status", "--porcelain") == ""

    # 2. MCP tools/call with approval="false" and with dry_run=True without approval=True
    server = DocGraphMCPServer()
    for extra_args in (
        {"approval": "false"},
        {"dry_run": True},
        {"approval": False, "dry_run": True},
        {"approval": "false", "dry_run": True},
    ):
        resp = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 101,
                "method": "tools/call",
                "params": {
                    "name": "apply_change",
                    "arguments": {
                        "change": str(change_yaml),
                        "repo_path": str(repo),
                        **extra_args,
                    },
                },
            }
        )
        assert resp is not None
        assert resp["result"]["isError"] is True
        err_text = resp["result"]["content"][0]["text"].lower()
        assert "approval" in err_text
        assert _snapshot_tree_hashes(repo) == before_snapshot
        assert _run_git(repo, "rev-parse", "HEAD") == initial_sha
        assert _run_git(repo, "symbolic-ref", "--short", "HEAD") == "main"
        assert _run_git(repo, "status", "--porcelain") == ""


def test_mcp_query_unindexed_repo_does_not_fallback_to_cwd_db(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Querying an unindexed repo_path fails with <repo>/.docgraph/docgraph.db not found even if CWD has a db."""
    from docgraph.mcp import (
        DocGraphMCPServer,
        find_impacted_topics,
        find_orphans,
        get_replacement,
        get_topic_graph,
        suggest_placement,
    )

    cwd_repo, _ = _setup_nimbusx_repo(tmp_path / "cwd_indexed_repo", index=True)
    unindexed_repo, _ = _setup_nimbusx_repo(tmp_path / "unindexed_repo", index=False)
    change_yaml = _write_deprecate_yaml(tmp_path / "deprecate.yaml")

    assert (cwd_repo / ".docgraph" / "docgraph.db").is_file()
    expected_db = unindexed_repo.resolve() / ".docgraph" / "docgraph.db"
    assert not expected_db.exists()

    monkeypatch.chdir(cwd_repo)

    # 1. Direct MCP tool functions must raise FileNotFoundError referencing <repo>/.docgraph/docgraph.db
    direct_calls = (
        lambda: find_orphans(repo_path=str(unindexed_repo)),
        lambda: get_topic_graph(topic_id="quickstart.dita", repo_path=str(unindexed_repo)),
        lambda: get_replacement(topic="install-v2.dita", repo_path=str(unindexed_repo)),
        lambda: find_impacted_topics(change=str(change_yaml), repo_path=str(unindexed_repo)),
        lambda: suggest_placement(
            new_topic_path=str(unindexed_repo / "orphan.dita"),
            repo_path=str(unindexed_repo),
        ),
    )
    for fn in direct_calls:
        with pytest.raises(FileNotFoundError) as exc_info:
            fn()
        err_msg = str(exc_info.value)
        assert str(expected_db) in err_msg
        assert "not found" in err_msg.lower()

    # 2. MCP server tools/call must return isError=True naming <repo>/.docgraph/docgraph.db
    server = DocGraphMCPServer()
    resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 102,
            "method": "tools/call",
            "params": {
                "name": "find_orphans",
                "arguments": {"repo_path": str(unindexed_repo)},
            },
        }
    )
    assert resp is not None
    assert resp["result"]["isError"] is True
    payload = _extract_mcp_text_payload(resp)
    assert payload["error_type"] == "FileNotFoundError"
    assert str(expected_db) in payload["error"]
    assert "not found" in payload["error"].lower()


def test_mcp_apply_change_with_approval_matches_cli_structure(tmp_path: Path) -> None:
    """MCP apply_change with approval=True applies changes and matches `docgraph apply --json` structure."""
    from docgraph.cli.main import app
    from docgraph.mcp import DocGraphMCPServer

    mcp_repo, _ = _setup_nimbusx_repo(tmp_path / "mcp_apply_repo", include_orphan=False)
    cli_repo, _ = _setup_nimbusx_repo(tmp_path / "cli_apply_repo", include_orphan=False)
    change_yaml = _write_deprecate_yaml(tmp_path / "deprecate.yaml")

    server = DocGraphMCPServer()
    mcp_resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 200,
            "method": "tools/call",
            "params": {
                "name": "apply_change",
                "arguments": {
                    "change": str(change_yaml),
                    "repo_path": str(mcp_repo),
                    "approval": True,
                },
            },
        }
    )
    assert mcp_resp is not None
    assert mcp_resp["result"].get("isError", False) is False
    mcp_apply = _extract_mcp_text_payload(mcp_resp)

    runner = CliRunner()
    cli_res = runner.invoke(
        app,
        ["apply", "--change", str(change_yaml), "--repo", str(cli_repo), "--json"],
    )
    assert cli_res.exit_code == 0, cli_res.output
    cli_apply = json.loads(cli_res.stdout)

    assert set(mcp_apply.keys()) == set(cli_apply.keys())
    assert mcp_apply["change_id"] == cli_apply["change_id"]
    assert mcp_apply["change_type"] == cli_apply["change_type"]
    assert mcp_apply["dry_run"] is False
    assert mcp_apply["deprecated_files"] == cli_apply["deprecated_files"] == ["install-v2.dita"]
    assert mcp_apply["cleaned_maps"] == cli_apply["cleaned_maps"] == ["map_v2.ditamap"]
    assert mcp_apply["archive_map"] == cli_apply["archive_map"] == "archive-2.0.ditamap"
    assert mcp_apply["counts"] == cli_apply["counts"]
    assert len(mcp_apply["fixed_xrefs"]) == len(cli_apply["fixed_xrefs"]) == 1
    assert len(mcp_apply["prs"]) == len(cli_apply["prs"]) == 1


# ---------------------------------------------------------------------------
# 4. Full E2E pipeline: `index -> impact -> apply -> validate`
# ---------------------------------------------------------------------------


def test_full_e2e_cli_pipeline_index_impact_apply_validate(tmp_path: Path) -> None:
    """Full CLI E2E: index -> impact -> apply (Mode B) -> validate exits 0 with valid=True."""
    from docgraph.cli.main import app

    repo, initial_main_sha = _setup_nimbusx_repo(
        tmp_path / "e2e_repo",
        include_orphan=False,
        index=False,
    )
    change_yaml = _write_deprecate_yaml(tmp_path / "change.yaml")
    runner = CliRunner()

    # Step 1: index
    idx_res = runner.invoke(app, ["index", "--repo", str(repo), "--json"])
    assert idx_res.exit_code == 0, idx_res.output
    idx_json = json.loads(idx_res.stdout)
    assert idx_json["topics_count"] == 3
    assert idx_json["maps_count"] == 2

    # Step 2: impact
    imp_res = runner.invoke(
        app,
        ["impact", "--change", str(change_yaml), "--repo", str(repo), "--json"],
    )
    assert imp_res.exit_code == 0, imp_res.output
    imp_json = json.loads(imp_res.stdout)
    assert imp_json["change_id"] == "CHG-NIMBUS-DEP-20"
    assert imp_json["total_impacted"] == 2

    # Step 3: apply (Mode B deprecation)
    app_res = runner.invoke(
        app,
        ["apply", "--change", str(change_yaml), "--repo", str(repo), "--json"],
    )
    assert app_res.exit_code == 0, app_res.output
    app_json = json.loads(app_res.stdout)
    assert app_json["deprecated_files"] == ["install-v2.dita"]
    assert app_json["cleaned_maps"] == ["map_v2.ditamap"]
    assert app_json["archive_map"] == "archive-2.0.ditamap"
    assert len(app_json["fixed_xrefs"]) == 1
    assert app_json["fixed_xrefs"][0]["source_file"] == "quickstart.dita"
    assert app_json["fixed_xrefs"][0]["new_href"] == "install-v3.dita"

    # PR branch created off main without moving main
    current_branch = _run_git(repo, "symbolic-ref", "--short", "HEAD")
    assert current_branch.startswith("docgraph/")
    assert _run_git(repo, "rev-parse", "main") == initial_main_sha

    # Verify XML transformations on disk
    assert (repo / "archive-2.0.ditamap").is_file()
    archive_hrefs = [
        el.attrib.get("href", "")
        for el in _parse_xml(repo / "archive-2.0.ditamap").iter()
        if isinstance(el.tag, str) and _localname(el) == "topicref"
    ]
    assert "install-v2.dita" in archive_hrefs

    map_v2_hrefs = [
        el.attrib.get("href", "")
        for el in _parse_xml(repo / "map_v2.ditamap").iter()
        if isinstance(el.tag, str) and _localname(el) == "topicref"
    ]
    assert "install-v2.dita" not in map_v2_hrefs

    quickstart_xrefs = [
        el.attrib.get("href", "")
        for el in _parse_xml(repo / "quickstart.dita").iter()
        if isinstance(el.tag, str) and _localname(el) == "xref"
    ]
    assert quickstart_xrefs == ["install-v3.dita"]

    # Step 4: validate on the resulting working tree MUST exit 0 (valid == True)
    val_json_res = runner.invoke(app, ["validate", "--repo", str(repo), "--json"])
    assert val_json_res.exit_code == 0, val_json_res.output
    val_json = json.loads(val_json_res.stdout)
    assert val_json["valid"] is True
    assert val_json["summary"]["errors"] == 0

    val_res = runner.invoke(app, ["validate", "--repo", str(repo)])
    assert val_res.exit_code == 0, val_res.output
