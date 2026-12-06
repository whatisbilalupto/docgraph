"""SQLite-backed topic review comments with anchor and resolution tracking."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect(db_path: Path | str) -> sqlite3.Connection:
    p = Path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS collab_comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                topic_id TEXT NOT NULL,
                anchor TEXT NOT NULL DEFAULT '',
                author TEXT NOT NULL,
                body TEXT NOT NULL,
                resolved INTEGER NOT NULL DEFAULT 0,
                resolved_by TEXT NOT NULL DEFAULT '',
                resolved_at TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
    return conn


def _format_comment(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["resolved"] = bool(d.get("resolved"))
    return d


def add_comment(
    db_path: Path | str,
    *,
    topic_id: str,
    author: str,
    body: str,
    anchor: str = "",
) -> dict[str, Any]:
    """Create a review comment on a topic and optional element/line anchor."""
    if not str(topic_id).strip():
        raise ValueError("topic_id is required")
    if not str(author).strip():
        raise ValueError("author is required")
    if not str(body).strip():
        raise ValueError("body is required")

    conn = _connect(db_path)
    try:
        now = _utc_now()
        with conn:
            cur = conn.execute(
                """
                INSERT INTO collab_comments (topic_id, anchor, author, body, resolved, created_at)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (str(topic_id).strip(), str(anchor or "").strip(), str(author).strip(), str(body).strip(), now),
            )
            row = conn.execute(
                "SELECT * FROM collab_comments WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
        return _format_comment(row) if row else {}
    finally:
        conn.close()


def list_comments(
    db_path: Path | str,
    *,
    topic_id: str | None = None,
    include_resolved: bool = True,
) -> list[dict[str, Any]]:
    """List review comments filtered optionally by topic_id and resolution state."""
    p = Path(db_path)
    if not p.exists():
        return []
    conn = _connect(db_path)
    try:
        clauses: list[str] = []
        params: list[Any] = []
        if topic_id:
            clauses.append("topic_id = ?")
            params.append(str(topic_id).strip())
        if not include_resolved:
            clauses.append("resolved = 0")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"SELECT * FROM collab_comments {where} ORDER BY id ASC",
            params,
        ).fetchall()
        return [_format_comment(r) for r in rows]
    finally:
        conn.close()


def resolve_comment(
    db_path: Path | str,
    *,
    comment_id: int,
    resolved_by: str = "human",
) -> dict[str, Any] | None:
    """Mark a comment as resolved by id."""
    conn = _connect(db_path)
    try:
        now = _utc_now()
        with conn:
            cur = conn.execute(
                """
                UPDATE collab_comments
                SET resolved = 1, resolved_by = ?, resolved_at = ?
                WHERE id = ?
                """,
                (str(resolved_by or "human").strip(), now, int(comment_id)),
            )
            if cur.rowcount == 0:
                return None
        row = conn.execute(
            "SELECT * FROM collab_comments WHERE id = ?", (int(comment_id),)
        ).fetchone()
        return _format_comment(row) if row else None
    finally:
        conn.close()
