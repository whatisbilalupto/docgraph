"""Structural, cross-reference, keyref, conref, and safety validator for DITA repos."""

from __future__ import annotations

import os
from pathlib import Path
import posixpath
import re

from docgraph.graph.models import normalize_path
from docgraph.graph.store import GraphStore, _resolve_target_path
from docgraph.parser.dita_parser import safe_parse_dita_file
from docgraph.parser.models import ParsedMap, ParsedTopic
from docgraph.validator.models import (
    IssueCode,
    ValidationIssue,
    ValidationReport,
    ValidationSeverity,
)
from docgraph.validator.safety import (
    compute_sha256,
    normalize_expected_hashes,
    verify_file_hashes,
)

DITA_EXTENSIONS: frozenset[str] = frozenset({".dita", ".ditamap", ".bookmap"})
IGNORED_DIRS: frozenset[str] = frozenset(
    {".git", ".venv", "venv", "node_modules", "__pycache__", ".docgraph", ".pytest_cache"}
)
_LINE_RE = re.compile(r",\s*line\s+(\d+)")


def _is_external_href(href: str, scope: str | None) -> bool:
    """Return True if href points outside the local DITA repo (external scope or URI scheme)."""
    if (scope or "").strip().lower() == "external":
        return True
    lower = href.strip().lower()
    if "://" in lower:
        return True
    return lower.startswith(("mailto:", "tel:", "javascript:", "urn:"))


def _is_active_map(dita_map: ParsedMap) -> bool:
    """Return True for active (non-archive, non-archived) DITA maps."""
    if posixpath.basename(dita_map.file_path).lower().startswith("archive-"):
        return False
    return (dita_map.status or "").strip().lower() != "archived"


def _extract_error_line(error_msg: str) -> int:
    """Extract a line number from an lxml error message when available."""
    match = _LINE_RE.search(error_msg)
    return int(match.group(1)) if match else 0


def _topic_has_target_id(topic: ParsedTopic, target_id: str) -> bool:
    """Check whether target_id ('topic_id' or 'topic_id/elem_id') exists in topic."""
    if "/" in target_id:
        req_topic_id, req_elem_id = target_id.split("/", 1)
        if req_topic_id and req_topic_id != ".":
            if topic.id != req_topic_id and req_topic_id not in topic.element_ids:
                return False
        if req_elem_id:
            return req_elem_id in topic.element_ids
        return True
    return target_id == topic.id or target_id in topic.element_ids


def _is_within_repo(repo: Path, rel_target: str) -> bool:
    """Return True if rel_target exists as a file inside repo."""
    if not rel_target or rel_target.startswith(".."):
        return False
    candidate = (repo / rel_target).resolve()
    try:
        candidate.relative_to(repo)
    except ValueError:
        return False
    return candidate.is_file()


class DitaValidator:
    """Validates DITA XML well-formedness, xrefs, active map status, keyrefs, conrefs, and hashes."""

    def __init__(
        self,
        repo_path: Path | str,
        store: GraphStore | None = None,
    ) -> None:
        self.repo_path = Path(repo_path).resolve()
        if not self.repo_path.exists():
            raise FileNotFoundError(f"Repository path does not exist: {self.repo_path}")
        if not self.repo_path.is_dir():
            raise NotADirectoryError(f"Repository path is not a directory: {self.repo_path}")
        self.store = store

    def discover_files(self) -> list[str]:
        """Discover all DITA topic and map files in repo_path as sorted POSIX relative paths."""
        discovered: list[str] = []
        for dirpath, dirnames, filenames in os.walk(self.repo_path):
            dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS)
            for fname in sorted(filenames):
                if Path(fname).suffix.lower() not in DITA_EXTENSIONS:
                    continue
                full_path = Path(dirpath) / fname
                rel = normalize_path(full_path.relative_to(self.repo_path).as_posix())
                discovered.append(rel)
        return sorted(set(discovered))

    def validate(
        self,
        *,
        expected_hashes: dict[str, str] | None = None,
        abort_on_hash_mismatch: bool = False,
    ) -> ValidationReport:
        """Run all DITA structural, reference, and optional hash checks on the repository."""
        issues: list[ValidationIssue] = []

        if expected_hashes is not None:
            self._check_hashes(
                expected_hashes=expected_hashes,
                issues=issues,
                abort_on_hash_mismatch=abort_on_hash_mismatch,
            )

        discovered_files = self.discover_files()
        parsed_topics: dict[str, ParsedTopic] = {}
        parsed_maps: dict[str, ParsedMap] = {}
        malformed_files: set[str] = set()

        for rel_path in discovered_files:
            parsed, err = safe_parse_dita_file(
                self.repo_path / rel_path,
                root_dir=self.repo_path,
            )
            if err is not None or parsed is None:
                malformed_files.add(rel_path)
                err_msg = err.error if err is not None else f"Malformed XML in '{rel_path}'"
                issues.append(
                    ValidationIssue(
                        code=IssueCode.INVALID_XML.value,
                        severity=ValidationSeverity.ERROR,
                        file_path=rel_path,
                        line=_extract_error_line(err_msg),
                        message=err_msg,
                        target=rel_path,
                    )
                )
                continue

            if isinstance(parsed, ParsedTopic):
                parsed_topics[parsed.file_path] = parsed
            elif isinstance(parsed, ParsedMap):
                parsed_maps[parsed.file_path] = parsed

        active_maps = [m for m in parsed_maps.values() if _is_active_map(m)]

        self._check_xrefs(parsed_topics, parsed_maps, malformed_files, issues)
        self._check_deprecated_in_active_maps(active_maps, parsed_topics, parsed_maps, issues)
        self._check_keyrefs(active_maps, parsed_topics, issues)
        self._check_conrefs(parsed_topics, malformed_files, issues)

        summary: dict[str, int] = {code.value: 0 for code in IssueCode}
        for issue in issues:
            summary[issue.code] = summary.get(issue.code, 0) + 1
        summary["errors"] = sum(
            1 for issue in issues if issue.severity == ValidationSeverity.ERROR
        )
        summary["warnings"] = sum(
            1 for issue in issues if issue.severity == ValidationSeverity.WARNING
        )
        summary["total"] = len(issues)

        return ValidationReport(
            valid=summary["errors"] == 0,
            repo_path=str(self.repo_path),
            files_checked=len(discovered_files),
            issues=issues,
            summary=summary,
        )

    def _check_hashes(
        self,
        *,
        expected_hashes: dict[str, str],
        issues: list[ValidationIssue],
        abort_on_hash_mismatch: bool,
    ) -> None:
        """Verify expected file hashes against disk, aborting or recording issues."""
        normalized = normalize_expected_hashes(expected_hashes, root_dir=self.repo_path)
        if abort_on_hash_mismatch:
            verify_file_hashes(normalized, root_dir=self.repo_path)
            return

        for rel_path, expected_hash in sorted(normalized.items()):
            full_path = Path(rel_path)
            if not full_path.is_absolute():
                full_path = self.repo_path / rel_path
            if not full_path.is_file():
                issues.append(
                    ValidationIssue(
                        code=IssueCode.CONCURRENT_MODIFICATION.value,
                        severity=ValidationSeverity.ERROR,
                        file_path=rel_path,
                        line=0,
                        message=(
                            f"Tracked file '{rel_path}' is missing on disk "
                            f"(expected sha256 {expected_hash[:12]}...)."
                        ),
                        target=rel_path,
                        details={"expected_hash": expected_hash, "actual_hash": ""},
                    )
                )
                continue

            actual_hash = compute_sha256(full_path)
            if actual_hash != expected_hash:
                issues.append(
                    ValidationIssue(
                        code=IssueCode.CONCURRENT_MODIFICATION.value,
                        severity=ValidationSeverity.ERROR,
                        file_path=rel_path,
                        line=0,
                        message=(
                            f"Concurrent modification in '{rel_path}': "
                            f"expected sha256 {expected_hash[:12]}..., got {actual_hash[:12]}...."
                        ),
                        target=rel_path,
                        details={"expected_hash": expected_hash, "actual_hash": actual_hash},
                    )
                )

    def _check_xrefs(
        self,
        parsed_topics: dict[str, ParsedTopic],
        parsed_maps: dict[str, ParsedMap],
        malformed_files: set[str],
        issues: list[ValidationIssue],
    ) -> None:
        """Validate every local <xref> target file and optional topic/element ID."""
        for topic in parsed_topics.values():
            for xref in topic.xrefs:
                if _is_external_href(xref.href, xref.scope):
                    continue
                if not xref.href:
                    if xref.keyref:
                        continue
                    issues.append(
                        ValidationIssue(
                            code=IssueCode.BROKEN_XREF.value,
                            severity=ValidationSeverity.ERROR,
                            file_path=topic.file_path,
                            line=xref.line,
                            message="<xref> has an empty @href and no @keyref.",
                            target="",
                        )
                    )
                    continue

                resolved_target = (
                    _resolve_target_path(topic.file_path, xref.target_file)
                    if xref.target_file
                    else topic.file_path
                )
                if not _is_within_repo(self.repo_path, resolved_target):
                    issues.append(
                        ValidationIssue(
                            code=IssueCode.BROKEN_XREF.value,
                            severity=ValidationSeverity.ERROR,
                            file_path=topic.file_path,
                            line=xref.line,
                            message=(
                                f"Broken xref '{xref.href}': target file "
                                f"'{resolved_target}' does not exist."
                            ),
                            target=xref.href,
                            details={"resolved_target": resolved_target},
                        )
                    )
                    continue

                if not xref.target_id or resolved_target in malformed_files:
                    continue

                target_topic = parsed_topics.get(resolved_target)
                if target_topic is not None:
                    if not _topic_has_target_id(target_topic, xref.target_id):
                        issues.append(
                            ValidationIssue(
                                code=IssueCode.BROKEN_XREF.value,
                                severity=ValidationSeverity.ERROR,
                                file_path=topic.file_path,
                                line=xref.line,
                                message=(
                                    f"Broken xref '{xref.href}': target ID "
                                    f"'{xref.target_id}' not found in '{resolved_target}'."
                                ),
                                target=xref.href,
                                details={
                                    "resolved_target": resolved_target,
                                    "target_id": xref.target_id,
                                },
                            )
                        )
                    continue

                target_map = parsed_maps.get(resolved_target)
                if target_map is not None:
                    if "/" in xref.target_id or xref.target_id != target_map.id:
                        issues.append(
                            ValidationIssue(
                                code=IssueCode.BROKEN_XREF.value,
                                severity=ValidationSeverity.ERROR,
                                file_path=topic.file_path,
                                line=xref.line,
                                message=(
                                    f"Broken xref '{xref.href}': target ID "
                                    f"'{xref.target_id}' not found in map '{resolved_target}'."
                                ),
                                target=xref.href,
                            )
                        )
                else:
                    issues.append(
                        ValidationIssue(
                            code=IssueCode.BROKEN_XREF.value,
                            severity=ValidationSeverity.ERROR,
                            file_path=topic.file_path,
                            line=xref.line,
                            message=(
                                f"Broken xref '{xref.href}': target ID "
                                f"'{xref.target_id}' cannot be resolved in '{resolved_target}'."
                            ),
                            target=xref.href,
                        )
                    )

    def _check_deprecated_in_active_maps(
        self,
        active_maps: list[ParsedMap],
        parsed_topics: dict[str, ParsedTopic],
        parsed_maps: dict[str, ParsedMap],
        issues: list[ValidationIssue],
    ) -> None:
        """Ensure active maps do not include <topicref> targets marked status='deprecated'."""
        for dita_map in active_maps:
            for ref in dita_map.topicrefs:
                if not ref.href or _is_external_href(ref.href, ref.scope):
                    continue
                href_file = ref.href.split("#", 1)[0]
                if not href_file:
                    continue
                resolved_target = _resolve_target_path(dita_map.file_path, href_file)
                target_obj = parsed_topics.get(resolved_target) or parsed_maps.get(
                    resolved_target
                )
                if (
                    target_obj is not None
                    and (target_obj.status or "").strip().lower() == "deprecated"
                ):
                    issues.append(
                        ValidationIssue(
                            code=IssueCode.DEPRECATED_IN_ACTIVE_MAP.value,
                            severity=ValidationSeverity.ERROR,
                            file_path=dita_map.file_path,
                            line=ref.line,
                            message=(
                                f"Active map '{dita_map.file_path}' references deprecated "
                                f"target '{resolved_target}'."
                            ),
                            target=resolved_target,
                        )
                    )

    def _check_keyrefs(
        self,
        active_maps: list[ParsedMap],
        parsed_topics: dict[str, ParsedTopic],
        issues: list[ValidationIssue],
    ) -> None:
        """Ensure every @keyref resolves to a defined key in active maps or GraphStore."""
        defined_keys: set[str] = set()
        for dita_map in active_maps:
            for kd in dita_map.keydefs:
                for token in kd.keys.split():
                    if token:
                        defined_keys.add(token)
            for ref in dita_map.topicrefs:
                if ref.keys:
                    for token in ref.keys.split():
                        if token:
                            defined_keys.add(token)

        if self.store is not None:
            for row in self.store.get_keys():
                for token in str(row.get("key_name") or "").split():
                    if token:
                        defined_keys.add(token)

        for topic in parsed_topics.values():
            for keyref in topic.keyrefs:
                raw_keyref = keyref.keyref.strip()
                base_key = raw_keyref.split("/", 1)[0].strip()
                if not base_key or base_key not in defined_keys:
                    issues.append(
                        ValidationIssue(
                            code=IssueCode.UNDEFINED_KEYREF.value,
                            severity=ValidationSeverity.ERROR,
                            file_path=topic.file_path,
                            line=keyref.line,
                            message=(
                                f"Undefined keyref '{raw_keyref}' in <{keyref.element_tag}> "
                                f"(key '{base_key}' has no <keydef> in active maps)."
                            ),
                            target=raw_keyref,
                            details={"key_name": base_key},
                        )
                    )

        for dita_map in active_maps:
            for ref in dita_map.topicrefs:
                if not ref.keyref:
                    continue
                raw_keyref = ref.keyref.strip()
                base_key = raw_keyref.split("/", 1)[0].strip()
                if not base_key or base_key not in defined_keys:
                    issues.append(
                        ValidationIssue(
                            code=IssueCode.UNDEFINED_KEYREF.value,
                            severity=ValidationSeverity.ERROR,
                            file_path=dita_map.file_path,
                            line=ref.line,
                            message=(
                                f"Undefined keyref '{raw_keyref}' in <topicref> "
                                f"(key '{base_key}' has no <keydef> in active maps)."
                            ),
                            target=raw_keyref,
                            details={"key_name": base_key},
                        )
                    )

    def _check_conrefs(
        self,
        parsed_topics: dict[str, ParsedTopic],
        malformed_files: set[str],
        issues: list[ValidationIssue],
    ) -> None:
        """Verify every @conref resolves to an existing topic and element ID."""
        for topic in parsed_topics.values():
            for conref in topic.conrefs:
                resolved_target = (
                    _resolve_target_path(topic.file_path, conref.target_file)
                    if conref.target_file
                    else topic.file_path
                )
                if not _is_within_repo(self.repo_path, resolved_target):
                    issues.append(
                        ValidationIssue(
                            code=IssueCode.MISSING_CONREF_ID.value,
                            severity=ValidationSeverity.ERROR,
                            file_path=topic.file_path,
                            line=conref.line,
                            message=(
                                f"Conref '{conref.conref}' in <{conref.element_tag}> "
                                f"targets missing file '{resolved_target}'."
                            ),
                            target=conref.conref,
                            details={"resolved_target": resolved_target},
                        )
                    )
                    continue

                if resolved_target in malformed_files:
                    continue

                target_topic = parsed_topics.get(resolved_target)
                if target_topic is None:
                    issues.append(
                        ValidationIssue(
                            code=IssueCode.MISSING_CONREF_ID.value,
                            severity=ValidationSeverity.ERROR,
                            file_path=topic.file_path,
                            line=conref.line,
                            message=(
                                f"Conref '{conref.conref}' in <{conref.element_tag}> "
                                f"does not target a parsed DITA topic ('{resolved_target}')."
                            ),
                            target=conref.conref,
                        )
                    )
                    continue

                if conref.target_topic_id is None:
                    issues.append(
                        ValidationIssue(
                            code=IssueCode.MISSING_CONREF_ID.value,
                            severity=ValidationSeverity.ERROR,
                            file_path=topic.file_path,
                            line=conref.line,
                            message=(
                                f"Conref '{conref.conref}' in <{conref.element_tag}> "
                                "is missing a '#topic_id/element_id' target."
                            ),
                            target=conref.conref,
                        )
                    )
                    continue

                if conref.target_topic_id != "." and conref.target_topic_id != target_topic.id:
                    issues.append(
                        ValidationIssue(
                            code=IssueCode.MISSING_CONREF_ID.value,
                            severity=ValidationSeverity.ERROR,
                            file_path=topic.file_path,
                            line=conref.line,
                            message=(
                                f"Conref '{conref.conref}' specifies topic ID "
                                f"'{conref.target_topic_id}', but '{resolved_target}' "
                                f"has root ID '{target_topic.id}'."
                            ),
                            target=conref.conref,
                        )
                    )
                    continue

                if (
                    not conref.conref_target_id
                    or conref.conref_target_id not in target_topic.element_ids
                ):
                    issues.append(
                        ValidationIssue(
                            code=IssueCode.MISSING_CONREF_ID.value,
                            severity=ValidationSeverity.ERROR,
                            file_path=topic.file_path,
                            line=conref.line,
                            message=(
                                f"Conref '{conref.conref}' element ID "
                                f"'{conref.conref_target_id or ''}' not found in "
                                f"'{resolved_target}'."
                            ),
                            target=conref.conref,
                            details={"conref_target_id": conref.conref_target_id or ""},
                        )
                    )


def validate_repo(
    repo_path: Path | str,
    store: GraphStore | None = None,
    *,
    expected_hashes: dict[str, str] | None = None,
    abort_on_hash_mismatch: bool = False,
) -> ValidationReport:
    """Validate a DITA repository and return a structured ValidationReport."""
    return DitaValidator(repo_path=repo_path, store=store).validate(
        expected_hashes=expected_hashes,
        abort_on_hash_mismatch=abort_on_hash_mismatch,
    )
