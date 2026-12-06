"""Extractive grounded answering over GraphRAG retrieval results."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from docgraph.rag.retriever import _extract_query_terms, retrieve

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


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
