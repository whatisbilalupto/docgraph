"""Safe DITA XML editor and report generator for command and terminology changes."""

from __future__ import annotations

from pathlib import Path
import posixpath
from typing import Any

from lxml import etree

from docgraph.editor.deprecation import (
    _discover_repo_files,
    _localname,
    _prepare_baseline_hashes,
    _safe_parse_xml,
    _serialize_xml,
    _write_verified_xml,
)
from docgraph.editor.git_pr import create_pr_batches, plan_pr_batches
from docgraph.editor.models import (
    ApplyResult,
    FixedKeydef,
    FixedOccurrence,
    FlaggedConref,
    PRBatch,
)
from docgraph.graph.models import normalize_path
from docgraph.graph.store import _resolve_target_path
from docgraph.impact.engine import (
    _CODE_VAR_CONTAINER_TAGS,
    _ERROR_CONTAINER_TAGS,
    _SKIP_BODY_TAGS,
    _TROUBLE_TAGS,
    _is_error_element,
    _replace_keydef_text,
    _replace_text_for_intent,
)
from docgraph.impact.models import ImpactClassification, ImpactedKeydef, ImpactReport
from docgraph.intent.models import ChangeIntent, ChangeType
from docgraph.parser.dita_parser import extract_conref_parts

_ALWAYS_SKIP_TAGS: frozenset[str] = (
    _SKIP_BODY_TAGS
    | _ERROR_CONTAINER_TAGS
    | _TROUBLE_TAGS
    | frozenset({"troubleshooting", "troublebody", "image", "alt"})
)
_KEYDEF_TEXT_TAGS: frozenset[str] = frozenset({"keyword", "linktext", "navtitle"})


def _replace_element_text_nodes(
    el: etree._Element,
    *,
    file_path: str,
    intent: ChangeIntent,
    is_keydef: bool = False,
) -> list[FixedOccurrence]:
    """Recursively replace text nodes inside a safe element without modifying protected tags."""
    changes: list[FixedOccurrence] = []

    if el.text:
        new_text = _replace_text_for_intent(el.text, intent)
        if new_text != el.text:
            changes.append(
                FixedOccurrence(
                    file_path=file_path,
                    element_tag=_localname(el),
                    old_text=el.text.strip(),
                    new_text=new_text.strip(),
                    line=el.sourceline or 0,
                )
            )
            el.text = new_text

    for child in el:
        if isinstance(child.tag, str):
            changes.extend(
                _walk_and_replace_topic_element(
                    child,
                    file_path=file_path,
                    intent=intent,
                    is_keydef=is_keydef,
                )
            )
        if child.tail:
            new_tail = _replace_text_for_intent(child.tail, intent)
            if new_tail != child.tail:
                changes.append(
                    FixedOccurrence(
                        file_path=file_path,
                        element_tag=_localname(el),
                        old_text=child.tail.strip(),
                        new_text=new_tail.strip(),
                        line=child.sourceline or el.sourceline or 0,
                    )
                )
                child.tail = new_tail

    return changes


def _should_skip_topic_element(el: etree._Element, intent: ChangeIntent) -> bool:
    """Return True if el and its subtree must never be auto-edited."""
    tag = _localname(el)
    if tag in _ALWAYS_SKIP_TAGS:
        return True
    if (el.attrib.get("conref") or "").strip():
        return True
    if (el.attrib.get("keyref") or "").strip():
        return True
    if _is_error_element(el, intent.type):
        return True
    if intent.type == ChangeType.TERMINOLOGY_CHANGE and tag in _CODE_VAR_CONTAINER_TAGS:
        return True
    return False


def _walk_and_replace_topic_element(
    el: etree._Element,
    *,
    file_path: str,
    intent: ChangeIntent,
    is_keydef: bool = False,
) -> list[FixedOccurrence]:
    """Safely walk an XML element, skipping protected elements and updating text/tail nodes."""
    if not isinstance(el.tag, str):
        return []
    if not is_keydef and _should_skip_topic_element(el, intent):
        return []
    return _replace_element_text_nodes(
        el,
        file_path=file_path,
        intent=intent,
        is_keydef=is_keydef,
    )


def _apply_keydef_updates(
    repo: Path,
    intent: ChangeIntent,
    report: ImpactReport,
    *,
    dry_run: bool,
    baseline_hashes: dict[str, str] | None = None,
) -> tuple[list[FixedKeydef], list[str]]:
    """Update each impacted <keydef> once in its .ditamap file."""
    by_map: dict[str, list[ImpactedKeydef]] = {}
    seen_kd: set[tuple[str, str, int]] = set()
    for kd in report.impacted_keydefs:
        if kd.classification != ImpactClassification.AUTO_FIXABLE and kd.action != "update-keydef":
            continue
        map_fp = normalize_path(kd.map_file_path)
        if not map_fp:
            continue
        dedup = (map_fp, kd.key_name, kd.line)
        if dedup in seen_kd:
            continue
        seen_kd.add(dedup)
        by_map.setdefault(map_fp, []).append(kd)

    fixed_keydefs: list[FixedKeydef] = []
    modified_maps: list[str] = []

    for map_fp in sorted(by_map.keys()):
        full_path = repo / map_fp
        tree, original_bytes = _safe_parse_xml(full_path)
        if tree is None or original_bytes is None:
            continue

        root = tree.getroot()
        targets = by_map[map_fp]
        handled_keys: set[tuple[str, int]] = set()
        file_changed = False

        for el in root.iter():
            if not isinstance(el.tag, str) or _localname(el) != "keydef":
                continue
            keys_attr = (el.attrib.get("keys") or "").strip()
            key_tokens = keys_attr.split()
            el_line = el.sourceline or 0

            matched_kd: ImpactedKeydef | None = None
            for cand in targets:
                if cand.key_name == keys_attr or cand.key_name in key_tokens:
                    if cand.line and el_line and cand.line != el_line:
                        continue
                    if (cand.key_name, el_line) not in handled_keys:
                        matched_kd = cand
                        break
            if matched_kd is None:
                for cand in targets:
                    if (cand.key_name == keys_attr or cand.key_name in key_tokens) and (
                        cand.key_name,
                        el_line,
                    ) not in handled_keys:
                        matched_kd = cand
                        break
            if matched_kd is None:
                continue

            kd_changed = False
            # 1. Update child <keyword>, <linktext>, <navtitle>
            for desc in el.iter():
                if desc is el or not isinstance(desc.tag, str):
                    continue
                if _localname(desc) in _KEYDEF_TEXT_TAGS:
                    changes = _replace_element_text_nodes(
                        desc,
                        file_path=map_fp,
                        intent=intent,
                        is_keydef=True,
                    )
                    if changes:
                        kd_changed = True

            # 2. Update @navtitle if present
            nav_attr = el.attrib.get("navtitle")
            if nav_attr:
                new_nav = _replace_text_for_intent(nav_attr, intent)
                if new_nav != nav_attr:
                    el.set("navtitle", new_nav)
                    kd_changed = True

            # 3. Update @href if it matched the old needle
            href_attr = el.attrib.get("href")
            if href_attr:
                new_href = _replace_keydef_text(href_attr, intent, allow_slug_fallback=True)
                if new_href != href_attr:
                    el.set("href", new_href)
                    kd_changed = True

            if kd_changed:
                handled_keys.add((matched_kd.key_name, el_line))
                fixed_keydefs.append(
                    FixedKeydef(
                        map_file=map_fp,
                        key_name=matched_kd.key_name,
                        old_value=matched_kd.old_value,
                        new_value=matched_kd.new_value,
                        line=el_line or matched_kd.line,
                    )
                )
                file_changed = True

        if file_changed:
            new_bytes = _serialize_xml(tree)
            if new_bytes != original_bytes:
                modified_maps.append(map_fp)
                if not dry_run:
                    _write_verified_xml(repo, map_fp, new_bytes, baseline_hashes)

    return (fixed_keydefs, modified_maps)


def _scan_all_conrefs(
    repo: Path,
    dita_files: list[str],
    report: ImpactReport,
) -> tuple[list[FlaggedConref], set[str]]:
    """Scan all DITA files for @conref references to impacted topics; never auto-fix conrefs."""
    impacted_set = {normalize_path(item.file_path) for item in report.impacted_topics}
    conref_flagged_set = {
        normalize_path(item.file_path)
        for item in report.impacted_topics
        if item.conref_flagged
    }
    flagged_conrefs: list[FlaggedConref] = []
    seen_conrefs: set[tuple[str, str, str, int]] = set()
    covered_files: set[str] = set()
    conref_consumer_files: set[str] = set()

    for dita_fp in dita_files:
        full_path = repo / dita_fp
        tree, original_bytes = _safe_parse_xml(full_path)
        if tree is None or original_bytes is None:
            continue
        root = tree.getroot()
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
                resolved_target in impacted_set
                or dita_fp in conref_flagged_set
                or resolved_target in conref_flagged_set
            ):
                conref_consumer_files.add(dita_fp)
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
                                f"Conref in <{tag}> references impacted topic "
                                f"'{resolved_target}'; manual review required (never auto-fixed)."
                            ),
                        )
                    )
                    covered_files.add(dita_fp)
                    covered_files.add(resolved_target)

    for item in report.impacted_topics:
        if not item.conref_flagged:
            continue
        fp = normalize_path(item.file_path)
        if fp not in covered_files:
            flagged_conrefs.append(
                FlaggedConref(
                    source_file=fp,
                    target=fp,
                    element_tag="conref",
                    line=0,
                    reason=item.reason or "Flagged via ImpactReport conref_flagged=True.",
                )
            )
            covered_files.add(fp)

    return (flagged_conrefs, conref_consumer_files)


def _edit_topic_safely(
    repo: Path,
    file_path: str,
    intent: ChangeIntent,
    *,
    dry_run: bool,
    baseline_hashes: dict[str, str] | None = None,
) -> tuple[bool, list[FixedOccurrence]]:
    """Safely update command/terminology occurrences in a single topic XML file."""
    full_path = repo / file_path
    tree, original_bytes = _safe_parse_xml(full_path)
    if tree is None or original_bytes is None:
        return (False, [])

    root = tree.getroot()
    if _localname(root) == "troubleshooting":
        return (False, [])

    occurrences = _walk_and_replace_topic_element(
        root,
        file_path=file_path,
        intent=intent,
        is_keydef=False,
    )
    if not occurrences:
        return (False, [])

    new_bytes = _serialize_xml(tree)
    if new_bytes == original_bytes:
        return (False, [])

    if not dry_run:
        _write_verified_xml(repo, file_path, new_bytes, baseline_hashes)
    return (True, occurrences)


def _render_change_report(
    *,
    intent: ChangeIntent,
    report: ImpactReport,
    result: ApplyResult,
    approve_conref_sources: bool,
) -> str:
    """Render a structured Markdown report for command or terminology changes."""
    if intent.type == ChangeType.COMMAND_CHANGE:
        old_val = intent.old_command or ""
        new_val = intent.new_command or ""
        change_label = "Command Change"
    else:
        old_val = intent.old_term or ""
        new_val = intent.new_term or ""
        change_label = "Terminology Change"

    lines: list[str] = [
        f"# {change_label} Report: {intent.change_id}",
        "",
        f"- **Product**: {intent.product}",
        f"- **Version**: {intent.version}",
        f"- **Change Type**: {intent.type.value}",
        f"- **Change**: `{old_val}` -> `{new_val}`",
        f"- **Approve Conref Sources**: {'Yes' if approve_conref_sources else 'No'}",
        f"- **Dry Run**: {'Yes' if result.dry_run else 'No'}",
        "",
        "## Summary Counts",
        "",
        "| Metric | Count |",
        "| --- | ---: |",
        f"| keydefs_fixed | {result.counts.get('keydefs_fixed', 0)} |",
        f"| occurrences_fixed | {result.counts.get('occurrences_fixed', 0)} |",
        f"| conref_sources_fixed | {result.counts.get('conref_sources_fixed', 0)} |",
        f"| conrefs_flagged | {result.counts.get('conrefs_flagged', 0)} |",
        f"| kept_as_is | {result.counts.get('kept_as_is', 0)} |",
        f"| needs_screenshot | {result.counts.get('needs_screenshot', 0)} |",
        f"| total_files_changed | {result.counts.get('total_files_changed', 0)} |",
        "",
        "## Fixed Keydefs (Fixed Once)",
        "",
    ]

    if result.fixed_keydefs:
        for fk in result.fixed_keydefs:
            lines.append(
                f"- `{fk.map_file}` (line {fk.line}, key `{fk.key_name}`): "
                f"`{fk.old_value}` -> `{fk.new_value}`"
            )
    else:
        lines.append("- None")

    lines.extend(["", "## Fixed Topic Occurrences", ""])
    if result.fixed_occurrences:
        for fo in result.fixed_occurrences:
            lines.append(
                f"- `{fo.file_path}` (line {fo.line}, `<{fo.element_tag}>`): "
                f"`{fo.old_text}` -> `{fo.new_text}`"
            )
    else:
        lines.append("- None")

    lines.extend(["", "## Conref Sources", ""])
    if result.fixed_conref_sources:
        for src in result.fixed_conref_sources:
            lines.append(f"- Fixed (approved): `{src}`")
    else:
        pending_sources = [
            item
            for item in report.impacted_topics
            if item.action == "fix-conref-source" or item.details.get("is_conref_source")
        ]
        if pending_sources:
            for item in pending_sources:
                lines.append(
                    f"- Pending human approval (`--approve-conrefs`): `{item.file_path}`"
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

    kept_items = [
        item
        for item in report.impacted_topics
        if item.classification == ImpactClassification.KEEP_AS_IS
    ]
    lines.extend(["", "## Kept As-Is Topics (Error / Code Variable Protection)", ""])
    if kept_items:
        for item in kept_items:
            lines.append(f"- `{item.file_path}` ({item.action}): {item.reason}")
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


def apply_command_terminology_change(
    repo_path: Path | str,
    intent: ChangeIntent,
    report: ImpactReport,
    *,
    dry_run: bool = False,
    create_pr: bool = True,
    approve_conref_sources: bool = False,
    max_pr_files: int = 50,
    report_path: Path | str | None = None,
    base_branch: str | None = None,
    expected_hashes: dict[str, str] | None = None,
    approved_files: list[str] | None = None,
    rejected_files: list[str] | None = None,
) -> ApplyResult:
    """Apply command_change or terminology_change safely to a DITA repository."""
    if intent.type not in (ChangeType.COMMAND_CHANGE, ChangeType.TERMINOLOGY_CHANGE):
        raise ValueError(
            f"apply_command_terminology_change does not support '{intent.type.value}'"
        )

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

    excluded_set = {
        normalize_path(str(entry.get("file_path") or ""))
        for entry in report.excluded_topics
        if entry.get("file_path")
    }

    modified_files: list[str] = []
    created_files: list[str] = []

    # 1. keydef -> fix key once
    fixed_keydefs, modified_maps = _apply_keydef_updates(
        repo=repo,
        intent=intent,
        report=report,
        dry_run=dry_run,
        baseline_hashes=baseline_hashes,
    )
    modified_files.extend(modified_maps)

    # 2. Flag all conrefs & identify conref consumers (NEVER edited) vs conref sources
    flagged_conrefs, conref_consumer_files = _scan_all_conrefs(
        repo=repo,
        dita_files=all_dita_files,
        report=report,
    )

    conref_source_candidates: set[str] = set()
    auto_fixable_files: list[str] = []
    seen_targets: set[str] = set()

    for item in report.impacted_topics:
        fp = normalize_path(item.file_path)
        if not fp or fp in excluded_set or intent.is_topic_excluded(fp, item.title, item.id, item.status):
            continue
        if fp in conref_consumer_files:
            continue

        is_conref_source = (
            item.conref_flagged
            and (item.action == "fix-conref-source" or bool(item.details.get("is_conref_source")))
        )
        if is_conref_source:
            if item.classification != ImpactClassification.KEEP_AS_IS:
                conref_source_candidates.add(fp)
            continue

        if (
            item.classification == ImpactClassification.AUTO_FIXABLE
            and not item.conref_flagged
            and not item.is_shared
            and fp not in seen_targets
        ):
            seen_targets.add(fp)
            auto_fixable_files.append(fp)

    # 3. Edit safe auto-fixable topics and (only if explicitly approved) conref source topics once
    fixed_occurrences: list[FixedOccurrence] = []
    fixed_conref_sources: list[str] = []

    for fp in sorted(auto_fixable_files):
        if not _permitted(fp):
            continue
        changed, occs = _edit_topic_safely(
            repo,
            fp,
            intent,
            dry_run=dry_run,
            baseline_hashes=baseline_hashes,
        )
        if changed:
            modified_files.append(fp)
            fixed_occurrences.extend(occs)

    if approve_conref_sources:
        for src_fp in sorted(conref_source_candidates):
            if src_fp in seen_targets or src_fp in conref_consumer_files:
                continue
            if not _permitted(src_fp):
                continue
            seen_targets.add(src_fp)
            changed, occs = _edit_topic_safely(
                repo,
                src_fp,
                intent,
                dry_run=dry_run,
                baseline_hashes=baseline_hashes,
            )
            if changed:
                modified_files.append(src_fp)
                fixed_conref_sources.append(src_fp)
                fixed_occurrences.extend(occs)

    # 4. Compute report path, counts, and write change-report.md
    if report_path is None:
        resolved_report_abs = repo / "change-report.md"
        report_rel: str | None = "change-report.md"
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
        "deprecated": 0,
        "xrefs_fixed": 0,
        "keydefs_fixed": len(fixed_keydefs),
        "occurrences_fixed": len(fixed_occurrences),
        "conref_sources_fixed": len(fixed_conref_sources),
        "conrefs_flagged": len(flagged_conrefs),
        "maps_cleaned": 0,
        "kept_as_is": kept_as_is_count,
        "needs_screenshot": needs_screenshot_count,
        "total_files_changed": len(all_changed),
    }

    result = ApplyResult(
        change_id=intent.change_id,
        change_type=intent.type.value,
        dry_run=dry_run,
        fixed_keydefs=fixed_keydefs,
        fixed_occurrences=fixed_occurrences,
        fixed_conref_sources=fixed_conref_sources,
        flagged_conrefs=flagged_conrefs,
        report_path=report_rel if report_rel is not None else str(resolved_report_abs),
        modified_files=modified_files,
        created_files=created_files,
        prs=[],
        counts=counts,
    )

    report_md = _render_change_report(
        intent=intent,
        report=report,
        result=result,
        approve_conref_sources=approve_conref_sources,
    )
    if not dry_run:
        resolved_report_abs.parent.mkdir(parents=True, exist_ok=True)
        resolved_report_abs.write_text(report_md, encoding="utf-8")

    # 5. Branch + PR batches (<= max_pr_files per PR, never committing to main)
    prs: list[PRBatch] = []
    if create_pr and all_changed:
        if intent.type == ChangeType.COMMAND_CHANGE:
            pr_title = (
                f"[{intent.change_id}] Update command "
                f"'{intent.old_command}' -> '{intent.new_command}'"
            )
        else:
            pr_title = (
                f"[{intent.change_id}] Update terminology "
                f"'{intent.old_term}' -> '{intent.new_term}'"
            )
        pr_body = (
            f"Automated DocGraph {intent.type.value} update for {intent.product} {intent.version}.\n\n"
            f"- Keydefs fixed: {counts['keydefs_fixed']}\n"
            f"- Occurrences fixed: {counts['occurrences_fixed']}\n"
            f"- Conref sources fixed: {counts['conref_sources_fixed']}\n"
            f"- Flagged conrefs: {counts['conrefs_flagged']}\n"
            f"- Kept as-is: {counts['kept_as_is']}\n"
            f"- Needs screenshot: {counts['needs_screenshot']}\n"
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
