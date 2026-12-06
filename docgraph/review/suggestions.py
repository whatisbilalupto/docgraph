"""Actionable Smart Review suggestions for broken links, stale topics, and readability."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from docgraph.autofix.fixer import fix_broken_link
from docgraph.graph.store import GraphStore
from docgraph.review.readability import analyze_repo_readability
from docgraph.review.stale import find_stale_topics
from docgraph.validator import IssueCode, validate_repo


def suggest_fixes(
    repo_path: Path | str,
    *,
    db_path: Path | str | None = None,
    stale_days: int = 180,
    readability_min: float = 50.0,
) -> list[dict[str, Any]]:
    """Collect review suggestions across broken links, stale content, and hard-to-read topics."""
    repo = Path(repo_path).resolve()
    suggestions: list[dict[str, Any]] = []

    store: GraphStore | None = None
    if db_path is not None and Path(db_path).exists():
        store = GraphStore(db_path)

    try:
        val_report = validate_repo(repo, store=store)
        for issue in val_report.issues:
            if issue.code == IssueCode.BROKEN_XREF.value and issue.target:
                fix_prop = fix_broken_link(
                    repo,
                    issue.file_path,
                    issue.target,
                    store=store,
                    apply=False,
                )
                suggestions.append(
                    {
                        "category": "broken_link",
                        "severity": "error",
                        "file_path": issue.file_path,
                        "line": issue.line,
                        "message": issue.message,
                        "suggestion": (
                            f"Update broken link '{issue.target}' -> '{fix_prop['suggested_href']}' "
                            f"(confidence {fix_prop['confidence']:.2f})"
                            if fix_prop.get("suggested_href")
                            else f"Fix or remove broken link '{issue.target}'."
                        ),
                        "confidence": fix_prop.get("confidence", 0.0),
                        "suggested_target": fix_prop.get("suggested_href", ""),
                    }
                )
    finally:
        if store is not None:
            store.close()

    for stale in find_stale_topics(repo, days=stale_days):
        suggestions.append(
            {
                "category": "stale",
                "severity": "warning",
                "file_path": stale["file_path"],
                "line": 0,
                "message": (
                    f"Topic '{stale['file_path']}' was last updated on {stale['last_updated']} "
                    f"({stale['age_days']} days ago)."
                ),
                "suggestion": "Review technical accuracy and refresh <prolog>/<critdates>/<revised>.",
                "age_days": stale["age_days"],
            }
        )

    read_report = analyze_repo_readability(repo)
    for item in read_report["topics"]:
        if item["word_count"] > 0 and item["flesch_reading_ease"] < float(readability_min):
            suggestions.append(
                {
                    "category": "readability",
                    "severity": "info",
                    "file_path": item["file_path"],
                    "line": 0,
                    "message": (
                        f"Low readability score ({item['flesch_reading_ease']}, "
                        f"grade {item['grade_level']})."
                    ),
                    "suggestion": "Shorten long sentences and simplify complex terms.",
                    "flesch_reading_ease": item["flesch_reading_ease"],
                    "grade_level": item["grade_level"],
                }
            )

    return suggestions
