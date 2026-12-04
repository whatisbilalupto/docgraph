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
