"""Pure-Python Flesch Reading Ease and Flesch-Kincaid Grade Level analyzers."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from lxml import etree

from docgraph.parser.dita_parser import localname, make_secure_xml_parser
from docgraph.validator.validator import DitaValidator

_WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
_SENTENCE_RE = re.compile(r"[.!?]+")
_VOWEL_GROUP_RE = re.compile(r"[aeiouy]+", re.IGNORECASE)


def count_syllables(word: str) -> int:
    """Estimate English syllable count for a single word without external libraries."""
    cleaned = re.sub(r"[^a-z]", "", word.lower())
    if not cleaned:
        return 0
    if len(cleaned) <= 3:
        return 1
    cleaned = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", cleaned)
    cleaned = re.sub(r"^y", "", cleaned)
    groups = _VOWEL_GROUP_RE.findall(cleaned)
    return max(1, len(groups))


def _text_metrics(text: str) -> tuple[int, int, int]:
    words = _WORD_RE.findall(str(text or ""))
    if not words:
        return (0, 0, 0)
    raw_sentences = [s.strip() for s in _SENTENCE_RE.split(str(text or "")) if _WORD_RE.search(s)]
    sentences = max(1, len(raw_sentences))
    syllables = sum(count_syllables(w) for w in words)
    return (len(words), sentences, syllables)


def flesch_reading_ease(text: str) -> float:
    """Compute Flesch Reading Ease score in pure Python."""
    words, sentences, syllables = _text_metrics(text)
    if words == 0:
        return 0.0
    score = 206.835 - 1.015 * (words / sentences) - 84.6 * (syllables / words)
    return round(score, 2)


def grade_level(text: str) -> float:
    """Compute Flesch-Kincaid Grade Level in pure Python."""
    words, sentences, syllables = _text_metrics(text)
    if words == 0:
        return 0.0
    grade = 0.39 * (words / sentences) + 11.8 * (syllables / words) - 15.59
    return round(max(0.0, grade), 2)


def _extract_topic_prose(full_path: Path) -> str:
    try:
        raw = full_path.read_bytes()
        if not raw.strip():
            return ""
        root = etree.fromstring(raw, parser=make_secure_xml_parser())
    except (OSError, etree.XMLSyntaxError, ValueError):
        return ""
    parts: list[str] = []
    for el in root:
        if isinstance(el.tag, str) and localname(el) not in {"prolog", "titlealts"}:
            txt = " ".join("".join(el.itertext()).split())
            if txt:
                parts.append(txt)
    return " ".join(parts)


def analyze_repo_readability(repo_path: Path | str) -> dict[str, Any]:
    """Compute readability metrics for all DITA topics in repo_path."""
    repo = Path(repo_path).resolve()
    files = [fp for fp in DitaValidator(repo).discover_files() if fp.endswith(".dita")]
    topics: list[dict[str, Any]] = []
    for rel in files:
        prose = _extract_topic_prose(repo / rel)
        ease = flesch_reading_ease(prose)
        gk = grade_level(prose)
        words, sentences, _ = _text_metrics(prose)
        topics.append(
            {
                "file_path": rel,
                "word_count": words,
                "sentence_count": sentences,
                "flesch_reading_ease": ease,
                "grade_level": gk,
            }
        )
    avg_ease = round(sum(t["flesch_reading_ease"] for t in topics) / len(topics), 2) if topics else 0.0
    avg_grade = round(sum(t["grade_level"] for t in topics) / len(topics), 2) if topics else 0.0
    return {
        "topics": topics,
        "count": len(topics),
        "average_reading_ease": avg_ease,
        "average_grade_level": avg_grade,
    }
