"""Phase 11 tests: FastAPI dashboard backend parity with DocGraph CLI."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from docgraph.api import create_app
from docgraph.cli.main import app as cli_app
from docgraph.indexer.indexer import index_repo

REPO_ROOT = Path(__file__).resolve().parent.parent
DEMO_DIR = REPO_ROOT / "examples" / "nimbusx-demo"
CHANGE_YAML_PATH = DEMO_DIR / "change-deprecate-v2.yaml"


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
    _run_git(repo_path, "init")
    _run_git(repo_path, "branch", "-M", "main")
    _run_git(repo_path, "config", "user.email", "docgraph-test@example.com")
    _run_git(repo_path, "config", "user.name", "DocGraph Test")
    gitignore = repo_path / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(".docgraph/\n", encoding="utf-8")
    _run_git(repo_path, "add", "-A")
    _run_git(repo_path, "commit", "-m", "Initial NimbusX corpus")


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


def _run_cli_json(*args: str, expected_exit_code: int | None = 0) -> dict[str, Any]:
    """Invoke the DocGraph CLI with --json and return parsed JSON output."""
    runner = CliRunner()
    result = runner.invoke(cli_app, [*args, "--json"])
    if expected_exit_code is not None:
        assert result.exit_code == expected_exit_code, f"CLI failed ({result.exit_code}): {result.output}"
    return json.loads(result.stdout)


@pytest.fixture()
def nimbusx_env(tmp_path: Path) -> dict[str, Any]:
    """Create a temp git-initialized, indexed NimbusX repo and TestClient."""
    repo_path = tmp_path / "nimbusx-repo"
    shutil.copytree(DEMO_DIR, repo_path)
    _init_git_repo(repo_path)

    db_path = repo_path / ".docgraph" / "docgraph.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    index_repo(repo_path, db_path=db_path)

    app = create_app(repo_path=repo_path, db_path=db_path)
    client = TestClient(app)
    return {
        "repo_path": repo_path,
        "db_path": db_path,
        "client": client,
        "change_yaml_path": repo_path / "change-deprecate-v2.yaml",
        "change_yaml_text": CHANGE_YAML_PATH.read_text(encoding="utf-8"),
    }


def test_get_topics_filtering(nimbusx_env: dict[str, Any]) -> None:
    """GET /api/topics?product=&version=&status= filters topics accurately."""
    client: TestClient = nimbusx_env["client"]

    resp_all = client.get("/api/topics", params={"limit": 1000})
    assert resp_all.status_code == 200
    all_data = resp_all.json()
    all_topics = all_data["topics"] if isinstance(all_data, dict) else all_data
    assert len(all_topics) >= 500

    resp_v2 = client.get("/api/topics", params={"product": "NimbusX", "version": "2.0"})
    assert resp_v2.status_code == 200
    v2_data = resp_v2.json()
    v2_topics = v2_data["topics"] if isinstance(v2_data, dict) else v2_data
    assert len(v2_topics) > 0
    assert len(v2_topics) < len(all_topics)
    for topic in v2_topics:
        assert topic["product"] == "NimbusX"
        assert str(topic["version"]) == "2.0"

    sample_status = v2_topics[0].get("status", "active")
    resp_status = client.get(
        "/api/topics",
        params={"product": "NimbusX", "version": "2.0", "status": sample_status},
    )
    assert resp_status.status_code == 200
    status_data = resp_status.json()
    status_topics = status_data["topics"] if isinstance(status_data, dict) else status_data
    assert len(status_topics) > 0
    for topic in status_topics:
        assert topic["product"] == "NimbusX"
        assert str(topic["version"]) == "2.0"
        assert topic["status"] == sample_status


def test_get_graph_parity_with_cli(nimbusx_env: dict[str, Any]) -> None:
    """GET /api/graph?topic_id=&hops=2 matches `docgraph graph --json`."""
    client: TestClient = nimbusx_env["client"]
    repo_path: Path = nimbusx_env["repo_path"]
    db_path: Path = nimbusx_env["db_path"]

    topic_id = "install-guide/install-overview.dita"
    cli_data = _run_cli_json(
        "graph",
        "--topic",
        topic_id,
        "--hops",
        "2",
        "--repo",
        str(repo_path),
        "--db",
        str(db_path),
    )

    resp = client.get("/api/graph", params={"topic_id": topic_id, "hops": 2})
    assert resp.status_code == 200
    api_data = resp.json()

    assert api_data["nodes"] == cli_data["nodes"]
    assert api_data["edges"] == cli_data["edges"]
    assert api_data["visited_keys"] == cli_data["visited_keys"]


def test_post_and_get_impact_parity_with_cli(nimbusx_env: dict[str, Any]) -> None:
    """POST /api/impact and GET /api/impact?change_id= match `docgraph impact --json`."""
    client: TestClient = nimbusx_env["client"]
    repo_path: Path = nimbusx_env["repo_path"]
    db_path: Path = nimbusx_env["db_path"]
    change_yaml_path: Path = nimbusx_env["change_yaml_path"]
    change_yaml_text: str = nimbusx_env["change_yaml_text"]

    cli_data = _run_cli_json(
        "impact",
        "--change",
        str(change_yaml_path),
        "--repo",
        str(repo_path),
        "--db",
        str(db_path),
    )

    post_resp = client.post("/api/impact", json={"yaml": change_yaml_text})
    assert post_resp.status_code == 200
    post_data = post_resp.json()

    assert post_data["change_id"] == cli_data["change_id"]
    assert post_data["total_impacted"] == cli_data["total_impacted"]
    assert post_data["summary"] == cli_data["summary"]
    assert post_data["impacted_topics"] == cli_data["impacted_topics"]

    get_resp = client.get("/api/impact", params={"change_id": cli_data["change_id"]})
    assert get_resp.status_code == 200
    get_data = get_resp.json()

    assert get_data["change_id"] == cli_data["change_id"]
    assert get_data["total_impacted"] == cli_data["total_impacted"]
    assert get_data["summary"] == cli_data["summary"]
    assert get_data["impacted_topics"] == cli_data["impacted_topics"]


def test_post_apply_requires_approval_and_matches_cli(
    nimbusx_env: dict[str, Any], tmp_path: Path
) -> None:
    """POST /api/apply returns 403 without approval=true; with approval=true matches CLI."""
    client: TestClient = nimbusx_env["client"]
    repo_path: Path = nimbusx_env["repo_path"]
    change_yaml_text: str = nimbusx_env["change_yaml_text"]

    before_hashes = _snapshot_tree_hashes(repo_path)

    # Without approval=true -> HTTP 403 and repo untouched
    unapproved_resp = client.post(
        "/api/apply",
        json={"yaml": change_yaml_text, "approval": False},
    )
    assert unapproved_resp.status_code == 403
    assert _snapshot_tree_hashes(repo_path) == before_hashes

    # Prepare a second identical repo for CLI apply comparison
    cli_repo = tmp_path / "nimbusx-cli-apply"
    shutil.copytree(DEMO_DIR, cli_repo)
    _init_git_repo(cli_repo)
    cli_db = cli_repo / ".docgraph" / "docgraph.db"
    cli_db.parent.mkdir(parents=True, exist_ok=True)
    index_repo(cli_repo, db_path=cli_db)

    cli_data = _run_cli_json(
        "apply",
        "--change",
        str(cli_repo / "change-deprecate-v2.yaml"),
        "--repo",
        str(cli_repo),
        "--db",
        str(cli_db),
        "--approve",
    )

    approved_resp = client.post(
        "/api/apply",
        json={"yaml": change_yaml_text, "approval": True},
    )
    assert approved_resp.status_code == 200
    api_data = approved_resp.json()

    assert api_data["change_id"] == cli_data["change_id"]
    assert api_data.get("applied") == cli_data.get("applied")
    assert _snapshot_tree_hashes(repo_path) != before_hashes


def test_get_health_parity_with_cli(nimbusx_env: dict[str, Any]) -> None:
    """GET /api/health matches `docgraph orphans --json` and `docgraph validate --json`."""
    client: TestClient = nimbusx_env["client"]
    repo_path: Path = nimbusx_env["repo_path"]
    db_path: Path = nimbusx_env["db_path"]

    orphans_cli = _run_cli_json(
        "orphans",
        "--repo",
        str(repo_path),
        "--db",
        str(db_path),
    )
    validate_cli = _run_cli_json(
        "validate",
        "--repo",
        str(repo_path),
        "--db",
        str(db_path),
        expected_exit_code=1,
    )

    resp = client.get("/api/health")
    assert resp.status_code == 200
    health = resp.json()

    assert health["orphans"] == orphans_cli.get("orphans", orphans_cli)
    assert len(health["broken_links"]) == len(validate_cli["issues"])
    assert isinstance(health["duplicates"], list)
    assert isinstance(health["unused_keys"], list)
    assert "counts" in health
    assert health["counts"]["orphans"] == len(health["orphans"])
    assert health["counts"]["broken_links"] == len(health["broken_links"])
    assert health["counts"]["duplicates"] == len(health["duplicates"])
    assert health["counts"]["unused_keys"] == len(health["unused_keys"])


def test_get_placement_parity_with_cli(nimbusx_env: dict[str, Any]) -> None:
    """GET /api/placement?new_topic= matches `docgraph placement --json`."""
    client: TestClient = nimbusx_env["client"]
    repo_path: Path = nimbusx_env["repo_path"]
    db_path: Path = nimbusx_env["db_path"]

    new_topic = str(Path(__file__).resolve().parent.parent / "examples" / "new-topic-install-k8s.dita")
    cli_data = _run_cli_json(
        "placement",
        "--new-topic",
        new_topic,
        "--repo",
        str(repo_path),
        "--db",
        str(db_path),
    )

    resp = client.get("/api/placement", params={"new_topic": new_topic})
    assert resp.status_code == 200
    api_data = resp.json()

    assert api_data["status"] == cli_data["status"]
    assert api_data["suggestions"] == cli_data["suggestions"]
