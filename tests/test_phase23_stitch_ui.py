"""Tests for DocGraph SaaS Stitch UI backend endpoints and frontend structure."""

from __future__ import annotations

from pathlib import Path
import shutil

from fastapi.testclient import TestClient

from docgraph.api import create_app
from docgraph.indexer import index_repo

REPO_ROOT = Path(__file__).resolve().parent.parent
PHASE17_REPO = REPO_ROOT / "tests" / "fixtures" / "phase17" / "repo"
DASHBOARD_SRC = REPO_ROOT / "dashboard" / "src"


def _make_client(tmp_path: Path) -> tuple[TestClient, Path]:
    repo = tmp_path / "repo"
    shutil.copytree(PHASE17_REPO, repo)
    db_path = repo / ".docgraph" / "docgraph.db"
    index_repo(repo, db_path=db_path)
    app = create_app(repo_path=repo, db_path=db_path)
    return TestClient(app), repo


def test_stitch_saas_frontend_components_exist() -> None:
    """All Stitch SaaS modular shell components and pages exist under dashboard/src/."""
    required = [
        "components/Sidebar.jsx",
        "components/Topbar.jsx",
        "components/TopicContentModal.jsx",
        "pages/OnboardingPage.jsx",
        "pages/GraphExplorer.jsx",
        "pages/ChangesPage.jsx",
        "pages/HealthPage.jsx",
        "pages/PlacementPage.jsx",
        "pages/RefactorPage.jsx",
        "pages/DuplicatesPage.jsx",
        "pages/TranslationPage.jsx",
        "pages/MultiRepoPage.jsx",
        "pages/BotPage.jsx",
        "pages/ActivityLogPage.jsx",
        "pages/SettingsPage.jsx",
    ]
    for rel in required:
        assert (DASHBOARD_SRC / rel).is_file(), f"Missing Stitch SaaS module: {rel}"


def test_topic_content_get_put_and_security(tmp_path: Path) -> None:
    """GET /api/topic/content and PUT /api/topic enforce path confinement, approval, and valid XML."""
    client, _repo = _make_client(tmp_path)

    # Path traversal rejected
    trav = client.get("/api/topic/content", params={"file_path": "../../etc/passwd"})
    assert trav.status_code == 403

    r_get = client.get("/api/topic/content", params={"file_path": "topic_install.dita"})
    assert r_get.status_code == 200
    orig_xml = r_get.json()["content"]
    assert "<title>" in orig_xml

    # Missing approval blocked
    r_unapproved = client.put(
        "/api/topic",
        json={"file_path": "topic_install.dita", "content": orig_xml, "approval": False},
    )
    assert r_unapproved.status_code == 403

    # Malformed XML blocked
    r_bad = client.put(
        "/api/topic",
        json={"file_path": "topic_install.dita", "content": "<topic><unclosed>", "approval": True},
    )
    assert r_bad.status_code == 400

    # Valid edit saves cleanly
    updated_xml = orig_xml.replace("</title>", " (Updated)</title>", 1)
    r_ok = client.put(
        "/api/topic",
        json={"file_path": "topic_install.dita", "content": updated_xml, "approval": True},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["saved"] is True
    assert "(Updated)</title>" in client.get("/api/topic/content", params={"file_path": "topic_install.dita"}).json()["content"]


def test_onboarding_and_multi_edge_graph_filter(tmp_path: Path) -> None:
    """GET /api/onboarding/status, POST /api/repo/index, and multi-edge /api/graph work cleanly."""
    client, _repo = _make_client(tmp_path)

    st = client.get("/api/onboarding/status")
    assert st.status_code == 200
    assert st.json()["indexed"] is True
    assert st.json()["stats"]["topics"] == 5

    idx = client.post("/api/repo/index", json={})
    assert idx.status_code == 200
    assert idx.json()["indexed"] is True
    assert idx.json()["topics_count"] == 5

    g = client.get("/api/graph", params={"edge_type": "INCLUDES,CONREFS"})
    assert g.status_code == 200
    edge_types = {e["edge_type"] for e in g.json().get("edges", [])}
    assert edge_types.issubset({"INCLUDES", "CONREFS"})

    browse = client.get("/api/onboarding/browse", params={"path": str(_repo.parent)})
    assert browse.status_code == 200
    assert any(e["path"] == str(_repo.resolve()) for e in browse.json()["entries"])
    assert "workspace_root" in browse.json()

    empty_dir = tmp_path / "empty-non-dita"
    empty_dir.mkdir()
    empty_res = client.post("/api/onboarding/connect", json={"provider": "local", "local_path": str(empty_dir)})
    assert empty_res.status_code == 200
    assert empty_res.json()["connected"] is False
    assert empty_res.json()["empty_dita"] is True
    assert "No DITA files found" in empty_res.json()["warning"]

    bad_local = client.post("/api/onboarding/connect", json={"provider": "local", "local_path": str(tmp_path / "missing-dir")})
    assert bad_local.status_code == 400
    bad_gh = client.post("/api/onboarding/connect", json={"provider": "github", "repo_url": ""})
    assert bad_gh.status_code == 400

    alt_repo = tmp_path / "alt-docs"
    alt_repo.mkdir()
    (alt_repo / "hello.dita").write_text(
        '<!DOCTYPE topic PUBLIC "-//OASIS//DTD DITA Topic//EN" "topic.dtd">'
        '<topic id="hello"><title>Hello</title><body><p>Hi</p></body></topic>',
        encoding="utf-8",
    )
    # Security blocker #1: provider != "local" must ignore local_path and require repo_url
    gh_with_local = client.post(
        "/api/onboarding/connect",
        json={"provider": "github", "local_path": str(alt_repo)},
    )
    assert gh_with_local.status_code == 400
    assert client.get("/api/onboarding/status").json()["repo_path"] == str(empty_dir.resolve()) or client.get("/api/onboarding/status").json()["repo_path"] == str(_repo.resolve())

    # Security blocker #2: reject embedded credentials/tokens and disallowed transports; never echo secret
    for bad_url in (
        "https://ghp_secrettoken123@github.com/org/repo.git",
        "https://alice:s3cr3t@gitlab.com/org/repo.git",
        "file:///tmp/repo",
        "git://github.com/org/repo.git",
        "ssh://git@github.com/org/repo.git",
        "http://github.com/org/repo.git",
        "https://evil.example.com/org/repo.git",
    ):
        res_bad = client.post(
            "/api/onboarding/connect",
            json={"provider": "github", "repo_url": bad_url},
        )
        assert res_bad.status_code == 400, f"Expected 400 for {bad_url}, got {res_bad.status_code}"
        detail = res_bad.json().get("detail", "")
        assert "ghp_secrettoken123" not in detail
        assert "s3cr3t" not in detail

    ok_local = client.post("/api/onboarding/connect", json={"provider": "local", "local_path": str(alt_repo)})
    assert ok_local.status_code == 200
    assert ok_local.json()["connected"] is True
    assert ok_local.json()["topics_count"] == 1
    assert client.get("/api/onboarding/status").json()["repo_path"] == str(alt_repo.resolve())


def test_settings_rbac_bot_and_dita_ot_endpoints(tmp_path: Path) -> None:
    """GET/POST endpoints for RBAC, Bot (non-secret), and DITA-OT configs work cleanly."""
    client, _repo = _make_client(tmp_path)

    r_rbac = client.post(
        "/api/settings/rbac",
        json={"users": {"alice": "writer", "bob": "lead"}, "block_self_approval": True},
    )
    assert r_rbac.status_code == 200
    assert client.get("/api/settings/rbac").json()["users"]["bob"] == "lead"

    r_bot = client.post("/api/settings/bot", json={"max_pr_files": 40, "timeout_seconds": 90})
    assert r_bot.status_code == 200
    bot_data = client.get("/api/settings/bot").json()
    assert bot_data["max_pr_files"] == 40
    assert "GITHUB_WEBHOOK_SECRET" in bot_data["webhook_secret_env"]

    r_ot = client.post("/api/settings/dita-ot", json={"default_format": "html5", "timeout_seconds": 250})
    assert r_ot.status_code == 200
    assert client.get("/api/settings/dita-ot").json()["timeout_seconds"] == 250
