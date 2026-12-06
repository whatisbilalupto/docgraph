"""Full graph database snapshot and atomic restore helpers."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any

from docgraph.graph.store import GraphStore

_SNAPSHOT_TABLES: tuple[str, ...] = (
    "topics",
    "maps",
    "keys",
    "edges",
    "indexed_files",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_table(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS txn_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                repo_id INTEGER NOT NULL DEFAULT 1,
                label TEXT NOT NULL DEFAULT '',
                snapshot_json TEXT NOT NULL,
                topic_count INTEGER NOT NULL DEFAULT 0,
                edge_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )


def create_snapshot(
    db_path: Path | str,
    *,
    repo_id: int = 1,
    label: str = "",
) -> dict[str, Any]:
    """Capture a full JSON snapshot of graph tables inside SQLite `txn_snapshots`."""
    db = Path(db_path)
    with GraphStore(db) as store:
        _ = store

    conn = sqlite3.connect(str(db), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        _ensure_table(conn)
        payload: dict[str, list[dict[str, Any]]] = {}
        for tbl in _SNAPSHOT_TABLES:
            rows = conn.execute(f"SELECT * FROM {tbl}").fetchall()
            payload[tbl] = [dict(r) for r in rows]

        topic_count = len(payload["topics"])
        edge_count = len(payload["edges"])
        now = _utc_now()
        with conn:
            cur = conn.execute(
                """
                INSERT INTO txn_snapshots (repo_id, label, snapshot_json, topic_count, edge_count, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (int(repo_id), str(label or ""), json.dumps(payload), topic_count, edge_count, now),
            )
            snap_id = cur.lastrowid
        return {
            "snapshot_id": snap_id,
            "id": snap_id,
            "repo_id": int(repo_id),
            "label": str(label or ""),
            "topic_count": topic_count,
            "edge_count": edge_count,
            "created_at": now,
        }
    finally:
        conn.close()


def restore_snapshot(
    db_path: Path | str,
    *,
    snapshot_id: int,
) -> dict[str, Any]:
    """Restore graph tables atomically from a previously recorded snapshot_id."""
    db = Path(db_path)
    if not db.exists():
        raise FileNotFoundError(f"Database not found: '{db_path}'")

    conn = sqlite3.connect(str(db), isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        _ensure_table(conn)
        row = conn.execute(
            "SELECT * FROM txn_snapshots WHERE id = ?", (int(snapshot_id),)
        ).fetchone()
        if row is None:
            raise LookupError(f"Snapshot {snapshot_id} not found.")
        payload = json.loads(row["snapshot_json"] or "{}")

        conn.execute("BEGIN IMMEDIATE")
        for tbl in _SNAPSHOT_TABLES:
            conn.execute(f"DELETE FROM {tbl}")
            items = payload.get(tbl) or []
            if not items:
                continue
            cols = list(items[0].keys())
            placeholders = ", ".join("?" for _ in cols)
            col_sql = ", ".join(cols)
            conn.executemany(
                f"INSERT INTO {tbl} ({col_sql}) VALUES ({placeholders})",
                [tuple(item.get(c) for c in cols) for item in items],
            )
        conn.execute("COMMIT")
        return {
            "restored": True,
            "snapshot_id": int(snapshot_id),
            "topic_count": len(payload.get("topics") or []),
            "edge_count": len(payload.get("edges") or []),
        }
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()
