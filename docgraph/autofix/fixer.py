"""Confidence-gated broken link auto-fixer using difflib similarity and audit log."""

from __future__ import annotations

from datetime import datetime, timezone
import difflib
import json
from pathlib import Path
import posixpath
import sqlite3
from typing import Any

from lxml import etree

from docgraph.parser.dita_parser import localname, make_secure_xml_parser
from docgraph.graph.models import normalize_path
from docgraph.graph.store import GraphStore
from docgraph.validator.validator import DitaValidator


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_autofix_table(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS autofix_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                repo_id INTEGER NOT NULL DEFAULT 1,
                file_path TEXT NOT NULL,
                fix_type TEXT NOT NULL,
                original_value TEXT NOT NULL DEFAULT '',
                fixed_value TEXT NOT NULL DEFAULT '',
                confidence REAL NOT NULL DEFAULT 0.0,
                status TEXT NOT NULL DEFAULT 'applied',
                actor TEXT NOT NULL DEFAULT 'autofix',
                details_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            )
            """
        )


def log_autofix(
    db_path: Path | str,
    *,
    repo_id: int = 1,
    file_path: str,
    fix_type: str,
    original_value: str,
    fixed_value: str,
    confidence: float,
    status: str = "applied",
    actor: str = "autofix",
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Record an autofix operation in the SQLite `autofix_log` table."""
    p = Path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        _ensure_autofix_table(conn)
        now = _utc_now()
        with conn:
            cur = conn.execute(
                """
                INSERT INTO autofix_log (
                    repo_id, file_path, fix_type, original_value, fixed_value,
                    confidence, status, actor, details_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(repo_id),
                    normalize_path(file_path),
                    str(fix_type),
                    str(original_value),
                    str(fixed_value),
                    float(confidence),
                    str(status),
                    str(actor or "autofix"),
                    json.dumps(details or {}),
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM autofix_log WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return dict(row) if row else {}
    finally:
        conn.close()


def list_autofix_history(
    db_path: Path | str,
    *,
    repo_id: int | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Return autofix audit history entries newest first."""
    p = Path(db_path)
    if not p.exists():
        return []
    conn = sqlite3.connect(str(p), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        _ensure_autofix_table(conn)
        clauses: list[str] = []
        params: list[Any] = []
        if repo_id is not None:
            clauses.append("repo_id = ?")
            params.append(int(repo_id))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(int(limit))
        rows = conn.execute(
            f"SELECT * FROM autofix_log {where} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()
        results: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            try:
                d["details"] = json.loads(d.get("details_json") or "{}")
            except json.JSONDecodeError:
                d["details"] = {}
            results.append(d)
        return results
    finally:
        conn.close()


def _candidate_topics(repo: Path, store: GraphStore | None) -> list[str]:
    candidates: set[str] = set()
    if repo.is_dir():
        for fp in DitaValidator(repo, store=store).discover_files():
            if fp.endswith(".dita"):
                candidates.add(normalize_path(fp))
    if store is not None:
        for t in store.get_topics():
            fp = str(t.get("file_path") or "").strip()
            if fp:
                candidates.add(normalize_path(fp))
    return sorted(candidates)


def _compute_href_confidence(broken_href: str, source_file: str, candidate: str) -> tuple[float, str]:
    """Compute similarity ratio between broken href (with optional #frag) and relative candidate."""
    href_file, frag = (broken_href.split("#", 1) + [""])[:2] if "#" in broken_href else (broken_href, "")
    src_dir = posixpath.dirname(normalize_path(source_file))
    rel_target = (
        posixpath.relpath(candidate, src_dir)
        if src_dir and src_dir != "."
        else candidate
    )
    score_rel = difflib.SequenceMatcher(None, href_file, rel_target).ratio()
    score_full = difflib.SequenceMatcher(None, href_file, candidate).ratio()
    score_base = difflib.SequenceMatcher(
        None,
        posixpath.basename(href_file),
        posixpath.basename(candidate),
    ).ratio()
    confidence = round(max(score_rel, score_full, score_base), 4)
    new_href = f"{rel_target}#{frag}" if frag else rel_target
    return confidence, new_href


def fix_broken_link(
    repo_path: Path | str,
    file_path: str,
    broken_href: str,
    *,
    store: GraphStore | None = None,
    db_path: Path | str | None = None,
    threshold: float = 0.85,
    apply: bool = False,
    actor: str = "autofix",
    repo_id: int = 1,
) -> dict[str, Any]:
    """Suggest or auto-fix a broken xref/conref href when confidence >= threshold."""
    repo = Path(repo_path).resolve()
    rel_source = normalize_path(file_path)
    full_source = (repo / rel_source).resolve()
    if not full_source.is_relative_to(repo):
        raise PermissionError(f"Path '{file_path}' escapes repository root.")
    if not full_source.is_file():
        raise FileNotFoundError(f"Source DITA file not found: '{file_path}'")

    candidates = [c for c in _candidate_topics(repo, store) if c != rel_source]
    best_cand = ""
    best_href = ""
    best_score = 0.0
    for cand in candidates:
        score, rel_href = _compute_href_confidence(broken_href, rel_source, cand)
        if score > best_score:
            best_score = score
            best_cand = cand
            best_href = rel_href

    eligible = bool(best_cand and best_score >= float(threshold))
    result: dict[str, Any] = {
        "file_path": rel_source,
        "broken_href": broken_href,
        "suggested_href": best_href,
        "target_file": best_cand,
        "confidence": best_score,
        "threshold": float(threshold),
        "eligible": eligible,
        "applied": False,
        "action": "auto_fix" if eligible else "suggestion_only",
        "reason": (
            f"Best match '{best_cand}' meets >= {threshold:.2f} confidence ({best_score:.2f})."
            if eligible
            else f"Confidence {best_score:.2f} is below required {threshold:.2f}; suggestion only."
        ),
    }

    if not apply or not eligible:
        return result

    raw = full_source.read_bytes()
    root = etree.fromstring(raw, parser=make_secure_xml_parser())
    changed = 0
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if localname(el) == "xref" and (el.attrib.get("href") or "").strip() == broken_href:
            el.attrib["href"] = best_href
            changed += 1
        elif (el.attrib.get("conref") or "").strip() == broken_href:
            el.attrib["conref"] = best_href
            changed += 1

    if changed > 0:
        xml_out = etree.tostring(root, encoding="utf-8", xml_declaration=True).decode("utf-8")
        full_source.write_text(xml_out, encoding="utf-8")
        result["applied"] = True
        result["replacements"] = changed
        target_db = db_path if db_path is not None else (repo / ".docgraph" / "docgraph.db")
        log_entry = log_autofix(
            target_db,
            repo_id=repo_id,
            file_path=rel_source,
            fix_type="broken_link",
            original_value=broken_href,
            fixed_value=best_href,
            confidence=best_score,
            status="applied",
            actor=actor,
            details={"replacements": changed, "target_file": best_cand},
        )
        result["log_id"] = log_entry.get("id")
    else:
        result["applied"] = False
        result["action"] = "not_found"
        result["reason"] = f"'{broken_href}' not found in '{rel_source}'."

    return result
