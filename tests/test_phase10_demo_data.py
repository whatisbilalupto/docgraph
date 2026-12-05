"""Phase 10 tests: NimbusX demo dataset validation."""

from __future__ import annotations

import time
from pathlib import Path

from lxml import etree

from docgraph.graph.store import GraphStore
from docgraph.impact.engine import analyze_impact
from docgraph.indexer.indexer import index_repo
from docgraph.intent import parse_change_yaml
from docgraph.placement.engine import find_orphans
from docgraph.validator.validator import validate_repo

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"
DEMO_DIR = EXAMPLES_DIR / "nimbusx-demo"

GUIDES = (
    "install-guide",
    "admin-guide",
    "command-reference",
    "configuration-guide",
    "troubleshooting-guide",
)


def test_topic_count_500_across_five_guides() -> None:
    """Verify 100 .dita topics exist in each of the 5 guides (500 total)."""
    assert DEMO_DIR.is_dir(), f"Missing demo directory: {DEMO_DIR}"
    total = 0
    for guide in GUIDES:
        guide_dir = DEMO_DIR / guide
        assert guide_dir.is_dir(), f"Missing guide directory: {guide_dir}"
        topics = list(guide_dir.rglob("*.dita"))
        assert len(topics) == 100, f"Expected 100 topics in {guide}, found {len(topics)}"
        total += len(topics)
    assert total == 500


def test_all_xml_parses_cleanly() -> None:
    """Verify every .dita and .ditamap in examples/nimbusx-demo/ parses with lxml.etree."""
    xml_files = list(DEMO_DIR.rglob("*.dita")) + list(DEMO_DIR.rglob("*.ditamap"))
    assert len(xml_files) >= 500
    errors: list[tuple[Path, Exception]] = []
    for xml_path in xml_files:
        try:
            etree.parse(str(xml_path))
        except Exception as exc:  # noqa: BLE001
            errors.append((xml_path, exc))
    assert not errors, f"XML parse errors in {len(errors)} file(s): {errors[:5]}"


def test_indexer_indexes_500_plus_topics_under_30s(tmp_path: Path) -> None:
    """Verify index_repo indexes examples/nimbusx-demo in < 30s with 0 parse errors."""
    db_path = tmp_path / "demo.db"
    start = time.perf_counter()
    result = index_repo(DEMO_DIR, db_path=db_path)
    elapsed = time.perf_counter() - start

    assert elapsed < 30.0, f"Indexing took {elapsed:.2f}s (limit: 30.0s)"
    assert result.errors == [], f"Unexpected parse errors: {result.errors}"
    assert len(result.files_parsed) >= 500


def test_impact_deprecate_v2_returns_over_80_topics(tmp_path: Path) -> None:
    """Verify impact analysis for examples/deprecate-v2.yaml returns > 80 topics."""
    db_path = tmp_path / "demo.db"
    index_repo(DEMO_DIR, db_path=db_path)
    intent_path = EXAMPLES_DIR / "deprecate-v2.yaml"
    assert intent_path.is_file(), f"Missing intent file: {intent_path}"

    intent = parse_change_yaml(intent_path)
    store = GraphStore(db_path)
    try:
        report = analyze_impact(store, intent)
    finally:
        store.close()

    assert len(report.impacted_topics) > 80, (
        f"Expected > 80 impacted topics for deprecate-v2, got {len(report.impacted_topics)}"
    )


def test_impact_command_change_returns_over_60_topics(tmp_path: Path) -> None:
    """Verify impact analysis for command-change-output-to-format.yaml returns > 60 topics."""
    db_path = tmp_path / "demo.db"
    index_repo(DEMO_DIR, db_path=db_path)
    intent_path = EXAMPLES_DIR / "command-change-output-to-format.yaml"
    assert intent_path.is_file(), f"Missing intent file: {intent_path}"

    intent = parse_change_yaml(intent_path)
    store = GraphStore(db_path)
    try:
        report = analyze_impact(store, intent)
    finally:
        store.close()

    assert len(report.impacted_topics) > 60, (
        f"Expected > 60 impacted topics for command-change, got {len(report.impacted_topics)}"
    )


def test_orphan_detection_finds_20_orphans(tmp_path: Path) -> None:
    """Verify find_orphans(store) returns exactly 20 orphan topics."""
    db_path = tmp_path / "demo.db"
    index_repo(DEMO_DIR, db_path=db_path)

    store = GraphStore(db_path)
    try:
        orphans = find_orphans(store)
    finally:
        store.close()

    assert len(orphans) == 20, f"Expected 20 orphans, found {len(orphans)}"


def test_broken_xref_detection_finds_5() -> None:
    """Verify validate_repo('examples/nimbusx-demo') finds 5 broken_xref issues."""
    report = validate_repo(DEMO_DIR)
    broken_xrefs = [
        issue for issue in report.issues if issue.code == "broken_xref"
    ]
    assert len(broken_xrefs) == 5, (
        f"Expected 5 broken_xref issues, found {len(broken_xrefs)}"
    )
