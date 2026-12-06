"""Phase 22 tests: V2 Demo, Docs, Migration, Performance & Security Hardening."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
from typing import Any

from fastapi.testclient import TestClient
import pytest
from typer.testing import CliRunner

from docgraph.api import create_app
from docgraph.cli.main import app as cli_app
from docgraph.federation import FederationRegistry, load_repos_config
from docgraph.graph import GraphStore
from docgraph.impact import analyze_impact
from docgraph.indexer import index_repo
from docgraph.intent import parse_change_dict
from docgraph.semantic import EmbeddingsConfig, reindex_embeddings
from tests.fixtures.phase19.mock_embedding_server import MockEmbeddingServer

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_NIMBUSX = REPO_ROOT / "examples" / "nimbusx-demo"
EXAMPLES_FEDERATION = REPO_ROOT / "examples" / "federation-demo"
FIXTURES_PHASE16_SPLIT = REPO_ROOT / "tests" / "fixtures" / "phase16" / "split"
FIXTURES_PHASE20_REPO = REPO_ROOT / "tests" / "fixtures" / "phase20" / "repo"
FIXTURES_PHASE20_RBAC = REPO_ROOT / "tests" / "fixtures" / "phase20" / "rbac.yaml"


def _init_git(repo: Path) -> None:
    """Initialize a clean git repository on branch main."""
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "phase22-test@docgraph.local"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "DocGraph Phase22 Test"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    gitignore = repo / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(".docgraph/\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True, capture_output=True)


def _get_unused_local_port() -> int:
    """Bind and close an ephemeral localhost TCP port to simulate an unreachable server."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _copy_nimbusx_demo(dest: Path) -> Path:
    """Copy examples/nimbusx-demo into dest without .docgraph or .git."""
    shutil.copytree(
        EXAMPLES_NIMBUSX,
        dest,
        ignore=shutil.ignore_patterns(".docgraph", ".git", "__pycache__"),
    )
    return dest


def _write_synthetic_topic(path: Path, idx: int, *, version: str = "2.0") -> None:
    """Write a minimal valid synthetic DITA topic for scale benchmarks."""
    next_idx = (idx + 1) % 1000
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<topic id="synth-{idx:04d}" product="NimbusX" status="active">
  <title>Synthetic Cloud Operations Topic {idx:04d}</title>
  <shortdesc>Operational runbook and reference {idx:04d} for NimbusX {version}.</shortdesc>
  <prolog>
    <metadata>
      <prodinfo>
        <prodname>NimbusX</prodname>
        <vrmlist><vrm version="{version}"/></vrmlist>
      </prodinfo>
      <audience type="admin"/>
      <othermeta name="status" content="active"/>
    </metadata>
  </prolog>
  <body>
    <p>Configure telemetry node {idx:04d} and see <xref href="topic-{next_idx:04d}.dita">next module</xref>.</p>
  </body>
</topic>
""",
        encoding="utf-8",
    )


def _write_synthetic_map(path: Path, map_id: str, topic_rel_paths: list[str], *, version: str = "2.0") -> None:
    """Write a synthetic DITA map referencing topic_rel_paths."""
    refs = "\n  ".join(f'<topicref href="{href}"/>' for href in topic_rel_paths)
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<map id="{map_id}">
  <title>Synthetic Map {map_id}</title>
  <topicmeta>
    <prodinfo>
      <prodname>NimbusX</prodname>
      <vrmlist><vrm version="{version}"/></vrmlist>
    </prodinfo>
  </topicmeta>
  {refs}
</map>
""",
        encoding="utf-8",
    )


def _snapshot_table_rows(conn: sqlite3.Connection, table: str) -> list[tuple[Any, ...]]:
    """Fetch deterministic ordered rows from a SQLite table."""
    return conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall()


# ---------------------------------------------------------------------------
# 1. V2 Deliverables & Docs Integrity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "rel_path",
    [
        "V2_DEMO.md",
        "MIGRATION_V1_TO_V2.md",
        "V3_ROADMAP.md",
        "README.md",
        "DEMO.md",
        "config/embeddings.yaml",
        "config/llm.yaml.example",
        "config/rbac.yaml",
        "config/bot.yaml.example",
        "config/dita_ot.yaml",
        "config/repos.yaml",
    ],
)
def test_v2_deliverables_and_config_files_exist(rel_path: str) -> None:
    """All required Phase 22 docs and V2 configuration files exist at repo root."""
    assert (REPO_ROOT / rel_path).is_file(), f"Missing Phase 22 deliverable: {rel_path}"


def test_v2_demo_md_covers_all_7_demos_and_ollama_models() -> None:
    """V2_DEMO.md documents all 7 V2 demos and local Ollama model pulls."""
    content = (REPO_ROOT / "V2_DEMO.md").read_text(encoding="utf-8")
    lower = content.lower()

    assert "ollama pull nomic-embed-text" in content
    assert "ollama pull llama3.1:8b" in content

    demo_checks = {
        "Split/Merge": ("split", "merge"),
        "PR Bot": ("webhook", "bot"),
        "DITA-OT Build": ("dita-ot", "build"),
        "Semantic Duplicates": ("duplicate", "semantic"),
        "Translation Impact": ("translation", "xliff"),
        "RBAC": ("rbac", "approve"),
        "Federation": ("federation", "repos.yaml"),
    }
    for label, keywords in demo_checks.items():
        assert all(kw in lower for kw in keywords), (
            f"V2_DEMO.md missing coverage for demo '{label}' (expected keywords: {keywords})"
        )


def test_readme_contains_v1_vs_v2_comparison() -> None:
    """README.md includes a V1 vs V2 feature comparison section or table."""
    content = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    lower = content.lower()
    assert "v1" in lower and "v2" in lower
    assert re.search(r"v1\s*(?:vs\.?|versus|&|and)\s*v2|v1.*\|.*v2", lower), (
        "README.md must contain a V1 vs V2 feature comparison section/table"
    )


def test_migration_v1_to_v2_md_covers_required_steps() -> None:
    """MIGRATION_V1_TO_V2.md documents installation, migration, embeddings, RBAC, Bot, DITA-OT, and V1 compat."""
    content = (REPO_ROOT / "MIGRATION_V1_TO_V2.md").read_text(encoding="utf-8")
    lower = content.lower()
    for marker in [
        "pip install -e ",
        "docgraph migrate --from v1",
        "docgraph embed --reindex",
    ]:
        assert marker in content, f"MIGRATION_V1_TO_V2.md missing '{marker}'"

    for keyword in ["rbac", "webhook", "dita-ot", "change.yaml"]:
        assert keyword in lower, f"MIGRATION_V1_TO_V2.md missing topic '{keyword}'"


def test_v3_roadmap_md_covers_required_initiatives() -> None:
    """V3_ROADMAP.md covers atomic multi-repo transactions, collaborative editing, >0.95 AI auto-fix, and visual DITA diff."""
    content = (REPO_ROOT / "V3_ROADMAP.md").read_text(encoding="utf-8")
    lower = content.lower()
    assert "atomic" in lower and "multi-repo" in lower
    assert "collaborative" in lower and "real-time" in lower
    assert "0.95" in content and "auto-fix" in lower
    assert "visual diff" in lower and "dita" in lower


# ---------------------------------------------------------------------------
# 2. V1 -> V2 Migration & Backward Compatibility
# ---------------------------------------------------------------------------


def test_v1_to_v2_migration_preserves_v1_data_and_adds_v2_schema(tmp_path: Path) -> None:
    """docgraph migrate --from v1 migrates a pure V1 SQLite DB with zero data loss."""
    repo = _copy_nimbusx_demo(tmp_path / "nimbusx-v1-repo")
    _init_git(repo)
    index_repo(repo)
    db_path = repo / ".docgraph" / "docgraph.db"

    # Strip all V2 tables/triggers to simulate an authentic V1-only database
    v2_tables = [
        "topic_embeddings",
        "approvals",
        "change_workflows",
        "bot_runs",
        "build_reports",
        "translation_status",
        "translation_impacts",
        "activity_log",
    ]
    conn = sqlite3.connect(str(db_path))
    try:
        with conn:
            conn.execute("DROP TRIGGER IF EXISTS prevent_approvals_update")
            conn.execute("DROP TRIGGER IF EXISTS prevent_approvals_delete")
            for tbl in v2_tables:
                conn.execute(f"DROP TABLE IF EXISTS {tbl}")

        existing_before = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "topics" in existing_before
        assert "maps" in existing_before
        assert "edges" in existing_before
        assert "keys" in existing_before
        for tbl in ("topic_embeddings", "approvals", "bot_runs", "build_reports", "translation_status", "change_workflows"):
            assert tbl not in existing_before

        v1_snapshot = {
            "topics": _snapshot_table_rows(conn, "topics"),
            "maps": _snapshot_table_rows(conn, "maps"),
            "edges": _snapshot_table_rows(conn, "edges"),
            "keys": _snapshot_table_rows(conn, "keys"),
        }
        assert len(v1_snapshot["topics"]) >= 500
        assert len(v1_snapshot["edges"]) > 0
    finally:
        conn.close()

    runner = CliRunner()
    res = runner.invoke(cli_app, ["migrate", "--from", "v1", "--repo", str(repo)])
    assert res.exit_code == 0, res.output

    # Verify idempotent re-run also succeeds
    res_again = runner.invoke(cli_app, ["migrate", "--from", "v1", "--repo", str(repo)])
    assert res_again.exit_code == 0, res_again.output

    conn = sqlite3.connect(str(db_path))
    try:
        # 100% of V1 rows preserved verbatim
        for tbl, expected_rows in v1_snapshot.items():
            actual_rows = _snapshot_table_rows(conn, tbl)
            assert actual_rows == expected_rows, f"V1 data mismatch in table '{tbl}' after migration"

        tables_after = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        for required_v2_table in (
            "topic_embeddings",
            "bot_runs",
            "build_reports",
            "translation_status",
            "change_workflows",
            "approvals",
        ):
            assert required_v2_table in tables_after, f"Missing V2 table '{required_v2_table}' after migration"

        triggers_after = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            ).fetchall()
        }
        assert "prevent_approvals_update" in triggers_after
        assert "prevent_approvals_delete" in triggers_after
    finally:
        conn.close()

    # V1 change.yaml backward compatibility: impact & apply --dry-run execute cleanly
    change_file = repo / "change-deprecate-v2.yaml"
    res_impact = runner.invoke(
        cli_app,
        ["impact", "--change", str(change_file), "--repo", str(repo)],
    )
    assert res_impact.exit_code == 0, res_impact.output

    res_apply_dry = runner.invoke(
        cli_app,
        ["apply", "--change", str(change_file), "--repo", str(repo), "--dry-run"],
    )
    assert res_apply_dry.exit_code == 0, res_apply_dry.output
    assert "DRY-RUN" in res_apply_dry.output

    # Also verify root examples/deprecate-v2.yaml compatibility
    res_root_impact = runner.invoke(
        cli_app,
        ["impact", "--change", str(REPO_ROOT / "examples" / "deprecate-v2.yaml"), "--repo", str(repo)],
    )
    assert res_root_impact.exit_code == 0, res_root_impact.output


# ---------------------------------------------------------------------------
# 3. Settings Embeddings Endpoints
# ---------------------------------------------------------------------------


class _MockEmbeddingsHealthServer:
    """Minimal threaded HTTP server returning 200 OK for Ollama /api/tags and /api/embeddings."""

    def __init__(self) -> None:
        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                raw = json.dumps({"models": [{"name": "nomic-embed-text"}]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0") or 0)
                _ = self.rfile.read(length) if length > 0 else b""
                raw = json.dumps({"embedding": [1.0, 0.0, 0.0, 0.0]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._server.server_address[1])
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> _MockEmbeddingsHealthServer:
        self._thread.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)


def test_settings_embeddings_endpoints_get_post_and_test(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /api/settings/embeddings, POST /api/settings/embeddings, and POST /api/settings/embeddings/test work."""
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    monkeypatch.delenv("DOCGRAPH_EMBEDDINGS_URL", raising=False)
    monkeypatch.delenv("DOCGRAPH_EMBEDDINGS_MODEL", raising=False)
    monkeypatch.delenv("DOCGRAPH_EMBEDDINGS_PROVIDER", raising=False)
    monkeypatch.delenv("DOCGRAPH_EMBEDDINGS_THRESHOLD", raising=False)

    repo = tmp_path / "settings-repo"
    repo.mkdir(parents=True)
    _write_synthetic_topic(repo / "install.dita", 1, version="3.0")
    _write_synthetic_map(repo / "map.ditamap", "m1", ["install.dita"], version="3.0")
    index_repo(repo)
    db_path = repo / ".docgraph" / "docgraph.db"

    app = create_app(repo_path=repo, db_path=db_path)
    client = TestClient(app)

    # GET defaults
    get_res = client.get("/api/settings/embeddings")
    assert get_res.status_code == 200, get_res.text
    initial = get_res.json()
    assert "provider" in initial
    assert "model" in initial
    assert "base_url" in initial
    assert "threshold" in initial

    with _MockEmbeddingsHealthServer() as server:
        # POST save updated settings
        updated_payload = {
            "provider": "ollama",
            "model": "nomic-embed-text",
            "base_url": server.base_url,
            "threshold": 0.88,
            "timeout": 5.0,
            "max_chunk_tokens": 1500,
        }
        post_res = client.post("/api/settings/embeddings", json=updated_payload)
        assert post_res.status_code == 200, post_res.text
        post_data = post_res.json()
        assert post_data.get("saved") is True

        # Verify persisted via GET
        verify_res = client.get("/api/settings/embeddings")
        assert verify_res.status_code == 200
        persisted = verify_res.json()
        assert persisted["base_url"] == server.base_url
        assert persisted["threshold"] == pytest.approx(0.88)

        # POST /api/settings/embeddings/test -> reachable mock server -> ok=True
        test_ok_res = client.post("/api/settings/embeddings/test", json=updated_payload)
        assert test_ok_res.status_code == 200, test_ok_res.text
        test_ok_data = test_ok_res.json()
        assert test_ok_data.get("ok") is True

    # POST /api/settings/embeddings/test -> unreachable port -> ok=False without crashing
    dead_port = _get_unused_local_port()
    test_fail_res = client.post(
        "/api/settings/embeddings/test",
        json={
            "provider": "ollama",
            "model": "nomic-embed-text",
            "base_url": f"http://127.0.0.1:{dead_port}",
            "timeout": 1.0,
        },
    )
    assert test_fail_res.status_code == 200, test_fail_res.text
    test_fail_data = test_fail_res.json()
    assert test_fail_data.get("ok") is False


# ---------------------------------------------------------------------------
# 4. V2_DEMO.md Live Clean-Checkout Smoke Verification
# ---------------------------------------------------------------------------


def test_v2_demo_live_clean_checkout_smoke(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Clean checkout smoke test of V2 CLI & workspace demos (split, embed/duplicates, federation, i18n)."""
    runner = CliRunner()

    # A. Split dry-run + approved apply on clean copy of phase16 split fixtures
    split_repo = tmp_path / "split-smoke"
    shutil.copytree(FIXTURES_PHASE16_SPLIT, split_repo)
    _init_git(split_repo)
    index_repo(split_repo)

    res_split_dry = runner.invoke(
        cli_app,
        [
            "split",
            "--plan",
            str(split_repo / "split-plan.yaml"),
            "--repo",
            str(split_repo),
            "--dry-run",
        ],
    )
    assert res_split_dry.exit_code == 0, res_split_dry.output

    res_split_apply = runner.invoke(
        cli_app,
        [
            "split",
            "--plan",
            str(split_repo / "split-plan.yaml"),
            "--repo",
            str(split_repo),
            "--approve",
            "--no-pr",
        ],
    )
    assert res_split_apply.exit_code == 0, res_split_apply.output
    assert (split_repo / "topic-A.dita").is_file()
    assert (split_repo / "topic-B.dita").is_file()

    # B. Embeddings reindex + semantic duplicates on clean copy of nimbusx-demo against MockEmbeddingServer
    nimbus_repo = _copy_nimbusx_demo(tmp_path / "nimbusx-smoke")
    index_repo(nimbus_repo)
    with MockEmbeddingServer() as server:
        monkeypatch.setenv("DOCGRAPH_EMBEDDINGS_URL", server.base_url)
        res_embed = runner.invoke(
            cli_app,
            ["embed", "--reindex", "--repo", str(nimbus_repo)],
        )
        assert res_embed.exit_code == 0, res_embed.output
        assert "fallback_used=False" in res_embed.output

        res_dups = runner.invoke(
            cli_app,
            ["duplicates", "--semantic", "--repo", str(nimbus_repo)],
        )
        assert res_dups.exit_code == 0, res_dups.output
        assert "fallback_used=False" in res_dups.output

    # C. Federation clean checkout smoke on examples/federation-demo
    fed_ws = tmp_path / "federation-smoke"
    shutil.copytree(
        EXAMPLES_FEDERATION,
        fed_ws,
        ignore=shutil.ignore_patterns(".docgraph", ".git", "__pycache__"),
    )
    repos = load_repos_config(fed_ws / "repos.yaml", repo_root=fed_ws)
    assert len(repos) >= 2
    registry = FederationRegistry(repos, config_path=fed_ws / "repos.yaml", repo_root=fed_ws)
    registry.index_federation()
    fed_graph = registry.get_graph()
    assert len(fed_graph.get("nodes", [])) > 0
    assert len(fed_graph.get("cross_repo_edges", fed_graph.get("edges", []))) >= 1

    # D. i18n + RBAC fixture clean checkout smoke
    i18n_repo = tmp_path / "i18n-smoke"
    shutil.copytree(FIXTURES_PHASE20_REPO, i18n_repo)
    (i18n_repo / "config").mkdir(parents=True, exist_ok=True)
    shutil.copy2(FIXTURES_PHASE20_RBAC, i18n_repo / "config" / "rbac.yaml")
    index_repo(i18n_repo)
    i18n_app = create_app(repo_path=i18n_repo, db_path=i18n_repo / ".docgraph" / "docgraph.db")
    i18n_client = TestClient(i18n_app)
    tr_res = i18n_client.get("/api/translation-status")
    assert tr_res.status_code == 200, tr_res.text
    tr_data = tr_res.json()
    assert tr_data.get("totals", {}).get("total", 0) >= 1
    assert len(tr_data.get("units", [])) >= 1


# ---------------------------------------------------------------------------
# 5. Performance & Hardening Tests
# ---------------------------------------------------------------------------


def test_performance_500_nimbusx_and_1000_synthetic_topics(tmp_path: Path) -> None:
    """Benchmark Graph Explorer (<2s), Impact (<5s), and Embeddings Re-index (<60s) on 1000 topics (plus 500+ NimbusX)."""
    # Verify 500+ topic NimbusX demo corpus indexes and responds smoothly
    nimbus_repo = _copy_nimbusx_demo(tmp_path / "nimbusx-500")
    nimbus_idx = index_repo(nimbus_repo)
    assert nimbus_idx.topics_count >= 500

    # Generate 1000 synthetic DITA topics across 10 maps
    repo_1k = tmp_path / "synthetic-1000"
    topics_dir = repo_1k / "topics"
    for idx in range(1000):
        _write_synthetic_topic(topics_dir / f"topic-{idx:04d}.dita", idx, version="2.0")

    for map_idx in range(10):
        start = map_idx * 100
        hrefs = [f"topics/topic-{i:04d}.dita" for i in range(start, start + 100)]
        _write_synthetic_map(repo_1k / f"map-{map_idx:02d}.ditamap", f"map_{map_idx:02d}", hrefs, version="2.0")

    idx_result = index_repo(repo_1k)
    assert idx_result.topics_count == 1000
    db_path = repo_1k / ".docgraph" / "docgraph.db"

    app = create_app(repo_path=repo_1k, db_path=db_path)
    client = TestClient(app)

    # 1. Graph Explorer query < 2.0s
    t0 = time.perf_counter()
    graph_res = client.get("/api/graph", params={"limit": 200, "offset": 0})
    graph_elapsed = time.perf_counter() - t0
    assert graph_res.status_code == 200, graph_res.text
    assert graph_res.json().get("total_nodes", 0) >= 1000
    assert graph_elapsed < 2.0, f"GET /api/graph took {graph_elapsed:.3f}s (limit: 2.0s)"

    # 2. Impact computation < 5.0s (both API and Python engine)
    change_payload = {
        "change": {
            "change_id": "PERF-1000",
            "type": "deprecate",
            "product": "NimbusX",
            "version": "2.0",
            "replacement_version": "3.0",
            "replacement_topic": "topics/topic-0000.dita",
            "description": "Benchmark deprecation across 1000 topics.",
        }
    }
    t1 = time.perf_counter()
    impact_res = client.post("/api/impact", json=change_payload)
    api_impact_elapsed = time.perf_counter() - t1
    assert impact_res.status_code == 200, impact_res.text
    assert api_impact_elapsed < 5.0, f"POST /api/impact took {api_impact_elapsed:.3f}s (limit: 5.0s)"

    intent = parse_change_dict(change_payload["change"])
    with GraphStore(db_path) as store:
        t2 = time.perf_counter()
        report = analyze_impact(store, intent, repo_path=repo_1k)
        engine_impact_elapsed = time.perf_counter() - t2
    assert len(report.impacted_topics) == 1000
    assert engine_impact_elapsed < 5.0, f"analyze_impact took {engine_impact_elapsed:.3f}s (limit: 5.0s)"

    # 3. Embeddings re-index on 1000 topics against MockEmbeddingServer < 60.0s
    with MockEmbeddingServer() as server:
        cfg = EmbeddingsConfig(
            provider="ollama",
            model="nomic-embed-text",
            base_url=server.base_url,
            timeout=10.0,
        )
        t3 = time.perf_counter()
        reindex_res = reindex_embeddings(db_path, repo_path=repo_1k, config=cfg)
        embed_elapsed = time.perf_counter() - t3
    assert reindex_res.total == 1000
    assert reindex_res.indexed == 1000
    assert reindex_res.fallback_used is False
    assert embed_elapsed < 60.0, f"reindex_embeddings(1000) took {embed_elapsed:.3f}s (limit: 60.0s)"


def test_security_no_hardcoded_secrets_and_webhook_rejects_invalid_signature(tmp_path: Path) -> None:
    """Static check confirms zero hardcoded API secrets in docgraph/ & config/, and /webhook/github enforces HMAC."""
    secret_patterns = [
        ("OpenAI key", re.compile(r"sk-[A-Za-z0-9]{20,}")),
        ("GitHub PAT", re.compile(r"ghp_[A-Za-z0-9]{20,}")),
        ("GitLab PAT", re.compile(r"glpat-[A-Za-z0-9_-]{20,}")),
        ("Google API key", re.compile(r"AIza[A-Za-z0-9_-]{20,}")),
        ("Slack token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
        ("AWS access key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ]

    scan_targets = list((REPO_ROOT / "docgraph").rglob("*.py")) + list(
        (REPO_ROOT / "config").glob("*.yaml*")
    )
    assert len(scan_targets) > 0

    findings: list[str] = []
    for file_path in scan_targets:
        text = file_path.read_text(encoding="utf-8", errors="replace")
        for label, pattern in secret_patterns:
            match = pattern.search(text)
            if match:
                rel = file_path.relative_to(REPO_ROOT).as_posix()
                findings.append(f"{rel}: matched {label}")

    assert not findings, f"Hardcoded secret patterns found: {findings}"

    # Verify POST /webhook/github without valid HMAC signature returns 401
    repo = tmp_path / "webhook-sec-repo"
    repo.mkdir(parents=True)
    _write_synthetic_topic(repo / "install.dita", 1, version="3.0")
    index_repo(repo)
    old_secret = os.environ.get("GITHUB_WEBHOOK_SECRET")
    os.environ["GITHUB_WEBHOOK_SECRET"] = "phase22-test-secret"
    try:
        app = create_app(repo_path=repo, db_path=repo / ".docgraph" / "docgraph.db")
        client = TestClient(app)

        res_missing = client.post(
            "/webhook/github",
            json={"zen": "Keep it logically awesome."},
            headers={"X-GitHub-Event": "ping"},
        )
        assert res_missing.status_code == 401

        res_bad = client.post(
            "/webhook/github",
            json={"zen": "Keep it logically awesome."},
            headers={
                "X-GitHub-Event": "ping",
                "X-Hub-Signature-256": "sha256=0000000000000000000000000000000000000000000000000000000000000000",
            },
        )
        assert res_bad.status_code == 401
    finally:
        if old_secret is None:
            os.environ.pop("GITHUB_WEBHOOK_SECRET", None)
        else:
            os.environ["GITHUB_WEBHOOK_SECRET"] = old_secret
