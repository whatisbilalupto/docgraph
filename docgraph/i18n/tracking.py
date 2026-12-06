"""XLIFF 1.2/2.0 parsing, DITA XML AST element diffing, and translation invalidation hooks."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any

from lxml import etree

from docgraph.i18n.models import (
    TranslationImpactItem,
    TranslationImpactReport,
    TranslationStatus,
    TranslationUnit,
)


def _make_secure_parser() -> etree.XMLParser:
    """Create a hardened lxml XMLParser blocking external entities and network access."""
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
    )


def _localname(element: etree._Element) -> str:
    """Return the local tag name without any XML namespace prefix."""
    if not isinstance(element.tag, str):
        return ""
    return etree.QName(element.tag).localname


def _normalize_ws(text: str | None) -> str:
    """Collapse insignificant XML formatting whitespace."""
    if not text:
        return ""
    return " ".join(text.split())


def _normalize_path(path_str: str | None) -> str:
    """Normalize relative path separators to forward slashes."""
    return str(path_str or "").strip().replace("\\", "/").lstrip("./")


def _extract_inline_text(element: etree._Element | None) -> str:
    """Extract normalized plain text from an XLIFF <source> or <target> element."""
    if element is None:
        return ""
    return _normalize_ws("".join(element.itertext()))


def _ensure_translation_tables(conn: sqlite3.Connection) -> None:
    """Ensure translation_status and translation_impacts tables exist in SQLite."""
    with conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS translation_status (
                element_id TEXT NOT NULL,
                topic_id TEXT NOT NULL DEFAULT '',
                file_path TEXT NOT NULL DEFAULT '',
                language TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'valid',
                last_change_id TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT '',
                source_text TEXT NOT NULL DEFAULT '',
                target_text TEXT NOT NULL DEFAULT '',
                xliff_file TEXT NOT NULL DEFAULT '',
                xliff_version TEXT NOT NULL DEFAULT '1.2',
                PRIMARY KEY (element_id, language)
            );

            CREATE TABLE IF NOT EXISTS translation_impacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                change_id TEXT NOT NULL,
                element_id TEXT NOT NULL,
                topic_id TEXT NOT NULL DEFAULT '',
                file_path TEXT NOT NULL DEFAULT '',
                languages_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'invalid',
                report_markdown TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT '',
                UNIQUE(change_id, element_id)
            );

            CREATE INDEX IF NOT EXISTS idx_translation_status_topic
                ON translation_status(topic_id);
            CREATE INDEX IF NOT EXISTS idx_translation_status_lang
                ON translation_status(language);
            CREATE INDEX IF NOT EXISTS idx_translation_status_state
                ON translation_status(status);
            CREATE INDEX IF NOT EXISTS idx_translation_impacts_change
                ON translation_impacts(change_id);
            """
        )


def _infer_language_from_path(xliff_path: Path, translations_root: Path | None) -> str:
    """Infer BCP-47 language tag from `translations/<lang>/file.xlf` when omitted in XML."""
    if translations_root is not None:
        try:
            rel = xliff_path.resolve().relative_to(translations_root.resolve())
            if len(rel.parts) >= 2:
                return rel.parts[0]
        except Exception:
            pass
    parent_name = xliff_path.parent.name
    if parent_name and parent_name.lower() not in {"translations", "xliff", "l10n", "i18n"}:
        return parent_name
    return ""


def parse_xliff_file(
    xliff_path: Path | str,
    *,
    translations_root: Path | None = None,
) -> list[TranslationUnit]:
    """Parse an XLIFF 1.2 or 2.0 file securely without ever modifying `<target>` text."""
    path = Path(xliff_path)
    if not path.is_file():
        return []

    parser = _make_secure_parser()
    try:
        tree = etree.parse(str(path), parser)
    except (etree.XMLSyntaxError, OSError, ValueError):
        return []

    root = tree.getroot()
    if root is None or _localname(root) != "xliff":
        return []

    version = str(root.get("version") or "").strip()
    root_trg_lang = str(root.get("trgLang") or "").strip()
    inferred_lang = _infer_language_from_path(path, translations_root)
    rel_xliff = (
        path.relative_to(translations_root).as_posix()
        if translations_root is not None and translations_root in path.parents
        else path.as_posix()
    )

    is_v2 = version.startswith("2") or bool(root_trg_lang)
    units: list[TranslationUnit] = []

    for elem in root.iter():
        if _localname(elem) != "file":
            continue

        file_original = _normalize_path(elem.get("original") or elem.get("id") or "")
        file_lang = str(
            elem.get("target-language")
            or elem.get("trgLang")
            or root_trg_lang
            or inferred_lang
            or ""
        ).strip()
        if not file_lang:
            file_lang = "und"

        topic_id = Path(file_original).stem if file_original else ""

        if is_v2 or any(_localname(sub) == "unit" for sub in elem.iter()):
            xliff_ver = version or "2.0"
            for sub in elem.iter():
                if _localname(sub) != "unit":
                    continue
                unit_id = str(sub.get("id") or sub.get("name") or "").strip()
                if not unit_id:
                    continue
                source_texts: list[str] = []
                target_texts: list[str] = []
                for child in sub.iter():
                    lname = _localname(child)
                    if lname == "source":
                        txt = _extract_inline_text(child)
                        if txt:
                            source_texts.append(txt)
                    elif lname == "target":
                        txt = _extract_inline_text(child)
                        if txt:
                            target_texts.append(txt)
                units.append(
                    TranslationUnit(
                        element_id=unit_id,
                        language=file_lang,
                        topic_id=topic_id,
                        file_path=file_original,
                        source_text=" ".join(source_texts),
                        target_text=" ".join(target_texts),
                        xliff_file=rel_xliff,
                        xliff_version=xliff_ver,
                        status=TranslationStatus.VALID.value,
                    )
                )
        else:
            xliff_ver = version or "1.2"
            for sub in elem.iter():
                if _localname(sub) != "trans-unit":
                    continue
                unit_id = str(sub.get("id") or sub.get("resname") or "").strip()
                if not unit_id:
                    continue
                src_el = None
                trg_el = None
                for child in sub:
                    lname = _localname(child)
                    if lname == "source" and src_el is None:
                        src_el = child
                    elif lname == "target" and trg_el is None:
                        trg_el = child
                units.append(
                    TranslationUnit(
                        element_id=unit_id,
                        language=file_lang,
                        topic_id=topic_id,
                        file_path=file_original,
                        source_text=_extract_inline_text(src_el),
                        target_text=_extract_inline_text(trg_el),
                        xliff_file=rel_xliff,
                        xliff_version=xliff_ver,
                        status=TranslationStatus.VALID.value,
                    )
                )

    return units


def parse_xliff_directory(translations_dir: Path | str) -> list[TranslationUnit]:
    """Scan `translations/` for `.xlf` / `.xliff` files and return parsed TranslationUnits."""
    root_dir = Path(translations_dir)
    if not root_dir.exists() or not root_dir.is_dir():
        return []

    files = sorted(
        {
            p
            for pattern in ("*.xlf", "*.xliff")
            for p in root_dir.rglob(pattern)
            if p.is_file()
        }
    )
    units: list[TranslationUnit] = []
    for fpath in files:
        units.extend(parse_xliff_file(fpath, translations_root=root_dir))
    return units


def _lookup_topic_id_by_path(conn: sqlite3.Connection, file_path: str) -> str:
    """Resolve DITA topic_id from SQLite `topics` table when indexed."""
    if not file_path:
        return ""
    try:
        row = conn.execute(
            "SELECT id, file_path FROM topics WHERE file_path = ? LIMIT 1",
            (file_path,),
        ).fetchone()
        if row and row["id"]:
            return str(row["id"])
        rows = conn.execute("SELECT id, file_path FROM topics").fetchall()
        norm = _normalize_path(file_path)
        for r in rows:
            fp = _normalize_path(r["file_path"])
            if fp == norm or fp.endswith("/" + norm) or norm.endswith("/" + fp):
                if r["id"]:
                    return str(r["id"])
    except sqlite3.OperationalError:
        pass
    return Path(file_path).stem


def sync_xliff_translations(
    repo_path: Path | str,
    db_path: Path | str,
    *,
    translations_dir: Path | str | None = None,
) -> list[TranslationUnit]:
    """Parse XLIFF files under `translations/` and seed `translation_status` (defaulting new rows to `valid`)."""
    repo = Path(repo_path)
    db = Path(db_path)
    db.parent.mkdir(parents=True, exist_ok=True)
    tdir = Path(translations_dir) if translations_dir is not None else (repo / "translations")
    units = parse_xliff_directory(tdir)
    now = datetime.now(timezone.utc).isoformat()

    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        _ensure_translation_tables(conn)
        with conn:
            for unit in units:
                resolved_topic_id = _lookup_topic_id_by_path(conn, unit.file_path) or unit.topic_id
                unit.topic_id = resolved_topic_id
                conn.execute(
                    """
                    INSERT OR IGNORE INTO translation_status (
                        element_id, topic_id, file_path, language, status,
                        last_change_id, updated_at, source_text, target_text,
                        xliff_file, xliff_version
                    ) VALUES (?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?)
                    """,
                    (
                        unit.element_id,
                        resolved_topic_id,
                        unit.file_path,
                        unit.language,
                        TranslationStatus.VALID.value,
                        now,
                        unit.source_text,
                        unit.target_text,
                        unit.xliff_file,
                        unit.xliff_version,
                    ),
                )
        return units
    finally:
        conn.close()


def _serialize_own_scope(element: etree._Element, *, is_root_id_elem: bool = False) -> Any:
    """Build a canonical AST signature for an element's own scope.

    Descendants that have their own `id` attribute are excluded from the ancestor's
    content signature (only their normalized `.tail` text, which belongs to the parent,
    is kept). Changes to a descendant without an `id` remain part of this element's
    signature so edits are attributed to the nearest ancestor with an `id`.
    """
    tag = _localname(element)
    attrs = tuple(sorted((str(k), str(v)) for k, v in element.attrib.items()))
    text = _normalize_ws(element.text)
    children_sigs: list[Any] = []
    for child in element:
        if not isinstance(child.tag, str):
            continue
        child_id = str(child.get("id") or "").strip()
        tail = _normalize_ws(child.tail)
        if child_id and not is_root_id_elem:
            # Child has its own ID -> tracked independently; preserve parent's tail text only.
            children_sigs.append(("__ID_REF__", _localname(child), child_id, tail))
        elif child_id and is_root_id_elem:
            # Same for direct children of an id-bearing root: track independently.
            children_sigs.append(("__ID_REF__", _localname(child), child_id, tail))
        else:
            children_sigs.append((_serialize_own_scope(child, is_root_id_elem=False), tail))
    return (tag, attrs, text, tuple(children_sigs))


def _collect_id_signatures(xml_content: str | bytes | None) -> dict[str, Any]:
    """Parse XML securely and map each element `id` to its own-scope AST signature."""
    if xml_content is None:
        return {}
    raw_bytes = xml_content.encode("utf-8") if isinstance(xml_content, str) else xml_content
    if not raw_bytes or not raw_bytes.strip():
        return {}

    parser = _make_secure_parser()
    try:
        root = etree.fromstring(raw_bytes, parser)
    except (etree.XMLSyntaxError, ValueError):
        return {}

    signatures: dict[str, Any] = {}
    for elem in root.iter():
        if not isinstance(elem.tag, str):
            continue
        elem_id = str(elem.get("id") or "").strip()
        if not elem_id:
            continue
        signatures[elem_id] = _serialize_own_scope(elem, is_root_id_elem=True)
    return signatures


def _collect_id_signatures_ignoring_id_children(xml_content: str | bytes | None) -> dict[str, Any]:
    """Collect element signatures where adding/removing id-bearing children does not dirty parent."""
    if xml_content is None:
        return {}
    raw_bytes = xml_content.encode("utf-8") if isinstance(xml_content, str) else xml_content
    if not raw_bytes or not raw_bytes.strip():
        return {}

    parser = _make_secure_parser()
    try:
        root = etree.fromstring(raw_bytes, parser)
    except (etree.XMLSyntaxError, ValueError):
        return {}

    def _sig_no_child_id(el: etree._Element) -> Any:
        tag = _localname(el)
        attrs = tuple(sorted((str(k), str(v)) for k, v in el.attrib.items()))
        text = _normalize_ws(el.text)
        child_parts: list[Any] = []
        for ch in el:
            if not isinstance(ch.tag, str):
                continue
            ch_id = str(ch.get("id") or "").strip()
            tail = _normalize_ws(ch.tail)
            if ch_id:
                if tail:
                    child_parts.append(("__TAIL__", tail))
            else:
                child_parts.append((_sig_no_child_id(ch), tail))
        return (tag, attrs, text, tuple(child_parts))

    signatures: dict[str, Any] = {}
    for elem in root.iter():
        if not isinstance(elem.tag, str):
            continue
        elem_id = str(elem.get("id") or "").strip()
        if elem_id:
            signatures[elem_id] = _sig_no_child_id(elem)
    return signatures


def compute_changed_element_ids(
    before_xml: str | bytes | None,
    after_xml: str | bytes | None,
) -> list[str]:
    """Compare two XML documents via lxml AST and return sorted changed/added/removed element IDs.

    - Ignores insignificant formatting/whitespace differences.
    - Changes inside elements without an `id` are attributed to the nearest ancestor with an `id`.
    - Adding/removing/modifying an element with its own `id` flags that element's `id` without
      falsely invalidating unaffected sibling or ancestor containers.
    """
    before_sigs = _collect_id_signatures_ignoring_id_children(before_xml)
    after_sigs = _collect_id_signatures_ignoring_id_children(after_xml)

    changed: set[str] = set()
    all_ids = set(before_sigs.keys()) | set(after_sigs.keys())
    for elem_id in all_ids:
        if elem_id not in before_sigs or elem_id not in after_sigs:
            changed.add(elem_id)
        elif before_sigs[elem_id] != after_sigs[elem_id]:
            changed.add(elem_id)
    return sorted(changed)


def render_translation_report(
    change_id: str,
    impacted_items: list[TranslationImpactItem],
) -> str:
    """Render Markdown translation impact report with clear per-element invalidation lines."""
    lines: list[str] = [
        f"# Translation Impact Report — {change_id}",
        "",
    ]
    if not impacted_items:
        lines.append(f"No tracked translation elements impacted by `{change_id}`.")
        return "\n".join(lines) + "\n"

    all_langs = sorted({lang for item in impacted_items for lang in item.languages})
    lines.append(
        f"- **Change ID**: `{change_id}`"
    )
    lines.append(
        f"- **Impacted Elements**: {len(impacted_items)}"
    )
    lines.append(
        f"- **Affected Languages**: {', '.join(all_langs) if all_langs else 'none'}"
    )
    lines.append("")
    lines.append("## Impacted Elements")
    lines.append("")
    for item in impacted_items:
        langs_str = ", ".join(item.languages) if item.languages else "none"
        lines.append(
            f"- Element {item.element_id} changed in {change_id}, {langs_str} invalid, needs re-translation"
        )
    lines.append("")
    return "\n".join(lines)


def record_translation_impact(
    change_id: str,
    repo_path: Path | str,
    db_path: Path | str,
    *,
    changed_elements: list[str] | None = None,
    before_xml: str | bytes | None = None,
    after_xml: str | bytes | None = None,
    before_after_files: list[tuple[str, str | bytes | None, str | bytes | None] | dict[str, Any]] | None = None,
    file_path: str = "",
    topic_id: str = "",
    languages: list[str] | None = None,
    write_report: bool = True,
    report_path: Path | str | None = None,
) -> TranslationImpactReport:
    """Mark changed DITA element IDs as `invalid` across all tracked languages and record report."""
    repo = Path(repo_path)
    db = Path(db_path)
    db.parent.mkdir(parents=True, exist_ok=True)

    # Ensure existing XLIFF files are synced into translation_status first.
    sync_xliff_translations(repo, db)

    element_file_map: dict[str, str] = {}
    impacted_ids: set[str] = set()

    if changed_elements:
        for eid in changed_elements:
            clean = str(eid or "").strip()
            if clean:
                impacted_ids.add(clean)
                if file_path:
                    element_file_map[clean] = _normalize_path(file_path)

    if before_xml is not None or after_xml is not None:
        for eid in compute_changed_element_ids(before_xml, after_xml):
            impacted_ids.add(eid)
            if file_path:
                element_file_map[eid] = _normalize_path(file_path)

    if before_after_files:
        for entry in before_after_files:
            if isinstance(entry, dict):
                fpath = _normalize_path(entry.get("file_path") or "")
                b_xml = entry.get("before_xml")
                a_xml = entry.get("after_xml")
            else:
                fpath_raw, b_xml, a_xml = entry
                fpath = _normalize_path(fpath_raw)
            for eid in compute_changed_element_ids(b_xml, a_xml):
                impacted_ids.add(eid)
                if fpath:
                    element_file_map[eid] = fpath

    now = datetime.now(timezone.utc).isoformat()
    sorted_ids = sorted(impacted_ids)

    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        _ensure_translation_tables(conn)

        impacted_items: list[TranslationImpactItem] = []
        affected_langs_set: set[str] = set()
        invalid_count = 0

        with conn:
            for eid in sorted_ids:
                existing_rows = conn.execute(
                    "SELECT element_id, topic_id, file_path, language FROM translation_status WHERE element_id = ? ORDER BY language",
                    (eid,),
                ).fetchall()

                langs_for_eid: list[str] = []
                resolved_file = element_file_map.get(eid, _normalize_path(file_path))
                resolved_topic = topic_id or (Path(resolved_file).stem if resolved_file else "")

                if existing_rows:
                    conn.execute(
                        """
                        UPDATE translation_status
                        SET status = ?, last_change_id = ?, updated_at = ?
                        WHERE element_id = ?
                        """,
                        (TranslationStatus.INVALID.value, change_id, now, eid),
                    )
                    for r in existing_rows:
                        langs_for_eid.append(str(r["language"]))
                        if not resolved_file and r["file_path"]:
                            resolved_file = str(r["file_path"])
                        if not resolved_topic and r["topic_id"]:
                            resolved_topic = str(r["topic_id"])
                    invalid_count += len(existing_rows)
                elif languages:
                    for lang in sorted({str(l).strip() for l in languages if str(l).strip()}):
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO translation_status (
                                element_id, topic_id, file_path, language, status,
                                last_change_id, updated_at, source_text, target_text,
                                xliff_file, xliff_version
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, '', '', '', '1.2')
                            """,
                            (
                                eid,
                                resolved_topic,
                                resolved_file,
                                lang,
                                TranslationStatus.INVALID.value,
                                change_id,
                                now,
                            ),
                        )
                        langs_for_eid.append(lang)
                    invalid_count += len(langs_for_eid)
                else:
                    # Check if repo has tracked languages in translation_status; do not pollute
                    # translation_status with untracked container IDs if XLIFF didn't track this element.
                    pass

                langs_for_eid = sorted(set(langs_for_eid))
                affected_langs_set.update(langs_for_eid)

                if existing_rows or languages:
                    impacted_items.append(
                        TranslationImpactItem(
                            element_id=eid,
                            topic_id=resolved_topic,
                            file_path=resolved_file,
                            languages=langs_for_eid,
                            status=TranslationStatus.INVALID.value,
                        )
                    )

            report_md = render_translation_report(change_id, impacted_items)
            for item in impacted_items:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO translation_impacts (
                        change_id, element_id, topic_id, file_path,
                        languages_json, status, report_markdown, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        change_id,
                        item.element_id,
                        item.topic_id,
                        item.file_path,
                        json.dumps(item.languages),
                        item.status,
                        report_md,
                        now,
                    ),
                )

        written_path: str | None = None
        if write_report:
            target_report = Path(report_path) if report_path is not None else (repo / "translation-report.md")
            target_report.parent.mkdir(parents=True, exist_ok=True)
            target_report.write_text(report_md, encoding="utf-8")
            written_path = str(target_report)

        return TranslationImpactReport(
            change_id=change_id,
            changed_elements=[item.element_id for item in impacted_items] or sorted_ids,
            affected_languages=sorted(affected_langs_set),
            invalid_count=invalid_count,
            impacted_items=impacted_items,
            report_markdown=report_md,
            report_path=written_path,
        )
    finally:
        conn.close()


def get_translation_impact(
    repo_path: Path | str,
    db_path: Path | str,
    *,
    change_id: str | None = None,
) -> dict[str, Any]:
    """Retrieve recorded translation impacts for a specific `change_id` or all changes."""
    repo = Path(repo_path)
    db = Path(db_path)
    if not db.exists():
        return {
            "change_id": change_id or "",
            "changed_elements": [],
            "affected_languages": [],
            "invalid_count": 0,
            "impacted_items": [],
            "report_markdown": "",
            "report_path": None,
        }

    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        _ensure_translation_tables(conn)
        if change_id:
            rows = conn.execute(
                "SELECT * FROM translation_impacts WHERE change_id = ? ORDER BY element_id",
                (change_id,),
            ).fetchall()
            items: list[TranslationImpactItem] = []
            langs_set: set[str] = set()
            report_md = ""
            for r in rows:
                try:
                    langs = json.loads(r["languages_json"] or "[]")
                except json.JSONDecodeError:
                    langs = []
                langs_set.update(str(l) for l in langs)
                if not report_md and r["report_markdown"]:
                    report_md = str(r["report_markdown"])
                items.append(
                    TranslationImpactItem(
                        element_id=str(r["element_id"]),
                        topic_id=str(r["topic_id"] or ""),
                        file_path=str(r["file_path"] or ""),
                        languages=[str(l) for l in langs],
                        status=str(r["status"] or TranslationStatus.INVALID.value),
                    )
                )
            if not report_md:
                report_md = render_translation_report(change_id, items)
            invalid_count = sum(len(it.languages) for it in items)
            default_rpt = repo / "translation-report.md"
            return TranslationImpactReport(
                change_id=change_id,
                changed_elements=[it.element_id for it in items],
                affected_languages=sorted(langs_set),
                invalid_count=invalid_count,
                impacted_items=items,
                report_markdown=report_md,
                report_path=str(default_rpt) if default_rpt.is_file() else None,
            ).to_dict()

        rows = conn.execute(
            "SELECT * FROM translation_impacts ORDER BY id DESC"
        ).fetchall()
        by_change: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            cid = str(r["change_id"])
            try:
                langs = json.loads(r["languages_json"] or "[]")
            except json.JSONDecodeError:
                langs = []
            by_change.setdefault(cid, []).append(
                {
                    "element_id": str(r["element_id"]),
                    "topic_id": str(r["topic_id"] or ""),
                    "file_path": str(r["file_path"] or ""),
                    "languages": langs,
                    "status": str(r["status"]),
                    "created_at": str(r["created_at"]),
                }
            )
        return {
            "change_ids": list(by_change.keys()),
            "impacts_by_change": by_change,
            "total": len(rows),
        }
    finally:
        conn.close()


def get_translation_status(
    repo_path: Path | str,
    db_path: Path | str,
    *,
    topic_id: str | None = None,
    sync: bool = True,
) -> dict[str, Any]:
    """Return translation status summary grouped by language plus element rows."""
    repo = Path(repo_path)
    db = Path(db_path)
    if sync:
        sync_xliff_translations(repo, db)

    if not db.exists():
        return {
            "topic_id": topic_id or "",
            "languages": [],
            "units": [],
            "totals": {"valid": 0, "invalid": 0, "needs_review": 0, "total": 0},
        }

    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        _ensure_translation_tables(conn)
        if topic_id and topic_id.strip():
            tid = topic_id.strip()
            norm_tid = _normalize_path(tid)
            rows = conn.execute(
                """
                SELECT * FROM translation_status
                WHERE topic_id = ? OR file_path = ? OR file_path LIKE ?
                ORDER BY language, element_id
                """,
                (tid, norm_tid, f"%/{norm_tid}"),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM translation_status ORDER BY language, element_id"
            ).fetchall()

        lang_counts: dict[str, dict[str, Any]] = {}
        units: list[dict[str, Any]] = []
        totals = {"valid": 0, "invalid": 0, "needs_review": 0, "total": 0}

        for r in rows:
            item = dict(r)
            lang = str(item.get("language") or "und")
            st = str(item.get("status") or TranslationStatus.VALID.value)
            bucket = lang_counts.setdefault(
                lang,
                {"language": lang, "valid": 0, "invalid": 0, "needs_review": 0, "total": 0},
            )
            if st == TranslationStatus.INVALID.value:
                bucket["invalid"] += 1
                totals["invalid"] += 1
            elif st == TranslationStatus.NEEDS_REVIEW.value:
                bucket["needs_review"] += 1
                totals["needs_review"] += 1
            else:
                bucket["valid"] += 1
                totals["valid"] += 1
            bucket["total"] += 1
            totals["total"] += 1
            units.append(item)

        languages_summary = [lang_counts[k] for k in sorted(lang_counts.keys())]
        return {
            "topic_id": topic_id or "",
            "languages": languages_summary,
            "units": units,
            "totals": totals,
        }
    finally:
        conn.close()


def export_xliff_list(
    db_path: Path | str,
    *,
    status: str | None = None,
    language: str | None = None,
    change_id: str | None = None,
    fmt: str = "json",
) -> dict[str, Any] | str:
    """Export invalid / needs-review translation units for localization teams."""
    db = Path(db_path)
    if not db.exists():
        if fmt == "xml":
            return '<?xml version="1.0" encoding="UTF-8"?>\n<xliff-export count="0"/>\n'
        return {"units": [], "total": 0, "languages": [], "xml": ""}

    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        _ensure_translation_tables(conn)
        clauses: list[str] = []
        params: list[Any] = []
        if status and status.strip().lower() != "all":
            clauses.append("status = ?")
            params.append(status.strip().lower())
        elif status is None:
            clauses.append("status IN ('invalid', 'needs-review')")

        if language and language.strip():
            clauses.append("language = ?")
            params.append(language.strip())
        if change_id and change_id.strip():
            clauses.append("last_change_id = ?")
            params.append(change_id.strip())

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"SELECT * FROM translation_status {where_sql} ORDER BY language, file_path, element_id",
            params,
        ).fetchall()
        units = [dict(r) for r in rows]

        root = etree.Element("xliff-export", count=str(len(units)))
        for u in units:
            el = etree.SubElement(
                root,
                "unit",
                id=str(u.get("element_id") or ""),
                language=str(u.get("language") or ""),
                status=str(u.get("status") or ""),
                topic_id=str(u.get("topic_id") or ""),
                file_path=str(u.get("file_path") or ""),
                change_id=str(u.get("last_change_id") or ""),
            )
            src = etree.SubElement(el, "source")
            src.text = str(u.get("source_text") or "")
            trg = etree.SubElement(el, "target")
            trg.text = str(u.get("target_text") or "")

        xml_str = etree.tostring(root, encoding="unicode", pretty_print=True)
        if fmt == "xml":
            return xml_str
        langs = sorted({str(u.get("language") or "") for u in units if u.get("language")})
        return {
            "units": units,
            "total": len(units),
            "languages": langs,
            "xml": xml_str,
        }
    finally:
        conn.close()
