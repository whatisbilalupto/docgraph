"""Full and 1-hop incremental repository indexer for DITA workspaces."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import time

from docgraph.graph.models import normalize_path
from docgraph.graph.store import GraphStore
from docgraph.indexer.git_diff import (
    commit_exists,
    get_changed_files_git,
    get_head_commit,
    is_git_repo,
)
from docgraph.indexer.models import IndexResult
from docgraph.parser.dita_parser import safe_parse_dita_file
from docgraph.parser.models import ParsedMap, ParsedTopic, ParseErrorInfo

DITA_EXTENSIONS: frozenset[str] = frozenset({".dita", ".ditamap", ".bookmap"})
IGNORED_DIRS: frozenset[str] = frozenset(
    {".git", ".venv", "venv", "node_modules", "__pycache__", ".docgraph", ".pytest_cache"}
)


def _compute_file_hash(path: Path) -> str:
    """Compute SHA-256 hex digest of a file's raw bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_dita_path(rel_path: str) -> bool:
    """Return True if rel_path has a supported DITA topic or map suffix."""
    return Path(rel_path).suffix.lower() in DITA_EXTENSIONS


class RepoIndexer:
    """Discovers DITA files and builds or incrementally updates the SQLite GraphStore."""

    def __init__(
        self,
        repo_path: Path | str,
        db_path: Path | str | None = None,
    ) -> None:
        self.repo_path = Path(repo_path).resolve()
        if not self.repo_path.exists():
            raise FileNotFoundError(f"Repository path does not exist: {self.repo_path}")
        if not self.repo_path.is_dir():
            raise NotADirectoryError(f"Repository path is not a directory: {self.repo_path}")

        self.db_path = (
            Path(db_path).resolve()
            if db_path is not None
            else (self.repo_path / ".docgraph" / "docgraph.db")
        )

    def discover_files(self) -> list[str]:
        """Walk repo_path and return sorted normalized relative paths for all DITA files."""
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

    def _detect_changes_by_hash(
        self,
        discovered_files: list[str],
        stored_hashes: dict[str, str],
    ) -> tuple[set[str], set[str]]:
        """Compare current file SHA-256 hashes against stored indexed_files hashes."""
        discovered_set = set(discovered_files)
        changed: set[str] = set()
        for rel_path in discovered_files:
            full_path = self.repo_path / rel_path
            try:
                current_hash = _compute_file_hash(full_path)
            except OSError:
                changed.add(rel_path)
                continue
            if stored_hashes.get(rel_path) != current_hash:
                changed.add(rel_path)
        deleted = set(stored_hashes.keys()) - discovered_set
        return (changed, deleted)

    def index(self, *, full: bool = False) -> IndexResult:
        """Index the repository (full on first run or ``full=True``, else incremental)."""
        start_ns = time.perf_counter_ns()
        discovered_files = self.discover_files()
        discovered_set = set(discovered_files)

        with GraphStore(self.db_path) as store:
            last_indexed_at = store.get_state("last_indexed_at")
            last_commit = store.get_state("last_commit") or ""
            stored_hashes = store.get_all_file_hashes()

            is_first_run = last_indexed_at is None
            mode = "full" if (full or is_first_run) else "incremental"

            if mode == "full":
                changed_set = set(discovered_files)
                deleted_set = set(stored_hashes.keys()) - discovered_set
                neighbor_set: set[str] = set()
            else:
                if is_git_repo(self.repo_path) and last_commit and commit_exists(
                    self.repo_path, last_commit
                ):
                    git_changed, git_deleted = get_changed_files_git(
                        self.repo_path, since_commit=last_commit
                    )
                    changed_set = git_changed & discovered_set
                    deleted_set = (
                        {p for p in git_deleted if _is_dita_path(p) or p in stored_hashes}
                        | (set(stored_hashes.keys()) - discovered_set)
                    ) - changed_set
                else:
                    changed_set, deleted_set = self._detect_changes_by_hash(
                        discovered_files, stored_hashes
                    )

                if changed_set:
                    raw_neighbors = store.get_1hop_neighbor_files(sorted(changed_set))
                    neighbor_set = (raw_neighbors & discovered_set) - changed_set
                else:
                    neighbor_set = set()

            for del_path in sorted(deleted_set):
                store.remove_file(del_path)

            to_parse = sorted(changed_set | neighbor_set)
            parsed_topics: list[ParsedTopic] = []
            parsed_maps: list[ParsedMap] = []
            files_parsed: list[str] = []
            skipped_files: list[str] = []
            errors: list[ParseErrorInfo] = []

            for rel_path in to_parse:
                parsed, err = safe_parse_dita_file(
                    self.repo_path / rel_path,
                    root_dir=self.repo_path,
                )
                if err is not None or parsed is None:
                    skipped_files.append(rel_path)
                    errors.append(
                        err
                        if err is not None
                        else ParseErrorInfo(file_path=rel_path, error="Unknown parse error")
                    )
                    continue

                files_parsed.append(rel_path)
                if isinstance(parsed, ParsedTopic):
                    parsed_topics.append(parsed)
                elif isinstance(parsed, ParsedMap):
                    parsed_maps.append(parsed)

            # Upsert topics before maps so maps with empty product/version can resolve INCLUDES targets.
            for topic in parsed_topics:
                store.remove_file(topic.file_path)
                store.upsert_topic(topic)
                store.set_file_hash(topic.file_path, topic.file_hash, doc_kind="topic")

            for dita_map in parsed_maps:
                store.remove_file(dita_map.file_path)
                store.upsert_map(dita_map)
                store.set_file_hash(dita_map.file_path, dita_map.file_hash, doc_kind="map")

            now_iso = datetime.now(timezone.utc).isoformat()
            store.set_state("last_indexed_at", now_iso)
            store.set_state("repo_path", str(self.repo_path))
            head_commit = get_head_commit(self.repo_path) if is_git_repo(self.repo_path) else None
            store.set_state("last_commit", head_commit or "")

            counts = store.get_counts()

        duration_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000, 3)

        return IndexResult(
            mode=mode,
            repo_path=str(self.repo_path),
            db_path=str(self.db_path),
            files_scanned=len(discovered_files),
            files_parsed=sorted(files_parsed),
            changed_files=sorted(changed_set),
            neighbor_files=sorted(neighbor_set),
            deleted_files=sorted(deleted_set),
            skipped_files=sorted(skipped_files),
            errors=errors,
            topics_count=counts["topics"],
            maps_count=counts["maps"],
            edges_count=counts["edges"],
            duration_ms=duration_ms,
        )

    def update_files(
        self,
        file_paths: list[str] | tuple[str, ...] | set[str],
    ) -> IndexResult:
        """Incrementally index only the specified DITA files without walking the repo."""
        start_ns = time.perf_counter_ns()
        normalized_targets: list[str] = []
        seen: set[str] = set()
        for raw_path in file_paths:
            candidate = Path(str(raw_path).strip())
            if not str(candidate):
                continue
            if candidate.is_absolute():
                try:
                    rel = normalize_path(candidate.resolve().relative_to(self.repo_path).as_posix())
                except ValueError:
                    continue
            else:
                rel = normalize_path(str(raw_path))
            if not rel or rel == "." or rel.startswith(".."):
                continue
            if not _is_dita_path(rel):
                continue
            if rel not in seen:
                seen.add(rel)
                normalized_targets.append(rel)

        normalized_targets.sort()
        changed_set: set[str] = set()
        deleted_set: set[str] = set()
        parsed_topics: list[ParsedTopic] = []
        parsed_maps: list[ParsedMap] = []
        files_parsed: list[str] = []
        skipped_files: list[str] = []
        errors: list[ParseErrorInfo] = []

        with GraphStore(self.db_path) as store:
            for rel_path in normalized_targets:
                full_path = self.repo_path / rel_path
                if not full_path.exists() or not full_path.is_file():
                    store.remove_file(rel_path)
                    deleted_set.add(rel_path)
                    continue

                changed_set.add(rel_path)
                parsed, err = safe_parse_dita_file(full_path, root_dir=self.repo_path)
                if err is not None or parsed is None:
                    skipped_files.append(rel_path)
                    errors.append(
                        err
                        if err is not None
                        else ParseErrorInfo(file_path=rel_path, error="Unknown parse error")
                    )
                    continue

                files_parsed.append(rel_path)
                if isinstance(parsed, ParsedTopic):
                    parsed_topics.append(parsed)
                elif isinstance(parsed, ParsedMap):
                    parsed_maps.append(parsed)

            for topic in parsed_topics:
                store.remove_file(topic.file_path)
                store.upsert_topic(topic)
                store.set_file_hash(topic.file_path, topic.file_hash, doc_kind="topic")

            for dita_map in parsed_maps:
                store.remove_file(dita_map.file_path)
                store.upsert_map(dita_map)
                store.set_file_hash(dita_map.file_path, dita_map.file_hash, doc_kind="map")

            now_iso = datetime.now(timezone.utc).isoformat()
            store.set_state("last_indexed_at", now_iso)
            store.set_state("repo_path", str(self.repo_path))
            counts = store.get_counts()

        duration_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000, 3)

        return IndexResult(
            mode="targeted",
            repo_path=str(self.repo_path),
            db_path=str(self.db_path),
            files_scanned=len(normalized_targets),
            files_parsed=sorted(files_parsed),
            changed_files=sorted(changed_set),
            neighbor_files=[],
            deleted_files=sorted(deleted_set),
            skipped_files=sorted(skipped_files),
            errors=errors,
            topics_count=counts["topics"],
            maps_count=counts["maps"],
            edges_count=counts["edges"],
            duration_ms=duration_ms,
        )


def index_repo(
    repo_path: Path | str,
    db_path: Path | str | None = None,
    *,
    full: bool = False,
) -> IndexResult:
    """Index a DITA repository into a SQLite GraphStore and return an IndexResult."""
    return RepoIndexer(repo_path=repo_path, db_path=db_path).index(full=full)
