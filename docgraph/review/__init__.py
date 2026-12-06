"""DocGraph Smart Review package: readability, staleness, difflib duplicates, and suggestions."""

from docgraph.review.duplicates import find_review_duplicates
from docgraph.review.readability import (
    analyze_repo_readability,
    count_syllables,
    flesch_reading_ease,
    grade_level,
)
from docgraph.review.stale import find_stale_topics
from docgraph.review.suggestions import suggest_fixes

__all__ = [
    "analyze_repo_readability",
    "count_syllables",
    "find_review_duplicates",
    "find_stale_topics",
    "flesch_reading_ease",
    "grade_level",
    "suggest_fixes",
]
