"""Hardening editors and lifecycle operations for DocGraph (Phase 14)."""

from __future__ import annotations

from pathlib import Path
import posixpath
import re
from typing import Any

from lxml import etree
from pydantic import BaseModel, Field

from docgraph.editor.command_terminology import _ALWAYS_SKIP_TAGS
from docgraph.impact.engine import (
    _CODE_VAR_CONTAINER_TAGS,
    _ERROR_CONTAINER_TAGS,
    _is_error_element,
)
from docgraph.editor.deprecation import (
    _discover_repo_files,
    _localname,
    _prepare_baseline_hashes,
    _safe_parse_xml,
    _serialize_xml,
    _write_verified_xml,
)
from docgraph.editor.git_pr import create_pr_batches, plan_pr_batches
from docgraph.editor.models import ApplyResult, FixedOccurrence, FixedXref, FlaggedConref
from docgraph.graph.models import EdgeType, normalize_path
from docgraph.graph.store import GraphStore, _resolve_target_path
from docgraph.impact.models import ImpactClassification, ImpactReport
from docgraph.intent.models import ChangeIntent, ChangeType
from docgraph.intent.parser import is_changelog_topic
from docgraph.parser.dita_parser import TOPICREF_TAGS, extract_conref_parts
from docgraph.placement.models import ApprovalRequiredError


class TopicReferencedError(ValueError):
    """Raised when attempting to delete a DITA topic still referenced in the graph or repo."""

    def __init__(self, topic_path: str, referenced_by: list[str]) -> None:
        self.topic_path = topic_path
        self.referenced_by = list(referenced_by)
        refs_preview = ", ".join(self.referenced_by[:5])
        suffix = f" (+{len(self.referenced_by) - 5} more)" if len(self.referenced_by) > 5 else ""
        super().__init__(
            f"Cannot delete '{topic_path}': still referenced by {len(self.referenced_by)} "
            f"file(s): {refs_preview}{suffix}."
        )


class V2StubProposal(BaseModel):
    """Structured V2-planned stub proposal for topic split/merge operations."""

    operation: str
    planned_for: str = "v2"
    status: str = "stub_v2_only"
    source_topics: list[str] = Field(default_factory=list)
    target_topics: list[str] = Field(default_factory=list)
    notes: str = ""


def is_file_approved(
    file_path: str,
    approved_files: set[str] | None = None,
    rejected_files: set[str] | None = None,
) -> bool:
    """Return True if file_path is permitted under partial-approval filters."""
    norm = normalize_path(file_path)
    if rejected_files is not None and norm in rejected_files:
        return False
    if approved_files is not None and norm not in approved_files:
        return False
    return True


def normalize_approval_sets(
    approved_files: list[str] | set[str] | None,
    rejected_files: list[str] | set[str] | None,
) -> tuple[set[str] | None, set[str] | None]:
    """Normalize optional approved/rejected file path collections."""
    app_set = {normalize_path(p) for p in approved_files} if approved_files is not None else None
    rej_set = {normalize_path(p) for p in rejected_files} if rejected_files is not None else None
    return app_set, rej_set


def _is_archived_topic(root: etree._Element, file_path: str, archived_only_files: set[str]) -> bool:
    """Return True if topic is marked archived or only lives in archive maps."""
    norm = normalize_path(file_path)
    if norm in archived_only_files:
        return True
    if (root.attrib.get("status") or "").strip().lower() == "archived":
        return True
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if _localname(el) == "othermeta" and (el.attrib.get("name") or "").strip().lower() == "status":
            if (el.attrib.get("content") or "").strip().lower() == "archived":
                return True
    return False


def _collect_archive_only_files(repo: Path, map_files: list[str]) -> set[str]:
    """Identify topics referenced only by archive-*.ditamap maps."""
    active_refs: set[str] = set()
    archive_refs: set[str] = set()
    for map_fp in map_files:
        is_archive = posixpath.basename(map_fp).lower().startswith("archive-")
        tree, _ = _safe_parse_xml(repo / map_fp)
        if tree is None:
            continue
        for el in tree.getroot().iter():
            if not isinstance(el.tag, str) or _localname(el) not in TOPICREF_TAGS:
                continue
            href = (el.attrib.get("href") or "").strip()
            if not href or "://" in href:
                continue
            resolved = _resolve_target_path(map_fp, href.split("#", 1)[0])
            if is_archive:
                archive_refs.add(resolved)
            else:
                active_refs.add(resolved)
    return archive_refs - active_refs


def _replace_boundary_text(text: str, old_val: str, new_val: str) -> str:
    """Replace old_val with new_val using whole-token boundaries."""
    if not text or not old_val:
        return text
    pattern = re.compile(rf"(?<![A-Za-z0-9_$-]){re.escape(old_val)}(?![A-Za-z0-9_$-])")
    return pattern.sub(lambda _: new_val, text)


def apply_product_rename(
    repo_path: Path | str,
    intent: ChangeIntent,
    report: ImpactReport,
    *,
    dry_run: bool = False,
    create_pr: bool = True,
    approved_files: list[str] | None = None,
    rejected_files: list[str] | None = None,
    max_pr_files: int = 50,
    report_path: Path | str | None = None,
    base_branch: str | None = None,
    expected_hashes: dict[str, str] | None = None,
) -> ApplyResult:
    """Rename product across active DITA topics while excluding archived topics and code variables."""
    repo = Path(repo_path).resolve()
    if not repo.exists() or not repo.is_dir():
        raise FileNotFoundError(f"Repository path does not exist or is not a directory: '{repo}'")

    old_prod = (intent.old_term or intent.product or "").strip()
    new_prod = (intent.new_product or intent.new_term or "").strip()
    if not old_prod or not new_prod:
        raise ValueError("product_rename requires both product/old_term and new_product/new_term.")

    all_dita_files, all_map_files = _discover_repo_files(repo)
    baseline_hashes = _prepare_baseline_hashes(
        repo=repo,
        paths=[*all_dita_files, *all_map_files],
        expected_hashes=expected_hashes,
        dry_run=dry_run,
    )
    app_set, rej_set = normalize_approval_sets(approved_files, rejected_files)
    archived_only = _collect_archive_only_files(repo, all_map_files)

    modified_files: list[str] = []
    fixed_occurrences: list[FixedOccurrence] = []

    for dita_fp in sorted(all_dita_files):
        if not is_file_approved(dita_fp, app_set, rej_set):
            continue
        full_path = repo / dita_fp
        tree, original_bytes = _safe_parse_xml(full_path)
        if tree is None or original_bytes is None:
            continue
        root = tree.getroot()
        if _is_archived_topic(root, dita_fp, archived_only):
            continue

        file_changed = False
        # Update @product attribute on root if matching
        if (root.attrib.get("product") or "").strip() == old_prod:
            root.set("product", new_prod)
            file_changed = True
            fixed_occurrences.append(
                FixedOccurrence(
                    file_path=dita_fp,
                    element_tag=_localname(root),
                    old_text=old_prod,
                    new_text=new_prod,
                    line=root.sourceline or 1,
                )
            )

        skip_tags = _ALWAYS_SKIP_TAGS | _CODE_VAR_CONTAINER_TAGS | _ERROR_CONTAINER_TAGS

        def walk(el: etree._Element) -> None:
            nonlocal file_changed
            if not isinstance(el.tag, str):
                return
            tag = _localname(el)
            if tag in skip_tags or _is_error_element(el, ChangeType.PRODUCT_RENAME):
                return
            if (el.attrib.get("conref") or "").strip():
                return

            if tag == "prodname":
                if el.text and old_prod in el.text:
                    new_txt = _replace_boundary_text(el.text, old_prod, new_prod)
                    if new_txt != el.text:
                        fixed_occurrences.append(
                            FixedOccurrence(
                                file_path=dita_fp,
                                element_tag=tag,
                                old_text=el.text.strip(),
                                new_text=new_txt.strip(),
                                line=el.sourceline or 0,
                            )
                        )
                        el.text = new_txt
                        file_changed = True
            else:
                if el.text and old_prod in el.text:
                    new_txt = _replace_boundary_text(el.text, old_prod, new_prod)
                    if new_txt != el.text:
                        fixed_occurrences.append(
                            FixedOccurrence(
                                file_path=dita_fp,
                                element_tag=tag,
                                old_text=el.text.strip(),
                                new_text=new_txt.strip(),
                                line=el.sourceline or 0,
                            )
                        )
                        el.text = new_txt
                        file_changed = True
                for child in el:
                    walk(child)
                    if child.tail and old_prod in child.tail:
                        new_tail = _replace_boundary_text(child.tail, old_prod, new_prod)
                        if new_tail != child.tail:
                            child.tail = new_tail
                            file_changed = True

        walk(root)
        if file_changed:
            if not dry_run:
                _write_verified_xml(
                    repo=repo,
                    rel_path=dita_fp,
                    new_bytes=_serialize_xml(tree),
                    baseline_hashes=baseline_hashes,
                )
            modified_files.append(dita_fp)

    prs = (
        plan_pr_batches(
            changed_files=modified_files,
            change_id=intent.change_id,
            title=f"[{intent.change_id}] Rename product '{old_prod}' -> '{new_prod}'",
            body=f"Product rename ({old_prod} -> {new_prod}); archived topics excluded.",
            max_files=max_pr_files,
            base_branch=base_branch or "main",
        )
        if dry_run
        else (
            create_pr_batches(
                repo_path=repo,
                changed_files=modified_files,
                change_id=intent.change_id,
                title=f"[{intent.change_id}] Rename product '{old_prod}' -> '{new_prod}'",
                body=f"Product rename ({old_prod} -> {new_prod}); archived topics excluded.",
                max_files=max_pr_files,
                base_branch=base_branch,
            )
            if create_pr and modified_files
            else []
        )
    )

    return ApplyResult(
        change_id=intent.change_id,
        change_type=intent.type.value,
        dry_run=dry_run,
        fixed_occurrences=fixed_occurrences,
        modified_files=sorted(set(modified_files)),
        prs=prs,
        counts={
            "occurrences_fixed": len(fixed_occurrences),
            "total_files_changed": len(set(modified_files)),
        },
    )


def apply_version_bump(
    repo_path: Path | str,
    intent: ChangeIntent,
    report: ImpactReport,
    *,
    dry_run: bool = False,
    create_pr: bool = True,
    approved_files: list[str] | None = None,
    rejected_files: list[str] | None = None,
    max_pr_files: int = 50,
    report_path: Path | str | None = None,
    base_branch: str | None = None,
    expected_hashes: dict[str, str] | None = None,
) -> ApplyResult:
    """Bump version across active DITA topics while excluding changelog/release-notes and archived topics."""
    repo = Path(repo_path).resolve()
    if not repo.exists() or not repo.is_dir():
        raise FileNotFoundError(f"Repository path does not exist or is not a directory: '{repo}'")

    old_ver = intent.version.strip()
    new_ver = (intent.replacement_version or "").strip()
    if not old_ver or not new_ver:
        raise ValueError("version_bump requires both version and replacement_version.")

    all_dita_files, all_map_files = _discover_repo_files(repo)
    baseline_hashes = _prepare_baseline_hashes(
        repo=repo,
        paths=[*all_dita_files, *all_map_files],
        expected_hashes=expected_hashes,
        dry_run=dry_run,
    )
    app_set, rej_set = normalize_approval_sets(approved_files, rejected_files)
    archived_only = _collect_archive_only_files(repo, all_map_files)

    modified_files: list[str] = []
    fixed_occurrences: list[FixedOccurrence] = []

    for dita_fp in sorted(all_dita_files):
        if not is_file_approved(dita_fp, app_set, rej_set):
            continue
        full_path = repo / dita_fp
        tree, original_bytes = _safe_parse_xml(full_path)
        if tree is None or original_bytes is None:
            continue
        root = tree.getroot()
        topic_id = (root.attrib.get("id") or "").strip()
        title_el = root.find("title")
        title_txt = "".join(title_el.itertext()).strip() if title_el is not None else ""

        if is_changelog_topic(dita_fp, title_txt, topic_id) or intent.is_topic_excluded(
            dita_fp, title_txt, topic_id
        ):
            continue
        if _is_archived_topic(root, dita_fp, archived_only):
            continue

        file_changed = False
        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            if _localname(el) == "vrm" and (el.attrib.get("version") or "").strip() == old_ver:
                el.set("version", new_ver)
                file_changed = True
                fixed_occurrences.append(
                    FixedOccurrence(
                        file_path=dita_fp,
                        element_tag="vrm",
                        old_text=old_ver,
                        new_text=new_ver,
                        line=el.sourceline or 0,
                    )
                )

        if file_changed:
            if not dry_run:
                _write_verified_xml(
                    repo=repo,
                    rel_path=dita_fp,
                    new_bytes=_serialize_xml(tree),
                    baseline_hashes=baseline_hashes,
                )
            modified_files.append(dita_fp)

    prs = (
        plan_pr_batches(
            changed_files=modified_files,
            change_id=intent.change_id,
            title=f"[{intent.change_id}] Bump version {old_ver} -> {new_ver}",
            body=f"Version bump ({old_ver} -> {new_ver}); changelog and archived topics excluded.",
            max_files=max_pr_files,
            base_branch=base_branch or "main",
        )
        if dry_run
        else (
            create_pr_batches(
                repo_path=repo,
                changed_files=modified_files,
                change_id=intent.change_id,
                title=f"[{intent.change_id}] Bump version {old_ver} -> {new_ver}",
                body=f"Version bump ({old_ver} -> {new_ver}); changelog and archived topics excluded.",
                max_files=max_pr_files,
                base_branch=base_branch,
            )
            if create_pr and modified_files
            else []
        )
    )

    return ApplyResult(
        change_id=intent.change_id,
        change_type=intent.type.value,
        dry_run=dry_run,
        fixed_occurrences=fixed_occurrences,
        modified_files=sorted(set(modified_files)),
        prs=prs,
        counts={
            "occurrences_fixed": len(fixed_occurrences),
            "total_files_changed": len(set(modified_files)),
        },
    )


def rename_or_move_topic(
    repo_path: Path | str,
    old_path: Path | str,
    new_path: Path | str,
    *,
    approved: bool = False,
    create_pr: bool = True,
    max_pr_files: int = 50,
    base_branch: str | None = None,
) -> ApplyResult:
    """Move or rename a topic inside repo_path, updating xrefs/topicrefs/keydefs and flagging conrefs."""
    if approved is not True:
        raise ApprovalRequiredError("Human approval required (approved=True) to move or rename a topic.")

    repo = Path(repo_path).resolve()
    old_disk = (repo / old_path).resolve() if not Path(old_path).is_absolute() else Path(old_path).resolve()
    new_disk = (repo / new_path).resolve() if not Path(new_path).is_absolute() else Path(new_path).resolve()

    old_rel = normalize_path(old_disk.relative_to(repo).as_posix())
    new_rel = normalize_path(new_disk.relative_to(repo).as_posix())

    if not old_disk.exists():
        raise FileNotFoundError(f"Source topic not found: '{old_rel}'")
    if new_disk.exists() and old_disk != new_disk:
        raise FileExistsError(f"Destination topic already exists: '{new_rel}'")

    all_dita_files, all_map_files = _discover_repo_files(repo)
    baseline_hashes = _prepare_baseline_hashes(
        repo=repo,
        paths=[*all_dita_files, *all_map_files],
        expected_hashes=None,
        dry_run=False,
    )

    new_disk.parent.mkdir(parents=True, exist_ok=True)
    old_disk.replace(new_disk)

    modified_files: list[str] = [new_rel]
    fixed_xrefs: list[FixedXref] = []
    flagged_conrefs: list[FlaggedConref] = []

    all_dita_after, all_map_after = _discover_repo_files(repo)
    for rel_fp in [*all_dita_after, *all_map_after]:
        tree, original_bytes = _safe_parse_xml(repo / rel_fp)
        if tree is None or original_bytes is None:
            continue
        root = tree.getroot()
        file_dir = posixpath.dirname(rel_fp) or "."
        new_rel_href = posixpath.relpath(new_rel, start=file_dir)
        changed = False

        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            tag = _localname(el)
            conref_val = (el.attrib.get("conref") or "").strip()
            if conref_val:
                c_file, _, _ = extract_conref_parts(conref_val)
                if c_file and _resolve_target_path(rel_fp, c_file) == old_rel:
                    flagged_conrefs.append(
                        FlaggedConref(
                            source_file=rel_fp,
                            target=conref_val,
                            element_tag=tag,
                            line=el.sourceline or 0,
                            reason=f"Conref targets moved file '{old_rel}' -> '{new_rel}'; manual update required.",
                        )
                    )

            if tag in ("xref", "topicref", "chapter", "appendix", "mapref", "keydef"):
                href_val = (el.attrib.get("href") or "").strip()
                if not href_val or "://" in href_val:
                    continue
                href_file, frag = (href_val.split("#", 1) + [""])[:2]
                if href_file and _resolve_target_path(rel_fp, href_file) == old_rel:
                    updated_href = f"{new_rel_href}#{frag}" if frag else new_rel_href
                    el.set("href", updated_href)
                    changed = True
                    fixed_xrefs.append(
                        FixedXref(
                            source_file=rel_fp,
                            old_href=href_val,
                            new_href=updated_href,
                            line=el.sourceline or 0,
                        )
                    )

        if changed:
            _write_verified_xml(
                repo=repo,
                rel_path=rel_fp,
                new_bytes=_serialize_xml(tree),
                baseline_hashes=baseline_hashes,
            )
            if rel_fp not in modified_files:
                modified_files.append(rel_fp)

    prs = (
        create_pr_batches(
            repo_path=repo,
            changed_files=[old_rel, *modified_files],
            change_id=f"move-{Path(old_rel).stem}",
            title=f"Move/rename {old_rel} -> {new_rel}",
            body=f"Moved {old_rel} to {new_rel}; updated {len(fixed_xrefs)} href(s), flagged {len(flagged_conrefs)} conref(s).",
            max_files=max_pr_files,
            base_branch=base_branch,
        )
        if create_pr
        else []
    )

    return ApplyResult(
        change_id=f"move-{Path(old_rel).stem}",
        change_type="rename_move",
        dry_run=False,
        fixed_xrefs=fixed_xrefs,
        flagged_conrefs=flagged_conrefs,
        modified_files=sorted(set(modified_files)),
        created_files=[new_rel],
        prs=prs,
        counts={
            "xrefs_fixed": len(fixed_xrefs),
            "conrefs_flagged": len(flagged_conrefs),
            "total_files_changed": len(set(modified_files)),
        },
    )


def delete_topic(
    repo_path: Path | str,
    store: GraphStore | None,
    topic_path: Path | str,
    *,
    approved: bool = False,
    create_pr: bool = True,
    base_branch: str | None = None,
) -> ApplyResult:
    """Delete a topic only if unreferenced by any xref, conref, topicref, or keydef."""
    repo = Path(repo_path).resolve()
    topic_disk = (repo / topic_path).resolve() if not Path(topic_path).is_absolute() else Path(topic_path).resolve()
    rel_fp = normalize_path(topic_disk.relative_to(repo).as_posix())

    referenced_by: set[str] = set()
    if store is not None:
        for edge in store.get_edges():
            if edge["edge_type"] in (
                EdgeType.XREFS.value,
                EdgeType.CONREFS.value,
                EdgeType.INCLUDES.value,
            ):
                tgt_fp = GraphStore._extract_file_path_from_key(str(edge["target"]))
                if tgt_fp == rel_fp:
                    src_fp = GraphStore._extract_file_path_from_key(str(edge["source"]))
                    if src_fp and src_fp != rel_fp:
                        referenced_by.add(src_fp)

    all_dita_files, all_map_files = _discover_repo_files(repo)
    for other_fp in [*all_dita_files, *all_map_files]:
        if other_fp == rel_fp:
            continue
        tree, _ = _safe_parse_xml(repo / other_fp)
        if tree is None:
            continue
        for el in tree.getroot().iter():
            if not isinstance(el.tag, str):
                continue
            for attr in ("href", "conref"):
                val = (el.attrib.get(attr) or "").strip()
                if not val or "://" in val:
                    continue
                target_file = val.split("#", 1)[0]
                if target_file and _resolve_target_path(other_fp, target_file) == rel_fp:
                    referenced_by.add(other_fp)

    if referenced_by:
        raise TopicReferencedError(rel_fp, sorted(referenced_by))

    if approved is not True:
        raise ApprovalRequiredError(f"Human approval required (approved=True) to delete '{rel_fp}'.")

    if not topic_disk.exists():
        raise FileNotFoundError(f"Topic not found: '{rel_fp}'")

    topic_disk.unlink()
    prs = (
        create_pr_batches(
            repo_path=repo,
            changed_files=[rel_fp],
            change_id=f"delete-{Path(rel_fp).stem}",
            title=f"Delete unreferenced topic {rel_fp}",
            body=f"Deleted unreferenced topic {rel_fp}.",
            base_branch=base_branch,
        )
        if create_pr
        else []
    )

    return ApplyResult(
        change_id=f"delete-{Path(rel_fp).stem}",
        change_type="delete_topic",
        dry_run=False,
        modified_files=[rel_fp],
        prs=prs,
        counts={"total_files_changed": 1},
    )


def split_topic_stub(source_topic: str, proposed_titles: list[str]) -> V2StubProposal:
    """V2 stub proposing how a monolithic topic would be split into smaller topics."""
    return V2StubProposal(
        operation="split",
        source_topics=[normalize_path(source_topic)],
        target_topics=[t.strip() for t in proposed_titles if t.strip()],
        notes="Topic splitting is planned for DocGraph V2; no files were modified.",
    )


def merge_topics_stub(source_topics: list[str], target_title: str) -> V2StubProposal:
    """V2 stub proposing how overlapping topics would be merged into one canonical topic."""
    return V2StubProposal(
        operation="merge",
        source_topics=[normalize_path(p) for p in source_topics if p.strip()],
        target_topics=[target_title.strip()] if target_title.strip() else [],
        notes="Topic merging is planned for DocGraph V2; no files were modified.",
    )
