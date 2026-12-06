"""SQLite baseline and visual diff history persistence."""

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
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS visual_baselines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                repo_id INTEGER NOT NULL DEFAULT 1,
                topic_id TEXT NOT NULL,
                viewport TEXT NOT NULL DEFAULT '1280x800',
                image_path TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(repo_id, topic_id, viewport)
            );
            CREATE TABLE IF NOT EXISTS visual_diffs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                repo_id INTEGER NOT NULL DEFAULT 1,
                topic_id TEXT NOT NULL,
                viewport TEXT NOT NULL DEFAULT '1280x800',
                baseline_id INTEGER,
                current_path TEXT NOT NULL DEFAULT '',
                diff_image_path TEXT NOT NULL DEFAULT '',
                diff_score REAL NOT NULL DEFAULT 0.0,
                diff_pixels INTEGER NOT NULL DEFAULT 0,
                total_pixels INTEGER NOT NULL DEFAULT 0,
                threshold REAL NOT NULL DEFAULT 0.1,
                passed INTEGER NOT NULL DEFAULT 0,
                approved INTEGER NOT NULL DEFAULT 0,
                approved_by TEXT NOT NULL DEFAULT '',
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            """
        )
    return conn


def save_baseline(
    db_path: Path | str,
    *,
    repo_id: int = 1,
    topic_id: str,
    viewport: str = "1280x800",
    image_path: str,
) -> dict[str, Any]:
    """Create or update a visual baseline image entry for (repo_id, topic_id, viewport)."""
    now = _utc_now()
    conn = _connect(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO visual_baselines (repo_id, topic_id, viewport, image_path, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(repo_id, topic_id, viewport) DO UPDATE SET
                    image_path = excluded.image_path,
                    updated_at = excluded.updated_at
                """,
                (int(repo_id), str(topic_id), str(viewport), str(image_path), now, now),
            )
        row = conn.execute(
            "SELECT * FROM visual_baselines WHERE repo_id = ? AND topic_id = ? AND viewport = ?",
            (int(repo_id), str(topic_id), str(viewport)),
        ).fetchone()
        return dict(row) if row else {}
    finally:
        conn.close()


def get_baseline(
    db_path: Path | str,
    *,
    repo_id: int = 1,
    topic_id: str,
    viewport: str = "1280x800",
) -> dict[str, Any] | None:
    """Fetch an existing visual baseline for (repo_id, topic_id, viewport)."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM visual_baselines WHERE repo_id = ? AND topic_id = ? AND viewport = ?",
            (int(repo_id), str(topic_id), str(viewport)),
        ).fetchone()
        return dict(row) if row is not None else None
    finally:
        conn.close()


def list_baselines(
    db_path: Path | str,
    *,
    repo_id: int | None = None,
    topic_id: str | None = None,
) -> list[dict[str, Any]]:
    """List saved visual baselines filtered optionally by repo_id and topic_id."""
    conn = _connect(db_path)
    try:
        clauses: list[str] = []
        params: list[Any] = []
        if repo_id is not None:
            clauses.append("repo_id = ?")
            params.append(int(repo_id))
        if topic_id:
            clauses.append("topic_id = ?")
            params.append(str(topic_id))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"SELECT * FROM visual_baselines {where} ORDER BY id DESC",
            params,
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def record_diff_result(
    db_path: Path | str,
    *,
    repo_id: int = 1,
    topic_id: str,
    viewport: str = "1280x800",
    baseline_id: int | None,
    current_path: str,
    diff_image_path: str,
    diff_score: float,
    diff_pixels: int,
    total_pixels: int,
    threshold: float,
    passed: bool,
    error: str = "",
) -> dict[str, Any]:
    """Persist a visual diff comparison result in SQLite."""
    now = _utc_now()
    conn = _connect(db_path)
    try:
        with conn:
            cur = conn.execute(
                """
                INSERT INTO visual_diffs (
                    repo_id, topic_id, viewport, baseline_id, current_path, diff_image_path,
                    diff_score, diff_pixels, total_pixels, threshold, passed, approved,
                    approved_by, error, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, '', ?, ?)
                """,
                (
                    int(repo_id),
                    str(topic_id),
                    str(viewport),
                    baseline_id,
                    str(current_path),
                    str(diff_image_path),
                    float(diff_score),
                    int(diff_pixels),
                    int(total_pixels),
                    float(threshold),
                    1 if passed else 0,
                    str(error),
                    now,
                ),
            )
            diff_id = cur.lastrowid
        row = conn.execute("SELECT * FROM visual_diffs WHERE id = ?", (diff_id,)).fetchone()
        return _format_diff_row(row) if row else {}
    finally:
        conn.close()


def _format_diff_row(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["passed"] = bool(d.get("passed"))
    d["approved"] = bool(d.get("approved"))
    return d


def list_diff_results(
    db_path: Path | str,
    *,
    repo_id: int | None = None,
    topic_id: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List recorded visual diff results newest first."""
    conn = _connect(db_path)
    try:
        clauses: list[str] = []
        params: list[Any] = []
        if repo_id is not None:
            clauses.append("repo_id = ?")
            params.append(int(repo_id))
        if topic_id:
            clauses.append("topic_id = ?")
            params.append(str(topic_id))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(int(limit))
        rows = conn.execute(
            f"SELECT * FROM visual_diffs {where} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()
        return [_format_diff_row(r) for r in rows]
    finally:
        conn.close()


def approve_diff(
    db_path: Path | str,
    *,
    diff_id: int,
    approved_by: str = "human",
) -> dict[str, Any] | None:
    """Approve a recorded visual diff by id."""
    conn = _connect(db_path)
    try:
        with conn:
            cur = conn.execute(
                "UPDATE visual_diffs SET approved = 1, approved_by = ? WHERE id = ?",
                (str(approved_by or "human"), int(diff_id)),
            )
            if cur.rowcount == 0:
                return None
        row = conn.execute("SELECT * FROM visual_diffs WHERE id = ?", (int(diff_id),)).fetchone()
        return _format_diff_row(row) if row else None
    finally:
        conn.close()
