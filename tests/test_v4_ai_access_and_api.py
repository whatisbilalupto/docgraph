"""Tests for DocGraph v4 AI Access, Readiness, Cited RAG, OpenAPI, Playground SSRF, API, and CLI."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from unittest.mock import patch

from fastapi.testclient import TestClient
from lxml import etree
import pytest
from typer.testing import CliRunner

from docgraph.ai_access import (
    SSRFBlockedError,
    compute_agent_readiness,
    execute_playground_request,
    generate_docs_from_openapi,
    generate_llms_full_txt,
    generate_llms_txt,
    get_latest_readiness,
    parse_openapi_spec,
)
from docgraph.api.main import create_app
from docgraph.cli.main import app as cli_app
from docgraph.indexer.indexer import index_repo
from docgraph.placement.models import ApprovalRequiredError
from docgraph.rag import ask_with_logging, build_index, list_ask_gaps


def _write_rich_repo(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    db = repo / ".docgraph" / "docgraph.db"
    repo.mkdir(parents=True, exist_ok=True)

    (repo / "install.dita").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<topic id="install" status="active">\n'
        "  <title>Install NimbusX</title>\n"
        "  <shortdesc>Install NimbusX clusters using Helm charts.</shortdesc>\n"
        "  <prolog><metadata>"
        "<prodinfo><prodname>nimbusx</prodname>"
        '<vrmlist><vrm version="3.0"/></vrmlist></prodinfo>'
        '<critdates><revised modified="2026-12-01"/></critdates>'
        "</metadata></prolog>\n"
        "  <body>\n"
        '    <section id="steps"><title>Quick Install</title>\n'
        "      <p>Run the following Helm command to deploy.</p>\n"
        '      <codeblock outputclass="language-bash">helm install nimbusx oci://example/nimbusx</codeblock>\n'
        '      <p>Next review <xref href="auth.dita">Authentication</xref>.</p>\n'
        "    </section>\n"
        "  </body>\n"
        "</topic>\n",
        encoding="utf-8",
    )

    (repo / "auth.dita").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<topic id="auth" status="active">\n'
        "  <title>Authentication</title>\n"
        "  <shortdesc>Configure API tokens and OAuth2 scopes.</shortdesc>\n"
        "  <prolog><metadata>"
        "<prodinfo><prodname>nimbusx</prodname>"
        '<vrmlist><vrm version="3.0"/></vrmlist></prodinfo>'
        '<critdates><revised modified="2024-01-10"/></critdates>'
        "</metadata></prolog>\n"
        "  <body>\n"
        "    <p>Pass Bearer tokens in the Authorization header.</p>\n"
        '    <p>Broken link check: <xref href="missing-page.dita">Missing</xref></p>\n'
        "  </body>\n"
        "</topic>\n",
        encoding="utf-8",
    )

    (repo / "deprecated-v1.dita").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<topic id="dep-v1" status="deprecated">\n'
        "  <title>Legacy v1 Install</title>\n"
        "  <prolog><metadata>"
        "<prodinfo><prodname>nimbusx</prodname>"
        '<vrmlist><vrm version="1.0"/></vrmlist></prodinfo>'
        "</metadata></prolog>\n"
        "  <body><p>Deprecated legacy instructions.</p></body>\n"
        "</topic>\n",
        encoding="utf-8",
    )

    (repo / "guide.ditamap").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<map id="nimbusx-guide">\n'
        "  <title>NimbusX 3.0 Guide</title>\n"
        '  <topicref href="install.dita"/>\n'
        '  <topicref href="auth.dita"/>\n'
        "</map>\n",
        encoding="utf-8",
    )

    index_repo(repo, db_path=db)
    build_index(repo, db)
    return repo, db


_OPENAPI_YAML = """
openapi: 3.0.3
info:
  title: NimbusX API
  version: 2.1.0
  description: Manage NimbusX clusters and tokens.
servers:
  - url: https://api.nimbusx.example/v2
paths:
  /clusters:
    get:
      operationId: listClusters
      summary: List clusters
      tags: [Clusters]
      parameters:
        - name: region
          in: query
          required: false
          description: Filter by cloud region.
          schema:
            type: string
      responses:
        "200":
          description: OK
          content:
            application/json:
              schema:
                type: array
    post:
      operationId: createCluster
      summary: Create a cluster
      tags: [Clusters]
      requestBody:
        required: true
        description: Cluster creation payload.
        content:
          application/json:
            schema:
              type: object
              properties:
                name:
                  type: string
      responses:
        "201":
          description: Created
"""


_SWAGGER_JSON = json.dumps(
    {
        "swagger": "2.0",
        "info": {"title": "Legacy Pet API", "version": "1.0.0"},
        "host": "pets.example.com",
        "basePath": "/api",
        "schemes": ["https"],
        "paths": {
            "/pets": {
                "get": {
                    "operationId": "getPets",
                    "summary": "Get all pets",
                    "responses": {"200": {"description": "List of pets"}},
                }
            }
        },
    }
)


def test_llms_txt_and_full_txt_generation(tmp_path: Path) -> None:
    repo, db = _write_rich_repo(tmp_path)

    with patch("docgraph.ai_access.llms_txt.shutil.which", return_value=None):
        llms = generate_llms_txt(repo, db)

    assert llms.startswith("# nimbusx\n")
    assert "## NimbusX 3.0 Guide" in llms
    assert "- [Install NimbusX](install.dita):" in llms
    assert "Helm charts" in llms
    assert "- [Authentication](auth.dita):" in llms
    assert "deprecated-v1.dita" not in llms

    # Version filtering
    v1_llms = generate_llms_txt(repo, db, version="1.0")
    assert "install.dita" not in v1_llms

    # llms-full.txt contains full markdown projection
    full = generate_llms_full_txt(repo, db)
    assert "# Install NimbusX" in full
    assert "```bash" in full
    assert "helm install nimbusx" in full
    assert "Source: `auth.dita`" in full
    assert "deprecated-v1.dita" not in full


def test_llms_txt_rust_binary_dispatch_and_fallback(tmp_path: Path) -> None:
    repo, db = _write_rich_repo(tmp_path)

    fake_proc = type("Proc", (), {"returncode": 0, "stdout": "# RustGenerated\n\n> Fast.\n"})()
    with (
        patch("docgraph.ai_access.llms_txt.shutil.which", return_value="/usr/local/bin/docgraph-mcp-rs"),
        patch("docgraph.ai_access.llms_txt.subprocess.run", return_value=fake_proc),
    ):
        assert generate_llms_txt(repo, db).startswith("# RustGenerated")

    # Failure falls back to pure Python seamlessly
    bad_proc = type("Proc", (), {"returncode": 1, "stdout": ""})()
    with (
        patch("docgraph.ai_access.llms_txt.shutil.which", return_value="/usr/local/bin/docgraph-mcp-rs"),
        patch("docgraph.ai_access.llms_txt.subprocess.run", return_value=bad_proc),
    ):
        assert "- [Install NimbusX](install.dita):" in generate_llms_txt(repo, db)


def test_agent_readiness_scoring_and_persistence(tmp_path: Path) -> None:
    repo, db = _write_rich_repo(tmp_path)

    report = compute_agent_readiness(repo, db, persist=True)
    assert 0 <= report["overall_score"] <= 100
    bd = report["breakdown"]
    assert set(bd.keys()) == {
        "retrievability_score",
        "structure_score",
        "llms_coverage_score",
        "link_health_score",
        "freshness_score",
    }
    assert report["topics_total"] == 2
    assert report["topics_in_llms"] == 2
    assert bd["retrievability_score"] == 100
    assert bd["llms_coverage_score"] == 100
    assert report["broken_links"] >= 1
    assert report["stale_topics"] >= 1
    assert bd["link_health_score"] < 100
    assert bd["freshness_score"] < 100
    assert len(report["issues"]) >= 2

    latest = get_latest_readiness(db)
    assert latest is not None
    assert latest["overall_score"] == report["overall_score"]
    assert latest["topics_total"] == 2


def test_ask_with_logging_and_gap_tracking(tmp_path: Path) -> None:
    repo, db = _write_rich_repo(tmp_path)

    good = ask_with_logging("Helm charts NimbusX install", db)
    assert good["confidence"] >= 0.45
    assert good["is_content_gap"] is False
    assert good["mode"] == "extractive"
    assert len(good["citations"]) >= 1
    assert good["citations"][0]["file_path"] == "install.dita"

    gap = ask_with_logging("quantumblockchain nonexistent topic", db)
    assert gap["confidence"] < 0.45
    assert gap["is_content_gap"] is True
    assert gap["citations"] == []

    gaps = list_ask_gaps(db)
    assert len(gaps) == 1
    assert gaps[0]["query"] == "quantumblockchain nonexistent topic"

    conn = sqlite3.connect(str(db))
    rows = conn.execute("SELECT query, is_content_gap FROM ask_ai_logs ORDER BY id ASC").fetchall()
    conn.close()
    assert len(rows) == 2
    assert rows[0][1] == 0
    assert rows[1][1] == 1


def test_openapi_parser_and_generation_gates(tmp_path: Path) -> None:
    repo, _ = _write_rich_repo(tmp_path)

    spec3 = parse_openapi_spec(_OPENAPI_YAML)
    assert spec3["title"] == "NimbusX API"
    assert spec3["version"] == "2.1.0"
    assert spec3["servers"] == ["https://api.nimbusx.example/v2"]
    assert len(spec3["operations"]) == 2
    assert spec3["operations"][0]["method"] == "GET"
    assert spec3["operations"][1]["request_body"] is not None

    spec2 = parse_openapi_spec(_SWAGGER_JSON, spec_format="json")
    assert spec2["title"] == "Legacy Pet API"
    assert spec2["servers"] == ["https://pets.example.com/api"]
    assert len(spec2["operations"]) == 1

    # Strict approval gate (False and non-boolean truthy strings)
    with pytest.raises(ApprovalRequiredError):
        generate_docs_from_openapi(spec3, "api-docs", repo_path=repo, approval=False)
    with pytest.raises(ApprovalRequiredError):
        generate_docs_from_openapi(spec3, "api-docs", repo_path=repo, approval="true")  # type: ignore[arg-type]

    # Strict path traversal guard
    with pytest.raises(ValueError, match="traversal|escapes"):
        generate_docs_from_openapi(spec3, "../outside", repo_path=repo, approval=True)

    # Valid DITA generation
    res_dita = generate_docs_from_openapi(spec3, "api-docs", repo_path=repo, fmt="dita", approval=True)
    assert len(res_dita["generated_files"]) == 3  # 2 operations + api-reference.ditamap
    for rel in res_dita["generated_files"]:
        full = repo / rel
        assert full.is_file()
        root = etree.parse(str(full), parser=etree.XMLParser(resolve_entities=False, no_network=True)).getroot()
        assert root.tag in {"reference", "map"}

    # Valid MDX generation
    res_mdx = generate_docs_from_openapi(spec3, "mdx-docs", repo_path=repo, fmt="mdx", approval=True)
    assert len(res_mdx["generated_files"]) == 2
    assert (repo / res_mdx["generated_files"][0]).read_text(encoding="utf-8").find("<ApiPlayground") != -1


@pytest.mark.parametrize(
    "blocked_url",
    [
        "http://127.0.0.1:8000",
        "http://localhost:8080",
        "http://[::1]:5000",
        "http://169.254.169.254",
        "http://10.0.0.5",
        "http://192.168.1.10",
        "file:///etc/passwd",
        "ftp://example.com",
    ],
)
def test_playground_ssrf_guard_blocks_unsafe_targets(blocked_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOCGRAPH_ALLOW_LOCAL_PLAYGROUND", raising=False)
    with pytest.raises(SSRFBlockedError):
        execute_playground_request(blocked_url, "GET", "/test")


def test_playground_path_smuggling_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOCGRAPH_ALLOW_LOCAL_PLAYGROUND", raising=False)
    with pytest.raises(SSRFBlockedError):
        execute_playground_request("https://api.example.com", "GET", "//evil.com/steal")


def test_api_v4_endpoints_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOCGRAPH_ALLOW_LOCAL_PLAYGROUND", raising=False)
    repo, db = _write_rich_repo(tmp_path)
    client = TestClient(create_app(repo_path=repo, db_path=db))

    # Pruned v2/v3 routes return 404
    for removed in (
        "/api/collab/comments",
        "/api/ditaval/profiles",
        "/api/federation/repos",
        "/api/translation-status",
        "/api/diff/baselines",
    ):
        assert client.get(removed).status_code == 404

    # llms.txt & llms-full.txt as text/plain
    r_llms = client.get("/api/llms.txt")
    assert r_llms.status_code == 200
    assert r_llms.headers["content-type"].startswith("text/plain")
    assert "install.dita" in r_llms.text

    r_full = client.get("/api/llms-full.txt")
    assert r_full.status_code == 200
    assert r_full.headers["content-type"].startswith("text/plain")
    assert "# Install NimbusX" in r_full.text

    r_gen_ai = client.post("/api/ai-access/generate", json={"write_files": True})
    assert r_gen_ai.status_code == 200
    assert (repo / "llms.txt").is_file()
    assert (repo / "llms-full.txt").is_file()

    # Readiness compute & get
    r_comp = client.post("/api/readiness/compute", json={})
    assert r_comp.status_code == 200
    assert 0 <= r_comp.json()["overall_score"] <= 100

    r_get_rd = client.get("/api/readiness")
    assert r_get_rd.status_code == 200
    assert r_get_rd.json()["overall_score"] == r_comp.json()["overall_score"]

    # Ask AI + gaps
    r_ask = client.post("/api/ask", json={"query": "Helm install NimbusX"})
    assert r_ask.status_code == 200
    assert r_ask.json()["is_content_gap"] is False
    assert len(r_ask.json()["citations"]) >= 1

    r_gap = client.post("/api/ask", json={"query": "completelyunknowntermxyz"})
    assert r_gap.status_code == 200
    assert r_gap.json()["is_content_gap"] is True

    r_gaps = client.get("/api/ask/gaps")
    assert r_gaps.status_code == 200
    assert r_gaps.json()["count"] == 1

    # Feedback & analytics
    r_fb = client.post(
        "/api/feedback",
        json={"file_path": "auth.dita", "helpful": False, "comment": "Need OAuth example"},
    )
    assert r_fb.status_code == 201
    assert client.get("/api/feedback?helpful=false").json()["total"] == 1

    r_view = client.post("/api/analytics/view", json={"file_path": "install.dita", "product": "nimbusx"})
    assert r_view.status_code == 201
    r_ins = client.get("/api/analytics/insights")
    assert r_ins.status_code == 200
    assert r_ins.json()["total_views"] == 1
    assert r_ins.json()["feedback"]["unhelpful"] == 1
    assert r_ins.json()["content_gaps_count"] == 1

    # In-Editor AI
    r_ed = client.post(
        "/api/editor/ai",
        json={"action": "review", "content": "TODO: add details here", "file_path": "auth.dita"},
    )
    assert r_ed.status_code == 200
    assert r_ed.json()["ok"] is True
    assert "TODO" in r_ed.json()["result_content"]

    # Automations CRUD + run + approval HTTP 400 gate + reject
    r_auto = client.post(
        "/api/automations",
        json={"name": "Feedback Self-Heal", "trigger_type": "feedback"},
    )
    assert r_auto.status_code == 201
    auto_id = r_auto.json()["id"]
    assert client.get("/api/automations").json()["total"] == 1

    r_run = client.post(f"/api/automations/{auto_id}/run", json={})
    assert r_run.status_code == 200
    run_id = r_run.json()["id"]
    assert r_run.json()["status"] == "draft_ready"

    assert client.get("/api/automations/runs").json()["total"] == 1
    assert client.post(f"/api/automations/runs/{run_id}/approve", json={}).status_code == 400
    assert client.post(f"/api/automations/runs/{run_id}/approve", json={"approval": False}).status_code == 400
    assert client.post(f"/api/automations/runs/{run_id}/approve", json={"approval": True, "actor": "lead"}).status_code == 200
    assert client.delete(f"/api/automations/{auto_id}").status_code == 200

    # OpenAPI import, approval=False 400, path traversal 400, valid generate, SSRF 400
    r_imp = client.post("/api/openapi/import", json={"spec_text": _OPENAPI_YAML})
    assert r_imp.status_code == 201
    spec_id = r_imp.json()["id"]
    assert client.get("/api/openapi/specs").json()["total"] == 1

    assert (
        client.post(f"/api/openapi/specs/{spec_id}/generate", json={"output_dir": "api-docs", "approval": False}).status_code
        == 400
    )
    assert (
        client.post(f"/api/openapi/specs/{spec_id}/generate", json={"output_dir": "../escape", "approval": True}).status_code
        == 400
    )
    r_gen = client.post(
        f"/api/openapi/specs/{spec_id}/generate",
        json={"output_dir": "api-docs", "format": "dita", "approval": True},
    )
    assert r_gen.status_code == 200
    assert len(r_gen.json()["generated_files"]) == 3

    for bad_host in ("http://127.0.0.1:9000", "http://localhost:8000", "http://169.254.169.254"):
        r_try = client.post("/api/openapi/try", json={"base_url": bad_host, "method": "GET", "path": "/"})
        assert r_try.status_code == 400


def test_cli_readiness_and_mcp_mode_option(tmp_path: Path) -> None:
    repo, db = _write_rich_repo(tmp_path)
    runner = CliRunner()

    res = runner.invoke(cli_app, ["readiness", "--repo", str(repo), "--db", str(db), "--json"])
    assert res.exit_code == 0, res.output
    data = json.loads(res.stdout)
    assert 0 <= data["overall_score"] <= 100
    assert data["topics_total"] == 2

    res_bad = runner.invoke(cli_app, ["mcp", "--mode", "invalid"])
    assert res_bad.exit_code == 1

    with patch("docgraph.cli.main.serve_stdio") as mock_serve:
        res_ok = runner.invoke(cli_app, ["mcp", "--mode", "authoring"])
        assert res_ok.exit_code == 0, res_ok.output
        mock_serve.assert_called_once_with(mode="authoring")
