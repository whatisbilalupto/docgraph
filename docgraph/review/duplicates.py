"""Pure-Python duplicate detection using difflib.SequenceMatcher (no sklearn)."""

from __future__ import annotations

import difflib
from pathlib import Path
from typing import Any

from docgraph.review.readability import _extract_topic_prose
from docgraph.validator.validator import DitaValidator


def find_review_duplicates(
    repo_path: Path | str,
    threshold: float = 0.8,
) -> list[dict[str, Any]]:
    """Find candidate duplicate DITA topics via difflib text similarity."""
    repo = Path(repo_path).resolve()
    files = [fp for fp in DitaValidator(repo).discover_files() if fp.endswith(".dita")]
    texts: list[tuple[str, str]] = []
    for rel in files:
        prose = _extract_topic_prose(repo / rel)
        if prose.strip():
            texts.append((rel, prose))

    duplicates: list[dict[str, Any]] = []
    thr = float(threshold)
    for i in range(len(texts)):
        fp_a, text_a = texts[i]
        la = len(text_a)
        for j in range(i + 1, len(texts)):
            fp_b, text_b = texts[j]
            lb = len(text_b)
            if la + lb == 0 or (2.0 * min(la, lb) / (la + lb)) < thr:
                continue
            sm = difflib.SequenceMatcher(None, text_a, text_b)
            if sm.quick_ratio() < thr:
                continue
            sim = round(sm.ratio(), 4)
            if sim >= thr:
                duplicates.append(
                    {
                        "topic_a": fp_a,
                        "topic_b": fp_b,
                        "similarity": sim,
                        "threshold": thr,
                    }
                )

    duplicates.sort(key=lambda d: (-d["similarity"], d["topic_a"], d["topic_b"]))
    return duplicates
