"""Safe lxml DITA normalizers: whitespace, heading hierarchy, and empty topics."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from lxml import etree

from docgraph.parser.dita_parser import localname, make_secure_xml_parser

_PRESERVE_WS_TAGS: frozenset[str] = frozenset({"codeblock", "pre", "msgblock", "lines"})
_INLINE_OR_BLOCK_WS_TAGS: frozenset[str] = frozenset(
    {"p", "shortdesc", "title", "li", "note", "cmd", "info", "stepresult", "dt", "dd"}
)
_HEADING_CLASS_RE = re.compile(r"\bh([1-6])\b", re.IGNORECASE)


def _load_xml_and_target(xml_or_path: Path | str) -> tuple[etree._Element, Path | None]:
    if isinstance(xml_or_path, str) and xml_or_path.lstrip().startswith("<"):
        raw = xml_or_path.encode("utf-8")
        return etree.fromstring(raw, parser=make_secure_xml_parser()), None
    p = Path(xml_or_path)
    raw = p.read_bytes()
    return etree.fromstring(raw, parser=make_secure_xml_parser()), p


def _serialize_xml(root: etree._Element, target: Path | None, *, write: bool) -> str:
    text = etree.tostring(root, encoding="utf-8", xml_declaration=True).decode("utf-8")
    if write and target is not None:
        target.write_text(text, encoding="utf-8")
    return text


def normalize_whitespace(
    xml_or_path: Path | str,
    *,
    write: bool = False,
) -> dict[str, Any]:
    """Collapse redundant whitespace in prose elements while preserving <codeblock>/<pre>."""
    root, target = _load_xml_and_target(xml_or_path)
    changes = 0

    def _visit(el: etree._Element, in_preserve: bool) -> None:
        nonlocal changes
        if not isinstance(el.tag, str):
            return
        tag = localname(el)
        preserve_now = in_preserve or (tag in _PRESERVE_WS_TAGS)
        if not preserve_now and tag in _INLINE_OR_BLOCK_WS_TAGS:
            if el.text:
                cleaned = " ".join(el.text.split())
                if el.text.startswith(" ") and not cleaned.startswith(" "):
                    pass
                if cleaned != el.text:
                    el.text = cleaned
                    changes += 1
        for child in el:
            _visit(child, preserve_now)
            if not preserve_now and tag in _INLINE_OR_BLOCK_WS_TAGS and child.tail:
                cleaned_tail = re.sub(r"[ \t\r\n]+", " ", child.tail)
                if cleaned_tail != child.tail:
                    child.tail = cleaned_tail
                    changes += 1

    _visit(root, False)
    xml_out = _serialize_xml(root, target, write=write)
    return {"changes": changes, "xml": xml_out, "modified": changes > 0}


def fix_heading_hierarchy(
    xml_or_path: Path | str,
    *,
    write: bool = False,
) -> dict[str, Any]:
    """Normalize skipped heading levels (outputclass='h2'..'h6') and empty section titles."""
    root, target = _load_xml_and_target(xml_or_path)
    fixes = 0

    # 1. Repair skipped outputclass heading levels (h1 -> h2 -> h3 without gaps like h2 -> h4)
    current_level = 1
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        oc = (el.attrib.get("outputclass") or "").strip()
        match = _HEADING_CLASS_RE.search(oc)
        if match:
            level = int(match.group(1))
            if level > current_level + 1:
                new_level = current_level + 1
                el.attrib["outputclass"] = _HEADING_CLASS_RE.sub(f"h{new_level}", oc, count=1)
                fixes += 1
                current_level = new_level
            else:
                current_level = level

        # 2. If a <section> begins with <p><b>Title</b></p>, promote it to <title>
        if localname(el) == "section":
            has_title = any(isinstance(c.tag, str) and localname(c) == "title" for c in el)
            if not has_title and len(el) > 0:
                first = el[0]
                if (
                    isinstance(first.tag, str)
                    and localname(first) == "p"
                    and len(first) == 1
                    and isinstance(first[0].tag, str)
                    and localname(first[0]) == "b"
                    and not (first.text or "").strip()
                    and not (first[0].tail or "").strip()
                ):
                    title_text = "".join(first[0].itertext()).strip()
                    if title_text:
                        title_el = etree.Element("title")
                        title_el.text = title_text
                        el.replace(first, title_el)
                        fixes += 1

    xml_out = _serialize_xml(root, target, write=write)
    return {"fixes": fixes, "xml": xml_out, "modified": fixes > 0}


def fix_empty_topics(
    xml_or_path: Path | str,
    *,
    write: bool = False,
) -> dict[str, Any]:
    """Strip redundant empty elements and ensure missing <title>/<body> placeholders."""
    root, target = _load_xml_and_target(xml_or_path)
    fixes = 0

    # Remove completely empty <p>, <note>, <section> elements (no text, no children, no key/conref attrs)
    for parent in list(root.iter()):
        if not isinstance(parent.tag, str):
            continue
        for child in list(parent):
            if not isinstance(child.tag, str):
                continue
            tag = localname(child)
            if tag in {"p", "note", "section"} and len(child) == 0 and not (child.text or "").strip():
                if not any(k in child.attrib for k in ("conref", "keyref", "href", "id")):
                    parent.remove(child)
                    fixes += 1

    # Ensure root topic has non-empty <title> and non-empty body if missing
    title_el = next((c for c in root if isinstance(c.tag, str) and localname(c) == "title"), None)
    if title_el is None:
        title_el = etree.Element("title")
        fallback_title = (root.attrib.get("id") or "Untitled Topic").replace("-", " ").title()
        title_el.text = fallback_title
        root.insert(0, title_el)
        fixes += 1
    elif not "".join(title_el.itertext()).strip():
        title_el.text = (root.attrib.get("id") or "Untitled Topic").replace("-", " ").title()
        fixes += 1

    body_el = next(
        (c for c in root if isinstance(c.tag, str) and localname(c) in {"body", "conbody", "taskbody", "refbody"}),
        None,
    )
    if body_el is not None and len(body_el) == 0 and not "".join(body_el.itertext()).strip():
        p_el = etree.SubElement(body_el, "p")
        p_el.text = "Documentation content pending."
        fixes += 1

    xml_out = _serialize_xml(root, target, write=write)
    return {"fixes": fixes, "xml": xml_out, "modified": fixes > 0}
