"""Stale topic detection based on DITA critdates and file modification timestamps."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lxml import etree

from docgraph.parser.dita_parser import localname, make_secure_xml_parser
from docgraph.validator.validator import DitaValidator


def _parse_iso_date(raw: str) -> datetime | None:
    val = str(raw or "").strip()
    if not val:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(val[:10], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(val)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _extract_topic_last_updated(full_path: Path) -> tuple[datetime, str, str]:
    topic_id = ""
    dates: list[datetime] = []
    try:
        raw = full_path.read_bytes()
        if raw.strip():
            root = etree.fromstring(raw, parser=make_secure_xml_parser())
            topic_id = (root.attrib.get("id") or "").strip()
            for el in root.iter():
                if not isinstance(el.tag, str):
                    continue
                tag = localname(el)
                if tag == "revised":
                    dt = _parse_iso_date(el.attrib.get("modified") or "")
                    if dt is not None:
                        dates.append(dt)
                elif tag == "created":
                    dt = _parse_iso_date(el.attrib.get("date") or "")
                    if dt is not None:
                        dates.append(dt)
                elif tag == "othermeta" and (el.attrib.get("name") or "").strip().lower() in {
                    "last_reviewed",
                    "updated",
                    "modified",
                }:
                    dt = _parse_iso_date(el.attrib.get("content") or "")
                    if dt is not None:
                        dates.append(dt)
    except (OSError, etree.XMLSyntaxError, ValueError):
        pass

    if dates:
        latest = max(dates)
        return latest, "prolog", topic_id

    mtime = datetime.fromtimestamp(full_path.stat().st_mtime, tz=timezone.utc)
    return mtime, "mtime", topic_id


def find_stale_topics(
    repo_path: Path | str,
    days: int = 180,
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return topics whose last updated date exceeds `days` days ago."""
    repo = Path(repo_path).resolve()
    ref_now = now or datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)

    dita_files = [fp for fp in DitaValidator(repo).discover_files() if fp.endswith(".dita")]
    stale: list[dict[str, Any]] = []

    for rel in dita_files:
        full_path = repo / rel
        updated_at, source, topic_id = _extract_topic_last_updated(full_path)
        age_days = (ref_now - updated_at).days
        if age_days > int(days):
            stale.append(
                {
                    "topic_id": topic_id or rel,
                    "file_path": rel,
                    "last_updated": updated_at.date().isoformat(),
                    "date_source": source,
                    "age_days": age_days,
                    "threshold_days": int(days),
                }
            )

    stale.sort(key=lambda item: (-item["age_days"], item["file_path"]))
    return stale
