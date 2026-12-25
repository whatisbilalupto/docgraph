"""Cross-graph code-to-doc edge lookup (SpannerCG-compatible local JSON or HTTP)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from docgraph.indexer.census import load_docgraph_json


def _match_symbol_key(symbol: str, key: str) -> bool:
    s = symbol.strip().lower()
    k = key.strip().lower()
    if not s or not k:
        return False
    return s == k or s.endswith(f".{k}") or k.endswith(f".{s}") or k.endswith(f"/{s}") or s.endswith(f"/{k}")


def resolve_docs_for_symbols(
    symbols: list[str],
    repo_path: Path | str,
    *,
    code_graph_config: dict[str, Any] | None = None,
    auth_env: str = "DOCGRAPH_CODE_GRAPH_TOKEN",
    timeout: float = 5.0,
) -> list[dict[str, str]]:
    """Trace modified code symbols/filenames to doc paths via docgraph.json `codeGraph`.

    Supports:
    - Local JSON index: ``{"path": "code-graph.json"}`` (object mapping symbol/file -> [doc_paths])
    - Inline mapping: ``{"edges": {"symbol": ["topic.dita"]}}``
    - Remote HTTP endpoint (SpannerCG-compatible): ``{"url": "https://..."}``
      calling ``POST <url>/v1/symbols/docs`` with ``{"symbols": [...]}``.
    """
    clean_symbols = [str(s).strip() for s in symbols if str(s).strip()]
    if not clean_symbols:
        return []

    repo = Path(repo_path).resolve()
    cfg = code_graph_config
    if cfg is None:
        binding = load_docgraph_json(repo)
        cfg = binding.get("codeGraph") if isinstance(binding.get("codeGraph"), dict) else {}
    if not isinstance(cfg, dict) or not cfg:
        return []

    edges_map: dict[str, list[str]] = {}

    # 1. Inline edges mapping in docgraph.json
    inline = cfg.get("edges")
    if isinstance(inline, dict):
        for sym, docs in inline.items():
            if isinstance(docs, list):
                edges_map[str(sym)] = [str(d) for d in docs if str(d).strip()]

    # 2. Local JSON symbol-to-doc index file (confined strictly under repo root)
    index_rel = str(cfg.get("path") or "").strip()
    if index_rel:
        candidate = (repo / index_rel).resolve()
        try:
            candidate.relative_to(repo)
        except ValueError as exc:
            raise ValueError(f"Code graph path '{index_rel}' escapes repository root.") from exc
        if candidate.is_file():
            try:
                raw = json.loads(candidate.read_text(encoding="utf-8"))
                raw_edges = raw.get("edges", raw) if isinstance(raw, dict) else {}
                if isinstance(raw_edges, dict):
                    for sym, docs in raw_edges.items():
                        if isinstance(docs, list):
                            edges_map.setdefault(str(sym), []).extend(
                                str(d) for d in docs if str(d).strip()
                            )
            except (OSError, json.JSONDecodeError):
                pass

    results: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for sym in clean_symbols:
        for edge_key, docs in edges_map.items():
            if _match_symbol_key(sym, edge_key):
                for doc_fp in docs:
                    norm_fp = doc_fp.replace("\\", "/")
                    pair = (sym, norm_fp)
                    if pair not in seen:
                        seen.add(pair)
                        results.append(
                            {
                                "symbol": sym,
                                "edge_key": edge_key,
                                "doc_path": norm_fp,
                                "source": "local_code_graph",
                            }
                        )

    # 3. Remote SpannerCG-compatible HTTP endpoint (optional)
    remote_url = str(cfg.get("url") or cfg.get("endpoint") or "").strip().rstrip("/")
    if remote_url:
        parsed = urlsplit(remote_url)
        if parsed.scheme.lower() in {"http", "https"} and not parsed.username and not parsed.password:
            headers = {"Content-Type": "application/json"}
            token = os.environ.get(auth_env, "").strip()
            if token:
                headers["Authorization"] = f"Bearer {token}"
            try:
                with httpx.Client(timeout=timeout) as client:
                    resp = client.post(
                        f"{remote_url}/v1/symbols/docs",
                        json={"symbols": clean_symbols},
                        headers=headers,
                    )
                    if resp.status_code < 400:
                        payload = resp.json()
                        for item in payload.get("edges", []) if isinstance(payload, dict) else []:
                            sym = str(item.get("symbol") or "").strip()
                            doc_fp = str(item.get("doc_path") or "").strip().replace("\\", "/")
                            if sym and doc_fp and (sym, doc_fp) not in seen:
                                seen.add((sym, doc_fp))
                                results.append(
                                    {
                                        "symbol": sym,
                                        "edge_key": sym,
                                        "doc_path": doc_fp,
                                        "source": "remote_code_graph",
                                    }
                                )
            except (httpx.HTTPError, ValueError, OSError):
                # Graceful degradation if external code graph is unreachable offline.
                pass

    return results
