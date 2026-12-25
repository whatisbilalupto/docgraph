"""Phase 12 tests: Dashboard frontend structure, build, 500-node pagination, and E2E workflows."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from docgraph.api import create_app
from docgraph.indexer.indexer import index_repo

REPO_ROOT = Path(__file__).resolve().parent.parent
DASHBOARD_DIR = REPO_ROOT / "dashboard"
DASHBOARD_SRC = DASHBOARD_DIR / "src"
DASHBOARD_DIST = DASHBOARD_DIR / "dist"
DEMO_DIR = REPO_ROOT / "examples" / "nimbusx-demo"
CHANGE_YAML_PATH = DEMO_DIR / "change-deprecate-v2.yaml"
NEW_TOPIC_PATH = REPO_ROOT / "examples" / "new-topic-install-k8s.dita"

EXPECTED_PAGES = [
    "WorkbenchPage",
    "GraphPage",
    "AutomationsPage",
    "PlaygroundPage",
    "InsightsPage",
    "GuardrailsPage",
    "SettingsPage",
]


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
        "change_yaml_text": CHANGE_YAML_PATH.read_text(encoding="utf-8"),
    }


# ---------------------------------------------------------------------------
# 1. Frontend structure & production build
# ---------------------------------------------------------------------------


def test_frontend_pages_exist_and_app_imports_xyflow() -> None:
    """All 6 page modules exist in dashboard/src/ and App.jsx imports @xyflow/react + nav."""
    assert DASHBOARD_SRC.is_dir(), f"Missing dashboard/src directory at {DASHBOARD_SRC}"

    for page_name in EXPECTED_PAGES:
        matches = [
            p
            for p in DASHBOARD_SRC.rglob(f"{page_name}.*")
            if p.suffix in {".jsx", ".js", ".tsx", ".ts"}
        ]
        assert matches, f"Missing page module '{page_name}' under {DASHBOARD_SRC}"

    app_jsx = DASHBOARD_SRC / "App.jsx"
    assert app_jsx.is_file(), f"Missing {app_jsx}"
    app_source = app_jsx.read_text(encoding="utf-8")

    assert "@xyflow/react" in app_source, "dashboard/src/App.jsx must import @xyflow/react"
    for page_name in EXPECTED_PAGES:
        assert page_name in app_source, (
            f"dashboard/src/App.jsx must reference and render navigation for {page_name}"
        )


def test_frontend_production_build() -> None:
    """Running `npm run build` in dashboard/ succeeds when node_modules is installed."""
    if not (DASHBOARD_DIR / "node_modules").is_dir():
        pytest.skip("dashboard/node_modules not installed in Python-only CI job (covered by frontend-unit)")
    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
    proc = subprocess.run(
        [npm_cmd, "run", "build"],
        cwd=DASHBOARD_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert proc.returncode == 0, f"npm run build failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    index_html = DASHBOARD_DIST / "index.html"
    assert index_html.is_file(), f"Expected production build output at {index_html}"
    assert index_html.stat().st_size > 0, "dashboard/dist/index.html must not be empty"


# ---------------------------------------------------------------------------
# 2. 500-node graph pagination / 200-node cap
# ---------------------------------------------------------------------------


def test_graph_endpoint_caps_at_200_nodes_for_500_plus_corpus(nimbusx_env: dict[str, Any]) -> None:
    """GET /api/graph without topic_id caps returned nodes at <= 200 and includes total_nodes >= 500."""
    client: TestClient = nimbusx_env["client"]

    resp = client.get("/api/graph")
    assert resp.status_code == 200
    data = resp.json()

    nodes = data.get("nodes", [])
    assert 0 < len(nodes) <= 200, f"Expected <= 200 nodes for React Flow safety, got {len(nodes)}"
    assert "total_nodes" in data, "GET /api/graph must return total_nodes pagination metadata"
    assert data["total_nodes"] >= 500, f"Expected total_nodes >= 500, got {data['total_nodes']}"


def test_topics_endpoint_paginates_500_plus_topics(nimbusx_env: dict[str, Any]) -> None:
    """GET /api/topics?limit=200&offset=0 and offset=200 paginate cleanly across all 500+ topics."""
    client: TestClient = nimbusx_env["client"]

    page0 = client.get("/api/topics", params={"limit": 200, "offset": 0})
    assert page0.status_code == 200
    data0 = page0.json()
    total = data0["total"]
    assert total >= 500
    assert len(data0["topics"]) == 200

    page1 = client.get("/api/topics", params={"limit": 200, "offset": 200})
    assert page1.status_code == 200
    data1 = page1.json()
    assert data1["total"] == total
    assert len(data1["topics"]) == 200

    def _topic_id(t: dict[str, Any]) -> str:
        return str(t.get("node_key") or t.get("file_path") or t.get("key") or t["id"])

    keys0 = {_topic_id(t) for t in data0["topics"]}
    keys1 = {_topic_id(t) for t in data1["topics"]}
    assert keys0.isdisjoint(keys1), "Paginated topic pages must not overlap"

    seen_keys = keys0 | keys1
    offset = 400
    while offset < total:
        page = client.get("/api/topics", params={"limit": 200, "offset": offset})
        assert page.status_code == 200
        pdata = page.json()
        page_keys = {_topic_id(t) for t in pdata["topics"]}
        assert seen_keys.isdisjoint(page_keys), f"Overlap at offset={offset}"
        seen_keys |= page_keys
        offset += 200

    assert len(seen_keys) == total


# ---------------------------------------------------------------------------
# 3. E2E Dashboard Workflow
# ---------------------------------------------------------------------------


def test_e2e_dashboard_change_graph_preview_approve_pr_activity(
    nimbusx_env: dict[str, Any],
) -> None:
    """E2E: POST /api/impact -> GET /api/graph -> dry_run apply -> approved apply -> GET /api/activity."""
    client: TestClient = nimbusx_env["client"]
    repo_path: Path = nimbusx_env["repo_path"]
    change_yaml_text: str = nimbusx_env["change_yaml_text"]

    # 1. Create / analyze change via POST /api/impact
    impact_resp = client.post("/api/impact", json={"yaml": change_yaml_text})
    assert impact_resp.status_code == 200
    impact_data = impact_resp.json()
    assert impact_data["change_id"] == "CHG-DEPRECATE-V2"
    assert impact_data["total_impacted"] > 80

    # 2. Inspect graph neighborhood for Graph Explorer
    graph_resp = client.get(
        "/api/graph",
        params={"topic_id": "install-guide/install-overview.dita", "hops": 1},
    )
    assert graph_resp.status_code == 200
    graph_data = graph_resp.json()
    assert len(graph_data.get("nodes", [])) > 0
    assert len(graph_data.get("edges", [])) > 0

    # 3. Preview PR batches with dry_run=true, approval=true (no files modified)
    before_hashes = _snapshot_tree_hashes(repo_path)
    preview_resp = client.post(
        "/api/apply",
        json={"yaml": change_yaml_text, "dry_run": True, "approval": True},
    )
    assert preview_resp.status_code == 200
    preview_data = preview_resp.json()
    assert preview_data.get("dry_run") is True
    assert len(preview_data.get("prs", [])) >= 1
    assert _snapshot_tree_hashes(repo_path) == before_hashes

    # 4. Unapproved apply must be rejected with HTTP 403
    unapproved_resp = client.post(
        "/api/apply",
        json={"yaml": change_yaml_text, "dry_run": False, "approval": False},
    )
    assert unapproved_resp.status_code == 403
    assert _snapshot_tree_hashes(repo_path) == before_hashes

    # 5. Approved apply creates PR branch(es) and modifies files
    apply_resp = client.post(
        "/api/apply",
        json={"yaml": change_yaml_text, "dry_run": False, "approval": True},
    )
    assert apply_resp.status_code == 200
    apply_data = apply_resp.json()
    assert apply_data.get("dry_run") is False
    prs = apply_data.get("prs", [])
    assert len(prs) >= 1
    assert _snapshot_tree_hashes(repo_path) != before_hashes

    branches_output = _run_git(repo_path, "branch", "--list")
    expected_branch = prs[0]["branch_name"]
    assert expected_branch in branches_output, (
        f"Expected PR branch '{expected_branch}' in git branches:\n{branches_output}"
    )

    # 6. Activity log records the approved apply with timestamp and approval record
    activity_resp = client.get("/api/activity")
    assert activity_resp.status_code == 200
    activity_payload = activity_resp.json()
    entries = (
        activity_payload
        if isinstance(activity_payload, list)
        else activity_payload.get("activities")
        or activity_payload.get("entries")
        or activity_payload.get("events")
        or []
    )
    assert len(entries) >= 1, "GET /api/activity must contain at least one recorded entry"

    matching = [
        entry
        for entry in entries
        if entry.get("change_id") == "CHG-DEPRECATE-V2"
        or "CHG-DEPRECATE-V2" in str(entry)
    ]
    assert matching, f"Expected CHG-DEPRECATE-V2 in activity log entries: {entries}"
    latest = matching[-1]
    assert latest.get("timestamp") or latest.get("created_at"), "Activity entry must include timestamp"
    assert latest.get("approved") is True or latest.get("approval") is True, (
        f"Activity entry must record approval: {latest}"
    )


def test_e2e_placement_upload_and_insert(nimbusx_env: dict[str, Any]) -> None:
    """E2E: POST /api/placement/upload -> GET /api/placement -> POST /api/placement/insert (with approval)."""
    client: TestClient = nimbusx_env["client"]
    repo_path: Path = nimbusx_env["repo_path"]

    topic_bytes = NEW_TOPIC_PATH.read_bytes()
    upload_resp = client.post(
        "/api/placement/upload",
        files={"file": ("new-topic-install-k8s.dita", topic_bytes, "application/xml")},
    )
    assert upload_resp.status_code == 200
    upload_data = upload_resp.json()
    suggestions = upload_data.get("suggestions", [])
    assert len(suggestions) >= 1, f"Expected placement suggestions, got: {upload_data}"

    top_suggestion = suggestions[0]
    target_map_rel = top_suggestion["map_file_path"]
    uploaded_topic_path = upload_data.get("new_topic_path", str(NEW_TOPIC_PATH))

    # Also verify GET /api/placement works for the same topic
    get_resp = client.get("/api/placement", params={"new_topic": uploaded_topic_path})
    assert get_resp.status_code == 200
    assert len(get_resp.json().get("suggestions", [])) >= 1

    # Insert without approval must be rejected with HTTP 403
    unapproved_insert = client.post(
        "/api/placement/insert",
        json={
            "new_topic": uploaded_topic_path,
            "map_file": target_map_rel,
            "insert_after": top_suggestion.get("insert_after_file", ""),
            "approval": False,
        },
    )
    assert unapproved_insert.status_code == 403

    # Insert with approval=true modifies the target ditamap
    insert_resp = client.post(
        "/api/placement/insert",
        json={
            "new_topic": uploaded_topic_path,
            "map_file": target_map_rel,
            "insert_after": top_suggestion.get("insert_after_file", ""),
            "approval": True,
        },
    )
    assert insert_resp.status_code == 200
    insert_data = insert_resp.json()
    assert insert_data.get("inserted") is True or insert_data.get("map_file")

    target_map_file = repo_path / target_map_rel
    assert target_map_file.is_file()
    assert "new-topic-install-k8s.dita" in target_map_file.read_text(encoding="utf-8")
