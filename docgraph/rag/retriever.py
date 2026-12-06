"""GraphRAG retriever combining SQLite FTS5 (or LIKE fallback) with 1-hop graph neighbors."""

from __future__ import annotations

from pathlib import Path
import re
import sqlite3
from typing import Any

from docgraph.rag.index import supports_fts5

_TOKEN_RE = re.compile(r"[A-Za-z0-9_.-]+")


def _extract_query_terms(query: str) -> list[str]:
    terms = [t.strip() for t in _TOKEN_RE.findall(str(query or "")) if len(t.strip()) >= 2]
    if not terms:
        terms = [t.strip() for t in str(query or "").split() if t.strip()]
    return terms


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name = ? LIMIT 1",
        (table_name,),
    ).fetchone()
    return row is not None


def _get_one_hop_neighbors(conn: sqlite3.Connection, node_key: str) -> list[dict[str, str]]:
    if not _table_exists(conn, "edges"):
        return []
    rows = conn.execute(
        """
        SELECT source, target, edge_type
        FROM edges
        WHERE source = ? OR target = ?
        LIMIT 25
        """,
        (node_key, node_key),
    ).fetchall()
    neighbors: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for r in rows:
        src = str(r["source"] or "")
        tgt = str(r["target"] or "")
        etype = str(r["edge_type"] or "")
        other = tgt if src == node_key else src
        direction = "outgoing" if src == node_key else "incoming"
        key = (other, etype, direction)
        if other and key not in seen:
            seen.add(key)
            neighbors.append({"node_key": other, "edge_type": etype, "direction": direction})
    return neighbors


def _matches_scope(
    row: dict[str, Any],
    *,
    product: str | None,
    version: str | None,
    audience: str | None,
    include_deprecated: bool,
) -> bool:
    status = str(row.get("status") or "").strip().lower()
    if not include_deprecated and status in {"deprecated", "archived"}:
        return False
    if product and str(row.get("product") or "").strip().lower() != product.strip().lower():
        return False
    if version and str(row.get("version") or "").strip().lower() != version.strip().lower():
        return False
    if audience and str(row.get("audience") or "").strip().lower() != audience.strip().lower():
        return False
    return True


def retrieve(
    query: str,
    db_path: Path | str,
    top_k: int = 5,
    *,
    product: str | None = None,
    version: str | None = None,
    audience: str | None = None,
    include_deprecated: bool = False,
    force_like: bool = False,
) -> list[dict[str, Any]]:
    """Retrieve matching topics via FTS5 MATCH (with LIKE fallback) plus 1-hop graph neighbors."""
    db = Path(db_path)
    if not db.exists():
        return []
    terms = _extract_query_terms(query)
    if not terms:
        return []

    conn = sqlite3.connect(str(db), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        use_fts = (not force_like) and supports_fts5(conn) and _table_exists(conn, "rag_fts")
        rows_raw: list[dict[str, Any]] = []

        if use_fts:
            fts_expr = " OR ".join(f'"{t.replace(chr(34), "")}"' for t in terms)
            try:
                sql_rows = conn.execute(
                    """
                    SELECT node_key, topic_id, file_path, product, version, audience, status, title, body,
                           bm25(rag_fts) AS rank_score
                    FROM rag_fts
                    WHERE rag_fts MATCH ?
                    ORDER BY rank_score ASC
                    LIMIT ?
                    """,
                    (fts_expr, max(20, int(top_k) * 5)),
                ).fetchall()
                rows_raw = [dict(r) for r in sql_rows]
            except sqlite3.OperationalError:
                rows_raw = []

        if not rows_raw and _table_exists(conn, "rag_chunks"):
            all_rows = conn.execute("SELECT * FROM rag_chunks").fetchall()
            scored: list[tuple[int, dict[str, Any]]] = []
            for r in all_rows:
                d = dict(r)
                hay = f"{d.get('title', '')}\n{d.get('body', '')}".lower()
                hits = sum(1 for t in terms if t.lower() in hay)
                if hits > 0:
                    d["rank_score"] = -float(hits)
                    scored.append((hits, d))
            scored.sort(key=lambda item: (-item[0], str(item[1].get("file_path") or "")))
            rows_raw = [item[1] for item in scored[: max(20, int(top_k) * 5)]]

        results: list[dict[str, Any]] = []
        for r in rows_raw:
            if not _matches_scope(
                r,
                product=product,
                version=version,
                audience=audience,
                include_deprecated=include_deprecated,
            ):
                continue
            node_key = str(r.get("node_key") or "")
            neighbors = _get_one_hop_neighbors(conn, node_key)
            body_txt = str(r.get("body") or "")
            results.append(
                {
                    "node_key": node_key,
                    "topic_id": str(r.get("topic_id") or ""),
                    "file_path": str(r.get("file_path") or ""),
                    "title": str(r.get("title") or ""),
                    "product": str(r.get("product") or ""),
                    "version": str(r.get("version") or ""),
                    "audience": str(r.get("audience") or ""),
                    "status": str(r.get("status") or ""),
                    "body": body_txt,
                    "snippet": body_txt[:240],
                    "neighbors": neighbors,
                    "backend": "fts5" if use_fts else "like",
                }
            )
            if len(results) >= int(top_k):
                break

        return results
    finally:
        conn.close()
