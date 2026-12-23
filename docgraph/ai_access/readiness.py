"""Agent readiness scoring (0-100) across retrievability, structure, llms.txt, links, and freshness."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any

from lxml import etree

from docgraph.ai_access.llms_txt import generate_llms_txt
from docgraph.graph.models import normalize_path
from docgraph.graph.store import GraphStore
from docgraph.parser.dita_parser import localname, make_secure_xml_parser
from docgraph.review.stale import find_stale_topics
from docgraph.validator.models import IssueCode
from docgraph.validator.validator import DitaValidator

_BROKEN_LINK_CODES = frozenset(
    {
        IssueCode.BROKEN_XREF,
        IssueCode.MISSING_CONREF_ID,
        IssueCode.UNDEFINED_KEYREF,
        IssueCode.INVALID_XML,
    }
)


def _ensure_readiness_table(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS readiness_scores (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                overall_score INTEGER NOT NULL,
                retrievability_score INTEGER NOT NULL,
                structure_score INTEGER NOT NULL,
                llms_coverage_score INTEGER NOT NULL,
                link_health_score INTEGER NOT NULL,
                freshness_score INTEGER NOT NULL,
                topics_total INTEGER NOT NULL,
                topics_in_llms INTEGER NOT NULL,
                broken_links INTEGER NOT NULL,
                stale_topics INTEGER NOT NULL,
                details_json TEXT NOT NULL DEFAULT '{}',
                computed_at TEXT NOT NULL
            )
            """
        )


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name = ? LIMIT 1",
        (table_name,),
    ).fetchone()
    return row is not None


def _score_topic_structure(full_path: Path, rel_path: str) -> tuple[float, list[dict[str, str]]]:
    issues: list[dict[str, str]] = []
    if not full_path.is_file():
        return 0.0, [
            {
                "category": "structure",
                "severity": "warning",
                "file_path": rel_path,
                "message": "Topic file is missing on disk.",
            }
        ]

    if rel_path.lower().endswith((".md", ".mdx")):
        text = full_path.read_text(encoding="utf-8", errors="replace")
        has_title = any(line.lstrip().startswith("# ") for line in text.splitlines())
        has_shortdesc = len([p for p in text.split("\n\n") if p.strip() and not p.strip().startswith("#")]) > 0
        has_heading = any(line.lstrip().startswith("## ") for line in text.splitlines())
        has_code = "```" in text or "`" in text
    else:
        try:
            raw = full_path.read_bytes()
            root = etree.fromstring(raw, parser=make_secure_xml_parser())
        except (OSError, etree.XMLSyntaxError, ValueError):
            return 0.0, [
                {
                    "category": "structure",
                    "severity": "error",
                    "file_path": rel_path,
                    "message": "Topic XML could not be parsed.",
                }
            ]
        tags = {localname(el) for el in root.iter() if isinstance(el.tag, str)}
        has_title = any(
            isinstance(ch.tag, str) and localname(ch) == "title" and "".join(ch.itertext()).strip()
            for ch in root
        )
        has_shortdesc = "shortdesc" in tags
        has_heading = bool(tags & {"section", "steps", "example", "prereq", "context", "result"})
        has_code = bool(tags & {"codeblock", "codeph", "simpletable", "table", "ul", "ol", "note"})

    score = 0.0
    if has_title:
        score += 25.0
    else:
        issues.append(
            {
                "category": "structure",
                "severity": "warning",
                "file_path": rel_path,
                "message": "Missing topic title.",
            }
        )
    if has_shortdesc:
        score += 25.0
    else:
        issues.append(
            {
                "category": "structure",
                "severity": "info",
                "file_path": rel_path,
                "message": "Missing <shortdesc> summary for AI snippet extraction.",
            }
        )
    if has_heading:
        score += 25.0
    else:
        issues.append(
            {
                "category": "structure",
                "severity": "info",
                "file_path": rel_path,
                "message": "No sections/headings detected for chunking.",
            }
        )
    if has_code:
        score += 25.0
    else:
        issues.append(
            {
                "category": "structure",
                "severity": "info",
                "file_path": rel_path,
                "message": "No codeblock, list, table, or note elements found.",
            }
        )
    return score, issues


def compute_agent_readiness(
    repo_path: Path | str,
    db_path: Path | str,
    *,
    persist: bool = True,
    stale_days: int = 180,
) -> dict[str, Any]:
    """Compute a 0-100 AI agent readiness score across 5 dimensions and optionally persist it."""
    repo = Path(repo_path).resolve()
    db = Path(db_path)
    computed_at = datetime.now(timezone.utc).isoformat()
    issues: list[dict[str, str]] = []

    topics: list[dict[str, Any]] = []
    if db.exists():
        with GraphStore(db) as store:
            all_topics = store.get_topics()
            topics = [
                t
                for t in all_topics
                if str(t.get("status") or "").strip().lower() not in {"deprecated", "archived"}
            ]
            val_report = DitaValidator(repo, store=store).validate()
    else:
        val_report = DitaValidator(repo, store=None).validate()

    topics_total = len(topics)
    topic_fps = [normalize_path(str(t.get("file_path") or "")) for t in topics]

    # 1. Retrievability (RAG FTS5 coverage)
    rag_indexed_fps: set[str] = set()
    used_fts5 = False
    if db.exists():
        conn = sqlite3.connect(str(db), check_same_thread=False)
        try:
            if _table_exists(conn, "rag_fts"):
                used_fts5 = True
                rows = conn.execute("SELECT file_path FROM rag_fts").fetchall()
                rag_indexed_fps = {normalize_path(str(r[0] or "")) for r in rows if r[0]}
            elif _table_exists(conn, "rag_chunks"):
                rows = conn.execute("SELECT file_path FROM rag_chunks").fetchall()
                rag_indexed_fps = {normalize_path(str(r[0] or "")) for r in rows if r[0]}
        except sqlite3.OperationalError:
            rag_indexed_fps = set()
        finally:
            conn.close()

    if topics_total == 0:
        retrievability_score = 0
    else:
        covered_rag = sum(1 for fp in topic_fps if fp in rag_indexed_fps)
        raw_ret = (covered_rag / topics_total) * 100.0
        if not used_fts5 and covered_rag > 0:
            raw_ret *= 0.85
        retrievability_score = int(round(max(0.0, min(100.0, raw_ret))))
        if covered_rag < topics_total:
            issues.append(
                {
                    "category": "retrievability",
                    "severity": "warning",
                    "file_path": "",
                    "message": f"{topics_total - covered_rag} active topic(s) missing from RAG index.",
                }
            )

    # 2. Structure (titles, shortdesc, headings/sections, code/lists/tables)
    if topics_total == 0:
        structure_score = 0
    else:
        per_topic_scores: list[float] = []
        for fp in topic_fps:
            t_score, t_issues = _score_topic_structure(repo / fp, fp)
            per_topic_scores.append(t_score)
            issues.extend(t_issues)
        structure_score = int(round(max(0.0, min(100.0, sum(per_topic_scores) / topics_total))))

    # 3. llms.txt coverage
    llms_text = generate_llms_txt(repo, db)
    topics_in_llms = sum(1 for fp in topic_fps if f"]({fp})" in llms_text)
    if topics_total == 0:
        llms_coverage_score = 0
    else:
        llms_coverage_score = int(round(max(0.0, min(100.0, (topics_in_llms / topics_total) * 100.0))))
        if topics_in_llms < topics_total:
            issues.append(
                {
                    "category": "llms_coverage",
                    "severity": "warning",
                    "file_path": "",
                    "message": f"{topics_total - topics_in_llms} active topic(s) missing from llms.txt.",
                }
            )

    # 4. Link health (DitaValidator)
    broken_issues = [iss for iss in val_report.issues if iss.code in _BROKEN_LINK_CODES]
    broken_links = len(broken_issues)
    for iss in broken_issues[:25]:
        code_str = iss.code.value if hasattr(iss.code, "value") else str(iss.code)
        issues.append(
            {
                "category": "link_health",
                "severity": "error",
                "file_path": iss.file_path,
                "message": f"[{code_str}] {iss.message}",
            }
        )
    if topics_total == 0:
        link_health_score = 100 if broken_links == 0 else 0
    else:
        link_health_score = int(
            round(max(0.0, min(100.0, (1.0 - broken_links / max(1, topics_total)) * 100.0)))
        )

    # 5. Freshness (staleness)
    stale_list = find_stale_topics(repo, days=stale_days)
    stale_topics = len(stale_list)
    for st in stale_list[:25]:
        issues.append(
            {
                "category": "freshness",
                "severity": "warning",
                "file_path": st["file_path"],
                "message": f"Topic last updated {st['last_updated']} ({st['age_days']} days ago).",
            }
        )
    if topics_total == 0:
        freshness_score = 100 if stale_topics == 0 else 0
    else:
        freshness_score = int(
            round(max(0.0, min(100.0, (1.0 - stale_topics / max(1, topics_total)) * 100.0)))
        )

    overall_score = int(
        round(
            0.25 * retrievability_score
            + 0.25 * structure_score
            + 0.20 * llms_coverage_score
            + 0.15 * link_health_score
            + 0.15 * freshness_score
        )
    )
    overall_score = max(0, min(100, overall_score))

    breakdown = {
        "retrievability_score": retrievability_score,
        "structure_score": structure_score,
        "llms_coverage_score": llms_coverage_score,
        "link_health_score": link_health_score,
        "freshness_score": freshness_score,
    }

    result: dict[str, Any] = {
        "overall_score": overall_score,
        "breakdown": breakdown,
        "topics_total": topics_total,
        "topics_in_llms": topics_in_llms,
        "broken_links": broken_links,
        "stale_topics": stale_topics,
        "issues": issues,
        "computed_at": computed_at,
    }

    if persist:
        db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db), check_same_thread=False)
        try:
            _ensure_readiness_table(conn)
            details_payload = json.dumps({"breakdown": breakdown, "issues": issues})
            with conn:
                conn.execute(
                    """
                    INSERT INTO readiness_scores (
                        overall_score,
                        retrievability_score,
                        structure_score,
                        llms_coverage_score,
                        link_health_score,
                        freshness_score,
                        topics_total,
                        topics_in_llms,
                        broken_links,
                        stale_topics,
                        details_json,
                        computed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        overall_score,
                        retrievability_score,
                        structure_score,
                        llms_coverage_score,
                        link_health_score,
                        freshness_score,
                        topics_total,
                        topics_in_llms,
                        broken_links,
                        stale_topics,
                        details_payload,
                        computed_at,
                    ),
                )
        finally:
            conn.close()

    return result


def get_latest_readiness(db_path: Path | str) -> dict[str, Any] | None:
    """Fetch the most recently persisted readiness score from SQLite, if any."""
    db = Path(db_path)
    if not db.exists():
        return None
    conn = sqlite3.connect(str(db), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        if not _table_exists(conn, "readiness_scores"):
            return None
        row = conn.execute(
            "SELECT * FROM readiness_scores ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        try:
            details = json.loads(d.get("details_json") or "{}")
        except json.JSONDecodeError:
            details = {}
        breakdown = details.get("breakdown") if isinstance(details.get("breakdown"), dict) else {}
        if not breakdown:
            breakdown = {
                "retrievability_score": int(d.get("retrievability_score", 0)),
                "structure_score": int(d.get("structure_score", 0)),
                "llms_coverage_score": int(d.get("llms_coverage_score", 0)),
                "link_health_score": int(d.get("link_health_score", 0)),
                "freshness_score": int(d.get("freshness_score", 0)),
            }
        issues = details.get("issues") if isinstance(details.get("issues"), list) else []
        return {
            "id": d.get("id"),
            "overall_score": int(d.get("overall_score", 0)),
            "breakdown": breakdown,
            "topics_total": int(d.get("topics_total", 0)),
            "topics_in_llms": int(d.get("topics_in_llms", 0)),
            "broken_links": int(d.get("broken_links", 0)),
            "stale_topics": int(d.get("stale_topics", 0)),
            "issues": issues,
            "computed_at": str(d.get("computed_at") or ""),
        }
    finally:
        conn.close()
