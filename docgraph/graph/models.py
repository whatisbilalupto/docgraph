"""Graph data models, edge types, and canonical node-key helpers."""

from __future__ import annotations

import posixpath
from enum import Enum
from pathlib import Path


class EdgeType(str, Enum):
    """Supported relationship types between nodes in the DocGraph store."""

    INCLUDES = "INCLUDES"
    XREFS = "XREFS"
    CONREFS = "CONREFS"
    KEYREFS = "KEYREFS"
    REPLACED_BY = "REPLACED_BY"


def normalize_path(path: str | Path) -> str:
    """Normalize a path string to POSIX forward-slash format."""
    raw = str(path).strip().replace("\\", "/")
    if not raw:
        return ""
    return posixpath.normpath(raw)


def make_node_key(
    file_path: str | Path,
    product: str = "",
    version: str = "",
) -> str:
    """Build the canonical node key combining (file_path, product, version).

    DocGraph node identity is always scoped by file_path + product + version,
    never file_path alone, so shared topics across product versions remain distinct.
    """
    norm_file = normalize_path(file_path)
    norm_product = product.strip()
    norm_version = version.strip()
    return f"{norm_file}|{norm_product}|{norm_version}"


def make_federated_node_key(
    repo: str = "default",
    file_path: str | Path = "",
    product: str = "",
    version: str = "",
) -> str:
    """Build a V2 federated node key combining (repo, file_path, product, version)."""
    norm_repo = repo.strip() or "default"
    return f"{norm_repo}:{make_node_key(file_path, product=product, version=version)}"


def parse_federated_node_key(key: str) -> tuple[str, str, str, str]:
    """Parse a federated (or V1) node key into (repo, file_path, product, version)."""
    raw = str(key or "").strip()
    if not raw:
        return ("default", "", "", "")

    repo = "default"
    rest = raw
    if ":" in raw:
        prefix, remainder = raw.split(":", 1)
        if prefix and "/" not in prefix and "\\" not in prefix:
            # Avoid misinterpreting Windows drive letters (e.g. "C:/..." or "C:\\...") as a repo name.
            if len(prefix) > 1 or not remainder.startswith(("/", "\\")):
                repo = prefix.strip() or "default"
                rest = remainder

    parts = rest.split("|")
    raw_file = parts[0] if len(parts) > 0 else ""
    norm_file = normalize_path(raw_file) if raw_file else ""
    product = parts[1].strip() if len(parts) > 1 else ""
    version = parts[2].strip() if len(parts) > 2 else ""
    return (repo, norm_file, product, version)
