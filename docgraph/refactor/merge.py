"""Automated DITA topic merge engine with pre-flight conref safety and AST rewriting."""

from __future__ import annotations

from pathlib import Path
import posixpath
import re
from typing import Any

from lxml import etree

from docgraph.editor.deprecation import (
    _DITA_MAP_DOCTYPE,
    _choose_archive_map_path,
    _discover_repo_files,
    _element_ns,
    _element_text,
    _find_child,
    _find_first_descendant,
    _insert_indented,
    _localname,
    _make_tag,
    _remove_element_cleanly,
    _safe_parse_xml,
)
from docgraph.graph.store import _resolve_target_path
from docgraph.parser.dita_parser import TOPICREF_TAGS, extract_conref_parts
from docgraph.placement.models import ApprovalRequiredError
from docgraph.refactor._common import (
    finalize_prs,
    load_plan_mapping,
    mark_topic_deprecated,
    relative_href,
    resolve_repo_rel_path,
    resolve_report_paths,
    serialize_with_doctype,
)
from docgraph.refactor.models import (
    ConrefUpdate,
    KeydefRewrite,
    MergeBlockedError,
    MergePlan,
    MergeResult,
    XrefRewrite,
)


def load_merge_plan(plan_path_or_dict: dict[str, Any] | Path | str) -> MergePlan:
    """Load and validate a MergePlan from a YAML file, YAML string, or dict."""
    data = load_plan_mapping(
        plan_path_or_dict,
        error_cls=ValueError,
        kind_label="merge plan",
    )

    canonical = str(
        data.get("canonical_topic")
        or data.get("canonical")
        or data.get("target_topic")
        or ""
    ).strip()
    if not canonical:
        raise ValueError("Merge plan must specify 'canonical_topic'.")

    raw_dep = None
    for key in ("deprecated_topics", "deprecated", "source_topics"):
        if key in data and data[key] is not None:
            raw_dep = data[key]
            break
    if not isinstance(raw_dep, list) or not raw_dep:
        raise ValueError("Merge plan must specify a non-empty list of 'deprecated_topics'.")

    deprecated = [str(item).strip() for item in raw_dep if str(item).strip()]
    if not deprecated:
        raise ValueError("Merge plan must contain at least one valid deprecated topic path.")

    redirect = bool(data.get("redirect", True))
    raw_arch = data.get("archive_map")
    archive_map = str(raw_arch).strip() if raw_arch is not None and str(raw_arch).strip() else None

    return MergePlan(
        canonical_topic=canonical,
        deprecated_topics=deprecated,
        redirect=redirect,
        archive_map=archive_map,
    )


def _extract_topic_version(root: etree._Element) -> str:
    """Extract version from <vrm version='...'/> or root @version."""
    vrm_el = _find_first_descendant(root, "vrm")
    if vrm_el is not None:
        ver = (vrm_el.attrib.get("version") or "").strip()
        if ver:
            return ver
    return (root.attrib.get("version") or "").strip()


def _extract_topic_product(root: etree._Element) -> str:
    """Extract product name from <prodname> or root @product."""
    prod_el = _find_first_descendant(root, "prodname")
    txt = _element_text(prod_el)
    if txt:
        return txt
    return (root.attrib.get("product") or "").strip()


def _rewrite_target_ref(
    caller_file: str,
    raw_ref: str,
    *,
    canonical_rel: str,
    canonical_id: str,
    dep_topic_id: str,
) -> str:
    """Rewrite an href or conref targeting a deprecated topic to canonical_rel + canonical_id."""
    _, frag = (raw_ref.split("#", 1) + [""])[:2]
    rel_canon = relative_href(caller_file, canonical_rel)
    if not frag:
        return rel_canon
    if "/" in frag:
        _, elem_id = frag.split("/", 1)
        if canonical_id and elem_id:
            return f"{rel_canon}#{canonical_id}/{elem_id}"
        if elem_id:
            return f"{rel_canon}#{elem_id}"
        return f"{rel_canon}#{canonical_id}" if canonical_id else rel_canon
    if frag == dep_topic_id:
        return f"{rel_canon}#{canonical_id}" if canonical_id else rel_canon
    return f"{rel_canon}#{canonical_id}/{frag}" if canonical_id else f"{rel_canon}#{frag}"


def _update_archive_map_for_merge(
    repo: Path,
    *,
    archive_map_rel: str,
    deprecated_rels: list[str],
    product: str,
    version: str,
    dry_run: bool,
) -> tuple[bool, bool, bytes | None]:
    """Create or update archive map with topicrefs to deprecated_rels."""
    archive_abs = repo / archive_map_rel
    existed_before = archive_abs.is_file()

    if existed_before:
        tree, original_bytes = _safe_parse_xml(archive_abs)
        if tree is None or original_bytes is None:
            return (True, False, None)
        root = tree.getroot()
        ns = _element_ns(root)
    else:
        safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", f"archive_{version or 'merge'}").strip("_") or "archive"
        root = etree.Element("map", id=safe_id, status="deprecated")
        root.text = "\n  "
        ns = None

        title_el = etree.Element("title")
        title_el.text = f"{product or 'DocGraph'} {version or 'Merged'} Archived Topics".strip()
        _insert_indented(root, title_el)

        topicmeta_el = etree.Element("topicmeta")
        if product or version:
            prodinfo_el = etree.Element("prodinfo")
            if product:
                prodname_el = etree.Element("prodname")
                prodname_el.text = product
                _insert_indented(prodinfo_el, prodname_el)
            if version:
                vrmlist_el = etree.Element("vrmlist")
                _insert_indented(vrmlist_el, etree.Element("vrm", version=version))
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
    for dep_fp in deprecated_rels:
        if dep_fp in existing_targets:
            continue
        topicref_el = etree.Element(
            _make_tag("topicref", ns),
            href=relative_href(archive_map_rel, dep_fp),
        )
        _insert_indented(root, topicref_el)
        existing_targets.add(dep_fp)
        added_any = True

    if existed_before and not added_any:
        return (True, False, None)

    new_bytes = serialize_with_doctype(tree, _DITA_MAP_DOCTYPE)
    if existed_before and new_bytes == original_bytes:
        return (True, False, None)

    return (existed_before, True, None if dry_run else new_bytes)


def _render_merge_report(result: MergeResult) -> str:
    """Render a structured Markdown merge report."""
    lines: list[str] = [
        f"# Merge Report: {result.canonical_topic}",
        "",
        f"- **Canonical Topic**: `{result.canonical_topic}` (`id={result.canonical_id}`)",
        f"- **Archive Map**: `{result.archive_map or 'None'}`",
        f"- **Dry Run**: {'Yes' if result.dry_run else 'No'}",
        f"- **Deprecated Topics**: {len(result.deprecated_topics)}",
        f"- **Rewritten Xrefs**: {len(result.xrefs_rewritten)}",
        f"- **Rewritten Conrefs**: {len(result.conrefs_rewritten)}",
        f"- **Rewritten Keydefs**: {len(result.keydefs_rewritten)}",
        f"- **Updated Maps**: {len(result.maps_updated)}",
        "",
        "## Deprecated Topics",
        "",
    ]
    for dep in result.deprecated_topics:
        lines.append(f"- `{dep}` (status=`deprecated`, redirect-to=`{result.canonical_id or result.canonical_topic}`)")

    lines.extend(["", "## Rewritten Xrefs", ""])
    if result.xrefs_rewritten:
        for fx in result.xrefs_rewritten:
            lines.append(f"- `{fx.source_file}` (line {fx.line}): `{fx.old_href}` -> `{fx.new_href}`")
    else:
        lines.append("- None")

    lines.extend(["", "## Rewritten Conrefs", ""])
    if result.conrefs_rewritten:
        for cu in result.conrefs_rewritten:
            lines.append(
                f"- `{cu.source_file}` (line {cu.line}, `<{cu.element_tag}>`): "
                f"`{cu.old_conref}` -> `{cu.new_conref}`"
            )
    else:
        lines.append("- None")

    lines.extend(["", "## Rewritten Keydefs", ""])
    if result.keydefs_rewritten:
        for kd in result.keydefs_rewritten:
            lines.append(
                f"- `{kd.map_file}` (line {kd.line}, keys=`{kd.key_name}`): "
                f"`{kd.old_href}` -> `{kd.new_href}`"
            )
    else:
        lines.append("- None")

    lines.extend(["", "## Updated Active Maps", ""])
    if result.maps_updated:
        for mp in result.maps_updated:
            lines.append(f"- `{mp}`")
    else:
        lines.append("- None")

    lines.append("")
    return "\n".join(lines)


def merge_topics(
    repo_path: Path | str,
    plan: MergePlan | dict[str, Any] | Path | str,
    *,
    dry_run: bool = False,
    approved: bool = False,
    create_pr: bool = True,
    max_pr_files: int = 50,
    base_branch: str | None = None,
    report_path: Path | str | None = None,
) -> MergeResult:
    """Merge deprecated DITA topics into a canonical topic with pre-flight conref checks.

    Blocks with ``MergeBlockedError`` if any ``@conref`` targeting a deprecated topic
    references an element ID missing from ``canonical_topic``. Requires ``approved=True``
    when ``dry_run=False``.
    """
    if not dry_run and approved is not True:
        raise ApprovalRequiredError(
            "Human approval required (approved=True) to execute topic merge."
        )

    repo = Path(repo_path).resolve()
    if not repo.exists() or not repo.is_dir():
        raise FileNotFoundError(f"Repository path does not exist or is not a directory: '{repo}'")

    parsed_plan = plan if isinstance(plan, MergePlan) else load_merge_plan(plan)
    canonical_rel = resolve_repo_rel_path(repo, parsed_plan.canonical_topic)
    deprecated_rels = sorted(
        {resolve_repo_rel_path(repo, p) for p in parsed_plan.deprecated_topics}
    )
    if canonical_rel in deprecated_rels:
        raise ValueError(f"Canonical topic '{canonical_rel}' cannot also be in deprecated_topics.")
    deprecated_set = set(deprecated_rels)

    canonical_abs = repo / canonical_rel
    if not canonical_abs.is_file():
        raise FileNotFoundError(f"Canonical topic not found: '{canonical_rel}'")
    for dep_rel in deprecated_rels:
        if not (repo / dep_rel).is_file():
            raise FileNotFoundError(f"Deprecated topic not found: '{dep_rel}'")

    canon_tree, _ = _safe_parse_xml(canonical_abs)
    if canon_tree is None:
        raise ValueError(f"Failed to parse canonical topic '{canonical_rel}': invalid XML.")
    canon_root = canon_tree.getroot()
    canonical_id = (canon_root.attrib.get("id") or "").strip()
    canonical_title = _element_text(_find_child(canon_root, "title"))

    canon_element_ids: set[str] = {
        (el.attrib.get("id") or "").strip()
        for el in canon_root.iter()
        if isinstance(el.tag, str) and (el.attrib.get("id") or "").strip()
    }

    dep_trees: dict[str, etree._ElementTree] = {}
    dep_bytes: dict[str, bytes] = {}
    dep_topic_ids: dict[str, str] = {}
    dep_titles: dict[str, str] = {}
    detected_version = _extract_topic_version(canon_root)
    detected_product = _extract_topic_product(canon_root)

    for dep_rel in deprecated_rels:
        t, raw_b = _safe_parse_xml(repo / dep_rel)
        if t is None or raw_b is None:
            raise ValueError(f"Failed to parse deprecated topic '{dep_rel}': invalid XML.")
        dep_trees[dep_rel] = t
        dep_bytes[dep_rel] = raw_b
        dep_root = t.getroot()
        dep_topic_ids[dep_rel] = (dep_root.attrib.get("id") or "").strip()
        dep_titles[dep_rel] = _element_text(_find_child(dep_root, "title"))
        if not detected_version:
            detected_version = _extract_topic_version(dep_root)
        if not detected_product:
            detected_product = _extract_topic_product(dep_root)

    all_dita_files, all_map_files = _discover_repo_files(repo)

    # Pre-flight Conref Element ID Check (must block before ANY mutation)
    missing_conrefs: list[dict[str, Any]] = []
    parsed_dita_cache: dict[str, tuple[etree._ElementTree, bytes]] = {}
    for dita_fp in all_dita_files:
        tree, original_bytes = _safe_parse_xml(repo / dita_fp)
        if tree is None or original_bytes is None:
            continue
        parsed_dita_cache[dita_fp] = (tree, original_bytes)
        if dita_fp in deprecated_set:
            continue
        for el in tree.getroot().iter():
            if not isinstance(el.tag, str):
                continue
            conref_val = (el.attrib.get("conref") or "").strip()
            if not conref_val:
                continue
            c_file, c_topic_id, c_elem_id = extract_conref_parts(conref_val)
            resolved = _resolve_target_path(dita_fp, c_file) if c_file else dita_fp
            if resolved not in deprecated_set:
                continue
            elem_id = c_elem_id
            if elem_id is None and c_topic_id and c_topic_id != dep_topic_ids.get(resolved, ""):
                elem_id = c_topic_id
            if elem_id and elem_id not in canon_element_ids:
                missing_conrefs.append(
                    {
                        "source_file": dita_fp,
                        "target_topic": resolved,
                        "conref": conref_val,
                        "missing_element_id": elem_id,
                        "line": el.sourceline or 0,
                    }
                )

    if missing_conrefs:
        details = "; ".join(
            f"{m['source_file']}:{m['line']} ({m['conref']} missing #{m['missing_element_id']})"
            for m in missing_conrefs
        )
        raise MergeBlockedError(
            f"Merge blocked: {len(missing_conrefs)} conref target element ID(s) missing in "
            f"canonical topic '{canonical_rel}': {details}",
            missing_conrefs=missing_conrefs,
        )

    # Step 4: Mark deprecated topics with status="deprecated" & redirect-to (keep on disk)
    pending_writes: dict[str, bytes] = {}
    modified_files: list[str] = []
    created_files: list[str] = []

    redirect_val = (canonical_id or canonical_rel) if parsed_plan.redirect else None
    for dep_rel in deprecated_rels:
        dep_tree = dep_trees[dep_rel]
        mark_topic_deprecated(dep_tree.getroot(), redirect_to=redirect_val)
        new_b = serialize_with_doctype(dep_tree)
        if new_b != dep_bytes[dep_rel]:
            modified_files.append(dep_rel)
            if not dry_run:
                pending_writes[dep_rel] = new_b

    # Archive map
    active_maps = [
        m for m in all_map_files if not posixpath.basename(m).lower().startswith("archive-")
    ]
    if parsed_plan.archive_map:
        archive_map_rel = resolve_repo_rel_path(repo, parsed_plan.archive_map)
    else:
        archive_map_rel = _choose_archive_map_path(
            active_maps=active_maps,
            cleaned_maps=[],
            version=detected_version or "deprecated",
        )

    arch_existed, arch_changed, arch_bytes = _update_archive_map_for_merge(
        repo,
        archive_map_rel=archive_map_rel,
        deprecated_rels=deprecated_rels,
        product=detected_product,
        version=detected_version,
        dry_run=dry_run,
    )
    if arch_changed:
        if arch_existed:
            modified_files.append(archive_map_rel)
        else:
            created_files.append(archive_map_rel)
        if arch_bytes is not None:
            pending_writes[archive_map_rel] = arch_bytes

    # Step 5: Rewrite incoming <xref> and @conref in non-deprecated DITA topics
    xrefs_rewritten: list[XrefRewrite] = []
    conrefs_rewritten: list[ConrefUpdate] = []

    for dita_fp, (tree, original_bytes) in parsed_dita_cache.items():
        if dita_fp in deprecated_set:
            continue
        file_changed = False
        for el in tree.getroot().iter():
            if not isinstance(el.tag, str):
                continue
            tag = _localname(el)
            line = el.sourceline or 0

            conref_val = (el.attrib.get("conref") or "").strip()
            if conref_val:
                c_file, _, _ = extract_conref_parts(conref_val)
                resolved_c = _resolve_target_path(dita_fp, c_file) if c_file else dita_fp
                if resolved_c in deprecated_set:
                    new_conref = _rewrite_target_ref(
                        dita_fp,
                        conref_val,
                        canonical_rel=canonical_rel,
                        canonical_id=canonical_id,
                        dep_topic_id=dep_topic_ids.get(resolved_c, ""),
                    )
                    if new_conref != conref_val:
                        el.set("conref", new_conref)
                        file_changed = True
                        conrefs_rewritten.append(
                            ConrefUpdate(
                                source_file=dita_fp,
                                old_conref=conref_val,
                                new_conref=new_conref,
                                element_tag=tag,
                                line=line,
                            )
                        )

            if tag == "xref":
                href = (el.attrib.get("href") or "").strip()
                scope = (el.attrib.get("scope") or "").strip().lower()
                if not href or "://" in href or scope == "external":
                    continue
                file_part = href.split("#", 1)[0]
                if not file_part:
                    continue
                resolved_x = _resolve_target_path(dita_fp, file_part)
                if resolved_x in deprecated_set:
                    new_href = _rewrite_target_ref(
                        dita_fp,
                        href,
                        canonical_rel=canonical_rel,
                        canonical_id=canonical_id,
                        dep_topic_id=dep_topic_ids.get(resolved_x, ""),
                    )
                    if new_href != href:
                        el.set("href", new_href)
                        file_changed = True
                        xrefs_rewritten.append(
                            XrefRewrite(
                                source_file=dita_fp,
                                old_href=href,
                                new_href=new_href,
                                line=line,
                            )
                        )

        if file_changed:
            new_b = serialize_with_doctype(tree)
            if new_b != original_bytes:
                modified_files.append(dita_fp)
                if not dry_run:
                    pending_writes[dita_fp] = new_b

    # Step 6: Update active maps (rewrite <keydef> @href, remove deprecated <topicref>, ensure canonical once)
    keydefs_rewritten: list[KeydefRewrite] = []
    maps_updated: list[str] = []

    for map_fp in active_maps:
        if map_fp == archive_map_rel:
            continue
        tree, original_bytes = _safe_parse_xml(repo / map_fp)
        if tree is None or original_bytes is None:
            continue

        root = tree.getroot()
        map_changed = False

        # Rewrite <keydef> @href targeting deprecated topics
        for el in root.iter():
            if not isinstance(el.tag, str) or _localname(el) != "keydef":
                continue
            href = (el.attrib.get("href") or "").strip()
            if not href or "://" in href:
                continue
            file_part = href.split("#", 1)[0]
            if not file_part:
                continue
            resolved_k = _resolve_target_path(map_fp, file_part)
            if resolved_k in deprecated_set:
                new_href = _rewrite_target_ref(
                    map_fp,
                    href,
                    canonical_rel=canonical_rel,
                    canonical_id=canonical_id,
                    dep_topic_id=dep_topic_ids.get(resolved_k, ""),
                )
                if new_href != href:
                    el.set("href", new_href)
                    map_changed = True
                    keydefs_rewritten.append(
                        KeydefRewrite(
                            map_file=map_fp,
                            key_name=(el.attrib.get("keys") or "").strip(),
                            old_href=href,
                            new_href=new_href,
                            line=el.sourceline or 0,
                        )
                    )

        # Inspect <topicref> entries for deprecated and canonical targets
        topicref_els = [
            el for el in root.iter() if isinstance(el.tag, str) and _localname(el) in TOPICREF_TAGS
        ]
        canon_refs: list[etree._Element] = []
        dep_refs: list[etree._Element] = []
        for el in topicref_els:
            href = (el.attrib.get("href") or "").strip()
            scope = (el.attrib.get("scope") or "").strip().lower()
            if not href or "://" in href or scope == "external":
                continue
            resolved_t = _resolve_target_path(map_fp, href.split("#", 1)[0])
            if resolved_t == canonical_rel:
                canon_refs.append(el)
            elif resolved_t in deprecated_set:
                dep_refs.append(el)

        has_canon = len(canon_refs) > 0
        # Deduplicate existing canonical topicrefs if >1
        if len(canon_refs) > 1:
            for extra_el in reversed(canon_refs[1:]):
                parent = extra_el.getparent()
                if parent is not None:
                    non_dup_children = [
                        c for c in list(extra_el) if isinstance(c.tag, str) and _localname(c) in TOPICREF_TAGS
                    ]
                    ins_idx = parent.index(extra_el)
                    for offset, child in enumerate(non_dup_children):
                        extra_el.remove(child)
                        _insert_indented(parent, child, index=ins_idx + offset)
                    _remove_element_cleanly(extra_el)
                    map_changed = True

        # Replace first deprecated topicref with canonical if map didn't already include canonical;
        # remove all remaining deprecated topicrefs cleanly.
        if dep_refs:
            replaced_first = False
            for el in dep_refs:
                if not has_canon and not replaced_first:
                    el.set("href", relative_href(map_fp, canonical_rel))
                    has_canon = True
                    replaced_first = True
                    map_changed = True
                else:
                    parent = el.getparent()
                    if parent is not None:
                        children = [
                            c for c in list(el) if isinstance(c.tag, str) and _localname(c) in TOPICREF_TAGS
                        ]
                        ins_idx = parent.index(el)
                        for offset, child in enumerate(children):
                            el.remove(child)
                            _insert_indented(parent, child, index=ins_idx + offset)
                        _remove_element_cleanly(el)
                        map_changed = True

        if map_changed:
            new_b = serialize_with_doctype(tree)
            if new_b != original_bytes:
                maps_updated.append(map_fp)
                modified_files.append(map_fp)
                if not dry_run:
                    pending_writes[map_fp] = new_b

    report_abs, report_rel = resolve_report_paths(repo, "merge-report.md", report_path)
    if report_rel is not None:
        if report_abs.exists():
            modified_files.append(report_rel)
        else:
            created_files.append(report_rel)

    modified_files = sorted(set(modified_files))
    created_files = sorted(set(created_files) - set(modified_files))
    all_changed = sorted(set(modified_files) | set(created_files))

    preview = {
        "canonical": {
            "file_path": canonical_rel,
            "id": canonical_id,
            "title": canonical_title,
        },
        "deprecated": [
            {
                "file_path": dep_rel,
                "id": dep_topic_ids.get(dep_rel, ""),
                "title": dep_titles.get(dep_rel, ""),
                "redirect_to": redirect_val or "",
            }
            for dep_rel in deprecated_rels
        ],
    }

    result = MergeResult(
        canonical_topic=canonical_rel,
        canonical_id=canonical_id,
        deprecated_topics=deprecated_rels,
        archive_map=archive_map_rel,
        xrefs_rewritten=xrefs_rewritten,
        conrefs_rewritten=conrefs_rewritten,
        keydefs_rewritten=keydefs_rewritten,
        maps_updated=sorted(set(maps_updated)),
        modified_files=modified_files,
        created_files=created_files,
        report_path=report_rel if report_rel is not None else str(report_abs),
        prs=[],
        dry_run=dry_run,
        preview=preview,
    )

    if not dry_run:
        for rel_fp, content_bytes in pending_writes.items():
            full_fp = repo / rel_fp
            full_fp.parent.mkdir(parents=True, exist_ok=True)
            full_fp.write_bytes(content_bytes)

        report_md = _render_merge_report(result)
        report_abs.parent.mkdir(parents=True, exist_ok=True)
        report_abs.write_text(report_md, encoding="utf-8")

    result.prs = finalize_prs(
        repo,
        changed_files=all_changed,
        change_id=f"merge-{Path(canonical_rel).stem}",
        title=f"Merge {len(deprecated_rels)} topic(s) into {canonical_rel}",
        body=(
            f"Merged {', '.join(deprecated_rels)} into `{canonical_rel}`.\n\n"
            f"- Archive map: {archive_map_rel}\n"
            f"- Rewritten xrefs: {len(xrefs_rewritten)}\n"
            f"- Rewritten conrefs: {len(conrefs_rewritten)}\n"
            f"- Rewritten keydefs: {len(keydefs_rewritten)}\n"
            f"- Updated maps: {len(maps_updated)}"
        ),
        dry_run=dry_run,
        create_pr=create_pr,
        max_pr_files=max_pr_files,
        base_branch=base_branch,
    )
    return result
