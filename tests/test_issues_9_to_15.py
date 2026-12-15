"""Regression tests for GitHub issues #9, #10, #11, #12, and #15."""

from __future__ import annotations

import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from docgraph.api import main as api_main
from docgraph.graph.store import GraphStore
from docgraph.indexer import index_repo
from docgraph.review.duplicates import find_review_duplicates, iter_length_bucketed_candidates


def _write_topic(path: Path, topic_id: str, title: str, body: str = "Body text.") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE topic PUBLIC "-//OASIS//DTD DITA Topic//EN" "topic.dtd">\n'
        f'<topic id="{topic_id}"><title>{title}</title><body><p>{body}</p></body></topic>\n',
        encoding="utf-8",
    )


def test_issue_9_failed_repo_index_preserves_previous_state(tmp_path: Path, monkeypatch) -> None:
    """Issue #9: Failed /api/repo/index leaves resolved_repo/resolved_db untouched and returns 500."""
    repo_a = tmp_path / "repo_a"
    _write_topic(repo_a / "a.dita", "a", "Alpha Topic")
    index_repo(repo_a)

    repo_b = tmp_path / "repo_b"
    _write_topic(repo_b / "b.dita", "b", "Beta Topic")

    app = api_main.create_app(repo_path=repo_a)
    client = TestClient(app)

    def _boom(*_args, **_kwargs):
        raise RuntimeError("simulated disk failure")

    monkeypatch.setattr(api_main, "index_repo", _boom)
    res = client.post("/api/repo/index", json={"local_path": str(repo_b)})
    assert res.status_code == 500
    assert "Indexing failed" in res.json()["detail"]

    status = client.get("/api/onboarding/status").json()
    assert Path(status["repo_path"]).resolve() == repo_a.resolve()


def test_issue_15_repo_index_docs_folder_updates_resolved_db(tmp_path: Path) -> None:
    """Issue #15: /api/repo/index with docs_folder updates resolved_repo and resolved_db together."""
    root_repo = tmp_path / "mono"
    _write_topic(root_repo / "root_only.dita", "root_only", "Root Only Topic")
    sub_docs = root_repo / "product-docs"
    _write_topic(sub_docs / "sub_a.dita", "sub_a", "Sub A")
    _write_topic(sub_docs / "sub_b.dita", "sub_b", "Sub B")

    index_repo(root_repo)
    client = TestClient(api_main.create_app(repo_path=root_repo))

    res = client.post("/api/repo/index", json={"docs_folder": "product-docs"})
    assert res.status_code == 200
    assert res.json()["indexed"] is True
    assert res.json()["topics_count"] == 2
    assert Path(res.json()["repo_path"]).resolve() == sub_docs.resolve()

    status = client.get("/api/onboarding/status").json()
    assert Path(status["repo_path"]).resolve() == sub_docs.resolve()
    assert status["stats"]["topics"] == 2

    health = client.get("/api/health", params={"include_duplicates": "false"})
    assert health.status_code == 200
    assert health.json()["counts"]["orphans"] == 2
    assert {o["id"] for o in health.json()["orphans"]} == {"sub_a", "sub_b"}


def test_issue_10_browse_caps_at_500_and_handles_empty_nested(tmp_path: Path) -> None:
    """Issue #10: /api/onboarding/browse runs in threadpool, caps at 500 entries, and stays safe."""
    base = tmp_path / "big"
    base.mkdir()
    for idx in range(515):
        (base / f"dir_{idx:03d}").mkdir()

    client = TestClient(api_main.create_app(repo_path=base))
    res = client.get("/api/onboarding/browse", params={"path": str(base)})
    assert res.status_code == 200
    data = res.json()
    assert len(data["entries"]) == 500

    empty_sub = base / "dir_000"
    res_empty = client.get("/api/onboarding/browse", params={"path": str(empty_sub)})
    assert res_empty.status_code == 200
    assert res_empty.json()["entries"] == []


def test_issue_11_inverted_index_duplicates_and_1000_topic_budget(tmp_path: Path) -> None:
    """Issue #11: Length-bucketed inverted index finds duplicates accurately and scales to 1000 topics <5s."""
    repo = tmp_path / "dup_repo"
    shared_body = (
        "Configure the authentication gateway and validate TLS certificates before deployment "
        "to production clusters across all regional availability zones."
    )
    _write_topic(repo / "t1.dita", "t1", "Authentication Gateway Setup", shared_body)
    _write_topic(repo / "t2.dita", "t2", "Authentication Gateway Setup", shared_body)
    _write_topic(repo / "t3.dita", "t3", "Completely Unrelated Topic", "Zebra xylophone quantum widget.")

    dups = find_review_duplicates(repo, threshold=0.8)
    assert len(dups) == 1
    assert {dups[0]["topic_a"], dups[0]["topic_b"]} == {"t1.dita", "t2.dita"}

    # 1,000 mostly distinct topics must run in well under 5s.
    corpus = [
        f"topic_{i} unique_token_{i} documentation guide configuration section {i % 17}"
        for i in range(1000)
    ]
    corpus[10] = "rare_alpha_token identical duplicate calibration procedure manual"
    corpus[510] = "rare_alpha_token identical duplicate calibration procedure manual"

    t0 = time.perf_counter()
    pairs = list(iter_length_bucketed_candidates(corpus, min_len_ratio=0.8))
    elapsed = time.perf_counter() - t0
    assert (10, 510) in pairs
    assert elapsed < 5.0


def test_issue_12_sqlite_retry_on_locked_and_10_thread_concurrency(tmp_path: Path) -> None:
    """Issue #12: GraphStore retries 5x on 'database is locked', re-raises other errors, and survives 10-thread writes."""
    db_path = tmp_path / "retry.db"
    store = GraphStore(db_path)

    attempts = {"n": 0}

    def _flaky_write() -> str:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise sqlite3.OperationalError("database is locked")
        return "ok"

    with patch("docgraph.graph.store.time.sleep") as sleep_mock:
        assert store._run_write_tx(_flaky_write) == "ok"
        assert attempts["n"] == 3
        assert sleep_mock.call_count == 2

    def _other_error() -> None:
        raise sqlite3.OperationalError("no such table: missing_tbl")

    try:
        store._run_write_tx(_other_error)
        raise AssertionError("Expected non-lock OperationalError to be raised immediately")
    except sqlite3.OperationalError as exc:
        assert "no such table" in str(exc)
    finally:
        store.close()

    # 10-thread concurrency test passing 20x in a row
    conc_db = tmp_path / "conc.db"
    GraphStore(conc_db).close()

    def _worker(round_idx: int, tid: int) -> None:
        with GraphStore(conc_db) as s:
            s.upsert_topic(
                file_path=f"t_{round_idx}_{tid}.dita",
                id=f"id_{round_idx}_{tid}",
                title=f"Topic {round_idx}-{tid}",
            )

    for r in range(20):
        with ThreadPoolExecutor(max_workers=10) as pool:
            futures = [pool.submit(_worker, r, t) for t in range(10)]
            for fut in futures:
                fut.result()

    with GraphStore(conc_db) as check_store:
        assert len(check_store.get_topics()) == 200
