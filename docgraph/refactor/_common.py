"""Shared XML, YAML plan-loading, and PR helper utilities for DocGraph V2 refactoring."""

from __future__ import annotations

from pathlib import Path
import posixpath
import re
from typing import Any

from lxml import etree
import yaml

from docgraph.editor.deprecation import (
    _POST_PROLOG_TAGS,
    _PRE_METADATA_PROLOG_TAGS,
    _element_ns,
    _find_child,
    _insert_indented,
    _localname,
    _make_tag,
    _serialize_xml,
    _upsert_othermeta,
)
from docgraph.editor.git_pr import create_pr_batches, plan_pr_batches
from docgraph.editor.models import PRBatch
from docgraph.graph.models import normalize_path

_BODY_TAGS: tuple[str, ...] = ("body", "conbody", "taskbody", "refbody", "troublebody")


def looks_like_file_path(text: str) -> bool:
    """Heuristically distinguish a file path string from inline YAML content."""
    if "\n" in text or "\r" in text:
        return False
    stripped = text.strip()
    if not stripped:
        return False
    if stripped.startswith(("{", "[")):
        return False
    if re.match(r"^[A-Za-z]:[/\\]", stripped):
        return True
    if stripped.startswith(("./", "../", ".\\", "..\\", "/", "\\")):
        return True
    if stripped.lower().endswith((".yaml", ".yml")):
        return True
    if ":" not in stripped:
        return True
    return False


def load_plan_mapping(
    plan_path_or_dict: dict[str, Any] | Path | str,
    *,
    error_cls: type[ValueError],
    kind_label: str,
) -> dict[str, Any]:
    """Load a split/merge plan dictionary from a dict, YAML file path, or YAML string."""
    if isinstance(plan_path_or_dict, dict):
        return dict(plan_path_or_dict)

    if isinstance(plan_path_or_dict, Path):
        if not plan_path_or_dict.is_file():
            raise FileNotFoundError(f"{kind_label} file not found: '{plan_path_or_dict}'")
        raw_text = plan_path_or_dict.read_text(encoding="utf-8")
    elif isinstance(plan_path_or_dict, str):
        stripped = plan_path_or_dict.strip()
        if not stripped:
            raise error_cls(f"{kind_label} content is empty.")
        candidate = Path(stripped)
        if "\n" not in stripped and "\r" not in stripped and candidate.is_file():
            raw_text = candidate.read_text(encoding="utf-8")
        elif looks_like_file_path(stripped):
            raise FileNotFoundError(f"{kind_label} file not found: '{stripped}'")
        else:
            raw_text = plan_path_or_dict
    else:
        raise error_cls(f"Unsupported {kind_label} input type: {type(plan_path_or_dict).__name__}")

    try:
        loaded = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise error_cls(f"Invalid YAML syntax in {kind_label}: {exc}") from exc

    if not isinstance(loaded, dict):
        raise error_cls(f"{kind_label} must be a YAML/dict mapping at the top level.")
    return loaded


def resolve_repo_rel_path(repo: Path, raw_path: Path | str) -> str:
    """Resolve a path inside repo to a normalized POSIX relative path."""
    p = Path(raw_path)
    if p.is_absolute():
        resolved = p.resolve()
        try:
            return normalize_path(resolved.relative_to(repo).as_posix())
        except ValueError as exc:
            raise ValueError(f"Path '{raw_path}' is outside repository '{repo}'.") from exc
    return normalize_path(str(raw_path))


def ensure_prolog_metadata(root: etree._Element) -> tuple[etree._Element, etree._Element]:
    """Ensure <prolog>/<metadata> exist inside a DITA topic root and return (prolog, metadata)."""
    ns = _element_ns(root)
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

    return prolog_el, metadata_el


def mark_topic_deprecated(
    root: etree._Element,
    *,
    redirect_to: str | None = None,
) -> None:
    """Set status='deprecated' and optional <othermeta name='redirect-to'> preserving root @id."""
    ns = _element_ns(root)
    root.set("status", "deprecated")
    _, metadata_el = ensure_prolog_metadata(root)
    _upsert_othermeta(metadata_el, "status", "deprecated", ns)
    if redirect_to is not None and redirect_to.strip():
        _upsert_othermeta(metadata_el, "redirect-to", redirect_to.strip(), ns)


def sanitize_xml_id(raw: str, fallback: str = "topic") -> str:
    """Convert arbitrary text into a valid DITA XML NCName identifier."""
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", raw.strip().lower()).strip("_-")
    if not slug:
        slug = fallback
    if not (slug[0].isalpha() or slug[0] == "_"):
        slug = f"t_{slug}"
    return slug


def slugify_filename(raw: str, fallback: str = "topic") -> str:
    """Convert a topic title into a clean kebab-case DITA filename stem."""
    slug = re.sub(r"[^a-z0-9]+", "-", raw.strip().lower()).strip("-")
    return slug or fallback


def find_body_element(root: etree._Element) -> etree._Element | None:
    """Locate the primary body element (body/conbody/taskbody/refbody/troublebody)."""
    for btag in _BODY_TAGS:
        el = _find_child(root, btag)
        if el is not None:
            return el
    return None


def resolve_report_paths(
    repo: Path,
    default_filename: str,
    report_path: Path | str | None,
) -> tuple[Path, str | None]:
    """Return (absolute_report_path, repo_relative_path_or_none)."""
    if report_path is None:
        return (repo / default_filename, default_filename)
    rp = Path(report_path)
    abs_path = rp.resolve() if rp.is_absolute() else (repo / rp).resolve()
    try:
        rel = normalize_path(abs_path.relative_to(repo).as_posix())
    except ValueError:
        rel = None
    return (abs_path, rel)


def finalize_prs(
    repo: Path,
    *,
    changed_files: list[str],
    change_id: str,
    title: str,
    body: str,
    dry_run: bool,
    create_pr: bool,
    max_pr_files: int,
    base_branch: str | None,
) -> list[PRBatch]:
    """Plan (on dry_run) or create git PR batches (<= max_pr_files per PR)."""
    if not create_pr or not changed_files:
        return []
    if dry_run:
        return plan_pr_batches(
            repo_path=repo,
            changed_files=changed_files,
            change_id=change_id,
            title=title,
            body=body,
            max_files=max_pr_files,
            base_branch=base_branch,
        )
    return create_pr_batches(
        repo_path=repo,
        changed_files=changed_files,
        change_id=change_id,
        title=title,
        body=body,
        max_files=max_pr_files,
        base_branch=base_branch,
    )


def serialize_with_doctype(tree: etree._ElementTree, default_doctype: str | None = None) -> bytes:
    """Serialize an XML tree, applying default_doctype when the tree has none."""
    has_doctype = tree.docinfo is not None and bool((tree.docinfo.doctype or "").strip())
    if has_doctype or not default_doctype:
        return _serialize_xml(tree)
    raw = etree.tostring(
        tree,
        xml_declaration=True,
        encoding="UTF-8",
        doctype=default_doctype,
    )
    if raw.startswith(b"<?xml version='1.0' encoding='UTF-8'?>"):
        raw = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            + raw[len(b"<?xml version='1.0' encoding='UTF-8'?>") :]
        )
    if not raw.endswith(b"\n"):
        raw += b"\n"
    return raw


def relative_href(source_file: str, target_file: str) -> str:
    """Compute a normalized POSIX relative href from source_file's directory to target_file."""
    src_dir = posixpath.dirname(normalize_path(source_file)) or "."
    return posixpath.relpath(normalize_path(target_file), start=src_dir)
