"""Tests for DocGraph Collab (`docgraph/collab/`)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from docgraph.api.main import create_app
from docgraph.collab import (
    DEFAULT_LOCK_TTL_SECONDS,
    acquire_lock,
    add_comment,
    clear_presence,
    get_presence,
    is_locked,
    list_comments,
    release_lock,
    resolve_comment,
    set_presence,
)


@pytest.fixture(autouse=True)
def _reset_presence() -> None:
    clear_presence()
    yield
    clear_presence()


def test_comments_add_list_resolve(tmp_path: Path) -> None:
    db = tmp_path / "docgraph.db"
    c1 = add_comment(db, topic_id="install-v3", author="alice", body="Clarify step 2", anchor="step-2")
    c2 = add_comment(db, topic_id="other", author="bob", body="Typo", anchor="p-1")
    assert c1["resolved"] is False
    assert len(list_comments(db, topic_id="install-v3")) == 1

    res = resolve_comment(db, comment_id=c1["id"], resolved_by="alice")
    assert res is not None and res["resolved"] is True
    assert len(list_comments(db, include_resolved=False)) == 1
    assert list_comments(db, include_resolved=False)[0]["id"] == c2["id"]


def test_comments_validation_and_missing(tmp_path: Path) -> None:
    db = tmp_path / "docgraph.db"
    with pytest.raises(ValueError):
        add_comment(db, topic_id="", author="alice", body="hi")
    assert resolve_comment(db, comment_id=9999) is None


def test_presence_in_memory_and_expiry() -> None:
    now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    set_presence("install-v3", "alice", status="editing", ttl_seconds=60, now=now)
    set_presence("install-v3", "bob", status="viewing", ttl_seconds=300, now=now)
    set_presence("upgrade", "carol", status="viewing", ttl_seconds=300, now=now)

    all_active = get_presence(now=now + timedelta(seconds=10))
    assert len(all_active) == 3
    after_ttl = get_presence("install-v3", now=now + timedelta(seconds=90))
    assert [p["user"] for p in after_ttl] == ["bob"]


def test_lock_acquire_conflict_and_renew(tmp_path: Path) -> None:
    db = tmp_path / "docgraph.db"
    assert DEFAULT_LOCK_TTL_SECONDS == 900

    l1 = acquire_lock(db, topic_id="install-v3", user="alice")
    assert l1["acquired"] is True
    assert is_locked(db, topic_id="install-v3")["owner"] == "alice"

    # Renew by same owner succeeds
    l1_renew = acquire_lock(db, topic_id="install-v3", user="alice")
    assert l1_renew["acquired"] is True

    # Different user blocked
    l2 = acquire_lock(db, topic_id="install-v3", user="bob")
    assert l2["acquired"] is False
    assert "alice" in l2["conflict"]


def test_lock_ttl_15min_expiration(tmp_path: Path) -> None:
    db = tmp_path / "docgraph.db"
    t0 = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    acquire_lock(db, topic_id="install-v3", user="alice", now=t0)

    # Still locked at 14m59s
    assert is_locked(db, topic_id="install-v3", now=t0 + timedelta(minutes=14, seconds=59))["locked"] is True
    # Expired at 15m01s -> unlocked and bob can acquire
    t_exp = t0 + timedelta(minutes=15, seconds=1)
    assert is_locked(db, topic_id="install-v3", now=t_exp)["locked"] is False
    assert acquire_lock(db, topic_id="install-v3", user="bob", now=t_exp)["acquired"] is True


def test_lock_release_checks_owner(tmp_path: Path) -> None:
    db = tmp_path / "docgraph.db"
    acquire_lock(db, topic_id="install-v3", user="alice")

    denied = release_lock(db, topic_id="install-v3", user="bob")
    assert denied["released"] is False
    assert denied["reason"] == "owned_by_another_user"

    ok = release_lock(db, topic_id="install-v3", user="alice")
    assert ok["released"] is True
    assert is_locked(db, topic_id="install-v3")["locked"] is False


def test_api_collab_comments_lifecycle(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    client = TestClient(create_app(repo_path=repo, db_path=repo / ".docgraph" / "docgraph.db"))

    add_r = client.post(
        "/api/collab/comments",
        json={"topic_id": "t1", "anchor": "cmd-1", "author": "alice", "body": "Update flag"},
    )
    assert add_r.status_code == 200
    cid = add_r.json()["id"]

    list_r = client.get("/api/collab/comments?topic_id=t1")
    assert list_r.status_code == 200
    assert len(list_r.json()["comments"]) == 1

    res_r = client.post(
        "/api/collab/comments/resolve",
        json={"comment_id": cid, "resolved_by": "bob"},
    )
    assert res_r.status_code == 200
    assert res_r.json()["resolved"] is True


def test_api_collab_presence_and_locks(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    client = TestClient(create_app(repo_path=repo, db_path=repo / ".docgraph" / "docgraph.db"))

    pres_r = client.get("/api/collab/presence?topic_id=t1&user=alice&status=editing")
    assert pres_r.status_code == 200
    assert len(pres_r.json()["presence"]) == 1

    lock1 = client.post("/api/collab/lock", json={"topic_id": "t1", "user": "alice"})
    assert lock1.status_code == 200 and lock1.json()["acquired"] is True

    lock2 = client.post("/api/collab/lock", json={"topic_id": "t1", "user": "bob"})
    assert lock2.status_code == 409

    unlock_wrong = client.post("/api/collab/unlock", json={"topic_id": "t1", "user": "bob"})
    assert unlock_wrong.status_code == 403

    unlock_ok = client.post("/api/collab/unlock", json={"topic_id": "t1", "user": "alice"})
    assert unlock_ok.status_code == 200 and unlock_ok.json()["released"] is True


def test_api_collab_error_cases(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    client = TestClient(create_app(repo_path=repo, db_path=repo / ".docgraph" / "docgraph.db"))

    assert client.post("/api/collab/comments", json={"topic_id": "", "author": "a", "body": "b"}).status_code == 400
    assert client.post("/api/collab/comments/resolve", json={"comment_id": 999}).status_code == 404
    assert client.post("/api/collab/lock", json={"topic_id": "t1", "user": ""}).status_code == 400


def test_unlock_nonexistent_lock_is_safe(tmp_path: Path) -> None:
    db = tmp_path / "docgraph.db"
    res = release_lock(db, topic_id="not-locked")
    assert res["released"] is False
    assert res["reason"] == "not_locked"
