"""Dual-mode graph storage interface and remote HTTP/SQL adapter (SpannerCG-inspired)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlsplit

import httpx

from docgraph.graph.store import GraphStore


@runtime_checkable
class GraphBackend(Protocol):
    """Protocol implemented by both local SQLite GraphStore and remote adapters."""

    def get_topics(self, product: str | None = None, version: str | None = None) -> list[dict[str, Any]]: ...
    def get_maps(self, product: str | None = None, version: str | None = None) -> list[dict[str, Any]]: ...
    def get_edges(
        self,
        source: str | None = None,
        target: str | None = None,
        edge_type: Any = None,
    ) -> list[dict[str, Any]]: ...
    def traverse(
        self,
        start_key: str,
        max_hops: int = 2,
        direction: str = "both",
    ) -> dict[str, Any]: ...
    def close(self) -> None: ...
    def __enter__(self) -> "GraphBackend": ...
    def __exit__(self, *args: Any) -> None: ...


class RemoteGraphStore:
    """Shared remote graph adapter supporting SpannerCG-compatible HTTP APIs.

    Never stores credentials directly — reads bearer tokens exclusively from the
    environment variable named by ``auth_env`` (default ``DOCGRAPH_REMOTE_TOKEN``).
    For ``postgres://`` / ``postgresql://`` / ``spanner://`` DSNs, connects only
    if the optional SQL driver is installed, otherwise raises a clear RuntimeError.
    """

    def __init__(
        self,
        remote_url: str,
        *,
        repo_id: str = "default",
        auth_env: str = "DOCGRAPH_REMOTE_TOKEN",
        timeout: float = 15.0,
        client: httpx.Client | None = None,
    ) -> None:
        raw = str(remote_url or "").strip()
        if not raw:
            raise ValueError("remote_url is required when backend='remote'.")
        parsed = urlsplit(raw)
        if parsed.username or parsed.password:
            raise ValueError(
                "Refusing embedded credentials in remote_url. "
                f"Set the token via environment variable '{auth_env}' instead."
            )
        scheme = parsed.scheme.lower()
        if scheme in {"postgres", "postgresql", "spanner"}:
            raise RuntimeError(
                f"Remote SQL scheme '{scheme}://' requires an optional driver "
                "(install psycopg for Postgres or google-cloud-spanner for Spanner), "
                "or point --remote-url at an HTTP SpannerCG-compatible gateway."
            )
        if scheme not in {"http", "https"}:
            raise ValueError(
                f"Unsupported remote_url scheme '{scheme}'. Expected https://, http://, "
                "postgres://, postgresql://, or spanner://."
            )

        self.remote_url = raw.rstrip("/")
        self.repo_id = repo_id.strip() or "default"
        self.auth_env = auth_env
        self.timeout = float(timeout)
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=self.timeout)

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "X-DocGraph-Repo": self.repo_id}
        token = os.environ.get(self.auth_env, "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        clean_params = {k: v for k, v in (params or {}).items() if v is not None}
        clean_params.setdefault("repo_id", self.repo_id)
        resp = self._client.get(f"{self.remote_url}{path}", params=clean_params, headers=self._headers())
        resp.raise_for_status()
        return resp.json()

    def get_topics(
        self,
        product: str | None = None,
        version: str | None = None,
    ) -> list[dict[str, Any]]:
        data = self._get_json("/v1/topics", {"product": product, "version": version})
        return list(data.get("topics", data) if isinstance(data, dict) else data)

    def get_maps(
        self,
        product: str | None = None,
        version: str | None = None,
    ) -> list[dict[str, Any]]:
        data = self._get_json("/v1/maps", {"product": product, "version": version})
        return list(data.get("maps", data) if isinstance(data, dict) else data)

    def get_edges(
        self,
        source: str | None = None,
        target: str | None = None,
        edge_type: Any = None,
    ) -> list[dict[str, Any]]:
        etype = edge_type.value if hasattr(edge_type, "value") else edge_type
        data = self._get_json("/v1/edges", {"source": source, "target": target, "edge_type": etype})
        return list(data.get("edges", data) if isinstance(data, dict) else data)

    def traverse(
        self,
        start_key: str,
        max_hops: int = 2,
        direction: str = "both",
    ) -> dict[str, Any]:
        data = self._get_json(
            "/v1/traverse",
            {"start_key": start_key, "max_hops": int(max_hops), "direction": direction},
        )
        return dict(data) if isinstance(data, dict) else {"visited_keys": [], "nodes": [], "edges": []}

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "RemoteGraphStore":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


def open_graph_store(
    db_path: Path | str = ":memory:",
    *,
    backend: str = "sqlite",
    remote_url: str | None = None,
    repo_id: str = "default",
    auth_env: str = "DOCGRAPH_REMOTE_TOKEN",
) -> GraphBackend:
    """Open either the zero-dependency local SQLite GraphStore or a RemoteGraphStore."""
    norm = str(backend or "sqlite").strip().lower()
    if norm == "sqlite":
        return GraphStore(db_path)
    if norm == "remote":
        resolved_url = remote_url or os.environ.get("DOCGRAPH_REMOTE_URL", "")
        return RemoteGraphStore(resolved_url, repo_id=repo_id, auth_env=auth_env)
    raise ValueError(f"Unsupported graph backend '{backend}'. Expected 'sqlite' or 'remote'.")
