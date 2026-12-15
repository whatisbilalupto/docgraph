"""Pure-Python duplicate detection using difflib.SequenceMatcher (no sklearn)."""

from __future__ import annotations

from collections import defaultdict
import difflib
from pathlib import Path
import re
from typing import Any, Iterator

from docgraph.review.readability import _extract_topic_prose
from docgraph.validator.validator import DitaValidator


def iter_length_bucketed_candidates(
    texts: list[str],
    min_len_ratio: float = 0.8,
) -> Iterator[tuple[int, int]]:
    """Yield deduplicated (i, j) index pairs sharing rare tokens within length-ratio bounds."""
    n = len(texts)
    if n < 2:
        return

    lengths = [len(t) for t in texts]
    postings: dict[str, list[int]] = defaultdict(list)
    for idx, text in enumerate(texts):
        tokens = set(re.findall(r"[a-z0-9]+", text.lower()))
        if not tokens:
            tokens = {tok for tok in text.lower().split() if tok}
        for tok in tokens:
            postings[tok].append(idx)

    # Skip boilerplate tokens present across a large fraction of a big corpus.
    max_df = max(20, int(0.25 * n)) if n > 40 else n
    min_ratio = max(float(min_len_ratio), 1e-6)
    seen: set[tuple[int, int]] = set()

    # Process rarest tokens first to prune candidate checks early.
    ordered_postings = sorted(
        (idxs for idxs in postings.values() if 2 <= len(idxs) <= max_df),
        key=len,
    )
    for bucket in ordered_postings:
        bucket_sorted = sorted(bucket, key=lambda idx: lengths[idx])
        m = len(bucket_sorted)
        for pos_a in range(m):
            i = bucket_sorted[pos_a]
            la = lengths[i]
            if la == 0:
                continue
            max_lb = la / min_ratio
            for pos_b in range(pos_a + 1, m):
                j = bucket_sorted[pos_b]
                lb = lengths[j]
                if lb > max_lb:
                    break
                if (2.0 * la / (la + lb)) < min_ratio:
                    continue
                pair = (i, j) if i < j else (j, i)
                if pair not in seen:
                    seen.add(pair)
                    yield pair


def find_review_duplicates(
    repo_path: Path | str,
    threshold: float = 0.8,
) -> list[dict[str, Any]]:
    """Find candidate duplicate DITA topics via length-bucketed inverted index + difflib."""
    repo = Path(repo_path).resolve()
    files = [fp for fp in DitaValidator(repo).discover_files() if fp.endswith(".dita")]
    texts: list[tuple[str, str]] = []
    for rel in files:
        prose = _extract_topic_prose(repo / rel)
        if prose.strip():
            texts.append((rel, prose))

    duplicates: list[dict[str, Any]] = []
    thr = float(threshold)
    raw_texts = [prose for _, prose in texts]
    for i, j in iter_length_bucketed_candidates(raw_texts, min_len_ratio=thr):
        fp_a, text_a = texts[i]
        fp_b, text_b = texts[j]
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
