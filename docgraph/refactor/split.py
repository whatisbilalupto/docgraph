"""Automated DITA topic split engine with AST manipulation and reference rewriting."""

from __future__ import annotations

import copy
from pathlib import Path
import posixpath
from typing import Any

from lxml import etree

from docgraph.editor.deprecation import (
    _discover_repo_files,
    _element_ns,
    _element_text,
    _find_child,
    _insert_indented,
    _localname,
    _make_tag,
    _remove_element_cleanly,
    _safe_parse_xml,
)
from docgraph.graph.models import normalize_path
from docgraph.graph.store import _resolve_target_path
from docgraph.parser.dita_parser import TOPICREF_TAGS, extract_conref_parts
from docgraph.placement.models import ApprovalRequiredError
from docgraph.refactor._common import (
    finalize_prs,
    find_body_element,
    load_plan_mapping,
    mark_topic_deprecated,
    relative_href,
    resolve_repo_rel_path,
    resolve_report_paths,
    sanitize_xml_id,
    serialize_with_doctype,
    slugify_filename,
)
from docgraph.refactor.models import (
    ConrefUpdate,
    FlaggedXref,
    InvalidSplitPlanError,
    SplitPlan,
    SplitResult,
    SplitTargetSpec,
    SplitTopicInfo,
    XrefRewrite,
)

_RESERVED_SPLIT_KEYS: frozenset[str] = frozenset(
    {"source_topic", "source", "delete_original", "targets", "new_topics"}
)
_DEFAULT_TOPIC_DOCTYPE = '<!DOCTYPE topic PUBLIC "-//OASIS//DTD DITA Topic//EN" "topic.dtd">'


def _parse_target_spec(raw: Any, key_hint: str | None = None) -> SplitTargetSpec:
    """Normalize a single split target entry into a SplitTargetSpec."""
    if not isinstance(raw, dict):
        raise InvalidSplitPlanError("Each split target must be a mapping with 'title' and 'elements'.")

    title = str(raw.get("title") or "").strip()
    if not title:
        if key_hint:
            raise InvalidSplitPlanError(f"Split target '{key_hint}' must specify a non-empty 'title'.")
        raise InvalidSplitPlanError("Each split target must specify a non-empty 'title'.")

    raw_elements = None
    for key in ("elements", "element_ids", "sections", "section_ids"):
        if key in raw and raw[key] is not None:
            raw_elements = raw[key]
            break
    if not isinstance(raw_elements, list) or not raw_elements:
        raise InvalidSplitPlanError(
            f"Split target '{title}' must specify a non-empty list of 'elements' IDs."
        )

    elements = [str(item).strip() for item in raw_elements if str(item).strip()]
    if not elements:
        raise InvalidSplitPlanError(
            f"Split target '{title}' must specify at least one valid element ID."
        )

    raw_fp = (
        raw.get("file_path")
        or raw.get("target_file")
        or raw.get("path")
        or raw.get("file")
    )
    file_path = str(raw_fp).strip() if raw_fp is not None and str(raw_fp).strip() else None

    raw_tid = raw.get("topic_id") or raw.get("id")
    topic_id = str(raw_tid).strip() if raw_tid is not None and str(raw_tid).strip() else None

    raw_sd = raw.get("shortdesc")
    shortdesc = str(raw_sd).strip() if raw_sd is not None and str(raw_sd).strip() else None

    return SplitTargetSpec(
        title=title,
        elements=elements,
        file_path=file_path,
        topic_id=topic_id,
        shortdesc=shortdesc,
    )


def load_split_plan(
    plan_path_or_dict: dict[str, Any] | Path | str,
    source_topic: str | None = None,
) -> SplitPlan:
    """Load and validate a SplitPlan from a YAML file, YAML string, or dict.

    Supports both ``targets: [...]`` / ``new_topics: [...]`` and dict-keyed forms
    such as ``{new_topic_1: {title, elements, file_path?}, new_topic_2: {...}}``.
    """
    data = load_plan_mapping(
        plan_path_or_dict,
        error_cls=InvalidSplitPlanError,
        kind_label="split plan",
    )

    eff_source = (source_topic or data.get("source_topic") or data.get("source") or "").strip()
    if not eff_source:
        raise InvalidSplitPlanError("Split plan must specify 'source_topic'.")

    delete_original = bool(data.get("delete_original", False))
    targets: list[SplitTargetSpec] = []

    raw_list = data.get("targets") if "targets" in data else data.get("new_topics")
    if raw_list is not None:
        if isinstance(raw_list, list):
            for entry in raw_list:
                targets.append(_parse_target_spec(entry))
        elif isinstance(raw_list, dict):
            for key, entry in raw_list.items():
                targets.append(_parse_target_spec(entry, key_hint=str(key)))
        else:
            raise InvalidSplitPlanError("'targets'/'new_topics' must be a list or mapping.")
    else:
        for key, val in data.items():
            if key in _RESERVED_SPLIT_KEYS:
                continue
            if isinstance(val, dict):
                targets.append(_parse_target_spec(val, key_hint=str(key)))

    if not targets:
        raise InvalidSplitPlanError("Split plan must define at least one target topic.")

    seen_elements: set[str] = set()
    for target in targets:
        for elem_id in target.elements:
            if elem_id in seen_elements:
                raise InvalidSplitPlanError(
                    f"Element ID '{elem_id}' is assigned to multiple split targets."
                )
            seen_elements.add(elem_id)

    return SplitPlan(
        source_topic=normalize_path(eff_source),
        targets=targets,
        delete_original=delete_original,
    )


def _extract_prolog_summary(root: etree._Element) -> dict[str, Any]:
    """Extract key prolog metadata (prodname, version, audience, author, othermeta)."""
    prolog = _find_child(root, "prolog")
    summary: dict[str, Any] = {
        "product": (root.attrib.get("product") or "").strip(),
        "version": (root.attrib.get("version") or "").strip(),
        "audience": (root.attrib.get("audience") or "").strip(),
        "author": "",
        "othermeta": {},
    }
    if prolog is None:
        return summary

    for el in prolog.iter():
        if not isinstance(el.tag, str):
            continue
        tag = _localname(el)
        if tag == "prodname":
            txt = _element_text(el)
            if txt:
                summary["product"] = txt
        elif tag == "vrm":
            ver = (el.attrib.get("version") or "").strip()
            if ver:
                summary["version"] = ver
        elif tag == "audience":
            aud = (el.attrib.get("type") or "").strip()
            if aud:
                summary["audience"] = aud
        elif tag == "author":
            txt = _element_text(el)
            if txt:
                summary["author"] = txt
        elif tag == "othermeta":
            name = (el.attrib.get("name") or "").strip()
            if name:
                summary["othermeta"][name] = (el.attrib.get("content") or "").strip()
    return summary


def _build_cloned_prolog(source_root: etree._Element) -> etree._Element | None:
    """Deep-copy <prolog> metadata into a new topic, resetting deprecation redirects."""
    prolog = _find_child(source_root, "prolog")
    if prolog is None:
        return None
    cloned = copy.deepcopy(prolog)
    for el in list(cloned.iter()):
        if not isinstance(el.tag, str):
            continue
        if _localname(el) == "othermeta":
            name = (el.attrib.get("name") or "").strip().lower()
            if name == "redirect-to":
                _remove_element_cleanly(el)
            elif name == "status" and (el.attrib.get("content") or "").strip().lower() == "deprecated":
                el.set("content", "active")
    return cloned


def _adjust_moved_element_paths(
    element: etree._Element,
    *,
    old_file: str,
    new_file: str,
) -> None:
    """Adjust relative @href and @conref values inside a moved element if directory changed."""
    if posixpath.dirname(old_file) == posixpath.dirname(new_file):
        return
    for el in element.iter():
        if not isinstance(el.tag, str):
            continue
        for attr in ("href", "conref"):
            val = (el.attrib.get(attr) or "").strip()
            if not val or "://" in val or val.startswith("#"):
                continue
            scope = (el.attrib.get("scope") or "").strip().lower()
            if attr == "href" and scope == "external":
                continue
            file_part, frag = (val.split("#", 1) + [""])[:2]
            if not file_part:
                continue
            resolved = _resolve_target_path(old_file, file_part)
            new_rel = relative_href(new_file, resolved)
            el.set(attr, f"{new_rel}#{frag}" if frag else new_rel)


def _rewrite_or_flag_topic_links(
    tree: etree._ElementTree,
    *,
    file_path: str,
    source_rel: str,
    source_id: str,
    source_all_ids: set[str],
    element_to_new: dict[str, SplitTopicInfo],
    new_file_set: set[str],
    delete_original: bool,
) -> tuple[bool, list[XrefRewrite], list[FlaggedXref], list[ConrefUpdate], list[str]]:
    """Rewrite incoming <xref> and @conref links targeting moved elements; flag ambiguous xrefs."""
    root = tree.getroot()
    changed = False
    xrefs_rewritten: list[XrefRewrite] = []
    xrefs_flagged: list[FlaggedXref] = []
    conrefs_updated: list[ConrefUpdate] = []
    conref_warnings: list[str] = []

    is_split_family = file_path == source_rel or file_path in new_file_set

    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        tag = _localname(el)
        line = el.sourceline or 0

        # 1. Handle @conref updates/warnings for moved elements
        conref_val = (el.attrib.get("conref") or "").strip()
        if conref_val:
            c_file, c_topic_id, c_elem_id = extract_conref_parts(conref_val)
            targets_source = False
            if c_file:
                targets_source = _resolve_target_path(file_path, c_file) == source_rel
            elif is_split_family:
                targets_source = True

            if targets_source:
                target_elem = c_elem_id
                if target_elem is None and c_topic_id and c_topic_id != source_id:
                    target_elem = c_topic_id

                if target_elem and target_elem in element_to_new:
                    info = element_to_new[target_elem]
                    rel_target = relative_href(file_path, info.file_path)
                    new_conref = f"{rel_target}#{info.id}/{target_elem}"
                    if new_conref != conref_val:
                        el.set("conref", new_conref)
                        changed = True
                    conrefs_updated.append(
                        ConrefUpdate(
                            source_file=file_path,
                            old_conref=conref_val,
                            new_conref=new_conref,
                            element_tag=tag,
                            line=line,
                        )
                    )
                    conref_warnings.append(
                        f"Conref in '{file_path}' (line {line}, <{tag}>) updated '{conref_val}' -> "
                        f"'{new_conref}'; verify conref registry and consumer context."
                    )
                elif delete_original or not target_elem or target_elem not in source_all_ids:
                    conref_warnings.append(
                        f"Conref in '{file_path}' (line {line}, <{tag}>) targets '{conref_val}' "
                        f"which may break after splitting '{source_rel}'; manual review required."
                    )

        # 2. Handle <xref> rewrites / ambiguous flagging
        if tag == "xref":
            href = (el.attrib.get("href") or "").strip()
            scope = (el.attrib.get("scope") or "").strip().lower()
            if not href or "://" in href or scope == "external":
                continue

            file_part, frag = (href.split("#", 1) + [""])[:2]
            if file_part:
                if _resolve_target_path(file_path, file_part) != source_rel:
                    continue
            elif not is_split_family:
                continue

            # Whole-topic xref (no fragment, or #topic_id without element ID) -> flag ambiguous
            if not frag or frag == source_id or frag == f"{source_id}/":
                xrefs_flagged.append(
                    FlaggedXref(
                        source_file=file_path,
                        href=href,
                        line=line,
                        reason=(
                            f"Ambiguous whole-topic xref to '{source_rel}' after split; "
                            f"manual selection among new topics required."
                        ),
                    )
                )
                continue

            elem_id = frag.split("/", 1)[1] if "/" in frag else frag
            if elem_id in element_to_new:
                info = element_to_new[elem_id]
                rel_target = relative_href(file_path, info.file_path)
                new_href = f"{rel_target}#{info.id}/{elem_id}"
                if new_href != href:
                    el.set("href", new_href)
                    changed = True
                xrefs_rewritten.append(
                    XrefRewrite(
                        source_file=file_path,
                        old_href=href,
                        new_href=new_href,
                        line=line,
                    )
                )
            elif delete_original or elem_id not in source_all_ids:
                xrefs_flagged.append(
                    FlaggedXref(
                        source_file=file_path,
                        href=href,
                        line=line,
                        reason=(
                            f"Xref target fragment '#{frag}' was not moved to a new topic "
                            f"and original '{source_rel}' is {'deleted' if delete_original else 'missing ID'}."
                        ),
                    )
                )

    return changed, xrefs_rewritten, xrefs_flagged, conrefs_updated, conref_warnings


def _update_maps_for_split(
    repo: Path,
    map_files: list[str],
    *,
    source_rel: str,
    new_topics: list[SplitTopicInfo],
    dry_run: bool,
) -> tuple[list[str], dict[str, bytes]]:
    """Replace 1 <topicref> to source_rel with N <topicref>s in exact position in all active maps."""
    updated_maps: list[str] = []
    pending_writes: dict[str, bytes] = {}

    for map_fp in map_files:
        if posixpath.basename(map_fp).lower().startswith("archive-"):
            continue
        tree, original_bytes = _safe_parse_xml(repo / map_fp)
        if tree is None or original_bytes is None:
            continue

        root = tree.getroot()
        ns = _element_ns(root)
        matches: list[etree._Element] = []
        for el in root.iter():
            if not isinstance(el.tag, str) or _localname(el) not in TOPICREF_TAGS:
                continue
            href = (el.attrib.get("href") or "").strip()
            scope = (el.attrib.get("scope") or "").strip().lower()
            if not href or "://" in href or scope == "external":
                continue
            href_file = href.split("#", 1)[0]
            if href_file and _resolve_target_path(map_fp, href_file) == source_rel:
                matches.append(el)

        if not matches:
            continue

        for target_el in matches:
            parent = target_el.getparent()
            if parent is None:
                continue
            insert_idx = parent.index(target_el)
            nested_children = list(target_el)
            for child in nested_children:
                target_el.remove(child)

            for offset, info in enumerate(new_topics):
                tr_tag = target_el.tag if _localname(target_el) == "topicref" else _make_tag("topicref", ns)
                new_tr = etree.Element(tr_tag, href=relative_href(map_fp, info.file_path))
                if offset == 0 and nested_children:
                    for nested in nested_children:
                        _insert_indented(new_tr, nested)
                _insert_indented(parent, new_tr, index=insert_idx + offset)

            _remove_element_cleanly(target_el)

        new_bytes = serialize_with_doctype(tree)
        if new_bytes != original_bytes:
            updated_maps.append(map_fp)
            if not dry_run:
                pending_writes[map_fp] = new_bytes

    return updated_maps, pending_writes


def _render_split_report(result: SplitResult) -> str:
    """Render a structured Markdown split report."""
    lines: list[str] = [
        f"# Split Report: {result.source_topic}",
        "",
        f"- **Source Topic**: `{result.source_topic}` (`id={result.source_id}`)",
        f"- **Original Topic Status**: `{result.original_topic_status}`",
        f"- **Dry Run**: {'Yes' if result.dry_run else 'No'}",
        "",
        "## New Topics Created",
        "",
    ]
    for info in result.new_topics:
        elems = ", ".join(f"`{e}`" for e in info.elements)
        lines.append(f"- `{info.file_path}` (`id={info.id}`, title={info.title!r}) — elements: {elems}")

    lines.extend(["", "## Rewritten Xrefs", ""])
    if result.xrefs_rewritten:
        for fx in result.xrefs_rewritten:
            lines.append(f"- `{fx.source_file}` (line {fx.line}): `{fx.old_href}` -> `{fx.new_href}`")
    else:
        lines.append("- None")

    lines.extend(["", "## Flagged Xrefs (Manual Review Required)", ""])
    if result.xrefs_flagged:
        for fl in result.xrefs_flagged:
            lines.append(f"- `{fl.source_file}` (line {fl.line}): `{fl.href}` — {fl.reason}")
    else:
        lines.append("- None")

    lines.extend(["", "## Conref Updates & Warnings", ""])
    if result.conrefs_updated:
        for cu in result.conrefs_updated:
            lines.append(
                f"- Updated `{cu.source_file}` (line {cu.line}, `<{cu.element_tag}>`): "
                f"`{cu.old_conref}` -> `{cu.new_conref}`"
            )
    else:
        lines.append("- No `@conref` targets updated.")
    for warn in result.conref_warnings:
        lines.append(f"- WARNING: {warn}")

    lines.extend(["", "## Updated Maps", ""])
    if result.maps_updated:
        for mp in result.maps_updated:
            lines.append(f"- `{mp}`")
    else:
        lines.append("- None")

    lines.append("")
    return "\n".join(lines)


def split_topic(
    repo_path: Path | str,
    plan: SplitPlan | dict[str, Any] | Path | str,
    *,
    source_topic: str | None = None,
    dry_run: bool = False,
    approved: bool = False,
    create_pr: bool = True,
    max_pr_files: int = 50,
    base_branch: str | None = None,
    report_path: Path | str | None = None,
) -> SplitResult:
    """Split a DITA topic into multiple focused topics using lxml AST manipulation.

    Requires ``approved=True`` when ``dry_run=False``. Validates every element ID in
    ``plan`` before writing any files.
    """
    if not dry_run and approved is not True:
        raise ApprovalRequiredError(
            "Human approval required (approved=True) to execute topic split."
        )

    repo = Path(repo_path).resolve()
    if not repo.exists() or not repo.is_dir():
        raise FileNotFoundError(f"Repository path does not exist or is not a directory: '{repo}'")

    parsed_plan = (
        plan
        if isinstance(plan, SplitPlan)
        else load_split_plan(plan, source_topic=source_topic)
    )
    eff_source_raw = source_topic.strip() if source_topic and source_topic.strip() else parsed_plan.source_topic
    source_rel = resolve_repo_rel_path(repo, eff_source_raw)
    source_abs = repo / source_rel
    if not source_abs.is_file():
        raise FileNotFoundError(f"Source topic not found: '{source_rel}'")

    source_tree, source_bytes = _safe_parse_xml(source_abs)
    if source_tree is None or source_bytes is None:
        raise InvalidSplitPlanError(f"Failed to parse source topic '{source_rel}': invalid XML.")

    source_root = source_tree.getroot()
    source_id = (source_root.attrib.get("id") or "").strip()
    source_doctype = (source_tree.docinfo.doctype or "").strip() if source_tree.docinfo is not None else ""
    if not source_doctype:
        source_doctype = _DEFAULT_TOPIC_DOCTYPE

    # Index all element IDs inside source_topic (excluding root element's own ID)
    id_to_element: dict[str, etree._Element] = {}
    all_source_ids: set[str] = set()
    for el in source_root.iter():
        if not isinstance(el.tag, str):
            continue
        el_id = (el.attrib.get("id") or "").strip()
        if el_id:
            all_source_ids.add(el_id)
            if el is not source_root and el_id not in id_to_element:
                id_to_element[el_id] = el

    missing_ids: list[str] = []
    for target in parsed_plan.targets:
        for elem_id in target.elements:
            if elem_id not in id_to_element:
                missing_ids.append(elem_id)

    if missing_ids:
        raise InvalidSplitPlanError(
            f"Missing element ID(s) in '{source_rel}': {', '.join(missing_ids)}. Zero files modified."
        )

    all_dita_files, all_map_files = _discover_repo_files(repo)

    # Collect existing topic IDs across repo to guarantee unique new topic IDs
    used_topic_ids: set[str] = {source_id} if source_id else set()
    for dita_fp in all_dita_files:
        t, _ = _safe_parse_xml(repo / dita_fp)
        if t is not None:
            tid = (t.getroot().attrib.get("id") or "").strip()
            if tid:
                used_topic_ids.add(tid)

    source_dir = posixpath.dirname(source_rel)
    used_file_paths: set[str] = {source_rel}
    new_topics_info: list[SplitTopicInfo] = []
    element_to_new: dict[str, SplitTopicInfo] = {}

    for idx, target in enumerate(parsed_plan.targets):
        if target.file_path:
            target_rel = resolve_repo_rel_path(repo, target.file_path)
        else:
            stem = slugify_filename(target.title, fallback=f"split-part-{idx + 1}")
            candidate = f"{source_dir}/{stem}.dita" if source_dir else f"{stem}.dita"
            counter = 2
            while candidate in used_file_paths:
                candidate = (
                    f"{source_dir}/{stem}-{counter}.dita"
                    if source_dir
                    else f"{stem}-{counter}.dita"
                )
                counter += 1
            target_rel = candidate

        if target_rel in used_file_paths:
            raise InvalidSplitPlanError(f"Duplicate or conflicting target file_path: '{target_rel}'.")
        used_file_paths.add(target_rel)

        base_id = sanitize_xml_id(
            target.topic_id or target.title,
            fallback=f"topic_{idx + 1}",
        )
        new_id = base_id
        suffix = 2
        while new_id in used_topic_ids:
            new_id = f"{base_id}_{suffix}"
            suffix += 1
        used_topic_ids.add(new_id)

        info = SplitTopicInfo(
            id=new_id,
            title=target.title,
            file_path=target_rel,
            elements=list(target.elements),
        )
        new_topics_info.append(info)
        for elem_id in target.elements:
            element_to_new[elem_id] = info
            for desc in id_to_element[elem_id].iter():
                if not isinstance(desc.tag, str):
                    continue
                desc_id = (desc.attrib.get("id") or "").strip()
                if desc_id:
                    element_to_new.setdefault(desc_id, info)

    # Build new DITA topic XML trees & remove moved elements from source_root
    ns = _element_ns(source_root)
    source_root_tag = _localname(source_root)
    source_body = find_body_element(source_root)
    body_tag = _localname(source_body) if source_body is not None else "body"
    source_prolog_summary = _extract_prolog_summary(source_root)
    source_title = _element_text(_find_child(source_root, "title"))

    new_trees: dict[str, etree._ElementTree] = {}
    elements_to_remove: list[etree._Element] = []

    for target, info in zip(parsed_plan.targets, new_topics_info):
        new_root = etree.Element(_make_tag(source_root_tag, ns), id=info.id)
        for attr in ("product", "audience", "platform", "otherprops"):
            val = (source_root.attrib.get(attr) or "").strip()
            if val:
                new_root.set(attr, val)

        title_el = etree.Element(_make_tag("title", ns))
        title_el.text = target.title
        _insert_indented(new_root, title_el)

        if target.shortdesc:
            sd_el = etree.Element(_make_tag("shortdesc", ns))
            sd_el.text = target.shortdesc
            _insert_indented(new_root, sd_el)

        cloned_prolog = _build_cloned_prolog(source_root)
        if cloned_prolog is not None:
            _insert_indented(new_root, cloned_prolog)

        new_body = etree.Element(_make_tag(body_tag, ns))
        steps_wrapper: etree._Element | None = None

        for elem_id in target.elements:
            src_el = id_to_element[elem_id]
            moved_copy = copy.deepcopy(src_el)
            _adjust_moved_element_paths(moved_copy, old_file=source_rel, new_file=info.file_path)

            if _localname(moved_copy) in ("step", "stepsection") and body_tag == "taskbody":
                if steps_wrapper is None:
                    steps_wrapper = etree.Element(_make_tag("steps", ns))
                    _insert_indented(new_body, steps_wrapper)
                _insert_indented(steps_wrapper, moved_copy)
            else:
                steps_wrapper = None
                _insert_indented(new_body, moved_copy)

            elements_to_remove.append(src_el)

        _insert_indented(new_root, new_body)
        new_trees[info.file_path] = etree.ElementTree(new_root)

    # Remove moved elements from source_root (deepest first to avoid parent-child conflicts)
    for src_el in reversed(elements_to_remove):
        if src_el.getparent() is not None:
            _remove_element_cleanly(src_el)

    new_ids = [info.id for info in new_topics_info]
    original_status = "deleted" if parsed_plan.delete_original else "deprecated"
    if not parsed_plan.delete_original:
        mark_topic_deprecated(source_root, redirect_to=", ".join(new_ids))

    # Rewrite incoming xrefs & conrefs across existing topics, source topic, and new topics
    xrefs_rewritten: list[XrefRewrite] = []
    xrefs_flagged: list[FlaggedXref] = []
    conrefs_updated: list[ConrefUpdate] = []
    conref_warnings: list[str] = []
    pending_dita_writes: dict[str, bytes] = {}
    new_file_set = {info.file_path for info in new_topics_info}

    for dita_fp in all_dita_files:
        if dita_fp == source_rel:
            continue
        tree, original_bytes = _safe_parse_xml(repo / dita_fp)
        if tree is None or original_bytes is None:
            continue
        changed, xr_rw, xr_fl, cr_up, cr_warn = _rewrite_or_flag_topic_links(
            tree,
            file_path=dita_fp,
            source_rel=source_rel,
            source_id=source_id,
            source_all_ids=all_source_ids,
            element_to_new=element_to_new,
            new_file_set=new_file_set,
            delete_original=parsed_plan.delete_original,
        )
        xrefs_rewritten.extend(xr_rw)
        xrefs_flagged.extend(xr_fl)
        conrefs_updated.extend(cr_up)
        conref_warnings.extend(cr_warn)
        if changed:
            new_bytes = serialize_with_doctype(tree)
            if new_bytes != original_bytes:
                pending_dita_writes[dita_fp] = new_bytes

    if not parsed_plan.delete_original:
        _, xr_rw, xr_fl, cr_up, cr_warn = _rewrite_or_flag_topic_links(
            source_tree,
            file_path=source_rel,
            source_rel=source_rel,
            source_id=source_id,
            source_all_ids=all_source_ids,
            element_to_new=element_to_new,
            new_file_set=new_file_set,
            delete_original=False,
        )
        xrefs_rewritten.extend(xr_rw)
        xrefs_flagged.extend(xr_fl)
        conrefs_updated.extend(cr_up)
        conref_warnings.extend(cr_warn)
        pending_dita_writes[source_rel] = serialize_with_doctype(source_tree, source_doctype)

    for new_fp, new_tree in new_trees.items():
        _, xr_rw, xr_fl, cr_up, cr_warn = _rewrite_or_flag_topic_links(
            new_tree,
            file_path=new_fp,
            source_rel=source_rel,
            source_id=source_id,
            source_all_ids=all_source_ids,
            element_to_new=element_to_new,
            new_file_set=new_file_set,
            delete_original=parsed_plan.delete_original,
        )
        xrefs_rewritten.extend(xr_rw)
        xrefs_flagged.extend(xr_fl)
        conrefs_updated.extend(cr_up)
        conref_warnings.extend(cr_warn)

    # Update <topicref> hierarchy in active maps
    maps_updated, pending_map_writes = _update_maps_for_split(
        repo,
        all_map_files,
        source_rel=source_rel,
        new_topics=new_topics_info,
        dry_run=dry_run,
    )

    report_abs, report_rel = resolve_report_paths(repo, "split-report.md", report_path)

    modified_files: list[str] = sorted(
        set(pending_dita_writes.keys()) | set(pending_map_writes.keys())
    )
    created_files: list[str] = []
    deleted_files: list[str] = [source_rel] if parsed_plan.delete_original else []

    for new_fp in sorted(new_trees.keys()):
        if (repo / new_fp).exists():
            if new_fp not in modified_files:
                modified_files.append(new_fp)
        else:
            created_files.append(new_fp)

    if report_rel is not None:
        if report_abs.exists():
            if report_rel not in modified_files:
                modified_files.append(report_rel)
        else:
            created_files.append(report_rel)

    modified_files = sorted(set(modified_files))
    created_files = sorted(set(created_files) - set(modified_files))
    all_changed = sorted(set(modified_files) | set(created_files) | set(deleted_files))

    preview = {
        "source": {
            "file_path": source_rel,
            "id": source_id,
            "title": source_title,
            "status_after": original_status,
            "redirect_to": ", ".join(new_ids) if not parsed_plan.delete_original else "",
            "prolog": source_prolog_summary,
        },
        "targets": [
            {
                "id": info.id,
                "title": info.title,
                "file_path": info.file_path,
                "elements": info.elements,
                "xml_preview": serialize_with_doctype(
                    new_trees[info.file_path], source_doctype
                ).decode("utf-8", errors="replace"),
            }
            for info in new_topics_info
        ],
    }

    result = SplitResult(
        source_topic=source_rel,
        source_id=source_id,
        original_topic_status=original_status,
        new_topics=new_topics_info,
        xrefs_rewritten=xrefs_rewritten,
        xrefs_flagged=xrefs_flagged,
        conrefs_updated=conrefs_updated,
        conref_warnings=conref_warnings,
        maps_updated=maps_updated,
        modified_files=modified_files,
        created_files=created_files,
        deleted_files=deleted_files,
        report_path=report_rel if report_rel is not None else str(report_abs),
        prs=[],
        dry_run=dry_run,
        preview=preview,
    )

    if not dry_run:
        for rel_fp, content_bytes in pending_dita_writes.items():
            full_fp = repo / rel_fp
            full_fp.parent.mkdir(parents=True, exist_ok=True)
            full_fp.write_bytes(content_bytes)
        for rel_fp, new_tree in new_trees.items():
            full_fp = repo / rel_fp
            full_fp.parent.mkdir(parents=True, exist_ok=True)
            full_fp.write_bytes(serialize_with_doctype(new_tree, source_doctype))
        for rel_fp, content_bytes in pending_map_writes.items():
            full_fp = repo / rel_fp
            full_fp.parent.mkdir(parents=True, exist_ok=True)
            full_fp.write_bytes(content_bytes)
        if parsed_plan.delete_original and source_abs.exists():
            source_abs.unlink()

        report_md = _render_split_report(result)
        report_abs.parent.mkdir(parents=True, exist_ok=True)
        report_abs.write_text(report_md, encoding="utf-8")

    result.prs = finalize_prs(
        repo,
        changed_files=all_changed,
        change_id=f"split-{Path(source_rel).stem}",
        title=f"Split topic {source_rel} into {len(new_topics_info)} topics",
        body=(
            f"Split `{source_rel}` into {', '.join(info.file_path for info in new_topics_info)}.\n\n"
            f"- Rewritten xrefs: {len(xrefs_rewritten)}\n"
            f"- Flagged xrefs: {len(xrefs_flagged)}\n"
            f"- Updated conrefs: {len(conrefs_updated)}\n"
            f"- Updated maps: {len(maps_updated)}"
        ),
        dry_run=dry_run,
        create_pr=create_pr,
        max_pr_files=max_pr_files,
        base_branch=base_branch,
    )
    return result
