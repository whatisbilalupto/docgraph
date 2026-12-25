"""Secure DITA XML topic and map parser built on lxml.etree."""

from __future__ import annotations

import hashlib
import posixpath
from pathlib import Path

from lxml import etree

from docgraph.parser.models import (
    ConrefLink,
    KeydefItem,
    KeyrefLink,
    ParsedMap,
    ParsedTopic,
    ParseErrorInfo,
    TopicrefLink,
    XrefLink,
)

TOPIC_ROOT_TAGS: frozenset[str] = frozenset(
    {"topic", "task", "concept", "reference", "troubleshooting", "glossentry"}
)
MAP_ROOT_TAGS: frozenset[str] = frozenset({"map", "bookmap"})
TOPICREF_TAGS: frozenset[str] = frozenset({"topicref", "chapter", "appendix", "mapref"})


class DitaParseError(Exception):
    """Raised when a DITA XML file cannot be read or parsed."""


def make_secure_xml_parser() -> etree.XMLParser:
    """Create a hardened lxml parser blocking external entities and network access."""
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
    )


def localname(element: etree._Element) -> str:
    """Return the local tag name without any XML namespace prefix."""
    return etree.QName(element.tag).localname


_make_secure_parser = make_secure_xml_parser
_localname = localname


def _element_text(element: etree._Element | None) -> str:
    """Extract normalized full text content from an element and its descendants."""
    if element is None:
        return ""
    return " ".join("".join(element.itertext()).split())


def normalize_file_path(path: Path | str, root_dir: Path | str | None = None) -> str:
    """Normalize a file path to POSIX forward-slash format, optionally relative to root_dir."""
    raw = str(path).replace("\\", "/")
    if root_dir is not None:
        root = Path(str(root_dir).replace("\\", "/")).resolve()
        p = Path(raw)
        if p.is_absolute():
            candidate = p.resolve()
        else:
            cwd_candidate = p.resolve()
            try:
                return cwd_candidate.relative_to(root).as_posix()
            except ValueError:
                candidate = (root / p).resolve()
        try:
            return candidate.relative_to(root).as_posix()
        except ValueError:
            return candidate.as_posix()
    return posixpath.normpath(raw)


def extract_conref_parts(conref: str) -> tuple[str, str | None, str | None]:
    """Split a DITA @conref value into (target_file, target_topic_id, conref_target_id)."""
    raw = conref.strip()
    if not raw:
        return ("", None, None)
    if "#" not in raw:
        return (raw.replace("\\", "/"), None, None)

    file_part, fragment = raw.split("#", 1)
    target_file = file_part.replace("\\", "/")
    if "/" in fragment:
        topic_id, element_id = fragment.split("/", 1)
        return (target_file, topic_id or None, element_id or None)
    return (target_file, fragment or None, None)


def _split_href(href: str) -> tuple[str, str | None]:
    """Split an @href value into (target_file, target_id)."""
    raw = href.strip()
    if not raw:
        return ("", None)
    if "#" in raw:
        file_part, fragment = raw.split("#", 1)
        return (file_part.replace("\\", "/"), fragment or None)
    return (raw.replace("\\", "/"), None)


def _find_first_by_localname(root: etree._Element, localname: str) -> etree._Element | None:
    """Find the first descendant element matching localname (namespace-agnostic)."""
    for el in root.iter():
        if isinstance(el.tag, str) and _localname(el) == localname:
            return el
    return None


def _extract_title(root: etree._Element) -> str:
    """Extract the primary <title> text from a topic or map root element."""
    for child in root:
        if isinstance(child.tag, str) and _localname(child) == "title":
            return _element_text(child)
    title_el = _find_first_by_localname(root, "title")
    return _element_text(title_el)


def _extract_othermeta(root: etree._Element) -> dict[str, str]:
    """Collect <othermeta name='...' content='...'/> entries."""
    result: dict[str, str] = {}
    for el in root.iter():
        if isinstance(el.tag, str) and _localname(el) == "othermeta":
            name = (el.attrib.get("name") or "").strip()
            if name:
                result[name] = (el.attrib.get("content") or "").strip()
    return result


def _extract_product(root: etree._Element) -> str:
    """Extract product name from <prodname> or root @product."""
    prodname_el = _find_first_by_localname(root, "prodname")
    text = _element_text(prodname_el)
    if text:
        return text
    return (root.attrib.get("product") or "").strip()


def _extract_version(root: etree._Element) -> str:
    """Extract version from <vrm version='...'/>."""
    vrm_el = _find_first_by_localname(root, "vrm")
    if vrm_el is not None:
        ver = (vrm_el.attrib.get("version") or "").strip()
        if ver:
            return ver
    return (root.attrib.get("version") or "").strip()


def _extract_audience(root: etree._Element) -> str:
    """Extract audience from <audience type='...'/> or root @audience."""
    aud_el = _find_first_by_localname(root, "audience")
    if aud_el is not None:
        aud_type = (aud_el.attrib.get("type") or "").strip()
        if aud_type:
            return aud_type
    return (root.attrib.get("audience") or "").strip()


def _extract_status(root: etree._Element, othermeta: dict[str, str]) -> str:
    """Extract status from othermeta[@name='status']/@content or root @status."""
    if othermeta.get("status"):
        return othermeta["status"]
    return (root.attrib.get("status") or "").strip()


def _extract_navtitle(el: etree._Element) -> str:
    """Extract navtitle from @navtitle or child <topicmeta>/<navtitle>."""
    attr_nav = (el.attrib.get("navtitle") or "").strip()
    if attr_nav:
        return attr_nav
    nav_el = _find_first_by_localname(el, "navtitle")
    return _element_text(nav_el)


def _extract_keydef_value(el: etree._Element) -> str:
    """Extract resolved text value from a <keydef> element."""
    for tag_name in ("keyword", "linktext", "navtitle"):
        found = _find_first_by_localname(el, tag_name)
        text = _element_text(found)
        if text:
            return text
    return (el.attrib.get("navtitle") or "").strip()


def _parse_topic(
    root: etree._Element,
    file_path: str,
    topic_type: str,
    file_hash: str,
) -> ParsedTopic:
    """Extract structured metadata, links, and element IDs from a DITA topic root."""
    othermeta = _extract_othermeta(root)
    xrefs: list[XrefLink] = []
    conrefs: list[ConrefLink] = []
    keyrefs: list[KeyrefLink] = []
    element_ids: list[str] = []
    seen_ids: set[str] = set()

    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        tag = _localname(el)
        line = el.sourceline or 0

        el_id = (el.attrib.get("id") or "").strip()
        if el_id and el_id not in seen_ids:
            seen_ids.add(el_id)
            element_ids.append(el_id)

        conref_val = (el.attrib.get("conref") or "").strip()
        if conref_val:
            target_file, target_topic_id, conref_target_id = extract_conref_parts(conref_val)
            conrefs.append(
                ConrefLink(
                    conref=conref_val,
                    target_file=target_file,
                    target_topic_id=target_topic_id,
                    conref_target_id=conref_target_id,
                    element_tag=tag,
                    line=line,
                )
            )

        keyref_val = (el.attrib.get("keyref") or "").strip()
        if keyref_val:
            keyrefs.append(
                KeyrefLink(
                    keyref=keyref_val,
                    element_tag=tag,
                    line=line,
                    text=_element_text(el),
                )
            )

        if tag == "xref":
            href_val = (el.attrib.get("href") or "").strip()
            target_file, target_id = _split_href(href_val)
            xrefs.append(
                XrefLink(
                    href=href_val,
                    target_file=target_file,
                    target_id=target_id,
                    keyref=keyref_val or None,
                    format=el.attrib.get("format"),
                    scope=el.attrib.get("scope"),
                    line=line,
                    element_tag=tag,
                    text=_element_text(el),
                )
            )

    return ParsedTopic(
        id=(root.attrib.get("id") or "").strip(),
        title=_extract_title(root),
        file_path=file_path,
        product=_extract_product(root),
        version=_extract_version(root),
        audience=_extract_audience(root),
        status=_extract_status(root, othermeta),
        topic_type=topic_type,
        xrefs=xrefs,
        conrefs=conrefs,
        keyrefs=keyrefs,
        element_ids=element_ids,
        othermeta=othermeta,
        file_hash=file_hash,
    )


def _parse_map(
    root: etree._Element,
    file_path: str,
    map_type: str,
    file_hash: str,
) -> ParsedMap:
    """Extract structured metadata, topicrefs, and keydefs from a DITA map root."""
    othermeta = _extract_othermeta(root)
    topicrefs: list[TopicrefLink] = []
    keydefs: list[KeydefItem] = []

    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        tag = _localname(el)
        line = el.sourceline or 0

        if tag in TOPICREF_TAGS:
            href = (el.attrib.get("href") or "").strip().replace("\\", "/")
            keyref = (el.attrib.get("keyref") or "").strip() or None
            keys = (el.attrib.get("keys") or "").strip() or None
            topicrefs.append(
                TopicrefLink(
                    href=href,
                    keyref=keyref,
                    keys=keys,
                    navtitle=_extract_navtitle(el),
                    format=el.attrib.get("format"),
                    scope=el.attrib.get("scope"),
                    line=line,
                )
            )
        elif tag == "keydef":
            keys = (el.attrib.get("keys") or "").strip()
            href = (el.attrib.get("href") or "").strip().replace("\\", "/")
            keydefs.append(
                KeydefItem(
                    keys=keys,
                    href=href,
                    value=_extract_keydef_value(el),
                    element_tag=tag,
                    line=line,
                )
            )

    return ParsedMap(
        id=(root.attrib.get("id") or "").strip(),
        title=_extract_title(root) or (root.attrib.get("title") or "").strip(),
        file_path=file_path,
        product=_extract_product(root),
        version=_extract_version(root),
        audience=_extract_audience(root),
        status=_extract_status(root, othermeta),
        map_type=map_type,
        topicrefs=topicrefs,
        keydefs=keydefs,
        file_hash=file_hash,
    )


def parse_dita_file(
    path: Path | str,
    root_dir: Path | str | None = None,
) -> ParsedTopic | ParsedMap:
    """Parse a DITA topic or map file and return a ParsedTopic or ParsedMap.

    Raises DitaParseError on I/O errors, malformed XML, or unsupported root tags.
    """
    file_path_obj = Path(path)
    norm_path = normalize_file_path(file_path_obj, root_dir=root_dir)

    try:
        raw_bytes = file_path_obj.read_bytes()
    except OSError as exc:
        raise DitaParseError(f"Failed to read DITA file '{norm_path}': {exc}") from exc

    if not raw_bytes.strip():
        raise DitaParseError(f"Empty DITA XML file '{norm_path}'")

    file_hash = hashlib.sha256(raw_bytes).hexdigest()

    try:
        root = etree.fromstring(raw_bytes, parser=_make_secure_parser())
    except (etree.XMLSyntaxError, ValueError) as exc:
        raise DitaParseError(f"Malformed XML in '{norm_path}': {exc}") from exc

    if root is None or not isinstance(root.tag, str):
        raise DitaParseError(f"Missing XML root element in '{norm_path}'")

    root_tag = _localname(root)
    if root_tag in TOPIC_ROOT_TAGS:
        return _parse_topic(root, norm_path, root_tag, file_hash)
    if root_tag in MAP_ROOT_TAGS:
        return _parse_map(root, norm_path, root_tag, file_hash)

    raise DitaParseError(f"Unsupported DITA root element <{root_tag}> in '{norm_path}'")


def safe_parse_dita_file(
    path: Path | str,
    root_dir: Path | str | None = None,
) -> tuple[ParsedTopic | ParsedMap | None, ParseErrorInfo | None]:
    """Safely parse a DITA file without raising on malformed XML or I/O errors."""
    norm_path = normalize_file_path(path, root_dir=root_dir)
    try:
        parsed = parse_dita_file(path, root_dir=root_dir)
        return (parsed, None)
    except DitaParseError as exc:
        return (None, ParseErrorInfo(file_path=norm_path, error=str(exc)))
