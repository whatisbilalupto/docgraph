"""Phase 16 tests: V2.0 Automated Topic Split & Merge (AST refactoring, CLI, API, Dashboard)."""

from __future__ import annotations

import hashlib
import inspect
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

from fastapi.testclient import TestClient
from lxml import etree
import pytest
from typer.testing import CliRunner

from docgraph.api import create_app
from docgraph.cli.main import app as cli_app
from docgraph.indexer.indexer import index_repo
from docgraph.parser import ParsedTopic, safe_parse_dita_file

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_PHASE16 = Path(__file__).resolve().parent / "fixtures" / "phase16"
SPLIT_FIXTURE_DIR = FIXTURES_PHASE16 / "split"
MERGE_FIXTURE_DIR = FIXTURES_PHASE16 / "merge"
DASHBOARD_DIR = REPO_ROOT / "dashboard"
DASHBOARD_SRC = DASHBOARD_DIR / "src"
DASHBOARD_DIST = DASHBOARD_DIR / "dist"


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


def _parse_xml(path: Path) -> etree._Element:
    """Parse an XML file securely and return its root element."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, dtd_validation=False)
    return etree.fromstring(path.read_bytes(), parser=parser)


def _topicref_hrefs(map_path: Path) -> list[str]:
    """Return ordered list of @href values from <topicref> elements in a map."""
    root = _parse_xml(map_path)
    hrefs: list[str] = []
    for el in root.iter():
        if isinstance(el.tag, str) and etree.QName(el.tag).localname == "topicref":
            href = (el.attrib.get("href") or "").strip()
            if href:
                hrefs.append(href)
    return hrefs


def _xref_hrefs(topic_path: Path) -> list[str]:
    """Return ordered list of @href values from <xref> elements in a topic."""
    root = _parse_xml(topic_path)
    hrefs: list[str] = []
    for el in root.iter():
        if isinstance(el.tag, str) and etree.QName(el.tag).localname == "xref":
            href = (el.attrib.get("href") or "").strip()
            if href:
                hrefs.append(href)
    return hrefs


def _conref_values(topic_path: Path) -> list[str]:
    """Return ordered list of @conref values from elements in a topic."""
    root = _parse_xml(topic_path)
    values: list[str] = []
    for el in root.iter():
        if isinstance(el.tag, str):
            val = (el.attrib.get("conref") or "").strip()
            if val:
                values.append(val)
    return values


def _section_ids(topic_path: Path) -> list[str]:
    """Return ordered list of @id attributes on <section> elements in a topic."""
    root = _parse_xml(topic_path)
    ids: list[str] = []
    for el in root.iter():
        if isinstance(el.tag, str) and etree.QName(el.tag).localname == "section":
            sec_id = (el.attrib.get("id") or "").strip()
            if sec_id:
                ids.append(sec_id)
    return ids


def _author_texts(topic_path: Path) -> list[str]:
    """Return text values of <author> elements inside <prolog>."""
    root = _parse_xml(topic_path)
    authors: list[str] = []
    for el in root.iter():
        if isinstance(el.tag, str) and etree.QName(el.tag).localname == "author":
            text = " ".join("".join(el.itertext()).split())
            if text:
                authors.append(text)
    return authors


def _othermeta_map(topic_path: Path) -> dict[str, str]:
    """Return {name: content} for all <othermeta> elements in a topic."""
    root = _parse_xml(topic_path)
    meta: dict[str, str] = {}
    for el in root.iter():
        if isinstance(el.tag, str) and etree.QName(el.tag).localname == "othermeta":
            name = (el.attrib.get("name") or "").strip()
            if name:
                meta[name] = (el.attrib.get("content") or "").strip()
    return meta


def _prepare_split_repo(tmp_path: Path, name: str = "split-repo") -> Path:
    """Copy split fixtures into tmp_path and index the repository."""
    repo = tmp_path / name
    shutil.copytree(SPLIT_FIXTURE_DIR, repo)
    db_path = repo / ".docgraph" / "docgraph.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    index_repo(repo, db_path=db_path)
    return repo


def _prepare_merge_repo(tmp_path: Path, name: str = "merge-repo") -> Path:
    """Copy merge fixtures into tmp_path and index the repository."""
    repo = tmp_path / name
    shutil.copytree(MERGE_FIXTURE_DIR, repo)
    db_path = repo / ".docgraph" / "docgraph.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    index_repo(repo, db_path=db_path)
    return repo


# ---------------------------------------------------------------------------
# 0. Module export contract
# ---------------------------------------------------------------------------


def test_refactor_module_exports() -> None:
    """docgraph.refactor exports all required Phase 16 classes, errors, and functions."""
    import docgraph.refactor as refactor

    expected = [
        "InvalidSplitPlanError",
        "MergeBlockedError",
        "SplitPlan",
        "SplitResult",
        "MergePlan",
        "MergeResult",
        "load_split_plan",
        "load_merge_plan",
        "split_topic",
        "merge_topics",
    ]
    for name in expected:
        assert hasattr(refactor, name), f"docgraph.refactor must export '{name}'"


# ---------------------------------------------------------------------------
# 1. Split happy-path test
# ---------------------------------------------------------------------------


def test_split_topic_happy_path(tmp_path: Path) -> None:
    """Splitting huge-topic.dita preserves prolog, updates maps, rewrites section xrefs, flags whole xrefs, updates conref, and writes split-report.md."""
    from docgraph.refactor import SplitPlan, SplitResult, load_split_plan, split_topic

    repo = _prepare_split_repo(tmp_path)
    plan = load_split_plan(repo / "split-plan.yaml")
    assert isinstance(plan, SplitPlan)

    result = split_topic(repo, plan, approved=True)
    assert isinstance(result, SplitResult)

    topic_a_path = repo / "topic-A.dita"
    topic_b_path = repo / "topic-B.dita"
    assert topic_a_path.is_file(), "topic-A.dita must be created"
    assert topic_b_path.is_file(), "topic-B.dita must be created"

    # Sections distributed accurately
    assert _section_ids(topic_a_path) == ["sec-1", "sec-2", "sec-3", "sec-4", "sec-5"]
    assert _section_ids(topic_b_path) == ["sec-6", "sec-7", "sec-8", "sec-9", "sec-10"]

    # <prolog> metadata preserved in both new topics with unique topic IDs
    parsed_a, err_a = safe_parse_dita_file(topic_a_path, root_dir=repo)
    parsed_b, err_b = safe_parse_dita_file(topic_b_path, root_dir=repo)
    assert err_a is None and isinstance(parsed_a, ParsedTopic)
    assert err_b is None and isinstance(parsed_b, ParsedTopic)

    assert parsed_a.id and parsed_b.id
    assert parsed_a.id != parsed_b.id
    assert parsed_a.id != "huge_topic" and parsed_b.id != "huge_topic"

    for tpath, parsed in [(topic_a_path, parsed_a), (topic_b_path, parsed_b)]:
        assert parsed.product == "NimbusX"
        assert str(parsed.version) == "3.0"
        assert parsed.audience == "admin"
        assert "Docs Team" in _author_texts(tpath)

    # Both active maps replace huge-topic.dita with topic-A.dita and topic-B.dita in exact position
    assert _topicref_hrefs(repo / "map_a.ditamap") == [
        "intro.dita",
        "topic-A.dita",
        "topic-B.dita",
        "outro.dita",
        "ref_sec7_1.dita",
        "ref_whole_1.dita",
        "conref_consumer.dita",
    ]
    assert _topicref_hrefs(repo / "map_b.ditamap") == [
        "intro.dita",
        "topic-A.dita",
        "topic-B.dita",
        "ref_sec7_2.dita",
        "ref_whole_2.dita",
        "ref_whole_3.dita",
        "outro.dita",
    ]

    # 2 xrefs to sec-7 now point to topic-B.dita#<topic_b_id>/sec-7
    expected_sec7_href = f"topic-B.dita#{parsed_b.id}/sec-7"
    assert _xref_hrefs(repo / "ref_sec7_1.dita") == [expected_sec7_href]
    assert _xref_hrefs(repo / "ref_sec7_2.dita") == [expected_sec7_href]

    # 3 xrefs to whole huge-topic.dita are flagged and NOT auto-fixed
    for fname in ("ref_whole_1.dita", "ref_whole_2.dita", "ref_whole_3.dita"):
        assert _xref_hrefs(repo / fname) == ["huge-topic.dita"], (
            f"Whole-topic xref in {fname} must NOT be auto-fixed"
        )
    assert len(result.xrefs_flagged) == 3

    # @conref to sec-3 updated to topic-A.dita#<topic_a_id>/sec-3 and recorded
    expected_conref = f"topic-A.dita#{parsed_a.id}/sec-3"
    assert _conref_values(repo / "conref_consumer.dita") == [expected_conref]
    assert len(result.conrefs_updated) == 1
    assert len(result.conref_warnings) >= 1

    # split-report.md exists and documents old->new mapping, xref rewrites, and flagged xrefs
    report_path = repo / "split-report.md"
    assert report_path.is_file(), "split-report.md must be created in repository root"
    report_text = report_path.read_text(encoding="utf-8")
    assert "huge-topic.dita" in report_text
    assert "topic-A.dita" in report_text
    assert "topic-B.dita" in report_text
    assert "sec-7" in report_text
    assert "ref_whole_1.dita" in report_text


# ---------------------------------------------------------------------------
# 2. Invalid split plan -> STOP, no changes
# ---------------------------------------------------------------------------


def test_split_invalid_plan_stops_with_no_file_changes(tmp_path: Path) -> None:
    """Split plan referencing nonexistent element ID sec-99 raises InvalidSplitPlanError and leaves all files untouched."""
    from docgraph.refactor import InvalidSplitPlanError, load_split_plan, split_topic

    repo = _prepare_split_repo(tmp_path, name="split-invalid-repo")
    before_hashes = _snapshot_tree_hashes(repo)

    plan = load_split_plan(repo / "split-plan-invalid.yaml")
    with pytest.raises(InvalidSplitPlanError) as exc_info:
        split_topic(repo, plan, approved=True)

    assert "sec-99" in str(exc_info.value)
    assert _snapshot_tree_hashes(repo) == before_hashes


# ---------------------------------------------------------------------------
# 3. Merge happy-path test
# ---------------------------------------------------------------------------


def test_merge_topics_happy_path(tmp_path: Path) -> None:
    """Merging duplicate-B.dita -> duplicate-A.dita rewrites 10 xrefs, deprecates with redirect-to, archives, dedupes maps, and writes merge-report.md."""
    from docgraph.refactor import MergePlan, MergeResult, load_merge_plan, merge_topics

    repo = _prepare_merge_repo(tmp_path)
    plan = load_merge_plan(repo / "merge-plan.yaml")
    assert isinstance(plan, MergePlan)

    kwargs: dict[str, Any] = {"approved": True}
    if "redirect" in inspect.signature(merge_topics).parameters:
        kwargs["redirect"] = True

    result = merge_topics(repo, plan, **kwargs)
    assert isinstance(result, MergeResult)

    # All 10 incoming xrefs across consumer_1..5 now point to duplicate-A.dita
    rewritten_count = 0
    for idx in range(1, 6):
        hrefs = _xref_hrefs(repo / f"consumer_{idx}.dita")
        assert len(hrefs) == 2
        for href in hrefs:
            assert href == "duplicate-A.dita"
            rewritten_count += 1
    assert rewritten_count == 10

    # duplicate-B.dita is NOT deleted, gets status="deprecated" + <othermeta name="redirect-to" content="duplicate_a"/>
    dup_b_path = repo / "duplicate-B.dita"
    assert dup_b_path.is_file(), "duplicate-B.dita must NOT be deleted when redirect=True"
    dup_b_root = _parse_xml(dup_b_path)
    othermeta = _othermeta_map(dup_b_path)
    assert dup_b_root.attrib.get("status") == "deprecated" or othermeta.get("status") == "deprecated"
    assert othermeta.get("redirect-to") == "duplicate_a"

    # duplicate-B.dita added to an archive map
    archive_maps = sorted(repo.glob("archive*.ditamap"))
    assert archive_maps, "An archive map containing duplicate-B.dita must be created or updated"
    archive_hrefs = [href for amap in archive_maps for href in _topicref_hrefs(amap)]
    assert "duplicate-B.dita" in archive_hrefs

    # Active maps remove duplicate-B.dita and contain duplicate-A.dita exactly once
    for map_name in ("guide_1.ditamap", "guide_2.ditamap"):
        hrefs = _topicref_hrefs(repo / map_name)
        assert "duplicate-B.dita" not in hrefs, f"{map_name} must remove duplicate-B.dita"
        assert hrefs.count("duplicate-A.dita") == 1, f"{map_name} must contain duplicate-A.dita once"

    # merge-report.md generated with accurate counts
    report_path = repo / "merge-report.md"
    assert report_path.is_file(), "merge-report.md must be created in repository root"
    report_text = report_path.read_text(encoding="utf-8")
    assert "duplicate-B.dita" in report_text
    assert "duplicate-A.dita" in report_text
    assert "10" in report_text


# ---------------------------------------------------------------------------
# 4. Merge BLOCK on missing conref element ID
# ---------------------------------------------------------------------------


def test_merge_blocked_on_missing_conref_element_id(tmp_path: Path) -> None:
    """Incoming conref to #duplicate_b/only_in_b missing from duplicate-A.dita raises MergeBlockedError and leaves ALL files untouched."""
    from docgraph.refactor import MergeBlockedError, load_merge_plan, merge_topics

    repo = _prepare_merge_repo(tmp_path, name="merge-blocked-repo")
    (repo / "conref_only_in_b.dita").write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE topic PUBLIC "-//OASIS//DTD DITA Topic//EN" "topic.dtd">
<topic id="conref_only_in_b">
  <title>Legacy UDP Consumer</title>
  <body>
    <note id="bad_conref" conref="duplicate-B.dita#duplicate_b/only_in_b"/>
  </body>
</topic>
""",
        encoding="utf-8",
    )
    index_repo(repo, db_path=repo / ".docgraph" / "docgraph.db")

    before_hashes = _snapshot_tree_hashes(repo)
    plan = load_merge_plan(repo / "merge-plan.yaml")

    kwargs: dict[str, Any] = {"approved": True}
    if "redirect" in inspect.signature(merge_topics).parameters:
        kwargs["redirect"] = True

    with pytest.raises(MergeBlockedError) as exc_info:
        merge_topics(repo, plan, **kwargs)

    assert "only_in_b" in str(exc_info.value)
    assert _snapshot_tree_hashes(repo) == before_hashes


# ---------------------------------------------------------------------------
# 5a. CLI tests (`docgraph split` & `docgraph merge`)
# ---------------------------------------------------------------------------


def test_cli_split_requires_approve_unless_dry_run(tmp_path: Path) -> None:
    """`docgraph split` requires --approve unless --dry-run is supplied."""
    repo = _prepare_split_repo(tmp_path, name="cli-split-repo")
    db_path = repo / ".docgraph" / "docgraph.db"
    plan_path = repo / "split-plan.yaml"
    runner = CliRunner()

    before_hashes = _snapshot_tree_hashes(repo)

    # Without --approve and without --dry-run -> rejected, no changes
    unapproved = runner.invoke(
        cli_app,
        ["split", "--plan", str(plan_path), "--repo", str(repo), "--db", str(db_path)],
    )
    assert unapproved.exit_code != 0
    assert _snapshot_tree_hashes(repo) == before_hashes

    # With --dry-run (without --approve) -> succeeds, no changes
    dry = runner.invoke(
        cli_app,
        ["split", "--plan", str(plan_path), "--repo", str(repo), "--db", str(db_path), "--dry-run", "--json"],
    )
    assert dry.exit_code == 0, f"CLI split --dry-run failed: {dry.output}"
    assert _snapshot_tree_hashes(repo) == before_hashes

    # With --approve -> succeeds and writes split artifacts
    approved = runner.invoke(
        cli_app,
        ["split", "--plan", str(plan_path), "--repo", str(repo), "--db", str(db_path), "--approve", "--json"],
    )
    assert approved.exit_code == 0, f"CLI split --approve failed: {approved.output}"
    payload = json.loads(approved.stdout)
    assert isinstance(payload, dict)
    assert (repo / "topic-A.dita").is_file()
    assert (repo / "topic-B.dita").is_file()
    assert (repo / "split-report.md").is_file()


def test_cli_merge_requires_approve_unless_dry_run(tmp_path: Path) -> None:
    """`docgraph merge` requires --approve unless --dry-run is supplied."""
    repo = _prepare_merge_repo(tmp_path, name="cli-merge-repo")
    db_path = repo / ".docgraph" / "docgraph.db"
    plan_path = repo / "merge-plan.yaml"
    runner = CliRunner()

    before_hashes = _snapshot_tree_hashes(repo)

    # Without --approve and without --dry-run -> rejected, no changes
    unapproved = runner.invoke(
        cli_app,
        ["merge", "--plan", str(plan_path), "--repo", str(repo), "--db", str(db_path)],
    )
    assert unapproved.exit_code != 0
    assert _snapshot_tree_hashes(repo) == before_hashes

    # With --dry-run (without --approve) -> succeeds, no changes
    dry = runner.invoke(
        cli_app,
        ["merge", "--plan", str(plan_path), "--repo", str(repo), "--db", str(db_path), "--dry-run", "--json"],
    )
    assert dry.exit_code == 0, f"CLI merge --dry-run failed: {dry.output}"
    assert _snapshot_tree_hashes(repo) == before_hashes

    # With --approve -> succeeds and writes merge artifacts
    approved = runner.invoke(
        cli_app,
        ["merge", "--plan", str(plan_path), "--repo", str(repo), "--db", str(db_path), "--approve", "--json"],
    )
    assert approved.exit_code == 0, f"CLI merge --approve failed: {approved.output}"
    payload = json.loads(approved.stdout)
    assert isinstance(payload, dict)
    assert (repo / "merge-report.md").is_file()
    assert "duplicate-B.dita" not in _topicref_hrefs(repo / "guide_2.ditamap")


# ---------------------------------------------------------------------------
# 5b. API tests (`POST /api/split` & `POST /api/merge`)
# ---------------------------------------------------------------------------


def test_api_split_role_and_approval_enforcement(tmp_path: Path) -> None:
    """POST /api/split requires approval=true and role='lead'; role='writer' or missing approval returns 403."""
    repo = _prepare_split_repo(tmp_path, name="api-split-repo")
    db_path = repo / ".docgraph" / "docgraph.db"
    app = create_app(repo_path=repo, db_path=db_path)
    client = TestClient(app)

    plan_yaml = (repo / "split-plan.yaml").read_text(encoding="utf-8")
    before_hashes = _snapshot_tree_hashes(repo)

    # Missing approval=true -> 403
    resp_no_approval = client.post(
        "/api/split",
        json={"yaml": plan_yaml, "approval": False, "role": "lead"},
    )
    assert resp_no_approval.status_code == 403
    assert _snapshot_tree_hashes(repo) == before_hashes

    # role="writer" even with approval=true -> 403
    resp_writer = client.post(
        "/api/split",
        json={"yaml": plan_yaml, "approval": True, "role": "writer"},
    )
    assert resp_writer.status_code == 403
    assert _snapshot_tree_hashes(repo) == before_hashes

    # role="lead" + approval=true -> 200
    resp_lead = client.post(
        "/api/split",
        json={"yaml": plan_yaml, "approval": True, "role": "lead"},
    )
    assert resp_lead.status_code == 200, resp_lead.text
    assert (repo / "topic-A.dita").is_file()
    assert (repo / "topic-B.dita").is_file()
    assert (repo / "split-report.md").is_file()


def test_api_merge_role_and_approval_enforcement(tmp_path: Path) -> None:
    """POST /api/merge requires approval=true and role='lead'; role='writer' or missing approval returns 403."""
    repo = _prepare_merge_repo(tmp_path, name="api-merge-repo")
    db_path = repo / ".docgraph" / "docgraph.db"
    app = create_app(repo_path=repo, db_path=db_path)
    client = TestClient(app)

    plan_yaml = (repo / "merge-plan.yaml").read_text(encoding="utf-8")
    before_hashes = _snapshot_tree_hashes(repo)

    # Missing approval=true -> 403
    resp_no_approval = client.post(
        "/api/merge",
        json={"yaml": plan_yaml, "approval": False, "role": "lead"},
    )
    assert resp_no_approval.status_code == 403
    assert _snapshot_tree_hashes(repo) == before_hashes

    # role="writer" even with approval=true -> 403
    resp_writer = client.post(
        "/api/merge",
        json={"yaml": plan_yaml, "approval": True, "role": "writer"},
    )
    assert resp_writer.status_code == 403
    assert _snapshot_tree_hashes(repo) == before_hashes

    # role="lead" + approval=true -> 200
    resp_lead = client.post(
        "/api/merge",
        json={"yaml": plan_yaml, "approval": True, "role": "lead"},
    )
    assert resp_lead.status_code == 200, resp_lead.text
    assert (repo / "merge-report.md").is_file()
    assert "duplicate-B.dita" not in _topicref_hrefs(repo / "guide_2.ditamap")


# ---------------------------------------------------------------------------
# 5c. Dashboard UI (`RefactorPage.jsx` & production build)
# ---------------------------------------------------------------------------


def test_dashboard_refactor_page_exists_and_builds() -> None:
    """dashboard/src/pages/RefactorPage.jsx exists, is wired into App.jsx, and `npm run build` succeeds."""
    refactor_page = DASHBOARD_SRC / "pages" / "RefactorPage.jsx"
    assert refactor_page.is_file(), f"Missing {refactor_page}"

    app_jsx = DASHBOARD_SRC / "App.jsx"
    assert app_jsx.is_file()
    assert "RefactorPage" in app_jsx.read_text(encoding="utf-8")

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
    assert index_html.is_file() and index_html.stat().st_size > 0
