"""Deprecation Mode B safe DITA XML editor and report generator."""

from __future__ import annotations

import os
from pathlib import Path
import posixpath
import re
from typing import Iterable

from lxml import etree

from docgraph.editor.git_pr import create_pr_batches, plan_pr_batches
from docgraph.editor.models import ApplyResult, FixedXref, FlaggedConref, PRBatch
from docgraph.graph.models import normalize_path
from docgraph.graph.store import _resolve_target_path
from docgraph.impact.engine import _is_error_element
from docgraph.impact.models import ImpactClassification, ImpactReport
from docgraph.intent.models import ChangeIntent
from docgraph.parser.dita_parser import TOPICREF_TAGS, extract_conref_parts
from docgraph.validator.safety import (
    capture_file_hashes,
    compute_sha256,
    normalize_expected_hashes,
    verify_file_hashes,
)

_IGNORED_DIRS: frozenset[str] = frozenset(
    {".git", ".venv", "venv", "node_modules", "__pycache__", ".docgraph", ".pytest_cache"}
)
_BODY_TAGS: tuple[str, ...] = ("body", "conbody", "taskbody", "refbody", "troublebody")
_POST_PROLOG_TAGS: frozenset[str] = frozenset(
    (*_BODY_TAGS, "related-links", "topic", "task", "concept", "reference", "troubleshooting")
)
_PRE_METADATA_PROLOG_TAGS: frozenset[str] = frozenset(
    {"author", "source", "publisher", "copyright", "critdates", "permissions"}
)
_SKIP_XREF_ANCESTOR_TAGS: frozenset[str] = frozenset(
    {"prolog", "titlealts", "msgblock", "msgph", "systemoutput"}
)
_DITA_MAP_DOCTYPE = '<!DOCTYPE map PUBLIC "-//OASIS//DTD DITA Map//EN" "map.dtd">'


def _make_secure_parser() -> etree.XMLParser:
    """Create a hardened lxml XMLParser blocking external entities and network access."""
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        remove_blank_text=False,
    )


def _localname(element: etree._Element) -> str:
    """Return the local tag name without any XML namespace prefix."""
    return etree.QName(element.tag).localname


def _element_ns(element: etree._Element) -> str | None:
    """Return the XML namespace URI of an element, or None if unnamespaced."""
    qname = etree.QName(element.tag)
    return qname.namespace


def _make_tag(tag_name: str, ns: str | None) -> str:
    """Build a qualified tag name matching the target namespace if present."""
    return f"{{{ns}}}{tag_name}" if ns else tag_name


def _element_text(element: etree._Element | None) -> str:
    """Extract normalized full text content from an element and its descendants."""
    if element is None:
        return ""
    return " ".join("".join(element.itertext()).split())


def _safe_parse_xml(path: Path) -> tuple[etree._ElementTree | None, bytes | None]:
    """Safely read and parse an XML file without crashing on malformed XML or I/O errors."""
    try:
        raw_bytes = path.read_bytes()
    except OSError:
        return (None, None)
    if not raw_bytes.strip():
        return (None, None)
    try:
        root = etree.fromstring(raw_bytes, parser=_make_secure_parser())
    except (etree.XMLSyntaxError, ValueError):
        return (None, None)
    if root is None or not isinstance(root.tag, str):
        return (None, None)
    return (root.getroottree(), raw_bytes)


def _serialize_xml(tree: etree._ElementTree) -> bytes:
    """Serialize an XML tree preserving UTF-8 declaration and DOCTYPE if present."""
    doctype = (tree.docinfo.doctype or "").strip() if tree.docinfo is not None else ""
    raw = etree.tostring(
        tree,
        xml_declaration=True,
        encoding="UTF-8",
        doctype=doctype if doctype else None,
    )
    # Normalize lxml's single-quoted XML declaration to standard double quotes.
    if raw.startswith(b"<?xml version='1.0' encoding='UTF-8'?>"):
        raw = b'<?xml version="1.0" encoding="UTF-8"?>' + raw[len(b"<?xml version='1.0' encoding='UTF-8'?>") :]
    if not raw.endswith(b"\n"):
        raw += b"\n"
    return raw


def _prepare_baseline_hashes(
    repo: Path,
    paths: Iterable[str],
    expected_hashes: dict[str, str] | None,
    *,
    dry_run: bool,
) -> dict[str, str]:
    """Capture pre-edit SHA-256 hashes and validate optional expected_hashes before writing."""
    baseline = capture_file_hashes(paths, root_dir=repo)
    if expected_hashes is not None:
        norm_expected = normalize_expected_hashes(expected_hashes, root_dir=repo)
        if not dry_run:
            verify_file_hashes(norm_expected, root_dir=repo)
        baseline.update(norm_expected)
    return baseline


def _write_verified_xml(
    repo: Path,
    rel_path: str,
    new_bytes: bytes,
    baseline_hashes: dict[str, str] | None,
) -> None:
    """Verify file SHA-256 immediately before writing XML bytes, then update tracked hash."""
    norm_rel = normalize_path(rel_path)
    if baseline_hashes is not None and norm_rel in baseline_hashes:
        verify_file_hashes({norm_rel: baseline_hashes[norm_rel]}, root_dir=repo)
    full_path = repo / norm_rel
    full_path.write_bytes(new_bytes)
    if baseline_hashes is not None:
        baseline_hashes[norm_rel] = compute_sha256(full_path)


def _find_child(parent: etree._Element, localname: str) -> etree._Element | None:
    """Find the first direct child element matching localname."""
    for child in parent:
        if isinstance(child.tag, str) and _localname(child) == localname:
            return child
    return None


def _find_first_descendant(parent: etree._Element, localname: str) -> etree._Element | None:
    """Find the first descendant element matching localname."""
    for el in parent.iter():
        if el is not parent and isinstance(el.tag, str) and _localname(el) == localname:
            return el
    return None


def _detect_child_indent(parent: etree._Element, default_indent: str = "  ") -> tuple[str, str]:
    """Infer (parent_closing_indent, child_indent) from existing formatting in parent."""
    parent_indent = ""
    if parent.text and "\n" in parent.text:
        after_nl = parent.text.rsplit("\n", 1)[-1]
        if after_nl.strip() == "":
            child_indent = after_nl
            if len(parent) > 0 and parent[-1].tail and "\n" in parent[-1].tail:
                cand = parent[-1].tail.rsplit("\n", 1)[-1]
                if cand.strip() == "":
                    parent_indent = cand
            elif len(child_indent) >= len(default_indent):
                parent_indent = child_indent[: len(child_indent) - len(default_indent)]
            return (parent_indent, child_indent)

    # Estimate from parent's tail or ancestor depth
    depth = 0
    cur = parent.getparent()
    while cur is not None:
        depth += 1
        cur = cur.getparent()
    parent_indent = default_indent * depth
    child_indent = default_indent * (depth + 1)
    return (parent_indent, child_indent)


def _insert_indented(parent: etree._Element, child: etree._Element, index: int | None = None) -> None:
    """Insert child into parent at index (or append if None) with clean whitespace indentation."""
    parent_indent, child_indent = _detect_child_indent(parent)
    if index is None or index >= len(parent):
        if len(parent) == 0:
            parent.text = f"\n{child_indent}"
            child.tail = f"\n{parent_indent}"
            parent.append(child)
        else:
            last = parent[-1]
            closing_ws = last.tail if (last.tail and "\n" in last.tail) else f"\n{parent_indent}"
            last.tail = f"\n{child_indent}"
            child.tail = closing_ws
            parent.append(child)
        return

    if index <= 0:
        if len(parent) == 0:
            parent.text = f"\n{child_indent}"
            child.tail = f"\n{parent_indent}"
            parent.insert(0, child)
        else:
            ws = parent.text if (parent.text and "\n" in parent.text) else f"\n{child_indent}"
            parent.text = ws
            child.tail = ws
            parent.insert(0, child)
        return

    prev = parent[index - 1]
    ws = prev.tail if (prev.tail and "\n" in prev.tail) else f"\n{child_indent}"
    prev.tail = f"\n{child_indent}"
    child.tail = ws
    parent.insert(index, child)


def _remove_element_cleanly(el: etree._Element) -> None:
    """Remove el from its parent while preserving clean surrounding line indentation."""
    parent = el.getparent()
    if parent is None:
        return
    idx = parent.index(el)
    el_tail = el.tail
    parent.remove(el)
    if el_tail and "\n" in el_tail and el_tail.strip() == "":
        if idx == len(parent):
            if idx == 0:
                parent.text = el_tail
            else:
                parent[idx - 1].tail = el_tail


def _relative_href(source_file: str, target_file: str) -> str:
    """Compute a normalized relative POSIX path from source_file's directory to target_file."""
    src_dir = posixpath.dirname(normalize_path(source_file)) or "."
    return posixpath.relpath(normalize_path(target_file), start=src_dir)


def _discover_repo_files(repo: Path) -> tuple[list[str], list[str]]:
    """Walk repo and return sorted (dita_topic_files, map_files) as normalized relative paths."""
    topics: list[str] = []
    maps: list[str] = []
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = sorted(d for d in dirnames if d not in _IGNORED_DIRS)
        for fname in sorted(filenames):
            suffix = Path(fname).suffix.lower()
            if suffix not in (".dita", ".ditamap", ".bookmap"):
                continue
            full_path = Path(dirpath) / fname
            rel = normalize_path(full_path.relative_to(repo).as_posix())
            if suffix == ".dita":
                topics.append(rel)
            else:
                maps.append(rel)
    return (sorted(set(topics)), sorted(set(maps)))


def _resolve_replacement_mapping(
    repo: Path,
    intent: ChangeIntent,
    deprecated_files: list[str],
    all_dita_files: list[str],
) -> dict[str, str]:
    """Map each deprecated file_path to its resolved replacement topic file_path (if any)."""
    all_dita_set = set(all_dita_files)
    deprecated_set = set(deprecated_files)

    explicit_rep: str | None = None
    if intent.replacement_topic and intent.replacement_topic.strip():
        raw_rep = normalize_path(intent.replacement_topic.strip())
        if raw_rep in all_dita_set or (repo / raw_rep).is_file():
            explicit_rep = raw_rep
        else:
            basename_matches = [
                f for f in all_dita_files if posixpath.basename(f) == posixpath.basename(raw_rep)
            ]
            if len(basename_matches) == 1:
                explicit_rep = basename_matches[0]
            else:
                explicit_rep = raw_rep

    def find_v3_counterpart(dep_fp: str) -> str | None:
        if not intent.version or not intent.replacement_version:
            return None
        old_ver = intent.version.strip()
        new_ver = intent.replacement_version.strip()
        candidates: list[str] = []
        if old_ver and new_ver and old_ver in dep_fp:
            candidates.append(dep_fp.replace(old_ver, new_ver))

        old_maj = old_ver.split(".", 1)[0]
        new_maj = new_ver.split(".", 1)[0]
        if old_maj and new_maj and old_maj != new_maj:
            pattern = re.compile(
                rf"(^|[/_\-.])(v?){re.escape(old_maj)}(?=[/_\-.]|$)",
                re.IGNORECASE,
            )
            swapped = pattern.sub(lambda m: f"{m.group(1)}{m.group(2)}{new_maj}", dep_fp)
            if swapped != dep_fp:
                candidates.append(swapped)

        for cand in candidates:
            norm_cand = normalize_path(cand)
            if norm_cand != dep_fp and norm_cand not in deprecated_set and norm_cand in all_dita_set:
                return norm_cand
        return None

    mapping: dict[str, str] = {}
    for dep_fp in deprecated_files:
        if len(deprecated_files) == 1 and explicit_rep and explicit_rep != dep_fp:
            mapping[dep_fp] = explicit_rep
            continue
        counterpart = find_v3_counterpart(dep_fp)
        if counterpart is not None:
            mapping[dep_fp] = counterpart
        elif explicit_rep and explicit_rep != dep_fp:
            mapping[dep_fp] = explicit_rep

    return mapping


def _collect_topic_titles(repo: Path, file_paths: Iterable[str], report: ImpactReport) -> dict[str, str]:
    """Collect best-known titles for candidate replacement topics."""
    titles: dict[str, str] = {}
    for item in report.impacted_topics:
        if item.title:
            titles[normalize_path(item.file_path)] = item.title

    for fp in file_paths:
        norm = normalize_path(fp)
        if norm in titles:
            continue
        tree, _ = _safe_parse_xml(repo / norm)
        if tree is None:
            continue
        root = tree.getroot()
        title_el = _find_child(root, "title")
        if title_el is None:
            title_el = _find_first_descendant(root, "title")
        text = _element_text(title_el)
        if text:
            titles[norm] = text
    return titles


def _upsert_othermeta(metadata_el: etree._Element, name: str, content: str, ns: str | None) -> None:
    """Update an existing <othermeta name='...'> or append a new one inside <metadata>."""
    for el in metadata_el:
        if (
            isinstance(el.tag, str)
            and _localname(el) == "othermeta"
            and (el.attrib.get("name") or "").strip() == name
        ):
            el.set("content", content)
            return

    meta_el = etree.Element(_make_tag("othermeta", ns), name=name, content=content)
    _insert_indented(metadata_el, meta_el)


def _find_deprecation_banner(body_el: etree._Element) -> etree._Element | None:
    """Locate an existing deprecation warning banner in body_el for idempotency."""
    for child in body_el:
        if not isinstance(child.tag, str) or _localname(child) != "note":
            continue
        if (child.attrib.get("outputclass") or "").strip() == "deprecation-banner":
            return child
        if (child.attrib.get("type") or "").strip().lower() == "warning":
            if "deprecated" in _element_text(child).lower():
                return child
    return None


def _populate_deprecation_banner(
    note_el: etree._Element,
    *,
    intent: ChangeIntent,
    dep_fp: str,
    replacement_fp: str | None,
    replacement_title: str | None,
    ns: str | None,
) -> None:
    """Set warning attributes, text, and optional replacement <xref> on note_el."""
    note_el.set("type", "warning")
    note_el.set("outputclass", "deprecation-banner")

    for child in list(note_el):
        note_el.remove(child)

    eol_clause = f" (EOL: {intent.eol_date})" if intent.eol_date else ""
    prefix = f"This topic applies to {intent.product} {intent.version}, which is deprecated{eol_clause}."

    if replacement_fp:
        rel_href = _relative_href(dep_fp, replacement_fp)
        label = replacement_title or (
            f"{intent.product} {intent.replacement_version}"
            if intent.replacement_version
            else posixpath.basename(replacement_fp)
        )
        note_el.text = f"{prefix} See "
        xref_el = etree.Element(_make_tag("xref", ns), href=rel_href)
        xref_el.text = label
        xref_el.tail = " instead."
        note_el.append(xref_el)
    elif intent.replacement_version:
        note_el.text = f"{prefix} Migrate to {intent.product} {intent.replacement_version}."
    else:
        note_el.text = prefix


def _edit_deprecated_topic(
    repo: Path,
    dep_fp: str,
    intent: ChangeIntent,
    replacement_fp: str | None,
    replacement_title: str | None,
    *,
    dry_run: bool,
    baseline_hashes: dict[str, str] | None = None,
) -> bool:
    """Apply Mode B deprecation metadata and warning banner to a single topic.

    Returns True if the file content changed (or would change).
    """
    full_path = repo / dep_fp
    tree, original_bytes = _safe_parse_xml(full_path)
    if tree is None or original_bytes is None:
        return False

    root = tree.getroot()
    ns = _element_ns(root)

    # 1. Root @status="deprecated"
    root.set("status", "deprecated")

    # 2. Ensure <prolog>/<metadata>
    prolog_el = _find_child(root, "prolog")
    if prolog_el is None:
        prolog_el = etree.Element(_make_tag("prolog", ns))
        insert_idx = len(root)
        for idx, child in enumerate(root):
            if isinstance(child.tag, str) and _localname(child) in _POST_PROLOG_TAGS:
                insert_idx = idx
                break
        _insert_indented(root, prolog_el, index=insert_idx)

    metadata_el = _find_child(prolog_el, "metadata")
    if metadata_el is None:
        metadata_el = etree.Element(_make_tag("metadata", ns))
        insert_idx = 0
        for idx, child in enumerate(prolog_el):
            if isinstance(child.tag, str) and _localname(child) in _PRE_METADATA_PROLOG_TAGS:
                insert_idx = idx + 1
        _insert_indented(prolog_el, metadata_el, index=insert_idx)

    _upsert_othermeta(metadata_el, "status", "deprecated", ns)
    _upsert_othermeta(metadata_el, "deprecated-version", intent.version, ns)

    replaced_by_val = (intent.replacement_topic or intent.replacement_version or "").strip()
    if replaced_by_val:
        _upsert_othermeta(metadata_el, "replaced-by", replaced_by_val, ns)
    if intent.eol_date and intent.eol_date.strip():
        _upsert_othermeta(metadata_el, "eol-date", intent.eol_date.strip(), ns)

    # 3. Insert or update <note type="warning"> banner at top of body
    body_el: etree._Element | None = None
    for btag in _BODY_TAGS:
        body_el = _find_child(root, btag)
        if body_el is not None:
            break

    if body_el is not None:
        existing_banner = _find_deprecation_banner(body_el)
        if existing_banner is not None:
            _populate_deprecation_banner(
                existing_banner,
                intent=intent,
                dep_fp=dep_fp,
                replacement_fp=replacement_fp,
                replacement_title=replacement_title,
                ns=ns,
            )
        else:
            note_el = etree.Element(_make_tag("note", ns))
            _populate_deprecation_banner(
                note_el,
                intent=intent,
                dep_fp=dep_fp,
                replacement_fp=replacement_fp,
                replacement_title=replacement_title,
                ns=ns,
            )
            _insert_indented(body_el, note_el, index=0)

    new_bytes = _serialize_xml(tree)
    if new_bytes == original_bytes:
        return False

    if not dry_run:
        _write_verified_xml(repo, dep_fp, new_bytes, baseline_hashes)
    return True


def _clean_active_map(
    repo: Path,
    map_fp: str,
    deprecated_set: set[str],
    *,
    dry_run: bool,
    baseline_hashes: dict[str, str] | None = None,
) -> bool:
    """Remove <topicref> entries targeting deprecated files from an active map.

    Returns True if the map was modified (or would be modified).
    """
    full_path = repo / map_fp
    tree, original_bytes = _safe_parse_xml(full_path)
    if tree is None or original_bytes is None:
        return False

    root = tree.getroot()
    removed_any = False

    # Walk bottom-up so lifting non-deprecated child topicrefs works cleanly.
    candidates: list[etree._Element] = [
        el
        for el in root.iter()
        if isinstance(el.tag, str) and _localname(el) in TOPICREF_TAGS
    ]
    for el in reversed(candidates):
        href = (el.attrib.get("href") or "").strip()
        scope = (el.attrib.get("scope") or "").strip().lower()
        if not href or "://" in href or scope == "external":
            continue
        href_file = href.split("#", 1)[0]
        resolved = _resolve_target_path(map_fp, href_file)
        if resolved not in deprecated_set:
            continue

        parent = el.getparent()
        if parent is not None:
            # Preserve any nested non-deprecated topicref children by lifting them before removal.
            non_dep_children = [
                c for c in list(el) if isinstance(c.tag, str) and _localname(c) in TOPICREF_TAGS
            ]
            insert_at = parent.index(el)
            for offset, child in enumerate(non_dep_children):
                el.remove(child)
                _insert_indented(parent, child, index=insert_at + offset)
            _remove_element_cleanly(el)
            removed_any = True

    if not removed_any:
        return False

    new_bytes = _serialize_xml(tree)
    if new_bytes == original_bytes:
        return False

    if not dry_run:
        _write_verified_xml(repo, map_fp, new_bytes, baseline_hashes)
    return True


def _choose_archive_map_path(
    active_maps: list[str],
    cleaned_maps: list[str],
    version: str,
) -> str:
    """Determine archive-{version}.ditamap path in the same directory as active maps."""
    safe_ver = re.sub(r"[/\\]+", "-", version.strip()) or "archived"
    filename = f"archive-{safe_ver}.ditamap"

    ref_maps = cleaned_maps or active_maps
    dirs = sorted({posixpath.dirname(m) for m in ref_maps})
    if len(dirs) == 1:
        archive_dir = dirs[0]
    elif dirs:
        if "" in dirs:
            archive_dir = ""
        else:
            common = posixpath.commonpath(dirs)
            archive_dir = common if common and common != "." else dirs[0]
    else:
        archive_dir = ""

    return f"{archive_dir}/{filename}" if archive_dir else filename


def _create_or_update_archive_map(
    repo: Path,
    archive_map_rel: str,
    intent: ChangeIntent,
    deprecated_files: list[str],
    *,
    dry_run: bool,
    baseline_hashes: dict[str, str] | None = None,
) -> tuple[bool, bool]:
    """Create or update archive-{version}.ditamap with topicrefs to deprecated_files.

    Returns (existed_before, changed).
    """
    archive_abs = repo / archive_map_rel
    existed_before = archive_abs.is_file()

    if existed_before:
        tree, original_bytes = _safe_parse_xml(archive_abs)
        if tree is None or original_bytes is None:
            return (True, False)
        root = tree.getroot()
        ns = _element_ns(root)
    else:
        safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", f"archive_{intent.version}").strip("_") or "archive"
        root = etree.Element("map", id=safe_id, status="deprecated")
        root.text = "\n  "
        ns = None

        title_el = etree.Element("title")
        title_el.text = f"{intent.product} {intent.version} Archived Topics"
        _insert_indented(root, title_el)

        topicmeta_el = etree.Element("topicmeta")
        prodinfo_el = etree.Element("prodinfo")
        prodname_el = etree.Element("prodname")
        prodname_el.text = intent.product
        vrmlist_el = etree.Element("vrmlist")
        vrm_el = etree.Element("vrm", version=intent.version)
        _insert_indented(prodinfo_el, prodname_el)
        _insert_indented(vrmlist_el, vrm_el)
        _insert_indented(prodinfo_el, vrmlist_el)
        _insert_indented(topicmeta_el, prodinfo_el)
        _insert_indented(topicmeta_el, etree.Element("othermeta", name="status", content="deprecated"))
        _insert_indented(root, topicmeta_el)

        tree = etree.ElementTree(root)
        original_bytes = b""

    existing_targets: set[str] = set()
    for el in root.iter():
        if isinstance(el.tag, str) and _localname(el) in TOPICREF_TAGS:
            href = (el.attrib.get("href") or "").strip()
            if href and "://" not in href:
                existing_targets.add(_resolve_target_path(archive_map_rel, href.split("#", 1)[0]))

    added_any = False
    for dep_fp in deprecated_files:
        if dep_fp in existing_targets:
            continue
        rel_href = _relative_href(archive_map_rel, dep_fp)
        topicref_el = etree.Element(_make_tag("topicref", ns), href=rel_href)
        _insert_indented(root, topicref_el)
        existing_targets.add(dep_fp)
        added_any = True

    if existed_before and not added_any:
        return (True, False)

    if not (tree.docinfo is not None and tree.docinfo.doctype):
        raw_out = etree.tostring(
            tree,
            xml_declaration=True,
            encoding="UTF-8",
            doctype=_DITA_MAP_DOCTYPE,
        )
        if raw_out.startswith(b"<?xml version='1.0' encoding='UTF-8'?>"):
            raw_out = (
                b'<?xml version="1.0" encoding="UTF-8"?>'
                + raw_out[len(b"<?xml version='1.0' encoding='UTF-8'?>") :]
            )
        if not raw_out.endswith(b"\n"):
            raw_out += b"\n"
    else:
        raw_out = _serialize_xml(tree)

    if existed_before and raw_out == original_bytes:
        return (True, False)

    if not dry_run:
        archive_abs.parent.mkdir(parents=True, exist_ok=True)
        _write_verified_xml(repo, archive_map_rel, raw_out, baseline_hashes)
    return (existed_before, True)


def _scan_conrefs_and_fix_xrefs(
    repo: Path,
    dita_files: list[str],
    intent: ChangeIntent,
    report: ImpactReport,
    deprecated_set: set[str],
    keep_as_is_set: set[str],
    excluded_set: set[str],
    replacement_by_deprecated: dict[str, str],
    *,
    dry_run: bool,
    baseline_hashes: dict[str, str] | None = None,
) -> tuple[list[FixedXref], list[FlaggedConref], list[str]]:
    """Scan all DITA topics to flag conrefs (never auto-fixed) and fix eligible xrefs."""
    impacted_set = {normalize_path(item.file_path) for item in report.impacted_topics}
    conref_flagged_set = {
        normalize_path(item.file_path)
        for item in report.impacted_topics
        if item.conref_flagged
    }
    flagged_conrefs: list[FlaggedConref] = []
    seen_conrefs: set[tuple[str, str, str, int]] = set()
    covered_conref_files: set[str] = set()

    fixed_xrefs: list[FixedXref] = []
    modified_xref_files: list[str] = []

    for dita_fp in dita_files:
        full_path = repo / dita_fp
        tree, original_bytes = _safe_parse_xml(full_path)
        if tree is None or original_bytes is None:
            continue
        root = tree.getroot()

        # 1. Scan @conref attributes (NEVER auto-fix!)
        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            conref_val = (el.attrib.get("conref") or "").strip()
            if not conref_val:
                continue
            target_file, _, _ = extract_conref_parts(conref_val)
            resolved_target = (
                _resolve_target_path(dita_fp, target_file) if target_file else dita_fp
            )
            if (
                resolved_target in deprecated_set
                or resolved_target in impacted_set
                or dita_fp in conref_flagged_set
            ):
                line = el.sourceline or 0
                tag = _localname(el)
                dedup_key = (dita_fp, conref_val, tag, line)
                if dedup_key not in seen_conrefs:
                    seen_conrefs.add(dedup_key)
                    flagged_conrefs.append(
                        FlaggedConref(
                            source_file=dita_fp,
                            target=conref_val,
                            element_tag=tag,
                            line=line,
                            reason=(
                                f"Conref in <{tag}> references impacted/deprecated topic "
                                f"'{resolved_target}'; manual review required (never auto-fixed)."
                            ),
                        )
                    )
                    covered_conref_files.add(dita_fp)
                    covered_conref_files.add(resolved_target)

        # 2. Fix eligible <xref> elements on non-deprecated, non-keep-as-is, non-excluded topics
        if (
            dita_fp in deprecated_set
            or dita_fp in keep_as_is_set
            or dita_fp in excluded_set
            or intent.is_topic_excluded(dita_fp)
        ):
            continue

        file_xrefs_fixed: list[FixedXref] = []

        def walk_fix_xrefs(el: etree._Element, in_error_context: bool) -> None:
            if not isinstance(el.tag, str):
                return
            tag = _localname(el)
            if tag in _SKIP_XREF_ANCESTOR_TAGS:
                return

            el_is_error = in_error_context or _is_error_element(el, intent.type)
            if el_is_error:
                return

            if tag == "xref":
                href = (el.attrib.get("href") or "").strip()
                scope = (el.attrib.get("scope") or "").strip().lower()
                if href and "://" not in href and scope != "external":
                    href_file = href.split("#", 1)[0]
                    if href_file:
                        resolved_target = _resolve_target_path(dita_fp, href_file)
                        replacement_fp = replacement_by_deprecated.get(resolved_target)
                        if resolved_target in deprecated_set and replacement_fp:
                            new_href = _relative_href(dita_fp, replacement_fp)
                            if new_href != href:
                                el.set("href", new_href)
                                file_xrefs_fixed.append(
                                    FixedXref(
                                        source_file=dita_fp,
                                        old_href=href,
                                        new_href=new_href,
                                        line=el.sourceline or 0,
                                    )
                                )

            for child in el:
                walk_fix_xrefs(child, el_is_error)

        walk_fix_xrefs(root, False)

        if file_xrefs_fixed:
            new_bytes = _serialize_xml(tree)
            if new_bytes != original_bytes:
                fixed_xrefs.extend(file_xrefs_fixed)
                modified_xref_files.append(dita_fp)
                if not dry_run:
                    _write_verified_xml(repo, dita_fp, new_bytes, baseline_hashes)

    # Ensure any conref_flagged item from ImpactReport not yet represented is still recorded.
    for item in report.impacted_topics:
        if not item.conref_flagged:
            continue
        fp = normalize_path(item.file_path)
        if fp not in covered_conref_files:
            flagged_conrefs.append(
                FlaggedConref(
                    source_file=fp,
                    target=fp,
                    element_tag="conref",
                    line=0,
                    reason=item.reason or "Flagged via ImpactReport conref_flagged=True.",
                )
            )
            covered_conref_files.add(fp)

    return (fixed_xrefs, flagged_conrefs, modified_xref_files)


def _render_deprecation_report(
    *,
    intent: ChangeIntent,
    report: ImpactReport,
    result: ApplyResult,
    replacement_by_deprecated: dict[str, str],
) -> str:
    """Render a structured Markdown deprecation report."""
    lines: list[str] = [
        f"# Deprecation Report: {intent.change_id}",
        "",
        f"- **Product**: {intent.product}",
        f"- **Deprecated Version**: {intent.version}",
        f"- **Replacement Version**: {intent.replacement_version or 'N/A'}",
        f"- **Replacement Topic**: {intent.replacement_topic or 'N/A'}",
        f"- **EOL Date**: {intent.eol_date or 'N/A'}",
        f"- **Action Mode**: {intent.action_mode}",
        f"- **Dry Run**: {'Yes' if result.dry_run else 'No'}",
        "",
        "## Summary Counts",
        "",
        "| Metric | Count |",
        "| --- | ---: |",
        f"| deprecated | {result.counts['deprecated']} |",
        f"| xrefs_fixed | {result.counts['xrefs_fixed']} |",
        f"| conrefs_flagged | {result.counts['conrefs_flagged']} |",
        f"| maps_cleaned | {result.counts['maps_cleaned']} |",
        f"| kept_as_is | {result.counts['kept_as_is']} |",
        f"| needs_screenshot | {result.counts['needs_screenshot']} |",
        f"| total_files_changed | {result.counts['total_files_changed']} |",
        "",
        "## Deprecated Topics (Mode B: Kept with Warning Banner)",
        "",
    ]

    if result.deprecated_files:
        for dep_fp in result.deprecated_files:
            rep = replacement_by_deprecated.get(dep_fp)
            rep_note = f" -> replacement: `{rep}`" if rep else ""
            lines.append(f"- `{dep_fp}`{rep_note}")
    else:
        lines.append("- None")

    lines.extend(["", "## Fixed Xrefs", ""])
    if result.fixed_xrefs:
        for fx in result.fixed_xrefs:
            lines.append(
                f"- `{fx.source_file}` (line {fx.line}): `{fx.old_href}` -> `{fx.new_href}`"
            )
    else:
        lines.append("- None")

    lines.extend(["", "## Flagged Conrefs (Manual Review Required)", ""])
    if result.flagged_conrefs:
        for fc in result.flagged_conrefs:
            lines.append(
                f"- `{fc.source_file}` (line {fc.line}, `<{fc.element_tag}>`): "
                f"`{fc.target}` — {fc.reason}"
            )
    else:
        lines.append("- None")

    lines.extend(["", "## Map Updates", ""])
    if result.cleaned_maps:
        lines.append("### Cleaned Active Maps")
        for m in result.cleaned_maps:
            lines.append(f"- `{m}`")
    else:
        lines.append("- Cleaned Active Maps: None")

    if result.archive_map:
        lines.append(f"- Archive Map: `{result.archive_map}`")
    else:
        lines.append("- Archive Map: None")

    kept_items = [
        item
        for item in report.impacted_topics
        if item.classification == ImpactClassification.KEEP_AS_IS
    ]
    lines.extend(["", "## Kept As-Is Topics", ""])
    if kept_items:
        for item in kept_items:
            lines.append(f"- `{item.file_path}`: {item.reason}")
    else:
        lines.append("- None")

    screenshot_items = [
        item
        for item in report.impacted_topics
        if item.classification == ImpactClassification.NEEDS_SCREENSHOT
    ]
    lines.extend(["", "## Needs Screenshot Review", ""])
    if screenshot_items:
        for item in screenshot_items:
            lines.append(f"- `{item.file_path}`: {item.reason}")
    else:
        lines.append("- None")

    lines.append("")
    return "\n".join(lines)


def apply_deprecation_mode_b(
    repo_path: Path | str,
    intent: ChangeIntent,
    report: ImpactReport,
    *,
    dry_run: bool = False,
    create_pr: bool = True,
    max_pr_files: int = 50,
    report_path: Path | str | None = None,
    base_branch: str | None = None,
    expected_hashes: dict[str, str] | None = None,
    approved_files: list[str] | None = None,
    rejected_files: list[str] | None = None,
) -> ApplyResult:
    """Apply Deprecation Mode B changes safely to a DITA repository.

    1. Keep deprecated files (never shared v2+v3 topics or error examples), setting
       root ``@status="deprecated"`` and ``<prolog>/<metadata>/<othermeta>`` entries.
    2. Add idempotent ``<note type="warning">`` deprecation banner with replacement xref.
    3. Remove ``<topicref>`` from active maps and create/update ``archive-{version}.ditamap``.
    4. Fix eligible ``<xref>`` targets (skipping error containers) and flag all ``@conref`` usages.
    5. Write ``deprecation-report.md`` with exact counts and change listings.
    6. Create git PR batch branch(es) (<= max_pr_files per PR), never committing to ``main``.
    """
    repo = Path(repo_path).resolve()
    if not repo.exists() or not repo.is_dir():
        raise FileNotFoundError(f"Repository path does not exist or is not a directory: '{repo}'")

    all_dita_files, all_map_files = _discover_repo_files(repo)
    baseline_hashes = _prepare_baseline_hashes(
        repo=repo,
        paths=[*all_dita_files, *all_map_files],
        expected_hashes=expected_hashes,
        dry_run=dry_run,
    )

    app_set = {normalize_path(p) for p in approved_files} if approved_files is not None else None
    rej_set = {normalize_path(p) for p in rejected_files} if rejected_files is not None else None

    def _permitted(fp: str) -> bool:
        nfp = normalize_path(fp)
        if rej_set is not None and nfp in rej_set:
            return False
        if app_set is not None and nfp not in app_set:
            return False
        return True

    # Identify deprecated, keep-as-is, and excluded sets from ImpactReport
    deprecated_files: list[str] = []
    seen_dep: set[str] = set()
    for item in report.impacted_topics:
        fp = normalize_path(item.file_path)
        if not item.deprecate or item.is_shared:
            continue
        if intent.is_topic_excluded(fp, item.title, item.id, item.status):
            continue
        if not _permitted(fp):
            continue
        if fp not in seen_dep and (repo / fp).is_file():
            seen_dep.add(fp)
            deprecated_files.append(fp)
    deprecated_files.sort()
    deprecated_set = set(deprecated_files)

    keep_as_is_set = {
        normalize_path(item.file_path)
        for item in report.impacted_topics
        if item.classification == ImpactClassification.KEEP_AS_IS
    }
    excluded_set = {
        normalize_path(str(entry.get("file_path") or ""))
        for entry in report.excluded_topics
        if entry.get("file_path")
    }

    replacement_by_deprecated = _resolve_replacement_mapping(
        repo=repo,
        intent=intent,
        deprecated_files=deprecated_files,
        all_dita_files=all_dita_files,
    )
    topic_titles = _collect_topic_titles(
        repo=repo,
        file_paths=replacement_by_deprecated.values(),
        report=report,
    )

    modified_files: list[str] = []
    created_files: list[str] = []

    # Step 1 & 2: Edit deprecated topics (keep files, add status/prolog/banner)
    for dep_fp in deprecated_files:
        rep_fp = replacement_by_deprecated.get(dep_fp)
        rep_title = topic_titles.get(rep_fp) if rep_fp else None
        changed = _edit_deprecated_topic(
            repo=repo,
            dep_fp=dep_fp,
            intent=intent,
            replacement_fp=rep_fp,
            replacement_title=rep_title,
            dry_run=dry_run,
            baseline_hashes=baseline_hashes,
        )
        if changed:
            modified_files.append(dep_fp)

    # Step 3: Clean active maps & create/update archive-{version}.ditamap
    active_maps = [
        m
        for m in all_map_files
        if not posixpath.basename(m).lower().startswith("archive-")
    ]
    cleaned_maps: list[str] = []
    if deprecated_set:
        for map_fp in active_maps:
            if not _permitted(map_fp):
                continue
            if _clean_active_map(
                repo,
                map_fp,
                deprecated_set,
                dry_run=dry_run,
                baseline_hashes=baseline_hashes,
            ):
                cleaned_maps.append(map_fp)
                modified_files.append(map_fp)

    archive_map_rel: str | None = None
    if deprecated_files:
        archive_map_rel = _choose_archive_map_path(
            active_maps=active_maps,
            cleaned_maps=cleaned_maps,
            version=intent.version,
        )
        existed_before, archive_changed = _create_or_update_archive_map(
            repo=repo,
            archive_map_rel=archive_map_rel,
            intent=intent,
            deprecated_files=deprecated_files,
            dry_run=dry_run,
            baseline_hashes=baseline_hashes,
        )
        if archive_changed:
            if existed_before:
                modified_files.append(archive_map_rel)
            else:
                created_files.append(archive_map_rel)

    # Step 4: Fix eligible xrefs & flag all conrefs (never auto-fix conrefs!)
    eligible_dita_files = [fp for fp in all_dita_files if _permitted(fp)]
    fixed_xrefs, flagged_conrefs, xref_modified_files = _scan_conrefs_and_fix_xrefs(
        repo=repo,
        dita_files=eligible_dita_files,
        intent=intent,
        report=report,
        deprecated_set=deprecated_set,
        keep_as_is_set=keep_as_is_set,
        excluded_set=excluded_set,
        replacement_by_deprecated=replacement_by_deprecated,
        dry_run=dry_run,
        baseline_hashes=baseline_hashes,
    )
    for fp in xref_modified_files:
        if fp not in modified_files:
            modified_files.append(fp)

    # Step 5: Compute report path & counts, generate deprecation-report.md
    if report_path is None:
        resolved_report_abs = repo / "deprecation-report.md"
        report_rel: str | None = "deprecation-report.md"
    else:
        rp = Path(report_path)
        resolved_report_abs = rp.resolve() if rp.is_absolute() else (repo / rp).resolve()
        try:
            report_rel = normalize_path(resolved_report_abs.relative_to(repo).as_posix())
        except ValueError:
            report_rel = None

    if report_rel is not None:
        if resolved_report_abs.exists():
            if report_rel not in modified_files:
                modified_files.append(report_rel)
        else:
            if report_rel not in created_files:
                created_files.append(report_rel)

    kept_as_is_count = sum(
        1
        for item in report.impacted_topics
        if item.classification == ImpactClassification.KEEP_AS_IS
    )
    needs_screenshot_count = sum(
        1
        for item in report.impacted_topics
        if item.classification == ImpactClassification.NEEDS_SCREENSHOT
    )

    modified_files = sorted(set(modified_files))
    created_files = sorted(set(created_files) - set(modified_files))
    all_changed = sorted(set(modified_files) | set(created_files))

    counts = {
        "deprecated": len(deprecated_files),
        "xrefs_fixed": len(fixed_xrefs),
        "conrefs_flagged": len(flagged_conrefs),
        "maps_cleaned": len(cleaned_maps),
        "kept_as_is": kept_as_is_count,
        "needs_screenshot": needs_screenshot_count,
        "total_files_changed": len(all_changed),
    }

    result = ApplyResult(
        change_id=intent.change_id,
        change_type=intent.type.value,
        dry_run=dry_run,
        deprecated_files=deprecated_files,
        fixed_xrefs=fixed_xrefs,
        flagged_conrefs=flagged_conrefs,
        cleaned_maps=cleaned_maps,
        archive_map=archive_map_rel,
        report_path=report_rel if report_rel is not None else str(resolved_report_abs),
        modified_files=modified_files,
        created_files=created_files,
        prs=[],
        counts=counts,
    )

    report_md = _render_deprecation_report(
        intent=intent,
        report=report,
        result=result,
        replacement_by_deprecated=replacement_by_deprecated,
    )
    if not dry_run:
        resolved_report_abs.parent.mkdir(parents=True, exist_ok=True)
        resolved_report_abs.write_text(report_md, encoding="utf-8")

    # Step 6: Branch + PR batches (split if > max_pr_files)
    prs: list[PRBatch] = []
    if create_pr and all_changed:
        pr_title = f"[{intent.change_id}] Deprecate {intent.product} {intent.version} (Mode B)"
        pr_body = (
            f"Automated DocGraph Deprecation Mode B update for {intent.product} {intent.version}.\n\n"
            f"- Deprecated topics: {counts['deprecated']}\n"
            f"- Fixed xrefs: {counts['xrefs_fixed']}\n"
            f"- Flagged conrefs: {counts['conrefs_flagged']}\n"
            f"- Cleaned maps: {counts['maps_cleaned']}\n"
            f"- Archive map: {archive_map_rel or 'None'}\n"
            f"- Report: {result.report_path}"
        )
        if dry_run:
            prs = plan_pr_batches(
                repo_path=repo,
                changed_files=all_changed,
                change_id=intent.change_id,
                title=pr_title,
                body=pr_body,
                max_files=max_pr_files,
                base_branch=base_branch,
            )
        else:
            prs = create_pr_batches(
                repo_path=repo,
                changed_files=all_changed,
                change_id=intent.change_id,
                title=pr_title,
                body=pr_body,
                max_files=max_pr_files,
                base_branch=base_branch,
            )

    result.prs = prs
    return result
