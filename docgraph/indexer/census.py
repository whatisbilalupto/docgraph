"""Repository binding & corpus census generating committable docgraph.json (no secrets)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlsplit

DEFAULT_EXCLUDES: tuple[str, ...] = (
    ".git",
    ".docgraph",
    "node_modules",
    ".venv",
    ".venv-docs",
    ".venv-video",
    "__pycache__",
    "dist",
    "build",
    "drafts",
    "test-results",
    "playwright-report",
)

_DRAFT_NAME_RE = re.compile(r"(^_draft|\.draft\.|-draft\.)", re.IGNORECASE)
_OPENAPI_NAME_RE = re.compile(r"^(openapi|swagger)\.(ya?ml|json)$", re.IGNORECASE)
_SECRET_URL_RE = re.compile(r"://[^/@\s]+@")


def _strip_url_credentials(url: str) -> str:
    """Reject URLs containing embedded username/password credentials."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    parsed = urlsplit(raw)
    if parsed.username or parsed.password or _SECRET_URL_RE.search(raw):
        raise ValueError(
            "Refusing to write credentials into docgraph.json. "
            "Pass only credential-free repository or gateway URLs."
        )
    return raw


def _is_excluded(rel_parts: tuple[str, ...], excludes: set[str]) -> bool:
    for part in rel_parts:
        if part in excludes:
            return True
    name = rel_parts[-1] if rel_parts else ""
    return bool(_DRAFT_NAME_RE.search(name))


def _default_repo_id(repo: Path) -> str:
    slug = re.sub(r"[^a-z0-9._-]+", "-", repo.name.lower()).strip("-._")
    return slug or "docgraph-repo"


def run_corpus_census(
    repo_path: Path | str,
    *,
    repo_id: str | None = None,
    excludes: list[str] | None = None,
    linked_code_repos: list[str] | None = None,
    code_graph: dict[str, Any] | None = None,
    backend: str = "sqlite",
    write_config: bool = False,
) -> dict[str, Any]:
    """Scan a repository for documentation & API spec files and build a docgraph.json binding."""
    repo = Path(repo_path).resolve()
    if not repo.exists() or not repo.is_dir():
        raise FileNotFoundError(f"Repository path does not exist: '{repo_path}'")

    eff_excludes = sorted(set(DEFAULT_EXCLUDES) | {e.strip("/") for e in (excludes or []) if e.strip()})
    exclude_set = set(eff_excludes)

    counts = {
        "dita": 0,
        "ditamap": 0,
        "bookmap": 0,
        "markdown": 0,
        "mdx": 0,
        "openapi": 0,
    }
    samples: dict[str, list[str]] = {k: [] for k in counts}
    skipped_drafts = 0

    for root_str, dirnames, filenames in os.walk(repo):
        rel_root = Path(root_str).relative_to(repo)
        # Prune excluded directories in-place for speed.
        dirnames[:] = sorted(d for d in dirnames if d not in exclude_set)
        if rel_root.parts and _is_excluded(rel_root.parts, exclude_set):
            continue

        for fname in sorted(filenames):
            rel_path = (rel_root / fname) if rel_root.parts else Path(fname)
            posix = rel_path.as_posix()
            if _DRAFT_NAME_RE.search(fname):
                skipped_drafts += 1
                continue
            low = fname.lower()
            if _OPENAPI_NAME_RE.match(low):
                bucket = "openapi"
            elif low.endswith(".bookmap"):
                bucket = "bookmap"
            elif low.endswith(".ditamap"):
                bucket = "ditamap"
            elif low.endswith(".dita"):
                bucket = "dita"
            elif low.endswith(".mdx"):
                bucket = "mdx"
            elif low.endswith(".md"):
                bucket = "markdown"
            else:
                continue

            counts[bucket] += 1
            if len(samples[bucket]) < 5:
                samples[bucket].append(posix)

    clean_linked_repos = [_strip_url_credentials(r) for r in (linked_code_repos or []) if str(r).strip()]
    clean_code_graph: dict[str, Any] = {}
    if code_graph:
        for k, v in code_graph.items():
            if k.lower() in {"token", "api_key", "apikey", "password", "secret", "authorization"}:
                raise ValueError(f"Refusing to persist secret field '{k}' in docgraph.json.")
            if k in {"url", "endpoint"} and isinstance(v, str):
                clean_code_graph[k] = _strip_url_credentials(v)
            else:
                clean_code_graph[k] = v

    config: dict[str, Any] = {
        "schemaVersion": "1",
        "repoId": (repo_id or _default_repo_id(repo)).strip(),
        "backend": "remote" if str(backend).lower() == "remote" else "sqlite",
        "excludes": eff_excludes,
        "linkedCodeRepos": clean_linked_repos,
        "corpusCounts": counts,
        "totalFiles": sum(counts.values()),
        "skippedDrafts": skipped_drafts,
    }
    if clean_code_graph:
        config["codeGraph"] = clean_code_graph

    config_path = repo / "docgraph.json"
    written = False
    if write_config:
        config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        written = True

    return {
        "config": config,
        "samples": samples,
        "config_path": str(config_path),
        "written": written,
    }


def load_docgraph_json(repo_path: Path | str) -> dict[str, Any]:
    """Load `docgraph.json` from a repository root if present, otherwise return `{}`."""
    cfg_path = Path(repo_path).resolve() / "docgraph.json"
    if not cfg_path.is_file():
        return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}
