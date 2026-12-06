"""Phase 21 tests: V2.4 Multi-Repository Federation."""

from __future__ import annotations

from pathlib import Path
import shutil
from typing import Any

from fastapi.testclient import TestClient
import pytest

from docgraph.api import create_app
from docgraph.federation import (
    ATOMIC_UNSUPPORTED_WARNING,
    ApprovalRequiredError,
    FederationRegistry,
    PARTIAL_FAILURE_WARNING,
    execute_multi_repo_pr_step,
    load_repos_config,
    plan_multi_repo_pr,
)
from docgraph.graph import (
    GraphStore,
    make_federated_node_key,
    make_node_key,
    parse_federated_node_key,
)
from docgraph.indexer import index_repo

FIXTURES_PHASE21 = Path(__file__).resolve().parent / "fixtures" / "phase21"
EXAMPLES_FEDERATION_DEMO = Path(__file__).resolve().parents[1] / "examples" / "federation-demo"


def _copy_phase21_workspace(dest: Path) -> Path:
    """Copy the Phase 21 federation fixture workspace into tmp_path."""
    shutil.copytree(
        FIXTURES_PHASE21,
        dest,
        ignore=shutil.ignore_patterns(".docgraph", "__pycache__"),
    )
    return dest


def _copy_federation_demo(dest: Path) -> Path:
    """Copy examples/federation-demo into tmp_path so indexing never mutates examples/."""
    shutil.copytree(
        EXAMPLES_FEDERATION_DEMO,
        dest,
        ignore=shutil.ignore_patterns(".docgraph", "__pycache__"),
    )
    return dest


# ---------------------------------------------------------------------------
# 1. V1 Key Preservation & Federated Key
# ---------------------------------------------------------------------------


def test_v1_key_preservation_and_federated_key(tmp_path: Path) -> None:
    """V1 make_node_key is unchanged; make_federated_node_key adds repo prefix; V1 query works."""
    v1_key = make_node_key("install.dita", "NimbusX", "3.0")
    assert v1_key == "install.dita|NimbusX|3.0"

    fed_key = make_federated_node_key("repo-A", "install.dita", "NimbusX", "3.0")
    assert fed_key == "repo-A:install.dita|NimbusX|3.0"
    assert fed_key.startswith("repo-A:")
    assert fed_key.endswith(v1_key)

    assert parse_federated_node_key(fed_key) == ("repo-A", "install.dita", "NimbusX", "3.0")
    assert parse_federated_node_key(v1_key) == ("default", "install.dita", "NimbusX", "3.0")

    # Single-repo V1 index_repo + GraphStore.traverse on repo-A alone still returns V1 keys
    ws = _copy_phase21_workspace(tmp_path / "ws_v1")
    repo_a = ws / "repo-A"
    res = index_repo(repo_a)
    assert res.topics_count == 5
    assert res.maps_count == 1

    with GraphStore(repo_a / ".docgraph" / "docgraph.db") as store:
        traversal = store.traverse("install.dita|NimbusX|3.0", max_hops=2, direction="both")
        visited = set(traversal["visited_keys"])
        assert "install.dita|NimbusX|3.0" in visited
        assert "quickstart.dita|NimbusX|3.0" in visited
        assert "core-map.ditamap||" in visited
        assert all(not key.startswith("repo-A:") for key in visited)


# ---------------------------------------------------------------------------
# 2. Federation Graph & Cross-Repo Edges + API Endpoints
# ---------------------------------------------------------------------------


def test_federation_graph_cross_repo_edges_and_api(tmp_path: Path) -> None:
    """Indexing repo-A + repo-B creates cross-repo edge and serves federation API endpoints."""
    ws = _copy_phase21_workspace(tmp_path / "ws_graph")
    cfg_path = ws / "repos.yaml"

    repos = load_repos_config(cfg_path)
    assert [r.name for r in repos] == ["repo-A", "repo-B"]

    registry = FederationRegistry(config_path=cfg_path)
    idx_summary = registry.index_federation(full=True, strict=True)
    assert idx_summary["cross_repo_count"] >= 1
    assert idx_summary["repo_results"]["repo-A"]["status"] == "indexed"
    assert idx_summary["repo_results"]["repo-B"]["status"] == "indexed"

    cross_edges = idx_summary["cross_repo_edges"]
    conref_edges = [
        e
        for e in cross_edges
        if e["source_repo"] == "repo-A"
        and e["target_repo"] == "repo-B"
        and e["source_file"] == "install.dita"
        and e["target_file"] == "shared-warning.dita"
    ]
    assert conref_edges, f"Expected repo-A install.dita -> repo-B shared-warning.dita edge, got: {cross_edges}"
    assert conref_edges[0]["cross_repo"] is True
    assert conref_edges[0]["edge_type"] == "CONREFS"
    assert conref_edges[0]["target_element_id"] == "security-note"

    # Verify API endpoints with TestClient
    app = create_app(
        repo_path=ws / "repo-A",
        db_path=ws / "repo-A" / ".docgraph" / "docgraph.db",
        federation_config_path=cfg_path,
    )
    client = TestClient(app)

    repos_resp = client.get("/api/federation/repos")
    assert repos_resp.status_code == 200
    listed_names = [r["name"] for r in repos_resp.json()["repos"]]
    assert "repo-A" in listed_names
    assert "repo-B" in listed_names

    graph_resp = client.get("/api/federation/graph", params={"topic_id": "shared-warning", "depth": 2})
    assert graph_resp.status_code == 200
    graph_data = graph_resp.json()

    node_repos = {n["repo"] for n in graph_data["nodes"]}
    assert "repo-A" in node_repos
    assert "repo-B" in node_repos

    node_files = {(n["repo"], n["file_path"]) for n in graph_data["nodes"]}
    assert ("repo-B", "shared-warning.dita") in node_files
    assert ("repo-A", "install.dita") in node_files

    cross_graph_edges = [
        e
        for e in graph_data["edges"]
        if e.get("cross_repo") is True
        and e.get("source_repo") == "repo-A"
        and e.get("target_repo") == "repo-B"
    ]
    assert len(cross_graph_edges) >= 1
    assert any(e["source_file"] == "install.dita" and e["target_file"] == "shared-warning.dita" for e in cross_graph_edges)


# ---------------------------------------------------------------------------
# 3. Cross-Repo Impact & Multi-Repo PR Ordering
# ---------------------------------------------------------------------------


def test_cross_repo_impact_and_pr_ordering(tmp_path: Path) -> None:
    """Planning a change to repo-B/shared-warning.dita impacts repo-A and orders repo-B first."""
    ws = _copy_phase21_workspace(tmp_path / "ws_plan")
    cfg_path = ws / "repos.yaml"
    registry = FederationRegistry(config_path=cfg_path)
    registry.index_federation(full=True, strict=True)

    plan = plan_multi_repo_pr(
        {
            "change_id": "CHG-FED-001",
            "repo": "repo-B",
            "target_topic": "shared-warning.dita",
            "type": "content_update",
            "title": "Update root warning text",
        },
        registry=registry,
    )

    assert "repo-B" in plan.repo_files
    assert "repo-A" in plan.repo_files
    assert "shared-warning.dita" in plan.repo_files["repo-B"]
    assert "install.dita" in plan.repo_files["repo-A"]
    assert len(plan.repo_files["repo-A"]) == 5

    assert plan.order == ["repo-B", "repo-A"]
    assert plan.atomic is False
    assert plan.warning == ATOMIC_UNSUPPORTED_WARNING
    assert plan.warning == "Atomic multi-repo merge not supported in V2.4, merge in order shown"

    assert [s.repo for s in plan.pr_steps] == ["repo-B", "repo-A"]
    assert plan.pr_steps[0].step_number == 1
    assert plan.pr_steps[1].step_number == 2
    assert "repo-B" in plan.pr_steps[1].depends_on

    # Also verify POST /api/federation/plan endpoint
    app = create_app(
        repo_path=ws / "repo-A",
        db_path=ws / "repo-A" / ".docgraph" / "docgraph.db",
        federation_config_path=cfg_path,
    )
    client = TestClient(app)
    plan_resp = client.post(
        "/api/federation/plan",
        json={
            "change_id": "CHG-FED-API",
            "repo": "repo-B",
            "target_topic": "shared-warning.dita",
            "type": "content_update",
        },
    )
    assert plan_resp.status_code == 200
    body = plan_resp.json()
    assert body["order"] == ["repo-B", "repo-A"]
    assert "repo-A" in body["repo_files"]
    assert "repo-B" in body["repo_files"]
    assert body["warning"] == "Atomic multi-repo merge not supported in V2.4, merge in order shown"


# ---------------------------------------------------------------------------
# 4. Partial Failure Handling (PR 2 fails -> manual rollback warning)
# ---------------------------------------------------------------------------


def test_partial_failure_handling_on_pr2_failure(tmp_path: Path) -> None:
    """When PR 1 succeeds/merges and PR 2 fails, return manual rollback warning and steps."""
    ws = _copy_phase21_workspace(tmp_path / "ws_partial")
    cfg_path = ws / "repos.yaml"
    registry = FederationRegistry(config_path=cfg_path)
    registry.index_federation(full=True, strict=True)

    plan = plan_multi_repo_pr(
        {
            "change_id": "CHG-FED-FAIL",
            "repo": "repo-B",
            "target_topic": "shared-warning.dita",
        },
        registry=registry,
    )
    assert plan.order == ["repo-B", "repo-A"]

    # Approval gate check
    with pytest.raises(ApprovalRequiredError):
        execute_multi_repo_pr_step(plan, "repo-B", approval=False, registry=registry)

    # Execute PR 1 (repo-B) -> succeeds
    def _pr1_ok(repo_name: str, files: list[str]) -> dict[str, Any]:
        assert repo_name == "repo-B"
        assert "shared-warning.dita" in files
        return {
            "status": "merged",
            "pr_url": "https://github.com/org/repo-B/pull/101",
            "commit_sha": "abc1234",
        }

    res1 = execute_multi_repo_pr_step(
        plan,
        "repo-B",
        approval=True,
        executor=_pr1_ok,
        dry_run=True,
        registry=registry,
    )
    assert res1.status == "merged"
    assert res1.partial_failure is False
    assert res1.rollback_steps == []

    # Execute PR 2 (repo-A) -> fails via executor hook
    def _pr2_fail(repo_name: str, files: list[str]) -> dict[str, Any]:
        raise RuntimeError(f"Simulated branch protection failure for {repo_name}")

    res2 = execute_multi_repo_pr_step(
        plan,
        "repo-A",
        approval=True,
        executor=_pr2_fail,
        dry_run=True,
        registry=registry,
    )
    assert res2.status == "failed"
    assert res2.partial_failure is True
    assert PARTIAL_FAILURE_WARNING in res2.warning
    assert "PR 1 merged, PR 2 failed - manual rollback needed" in res2.warning
    assert len(res2.rollback_steps) > 0
    assert any("repo-B" in step for step in res2.rollback_steps)

    # Also verify POST /api/federation/execute approval + partial failure over HTTP
    app = create_app(
        repo_path=ws / "repo-A",
        db_path=ws / "repo-A" / ".docgraph" / "docgraph.db",
        federation_config_path=cfg_path,
    )
    client = TestClient(app)

    plan_resp = client.post(
        "/api/federation/plan",
        json={"repo": "repo-B", "target_topic": "shared-warning.dita"},
    )
    assert plan_resp.status_code == 200
    plan_id = plan_resp.json()["plan_id"]

    unapproved = client.post(
        "/api/federation/execute",
        json={"plan_id": plan_id, "repo_name": "repo-B", "approval": False},
    )
    assert unapproved.status_code == 403

    exec1 = client.post(
        "/api/federation/execute",
        json={
            "plan_id": plan_id,
            "repo_name": "repo-B",
            "approval": True,
            "dry_run": True,
            "mark_merged": True,
        },
    )
    assert exec1.status_code == 200
    assert exec1.json()["status"] == "merged"

    exec2 = client.post(
        "/api/federation/execute",
        json={
            "plan_id": plan_id,
            "repo_name": "repo-A",
            "approval": True,
            "dry_run": True,
            "simulate_failure": True,
        },
    )
    assert exec2.status_code == 200
    exec2_data = exec2.json()
    assert exec2_data["status"] == "failed"
    assert exec2_data["partial_failure"] is True
    assert "PR 1 merged, PR 2 failed - manual rollback needed" in exec2_data["warning"]
    assert len(exec2_data["rollback_steps"]) > 0


# ---------------------------------------------------------------------------
# 5. 2-Repo Demo Smoke Test (examples/federation-demo/)
# ---------------------------------------------------------------------------


def test_examples_federation_demo_smoke(tmp_path: Path) -> None:
    """examples/federation-demo/ indexes cleanly in tmp_path and yields docs-core -> docs-components edge."""
    assert (EXAMPLES_FEDERATION_DEMO / "repos.yaml").is_file()
    demo_ws = _copy_federation_demo(tmp_path / "federation-demo")
    cfg_path = demo_ws / "repos.yaml"

    repos = load_repos_config(cfg_path)
    assert {r.name for r in repos} == {"docs-core", "docs-components"}

    registry = FederationRegistry(config_path=cfg_path)
    summary = registry.index_federation(full=True, strict=True)
    assert summary["repo_results"]["docs-core"]["status"] == "indexed"
    assert summary["repo_results"]["docs-components"]["status"] == "indexed"
    assert summary["cross_repo_count"] >= 1

    cross_edges = [
        e
        for e in summary["cross_repo_edges"]
        if e["cross_repo"] is True
        and e["source_repo"] == "docs-core"
        and e["target_repo"] == "docs-components"
    ]
    assert len(cross_edges) >= 1

    plan = plan_multi_repo_pr(
        {"repo": "docs-components", "target_topic": "shared-warning.dita"},
        registry=registry,
    )
    assert "docs-components" in plan.repo_files
    assert "docs-core" in plan.repo_files
    assert plan.order == ["docs-components", "docs-core"]
