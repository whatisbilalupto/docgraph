"""SQLite-backed topic editing locks with 15-minute default TTL."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from typing import Any

DEFAULT_LOCK_TTL_SECONDS = 15 * 60


def _connect(db_path: Path | str) -> sqlite3.Connection:
    p = Path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS collab_locks (
                topic_id TEXT PRIMARY KEY,
                owner TEXT NOT NULL,
                acquired_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
            """
        )
    return conn


def _prune_expired(conn: sqlite3.Connection, now_dt: datetime) -> None:
    rows = conn.execute("SELECT topic_id, expires_at FROM collab_locks").fetchall()
    expired_ids = []
    for row in rows:
        try:
            exp = datetime.fromisoformat(str(row["expires_at"]))
        except ValueError:
            expired_ids.append(row["topic_id"])
            continue
        if exp <= now_dt:
            expired_ids.append(row["topic_id"])
    if expired_ids:
        with conn:
            conn.executemany(
                "DELETE FROM collab_locks WHERE topic_id = ?",
                [(tid,) for tid in expired_ids],
            )


def acquire_lock(
    db_path: Path | str,
    *,
    topic_id: str,
    user: str,
    ttl_seconds: int = DEFAULT_LOCK_TTL_SECONDS,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Acquire or renew an exclusive editing lock for topic_id with TTL (default 15m)."""
    tid = str(topic_id or "").strip()
    owner = str(user or "").strip()
    if not tid:
        raise ValueError("topic_id is required")
    if not owner:
        raise ValueError("user is required")

    ts = now or datetime.now(timezone.utc)
    expires_at = (ts + timedelta(seconds=max(1, int(ttl_seconds)))).isoformat()

    conn = _connect(db_path)
    try:
        _prune_expired(conn, ts)
        existing = conn.execute(
            "SELECT * FROM collab_locks WHERE topic_id = ?", (tid,)
        ).fetchone()
        if existing is not None and str(existing["owner"]) != owner:
            return {
                "acquired": False,
                "locked": True,
                "topic_id": tid,
                "owner": str(existing["owner"]),
                "acquired_at": str(existing["acquired_at"]),
                "expires_at": str(existing["expires_at"]),
                "conflict": f"Topic '{tid}' is locked by '{existing['owner']}'.",
            }

        with conn:
            conn.execute(
                """
                INSERT INTO collab_locks (topic_id, owner, acquired_at, expires_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(topic_id) DO UPDATE SET
                    owner = excluded.owner,
                    acquired_at = excluded.acquired_at,
                    expires_at = excluded.expires_at
                """,
                (tid, owner, ts.isoformat(), expires_at),
            )
        return {
            "acquired": True,
            "locked": True,
            "topic_id": tid,
            "owner": owner,
            "acquired_at": ts.isoformat(),
            "expires_at": expires_at,
        }
    finally:
        conn.close()


def release_lock(
    db_path: Path | str,
    *,
    topic_id: str,
    user: str | None = None,
) -> dict[str, Any]:
    """Release an editing lock on topic_id (optionally enforcing lock ownership)."""
    tid = str(topic_id or "").strip()
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM collab_locks WHERE topic_id = ?", (tid,)
        ).fetchone()
        if row is None:
            return {"released": False, "topic_id": tid, "reason": "not_locked"}
        if user is not None and str(user).strip() and str(row["owner"]) != str(user).strip():
            return {
                "released": False,
                "topic_id": tid,
                "owner": str(row["owner"]),
                "reason": "owned_by_another_user",
            }
        with conn:
            conn.execute("DELETE FROM collab_locks WHERE topic_id = ?", (tid,))
        return {"released": True, "topic_id": tid, "owner": str(row["owner"])}
    finally:
        conn.close()


def is_locked(
    db_path: Path | str,
    *,
    topic_id: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Check whether topic_id currently holds an active non-expired lock."""
    tid = str(topic_id or "").strip()
    ts = now or datetime.now(timezone.utc)
    p = Path(db_path)
    if not p.exists():
        return {"locked": False, "topic_id": tid, "owner": None, "expires_at": None}
    conn = _connect(db_path)
    try:
        _prune_expired(conn, ts)
        row = conn.execute(
            "SELECT * FROM collab_locks WHERE topic_id = ?", (tid,)
        ).fetchone()
        if row is None:
            return {"locked": False, "topic_id": tid, "owner": None, "expires_at": None}
        return {
            "locked": True,
            "topic_id": tid,
            "owner": str(row["owner"]),
            "acquired_at": str(row["acquired_at"]),
            "expires_at": str(row["expires_at"]),
        }
    finally:
        conn.close()
