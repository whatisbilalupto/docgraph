"""Extractive grounded answering and cited Ask AI logging over GraphRAG retrieval results."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
from typing import Any

from docgraph.rag.retriever import _extract_query_terms, retrieve

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_CONTENT_GAP_THRESHOLD = 0.45


def _best_extractive_sentence(body: str, title: str, terms: list[str]) -> str:
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(body) if s.strip()]
    best = ""
    best_hits = 0
    for sent in sentences:
        low = sent.lower()
        hits = sum(1 for t in terms if t.lower() in low)
        if hits > best_hits:
            best_hits = hits
            best = sent
    if best:
        return best
    return title or (sentences[0] if sentences else "")


def _ensure_ask_ai_logs_table(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ask_ai_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                query TEXT NOT NULL,
                product TEXT NOT NULL DEFAULT '',
                version TEXT NOT NULL DEFAULT '',
                answer TEXT NOT NULL DEFAULT '',
                citations_json TEXT NOT NULL DEFAULT '[]',
                confidence REAL NOT NULL DEFAULT 0.0,
                is_content_gap INTEGER NOT NULL DEFAULT 0,
                mode TEXT NOT NULL DEFAULT 'extractive',
                created_at TEXT NOT NULL
            )
            """
        )


def answer(
    query: str,
    db_path: Path | str,
    *,
    top_k: int = 5,
    product: str | None = None,
    version: str | None = None,
    audience: str | None = None,
    include_deprecated: bool = False,
    force_like: bool = False,
) -> dict[str, Any]:
    """Return an extractive answer strictly grounded in retrieved GraphRAG topics."""
    hits = retrieve(
        query,
        db_path,
        top_k=top_k,
        product=product,
        version=version,
        audience=audience,
        include_deprecated=include_deprecated,
        force_like=force_like,
    )
    if not hits:
        return {
            "answer": "No relevant topics found",
            "sources": [],
            "confidence": 0,
        }

    terms = _extract_query_terms(query)
    snippets: list[str] = []
    sources: list[dict[str, Any]] = []
    total_term_coverage = 0.0

    for item in hits:
        excerpt = _best_extractive_sentence(
            str(item.get("body") or ""),
            str(item.get("title") or ""),
            terms,
        )
        if excerpt and excerpt not in snippets:
            snippets.append(excerpt)
        hay = f"{item.get('title', '')} {item.get('body', '')}".lower()
        cov = (sum(1 for t in terms if t.lower() in hay) / len(terms)) if terms else 0.0
        total_term_coverage = max(total_term_coverage, cov)
        sources.append(
            {
                "node_key": item["node_key"],
                "topic_id": item["topic_id"],
                "file_path": item["file_path"],
                "title": item["title"],
                "product": item["product"],
                "version": item["version"],
                "snippet": excerpt,
                "neighbors": item["neighbors"],
            }
        )

    confidence = round(min(1.0, max(0.2, total_term_coverage)), 4)
    return {
        "answer": " ".join(snippets[:3]),
        "sources": sources,
        "confidence": confidence,
    }


def ask_with_logging(
    query: str,
    db_path: Path | str,
    *,
    product: str | None = None,
    version: str | None = None,
    audience: str | None = None,
    top_k: int = 5,
    include_deprecated: bool = False,
    force_like: bool = False,
) -> dict[str, Any]:
    """Answer a user query with structured citations and log it into ask_ai_logs."""
    clean_query = str(query or "").strip()
    hits = (
        retrieve(
            clean_query,
            db_path,
            top_k=top_k,
            product=product,
            version=version,
            audience=audience,
            include_deprecated=include_deprecated,
            force_like=force_like,
        )
        if clean_query
        else []
    )

    citations: list[dict[str, Any]] = []
    snippets: list[tuple[int, str]] = []
    terms = _extract_query_terms(clean_query)

    if not hits:
        answer_text = "No relevant topics found"
        confidence = 0.0
        mode = "none"
    else:
        max_cov = 0.0
        for idx, item in enumerate(hits, start=1):
            body_text = str(item.get("body") or "")
            title_text = str(item.get("title") or "")
            excerpt = _best_extractive_sentence(body_text, title_text, terms)
            hay = f"{title_text} {body_text}".lower()
            cov = (sum(1 for t in terms if t.lower() in hay) / len(terms)) if terms else 0.0
            max_cov = max(max_cov, cov)
            score = round(min(1.0, max(0.0, cov)), 4)
            if excerpt and len(snippets) < 3 and excerpt not in [s[1] for s in snippets]:
                snippets.append((idx, excerpt))
            citations.append(
                {
                    "node_key": str(item.get("node_key") or ""),
                    "topic_id": str(item.get("topic_id") or ""),
                    "file_path": str(item.get("file_path") or ""),
                    "section": title_text,
                    "title": title_text,
                    "snippet": excerpt,
                    "score": score,
                }
            )
        confidence = round(min(1.0, max(0.0, max_cov)), 4)
        answer_text = " ".join(f"{txt} [{idx}]" for idx, txt in snippets) or "No relevant topics found"
        mode = "extractive"

    is_content_gap = bool(confidence < _CONTENT_GAP_THRESHOLD)
    ts = datetime.now(timezone.utc).isoformat()

    db = Path(db_path)
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db), check_same_thread=False)
    try:
        _ensure_ask_ai_logs_table(conn)
        with conn:
            conn.execute(
                """
                INSERT INTO ask_ai_logs (
                    query, product, version, answer, citations_json, confidence,
                    is_content_gap, mode, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_query,
                    str(product or ""),
                    str(version or ""),
                    answer_text,
                    json.dumps(citations),
                    confidence,
                    1 if is_content_gap else 0,
                    mode,
                    ts,
                ),
            )
    finally:
        conn.close()

    return {
        "answer": answer_text,
        "citations": citations,
        "confidence": confidence,
        "is_content_gap": is_content_gap,
        "mode": mode,
    }


def list_ask_gaps(db_path: Path | str, *, limit: int = 50) -> list[dict[str, Any]]:
    """Return logged Ask AI queries flagged as content gaps (confidence < 0.45)."""
    db = Path(db_path)
    if not db.exists():
        return []
    conn = sqlite3.connect(str(db), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        _ensure_ask_ai_logs_table(conn)
        rows = conn.execute(
            """
            SELECT id, query, product, version, answer, citations_json, confidence,
                   is_content_gap, mode, created_at
            FROM ask_ai_logs
            WHERE is_content_gap = 1
            ORDER BY id DESC
            LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
        results: list[dict[str, Any]] = []
        for r in rows:
            try:
                cites = json.loads(r["citations_json"] or "[]")
            except json.JSONDecodeError:
                cites = []
            results.append(
                {
                    "id": int(r["id"]),
                    "query": str(r["query"]),
                    "product": str(r["product"]),
                    "version": str(r["version"]),
                    "answer": str(r["answer"]),
                    "citations": cites,
                    "confidence": float(r["confidence"]),
                    "is_content_gap": bool(r["is_content_gap"]),
                    "mode": str(r["mode"]),
                    "created_at": str(r["created_at"]),
                }
            )
        return results
    finally:
        conn.close()
