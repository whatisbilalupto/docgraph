"""SHA-256 pre-edit hash capture and concurrent-modification safety guards."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Iterable

from docgraph.parser.dita_parser import normalize_file_path
from docgraph.validator.models import ConcurrentEditError


def compute_sha256(path: Path | str) -> str:
    """Compute the lowercase SHA-256 hex digest of a file's raw bytes."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _resolve_and_key(
    path: Path | str,
    root_dir: Path | str | None = None,
) -> tuple[Path, str]:
    """Resolve a path on disk and compute its normalized tracking key."""
    raw = Path(path)
    if root_dir is not None:
        root = Path(root_dir).resolve()
        full = raw.resolve() if raw.is_absolute() else (root / raw).resolve()
        key = normalize_file_path(full, root_dir=root)
        return (full, key)
    return (raw, normalize_file_path(raw))


def normalize_expected_hashes(
    expected_hashes: dict[str, str],
    root_dir: Path | str | None = None,
) -> dict[str, str]:
    """Normalize keys of an expected-hashes mapping relative to root_dir if provided."""
    normalized: dict[str, str] = {}
    for raw_path, digest in expected_hashes.items():
        _, key = _resolve_and_key(raw_path, root_dir=root_dir)
        normalized[key] = digest
    return normalized


def capture_file_hashes(
    paths: Iterable[Path | str],
    root_dir: Path | str | None = None,
) -> dict[str, str]:
    """Capture SHA-256 digests for all existing files in paths."""
    hashes: dict[str, str] = {}
    for path in paths:
        full, key = _resolve_and_key(path, root_dir=root_dir)
        if full.is_file():
            hashes[key] = compute_sha256(full)
    return hashes


def verify_file_hashes(
    expected_hashes: dict[str, str],
    root_dir: Path | str | None = None,
) -> None:
    """Verify every file in expected_hashes still exists with the exact SHA-256 digest.

    Raises ConcurrentEditError immediately on the first missing or modified file.
    """
    for raw_path, expected_hash in expected_hashes.items():
        full, key = _resolve_and_key(raw_path, root_dir=root_dir)
        if not full.is_file():
            raise ConcurrentEditError(
                file_path=key,
                expected_hash=expected_hash,
                actual_hash="",
            )
        actual_hash = compute_sha256(full)
        if actual_hash != expected_hash:
            raise ConcurrentEditError(
                file_path=key,
                expected_hash=expected_hash,
                actual_hash=actual_hash,
            )


class EditSafetyGuard:
    """Snapshot and pre-write verification helper to prevent concurrent edit races."""

    def __init__(
        self,
        paths: Iterable[Path | str] | None = None,
        root_dir: Path | str | None = None,
        expected_hashes: dict[str, str] | None = None,
    ) -> None:
        self.root_dir: Path | None = (
            Path(root_dir).resolve() if root_dir is not None else None
        )
        self.hashes: dict[str, str] = {}
        if paths is not None:
            self.snapshot(paths)
        if expected_hashes is not None:
            self.hashes.update(
                normalize_expected_hashes(expected_hashes, root_dir=self.root_dir)
            )

    def snapshot(
        self,
        paths: Iterable[Path | str],
        *,
        overwrite: bool = True,
    ) -> dict[str, str]:
        """Capture and store current SHA-256 hashes for the provided paths."""
        captured = capture_file_hashes(paths, root_dir=self.root_dir)
        if overwrite:
            self.hashes.update(captured)
        else:
            for key, digest in captured.items():
                self.hashes.setdefault(key, digest)
        return dict(self.hashes)

    def verify_or_abort(self, paths: Iterable[Path | str] | None = None) -> None:
        """Verify tracked hashes match disk, raising ConcurrentEditError on mismatch."""
        if paths is None:
            target_hashes = self.hashes
        else:
            target_keys = {
                _resolve_and_key(path, root_dir=self.root_dir)[1] for path in paths
            }
            target_hashes = {
                key: digest
                for key, digest in self.hashes.items()
                if key in target_keys
            }
        verify_file_hashes(target_hashes, root_dir=self.root_dir)

    def refresh(self, paths: Iterable[Path | str]) -> dict[str, str]:
        """Update stored hashes for paths after an intentional controlled write."""
        return self.snapshot(paths, overwrite=True)

    def __enter__(self) -> EditSafetyGuard:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        return None
