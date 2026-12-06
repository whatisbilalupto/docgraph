"""Tests for DocGraph Smart Review (`docgraph/review/`)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from docgraph.api.main import create_app
from docgraph.indexer.indexer import index_repo
from docgraph.review import (
    analyze_repo_readability,
    find_review_duplicates,
    find_stale_topics,
    flesch_reading_ease,
    grade_level,
    suggest_fixes,
)


def _write_topic(
    path: Path,
    topic_id: str,
    title: str,
    body: str,
    *,
    revised: str = "",
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    crit = f'<prolog><critdates><revised modified="{revised}"/></critdates></prolog>' if revised else ""
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<topic id="{topic_id}"><title>{title}</title>{crit}<body>{body}</body></topic>\n',
        encoding="utf-8",
    )
    return path


def test_readability_simple_vs_complex_and_empty() -> None:
    assert flesch_reading_ease("") == 0.0
    assert grade_level("") == 0.0

    simple = "Click Save. Open the file. Close the tab."
    complex_prose = (
        "Notwithstanding the architectural decomposition of distributed orchestration microservices, "
        "deterministic transactional reconciliation necessitates idempotent compensation mechanisms."
    )
    assert flesch_reading_ease(simple) > flesch_reading_ease(complex_prose)
    assert grade_level(complex_prose) > grade_level(simple)


def test_analyze_repo_readability(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _write_topic(repo / "easy.dita", "easy", "Easy", "<p>Run the tool. Check the output.</p>")
    _write_topic(
        repo / "dense.dita",
        "dense",
        "Dense",
        "<p>Deterministic synchronization across heterogeneous orchestration topologies necessitates comprehensive configuration.</p>",
    )

    rep = analyze_repo_readability(repo)
    assert rep["count"] == 2
    by_fp = {t["file_path"]: t for t in rep["topics"]}
    assert by_fp["easy.dita"]["flesch_reading_ease"] > by_fp["dense.dita"]["flesch_reading_ease"]


def test_find_stale_topics_by_prolog_date(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    now = datetime(2026, 12, 6, tzinfo=timezone.utc)
    old_date = (now - timedelta(days=250)).date().isoformat()
    fresh_date = (now - timedelta(days=20)).date().isoformat()

    _write_topic(repo / "old.dita", "old", "Old Guide", "<p>Legacy</p>", revised=old_date)
    _write_topic(repo / "fresh.dita", "fresh", "Fresh Guide", "<p>Current</p>", revised=fresh_date)

    stale = find_stale_topics(repo, days=180, now=now)
    assert len(stale) == 1
    assert stale[0]["file_path"] == "old.dita"
    assert stale[0]["age_days"] == 250


def test_find_stale_topics_days_boundary(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    now = datetime(2026, 12, 6, tzinfo=timezone.utc)
    exact_180 = (now - timedelta(days=180)).date().isoformat()
    _write_topic(repo / "boundary.dita", "b", "Boundary", "<p>Body</p>", revised=exact_180)

    assert find_stale_topics(repo, days=180, now=now) == []
    assert len(find_stale_topics(repo, days=179, now=now)) == 1


def test_find_review_duplicates_difflib(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _write_topic(
        repo / "install-a.dita",
        "ia",
        "Install Docker",
        "<p>Run docker compose up to start the NimbusX cluster nodes cleanly.</p>",
    )
    _write_topic(
        repo / "install-b.dita",
        "ib",
        "Install Docker",
        "<p>Run docker compose up to start the NimbusX cluster nodes fast.</p>",
    )
    _write_topic(
        repo / "billing.dita",
        "bill",
        "Billing Overview",
        "<p>Invoices are generated monthly for enterprise accounts.</p>",
    )

    dups = find_review_duplicates(repo, threshold=0.8)
    assert len(dups) == 1
    assert {dups[0]["topic_a"], dups[0]["topic_b"]} == {"install-a.dita", "install-b.dita"}


def test_suggest_fixes_aggregates_all_categories(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db = repo / ".docgraph" / "docgraph.db"
    _write_topic(repo / "install-kubernetes.dita", "k8s", "Install K8s", "<p>Simple setup guide.</p>", revised="2026-12-01")
    _write_topic(
        repo / "broken-stale-complex.dita",
        "bsc",
        "Complex Topic",
        '<p>Notwithstanding architectural orchestration synchronization considerations, '
        'see <xref href="install-kubernets.dita">K8s</xref> immediately.</p>',
        revised="2020-01-01",
    )
    index_repo(repo, db_path=db)

    items = suggest_fixes(repo, db_path=db, stale_days=180, readability_min=60.0)
    cats = {s["category"] for s in items}
    assert "broken_link" in cats
    assert "stale" in cats
    assert "readability" in cats


def test_api_review_readability(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _write_topic(repo / "a.dita", "a", "A", "<p>Short clear sentence.</p>")
    client = TestClient(create_app(repo_path=repo, db_path=repo / ".docgraph" / "docgraph.db"))

    r = client.get("/api/review/readability")
    assert r.status_code == 200
    assert r.json()["count"] == 1
    assert r.json()["average_reading_ease"] > 0


def test_api_review_stale(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _write_topic(repo / "old.dita", "old", "Old", "<p>Old.</p>", revised="2020-05-01")
    client = TestClient(create_app(repo_path=repo, db_path=repo / ".docgraph" / "docgraph.db"))

    r = client.get("/api/review/stale?days=180")
    assert r.status_code == 200
    assert r.json()["count"] == 1


def test_api_review_duplicates(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _write_topic(repo / "d1.dita", "d1", "Title", "<p>Exact shared duplicate guide text here.</p>")
    _write_topic(repo / "d2.dita", "d2", "Title", "<p>Exact shared duplicate guide text here.</p>")
    client = TestClient(create_app(repo_path=repo, db_path=repo / ".docgraph" / "docgraph.db"))

    r = client.get("/api/review/duplicates?threshold=0.8")
    assert r.status_code == 200
    assert r.json()["count"] == 1


def test_api_review_suggestions(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _write_topic(repo / "old.dita", "old", "Old", "<p>Old.</p>", revised="2020-01-01")
    client = TestClient(create_app(repo_path=repo, db_path=repo / ".docgraph" / "docgraph.db"))

    r = client.get("/api/review/suggestions")
    assert r.status_code == 200
    assert r.json()["count"] >= 1
