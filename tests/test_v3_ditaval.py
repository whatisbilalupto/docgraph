"""Tests for DocGraph V3 Phase 1 (V3-1): DITAVAL & SubjectScheme Taxonomy Validation."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil

from fastapi.testclient import TestClient
import pytest

from docgraph.api.main import create_app
from docgraph.ditaval import (
    DitavalProfile,
    DitavalRule,
    DitavalStore,
    filter_impact,
    is_visible,
    parse_ditaval,
    parse_subject_scheme,
    validate_taxonomy,
)
from docgraph.graph.store import GraphStore
from docgraph.indexer.indexer import index_repo

FIXTURES_V3 = Path(__file__).parent / "fixtures" / "v3"
MOCK_DITA_OT_DIR = Path(__file__).parent / "fixtures" / "phase18" / "mock_dita_ot"


def _write_topic(
    path: Path,
    topic_id: str,
    title: str,
    *,
    body: str = "<p>NimbusX guide content.</p>",
    product: str = "",
    prodname: str | None = None,
    platform: str = "",
    audience: str = "",
    version: str = "2.0",
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    attrs = [f'id="{topic_id}"']
    if product:
        attrs.append(f'product="{product}"')
    if platform:
        attrs.append(f'platform="{platform}"')
    if audience:
        attrs.append(f'audience="{audience}"')

    eff_prodname = prodname if prodname is not None else product
    prod_meta = (
        f'<prodinfo><prodname>{eff_prodname}</prodname><vrmlist><vrm version="{version}"/></vrmlist></prodinfo>'
        if eff_prodname or version
        else ""
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<topic {" ".join(attrs)}>\n'
        f"  <title>{title}</title>\n"
        f"  <prolog><metadata>{prod_meta}</metadata></prolog>\n"
        f"  <body>\n    {body}\n  </body>\n"
        "</topic>\n"
    )
    path.write_text(xml, encoding="utf-8")
    return path


def _write_map(path: Path, map_id: str, title: str, topic_hrefs: list[str], *, product: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    map_attr = f' product="{product}"' if product else ""
    refs = "\n  ".join(f'<topicref href="{href}"/>' for href in topic_hrefs)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<map id="{map_id}"{map_attr}>\n'
        f"  <title>{title}</title>\n"
        f"  {refs}\n"
        "</map>\n"
    )
    path.write_text(xml, encoding="utf-8")
    return path


def test_parse_ditaval_include_exclude() -> None:
    profile = parse_ditaval(FIXTURES_V3 / "cloud-starter.ditaval")

    assert profile.name == "cloud-starter"
    assert len(profile.rules) == 2
    assert profile.conditions["exclude"]["product"] == ["enterprise"]
    assert profile.conditions["include"]["product"] == ["cloud"]


def test_parse_subject_scheme() -> None:
    schemes = parse_subject_scheme(FIXTURES_V3 / "subjectScheme.ditamap")

    assert len(schemes) == 1
    assert schemes[0].attribute == "product"
    assert schemes[0].allowed_values == ["enterprise", "cloud", "starter"]


def test_evaluator_no_attrs_visible() -> None:
    profile = parse_ditaval(FIXTURES_V3 / "cloud-starter.ditaval")

    assert is_visible({}, profile) is True
    assert is_visible({"id": "intro", "title": "Overview"}, profile) is True


def test_evaluator_product_match() -> None:
    cloud_starter = parse_ditaval(FIXTURES_V3 / "cloud-starter.ditaval")
    enterprise = DitavalProfile(
        name="enterprise",
        rules=[
            DitavalRule(att="product", val="enterprise", action="include"),
            DitavalRule(att="product", val="cloud", action="exclude"),
        ],
    )

    assert is_visible({"product": "enterprise"}, enterprise) is True
    assert is_visible({"product": "enterprise"}, cloud_starter) is False
    assert is_visible({"product": "cloud"}, cloud_starter) is True


def test_evaluator_multi_value() -> None:
    cloud_starter = parse_ditaval(FIXTURES_V3 / "cloud-starter.ditaval")

    assert is_visible({"product": "enterprise cloud"}, cloud_starter) is True


def test_evaluator_exclude_wins() -> None:
    # Conflicting rules on same attribute/value -> exclude wins
    conflicting = DitavalProfile(
        name="conflict-test",
        rules=[
            DitavalRule(att="product", val="enterprise", action="include"),
            DitavalRule(att="product", val="enterprise", action="exclude"),
        ],
    )
    assert is_visible({"product": "enterprise"}, conflicting) is False

    # Across multiple attributes -> exclude on any attribute wins
    multi_attr = DitavalProfile(
        name="multi-attr",
        rules=[
            DitavalRule(att="product", val="cloud", action="include"),
            DitavalRule(att="audience", val="internal", action="exclude"),
        ],
    )
    assert is_visible({"product": "cloud", "audience": "internal"}, multi_attr) is False


def test_taxonomy_valid(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    shutil.copy2(FIXTURES_V3 / "subjectScheme.ditamap", repo / "subjectScheme.ditamap")
    _write_topic(repo / "cloud.dita", "t-cloud", "Cloud Setup", product="cloud")
    _write_topic(repo / "ent.dita", "t-ent", "Enterprise Setup", product="enterprise")

    report = validate_taxonomy(repo)
    assert report.valid is True
    assert report.schemes_checked == 1
    assert report.violations == []


def test_taxonomy_invalid_with_suggestion(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    shutil.copy2(FIXTURES_V3 / "subjectScheme.ditamap", repo / "subjectScheme.ditamap")
    _write_topic(repo / "typo.dita", "t-typo", "Typo Topic", product="enterprize")

    client = TestClient(create_app(repo_path=repo, db_path=repo / ".docgraph" / "docgraph.db"))
    resp = client.post("/api/taxonomy/validate", json={"repo_id": 1})
    assert resp.status_code == 200
    data = resp.json()
    assert data["valid"] is False
    assert len(data["violations"]) == 1
    violation = data["violations"][0]
    assert violation["topic_id"] == "t-typo"
    assert violation["attribute"] == "product"
    assert violation["value"] == "enterprize"
    assert violation["suggestion"] == "enterprise"


def test_taxonomy_no_scheme_skips(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _write_topic(repo / "anything.dita", "t-any", "Custom Product", product="arbitrary-sku")

    report = validate_taxonomy(repo)
    assert report.valid is True
    assert report.schemes_checked == 0
    assert report.violations == []


def test_filtered_impact_excludes(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db_path = repo / ".docgraph" / "docgraph.db"
    ditaval_dir = repo / "profiles"
    ditaval_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(FIXTURES_V3 / "cloud-starter.ditaval", ditaval_dir / "cloud-starter.ditaval")

    # Seed Enterprise profile as id=1 and Cloud Starter profile as id=2
    ent_ditaval = ditaval_dir / "enterprise.ditaval"
    ent_ditaval.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<val><prop att="product" val="enterprise" action="include"/></val>\n',
        encoding="utf-8",
    )

    # 5 topics in NimbusX 2.0 impacted by `nimbusx-cli` command change: 2 visible (cloud + untagged), 3 excluded (enterprise)
    _write_topic(
        repo / "c1.dita",
        "c1",
        "Cloud Install",
        product="cloud",
        prodname="nimbusx",
        body="<p>Run <cmdname>nimbusx-cli</cmdname> now.</p>",
    )
    _write_topic(
        repo / "c2.dita",
        "c2",
        "Common Quickstart",
        product="",
        prodname="nimbusx",
        body="<p>Run <cmdname>nimbusx-cli</cmdname> quickly.</p>",
    )
    for idx in (1, 2, 3):
        _write_topic(
            repo / f"e{idx}.dita",
            f"e{idx}",
            f"Enterprise Guide {idx}",
            product="enterprise",
            prodname="nimbusx",
            body="<p>Run <cmdname>nimbusx-cli</cmdname> on cluster.</p>",
        )
    _write_map(
        repo / "guide.ditamap",
        "guide-map",
        "All Guides",
        ["c1.dita", "c2.dita", "e1.dita", "e2.dita", "e3.dita"],
    )

    index_repo(repo, db_path=db_path)

    client = TestClient(create_app(repo_path=repo, db_path=db_path))
    p1 = client.post("/api/ditaval/parse", json={"repo_id": 1, "file_path": "profiles/enterprise.ditaval"})
    p2 = client.post("/api/ditaval/parse", json={"repo_id": 1, "file_path": "profiles/cloud-starter.ditaval"})
    assert p1.status_code == 200
    assert p2.status_code == 200
    profile_id = p2.json()["profile_id"]
    assert profile_id == 2

    resp = client.post(
        f"/api/impact?ditaval_profile_id={profile_id}",
        json={
            "change": {
                "change_id": "CHG-FILTER-TEST",
                "type": "command_change",
                "product": "nimbusx",
                "version": "2.0",
                "old_command": "nimbusx-cli",
                "new_command": "nimbusx",
                "target_topics": ["c1.dita", "c2.dita", "e1.dita", "e2.dita", "e3.dita"],
            }
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["global_impact"]) == 5
    assert len(data["filtered_impact"]) == 2
    assert len(data["excluded_by_filter"]) == 3
    assert {t["id"] for t in data["filtered_impact"]} == {"c1", "c2"}
    assert {t["id"] for t in data["excluded_by_filter"]} == {"e1", "e2", "e3"}


def test_health_broken_only_in_profile(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db_path = repo / ".docgraph" / "docgraph.db"
    ditaval_dir = repo / "profiles"
    ditaval_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(FIXTURES_V3 / "cloud-starter.ditaval", ditaval_dir / "cloud-starter.ditaval")

    ent_ditaval = ditaval_dir / "enterprise.ditaval"
    ent_ditaval.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<val><prop att="product" val="enterprise" action="include"/><prop att="product" val="cloud" action="include"/></val>\n',
        encoding="utf-8",
    )

    # Cloud topic references an enterprise-only topic without conditional filtering on the xref
    _write_topic(
        repo / "cloud-home.dita",
        "cloud-home",
        "Cloud Home",
        product="cloud",
        body='<p>See <xref href="ent-sso.dita">SSO Setup</xref>.</p>',
    )
    _write_topic(
        repo / "ent-sso.dita",
        "ent-sso",
        "Enterprise SSO",
        product="enterprise",
        body="<p>Enterprise SAML configuration.</p>",
    )
    _write_map(repo / "main.ditamap", "main-map", "Main Map", ["cloud-home.dita", "ent-sso.dita"])

    index_repo(repo, db_path=db_path)

    client = TestClient(create_app(repo_path=repo, db_path=db_path))
    p_ent = client.post("/api/ditaval/parse", json={"repo_id": 1, "file_path": "profiles/enterprise.ditaval"})
    p_cloud = client.post("/api/ditaval/parse", json={"repo_id": 1, "file_path": "profiles/cloud-starter.ditaval"})
    ent_id = p_ent.json()["profile_id"]
    cloud_id = p_cloud.json()["profile_id"]

    # Enterprise profile -> valid (0 broken_only_in_profile)
    r_ent = client.post(f"/api/health?ditaval_profile_id={ent_id}")
    assert r_ent.status_code == 200
    assert r_ent.json()["broken_links_global"] == []
    assert r_ent.json()["broken_only_in_profile"] == []

    # Cloud Starter profile -> target ent-sso.dita excluded -> broken ONLY in Cloud Starter
    r_cloud = client.post(f"/api/health?ditaval_profile_id={cloud_id}")
    assert r_cloud.status_code == 200
    c_data = r_cloud.json()
    assert c_data["broken_links_global"] == []
    assert len(c_data["broken_links_in_profile"]) >= 1
    assert len(c_data["broken_only_in_profile"]) >= 1
    assert any(
        "ent-sso.dita" in str(item.get("target") or "")
        for item in c_data["broken_only_in_profile"]
    )


def test_impact_backward_compat(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db_path = repo / ".docgraph" / "docgraph.db"
    _write_topic(
        repo / "intro.dita",
        "intro",
        "Intro",
        product="nimbusx",
        version="2.0",
        body="<p>Legacy <cmdname>nimbusx-cli</cmdname> command.</p>",
    )
    index_repo(repo, db_path=db_path)

    client = TestClient(create_app(repo_path=repo, db_path=db_path))
    resp = client.post(
        "/api/impact",
        json={
            "change": {
                "change_id": "CHG-COMPAT-1",
                "type": "command_change",
                "product": "nimbusx",
                "version": "2.0",
                "old_command": "nimbusx-cli",
                "new_command": "nimbusx",
            }
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "impacted_topics" in data
    assert "total_impacted" in data
    assert "filtered_impact" not in data


def test_ditaval_profiles_crud(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    db_path = repo / ".docgraph" / "docgraph.db"
    shutil.copy2(FIXTURES_V3 / "cloud-starter.ditaval", repo / "cloud-starter.ditaval")

    client = TestClient(create_app(repo_path=repo, db_path=db_path))
    create_resp = client.post(
        "/api/ditaval/parse",
        json={"repo_id": 1, "file_path": "cloud-starter.ditaval"},
    )
    assert create_resp.status_code == 200
    created = create_resp.json()
    assert created["profile_id"] == 1
    assert created["conditions"]["exclude"]["product"] == ["enterprise"]

    list_resp = client.get("/api/ditaval/profiles?repo_id=1")
    assert list_resp.status_code == 200
    profiles = list_resp.json()
    assert len(profiles) == 1
    assert profiles[0]["id"] == 1
    assert profiles[0]["name"] == "cloud-starter"
    assert profiles[0]["file_path"] == "cloud-starter.ditaval"
    assert profiles[0]["conditions"]["include"]["product"] == ["cloud"]

    # Direct DitavalStore verification
    store = DitavalStore(db_path)
    assert store.get_profile(1) is not None
    assert store.delete_profile(1) is True
    assert store.list_profiles(1) == []


def test_build_with_ditaval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    db_path = repo / ".docgraph" / "docgraph.db"
    ditaval_dir = repo / "profiles"
    ditaval_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(FIXTURES_V3 / "cloud-starter.ditaval", ditaval_dir / "cloud-starter.ditaval")
    (ditaval_dir / "enterprise.ditaval").write_text(
        '<?xml version="1.0" encoding="UTF-8"?><val><prop att="product" val="enterprise" action="include"/></val>\n',
        encoding="utf-8",
    )

    _write_topic(repo / "cloud.dita", "cloud-t", "Cloud Guide", product="cloud")
    _write_map(repo / "guide.ditamap", "guide", "Guide Map", ["cloud.dita"])
    index_repo(repo, db_path=db_path)

    log_file = tmp_path / "mock-dita.jsonl"
    monkeypatch.setenv("DITA_OT_HOME", str(MOCK_DITA_OT_DIR.resolve()))
    monkeypatch.setenv("DITA_OT_MOCK", "false")
    monkeypatch.setenv("MOCK_DITA_LOG", str(log_file))

    client = TestClient(create_app(repo_path=repo, db_path=db_path))
    client.post("/api/ditaval/parse", json={"repo_id": 1, "file_path": "profiles/enterprise.ditaval"})
    p2 = client.post("/api/ditaval/parse", json={"repo_id": 1, "file_path": "profiles/cloud-starter.ditaval"})
    profile_id = p2.json()["profile_id"]
    assert profile_id == 2

    build_resp = client.post(
        f"/api/build?ditaval_profile_id={profile_id}",
        json={"map": "guide.ditamap", "format": "html5"},
    )
    assert build_resp.status_code == 200
    bdata = build_resp.json()
    assert bdata["status"] == "success"
    assert any(arg.startswith("--filter=") and "cloud-starter.ditaval" in arg for arg in bdata["command"])

    logged = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(logged) == 1
    assert any(arg.startswith("--filter=") and "cloud-starter.ditaval" in arg for arg in logged[0]["argv"])


def test_v1_v2_regression(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db_path = repo / ".docgraph" / "docgraph.db"
    _write_topic(repo / "a.dita", "topic-a", "Topic A", product="nimbusx", version="2.0")
    _write_map(repo / "map.ditamap", "map-a", "Map A", ["a.dita"], product="nimbusx")
    index_repo(repo, db_path=db_path)

    with GraphStore(db_path) as store:
        assert len(store.get_topics()) == 1
        assert len(store.get_maps()) == 1

    client = TestClient(create_app(repo_path=repo, db_path=db_path))
    health_resp = client.get("/api/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["counts"]["orphans"] == 0

    topics_resp = client.get("/api/topics")
    assert topics_resp.status_code == 200
    assert len(topics_resp.json()["topics"]) == 1
