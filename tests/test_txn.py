"""Tests for DocGraph Atomic TXN & Snapshot (`docgraph/txn/`)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from docgraph.api.main import create_app
from docgraph.graph.store import GraphStore
from docgraph.txn import atomic_ingest, create_snapshot, restore_snapshot


def _write_valid_topic(path: Path, topic_id: str, title: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<topic id="{topic_id}"><title>{title}</title><body><p>Body</p></body></topic>\n',
        encoding="utf-8",
    )
    return path


def _write_valid_map(path: Path, map_id: str, hrefs: list[str]) -> Path:
    refs = "".join(f'<topicref href="{h}"/>' for h in hrefs)
    path.write_text(
        f'<?xml version="1.0" encoding="UTF-8"?><map id="{map_id}"><title>M</title>{refs}</map>\n',
        encoding="utf-8",
    )
    return path


def test_atomic_ingest_happy_path(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db = repo / ".docgraph" / "docgraph.db"
    _write_valid_topic(repo / "t1.dita", "t1", "Topic 1")
    _write_valid_topic(repo / "t2.dita", "t2", "Topic 2")
    _write_valid_map(repo / "m.ditamap", "m1", ["t1.dita", "t2.dita"])

    res = atomic_ingest(repo, db)
    assert res["committed"] is True
    assert res["rolled_back"] is False
    assert res["topics_ingested"] == 2
    assert res["maps_ingested"] == 1

    with GraphStore(db) as store:
        assert len(store.get_topics()) == 2
        assert len(store.get_edges()) == 2


def test_atomic_ingest_one_bad_file_rolls_back_all(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db = repo / ".docgraph" / "docgraph.db"
    _write_valid_topic(repo / "good1.dita", "g1", "Good 1")
    _write_valid_topic(repo / "good2.dita", "g2", "Good 2")
    (repo / "broken.dita").write_text("<topic><title>Unclosed</topic>", encoding="utf-8")

    res = atomic_ingest(repo, db)
    assert res["committed"] is False
    assert res["rolled_back"] is True
    assert res["failed_file"] == "broken.dita"

    with GraphStore(db) as store:
        assert store.get_topics() == []
        assert store.get_edges() == []


def test_atomic_ingest_preserves_existing_db_on_rollback(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db = repo / ".docgraph" / "docgraph.db"
    _write_valid_topic(repo / "existing.dita", "ex", "Existing")
    assert atomic_ingest(repo, db, files=["existing.dita"])["committed"] is True

    _write_valid_topic(repo / "new_good.dita", "ng", "New Good")
    (repo / "bad_batch.dita").write_text("<topic><unclosed>", encoding="utf-8")

    res = atomic_ingest(repo, db, files=["new_good.dita", "bad_batch.dita"])
    assert res["committed"] is False
    assert res["rolled_back"] is True

    with GraphStore(db) as store:
        topics = store.get_topics()
        assert len(topics) == 1
        assert topics[0]["id"] == "ex"


def test_atomic_ingest_path_escape_rejected(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    db = repo / ".docgraph" / "docgraph.db"

    res = atomic_ingest(repo, db, files=["../outside.dita"])
    assert res["committed"] is False
    assert res["rolled_back"] is True


def test_snapshot_create_and_restore(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db = repo / ".docgraph" / "docgraph.db"
    _write_valid_topic(repo / "t1.dita", "t1", "Topic 1")
    _write_valid_map(repo / "m.ditamap", "m1", ["t1.dita"])
    atomic_ingest(repo, db)

    snap = create_snapshot(db, label="baseline-1")
    assert snap["topic_count"] == 1
    assert snap["edge_count"] == 1

    # Mutate repo DB by ingesting extra topic
    _write_valid_topic(repo / "t2.dita", "t2", "Topic 2")
    atomic_ingest(repo, db, files=["t2.dita"])
    with GraphStore(db) as store:
        assert len(store.get_topics()) == 2

    restored = restore_snapshot(db, snapshot_id=snap["snapshot_id"])
    assert restored["restored"] is True
    assert restored["topic_count"] == 1

    with GraphStore(db) as store:
        topics = store.get_topics()
        assert len(topics) == 1
        assert topics[0]["id"] == "t1"


def test_restore_missing_snapshot_raises(tmp_path: Path) -> None:
    db = tmp_path / "docgraph.db"
    create_snapshot(db, label="empty")
    with pytest.raises(LookupError):
        restore_snapshot(db, snapshot_id=9999)


def test_restore_missing_db_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        restore_snapshot(tmp_path / "missing.db", snapshot_id=1)


def test_api_txn_ingest_commit_and_rollback(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db = repo / ".docgraph" / "docgraph.db"
    _write_valid_topic(repo / "a.dita", "a", "Alpha")

    client = TestClient(create_app(repo_path=repo, db_path=db))
    ok = client.post("/api/txn/ingest", json={"files": ["a.dita"]})
    assert ok.status_code == 200
    assert ok.json()["committed"] is True

    _write_valid_topic(repo / "b.dita", "b", "Beta")
    (repo / "c.dita").write_text("not xml", encoding="utf-8")
    fail = client.post("/api/txn/ingest", json={"files": ["b.dita", "c.dita"]})
    assert fail.status_code == 400
    assert fail.json()["rolled_back"] is True

    # Only 'a.dita' exists in DB
    topics = client.get("/api/topics").json()["topics"]
    assert [t["id"] for t in topics] == ["a"]


def test_api_txn_snapshot_and_restore(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db = repo / ".docgraph" / "docgraph.db"
    _write_valid_topic(repo / "a.dita", "a", "Alpha")
    client = TestClient(create_app(repo_path=repo, db_path=db))
    client.post("/api/txn/ingest", json={"files": ["a.dita"]})

    snap_r = client.post("/api/txn/snapshot", json={"label": "v1"})
    assert snap_r.status_code == 200
    sid = snap_r.json()["snapshot_id"]

    _write_valid_topic(repo / "b.dita", "b", "Beta")
    client.post("/api/txn/ingest", json={"files": ["b.dita"]})
    assert len(client.get("/api/topics").json()["topics"]) == 2

    rest_r = client.post("/api/txn/restore", json={"snapshot_id": sid})
    assert rest_r.status_code == 200
    assert rest_r.json()["restored"] is True
    assert len(client.get("/api/topics").json()["topics"]) == 1


def test_api_txn_restore_missing_returns_404(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    db = repo / ".docgraph" / "docgraph.db"
    repo.mkdir()
    client = TestClient(create_app(repo_path=repo, db_path=db))
    client.post("/api/txn/snapshot", json={"label": "init"})
    assert client.post("/api/txn/restore", json={"snapshot_id": 777}).status_code == 404
