"""SQLite FTS5 indexer for DocGraph GraphRAG with automatic LIKE fallback."""

from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any

from lxml import etree

from docgraph.ditaval.parser import localname, make_secure_xml_parser
from docgraph.graph.models import normalize_path
from docgraph.graph.store import GraphStore
from docgraph.parser.dita_parser import safe_parse_dita_file
from docgraph.parser.models import ParsedTopic
from docgraph.validator.validator import DitaValidator


def supports_fts5(conn: sqlite3.Connection) -> bool:
    """Return True if SQLite FTS5 extension is enabled on this connection."""
    rows = conn.execute("PRAGMA compile_options").fetchall()
    return any("FTS5" in str(r[0]).upper() for r in rows)


def _extract_body_text(full_path: Path) -> str:
    try:
        raw = full_path.read_bytes()
        if not raw.strip():
            return ""
        root = etree.fromstring(raw, parser=make_secure_xml_parser())
    except (OSError, etree.XMLSyntaxError, ValueError):
        return ""

    parts: list[str] = []
    for el in root:
        if not isinstance(el.tag, str):
            continue
        if localname(el) in {"prolog", "titlealts"}:
            continue
        txt = " ".join("".join(el.itertext()).split())
        if txt:
            parts.append(txt)
    return "\n".join(parts).strip()


def _ensure_fallback_table(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS rag_chunks (
                node_key TEXT PRIMARY KEY,
                topic_id TEXT NOT NULL DEFAULT '',
                file_path TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                body TEXT NOT NULL DEFAULT '',
                product TEXT NOT NULL DEFAULT '',
                version TEXT NOT NULL DEFAULT '',
                audience TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT ''
            )
            """
        )


def _ensure_fts_table(conn: sqlite3.Connection) -> bool:
    try:
        with conn:
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS rag_fts USING fts5(
                    node_key UNINDEXED,
                    topic_id UNINDEXED,
                    file_path UNINDEXED,
                    product UNINDEXED,
                    version UNINDEXED,
                    audience UNINDEXED,
                    status UNINDEXED,
                    title,
                    body
                )
                """
            )
        return True
    except sqlite3.OperationalError:
        return False


def build_index(
    repo_path: Path | str,
    db_path: Path | str,
    *,
    force_like: bool = False,
) -> dict[str, Any]:
    """Index DITA topic titles and bodies into SQLite FTS5 (and LIKE fallback table)."""
    repo = Path(repo_path).resolve()
    db = Path(db_path)

    with GraphStore(db) as store:
        stored_by_fp = {
            normalize_path(str(t.get("file_path") or "")): t
            for t in store.get_topics()
        }

    dita_files = [fp for fp in DitaValidator(repo).discover_files() if fp.endswith(".dita")]
    records: list[tuple[str, str, str, str, str, str, str, str, str]] = []

    for rel in dita_files:
        parsed, err = safe_parse_dita_file(repo / rel, root_dir=repo)
        if err is not None or not isinstance(parsed, ParsedTopic):
            continue
        stored = stored_by_fp.get(rel, {})
        node_key = str(stored.get("node_key") or f"{rel}|{parsed.product}|{parsed.version}")
        topic_id = parsed.id or str(stored.get("id") or "")
        title = parsed.title or str(stored.get("title") or "")
        body = _extract_body_text(repo / rel) or title
        product = parsed.product or str(stored.get("product") or "")
        version = parsed.version or str(stored.get("version") or "")
        audience = parsed.audience or str(stored.get("audience") or "")
        status = (parsed.status or str(stored.get("status") or "")).strip().lower()
        records.append((node_key, topic_id, rel, product, version, audience, status, title, body))

    conn = sqlite3.connect(str(db), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        _ensure_fallback_table(conn)
        with conn:
            conn.execute("DELETE FROM rag_chunks")
            conn.executemany(
                """
                INSERT INTO rag_chunks (node_key, topic_id, file_path, product, version, audience, status, title, body)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                records,
            )

        use_fts = (not force_like) and supports_fts5(conn) and _ensure_fts_table(conn)
        if use_fts:
            with conn:
                conn.execute("DELETE FROM rag_fts")
                conn.executemany(
                    """
                    INSERT INTO rag_fts (node_key, topic_id, file_path, product, version, audience, status, title, body)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    records,
                )

        return {
            "indexed_topics": len(records),
            "backend": "fts5" if use_fts else "like",
            "fts5_enabled": use_fts,
        }
    finally:
        conn.close()
