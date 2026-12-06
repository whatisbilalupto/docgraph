"""Deterministic mock HTTP embedding server for Phase 19 semantic embedding tests."""

from __future__ import annotations

import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import re
import threading
from typing import Any
from urllib.parse import unquote


def _has_word(text: str, *words: str) -> bool:
    """Return True if any keyword/phrase appears at word boundaries in lowercased text."""
    return any(re.search(rf"\b{re.escape(w)}\b", text) for w in words)


def deterministic_embedding_for_text(text: str) -> list[float]:
    """Return a deterministic 4D embedding vector based on semantic domain keywords."""
    lower = (text or "").lower()

    if "ingress routing" in lower or "tls certificates" in lower or "wildcard tls" in lower:
        return [0.65, 0.75, 0.0, 0.0]

    if _has_word(lower, "kubernetes", "helm", "runbook", "orchestrator", "pods"):
        return [0.95, 0.25, 0.0, 0.0]

    if _has_word(lower, "k8s", "workloads", "installing", "provision", "cluster", "deploy"):
        return [1.0, 0.2, 0.0, 0.0]

    if _has_word(lower, "billing", "invoice", "invoices", "finance", "ledger", "tax"):
        return [0.0, 0.0, 1.0, 0.0]

    if _has_word(lower, "telemetry", "metric", "metrics", "audit", "retention", "alert"):
        return [0.0, 0.0, 0.0, 1.0]

    # Deterministic fallback vector for synthetic topics (normalized, never zero)
    digest = hashlib.sha256(lower.encode("utf-8")).digest()
    raw = [float(digest[i] + 1) for i in range(4)]
    norm = math.sqrt(sum(v * v for v in raw))
    return [round(v / norm, 6) for v in raw]


class MockEmbeddingServer:
    """Thread-safe local HTTP server mimicking Ollama /api/embeddings (and /api/embed, /v1/embeddings)."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def _send_json(self, status: int, payload: Any) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self) -> None:  # noqa: N802
                path = unquote(self.path.split("?", 1)[0])
                length = int(self.headers.get("Content-Length", "0"))
                raw_body = self.rfile.read(length).decode("utf-8", errors="replace")
                body = json.loads(raw_body) if raw_body else {}

                if path == "/api/embeddings":
                    prompt = str(body.get("prompt") or "")
                    vec = deterministic_embedding_for_text(prompt)
                    with parent._lock:
                        parent.calls.append(
                            {
                                "path": path,
                                "model": str(body.get("model") or ""),
                                "prompt": prompt,
                                "vector": vec,
                            }
                        )
                    self._send_json(200, {"embedding": vec})
                    return

                if path == "/api/embed":
                    inp = body.get("input", "")
                    inputs = inp if isinstance(inp, list) else [inp]
                    vecs = []
                    for item in inputs:
                        prompt = str(item or "")
                        vec = deterministic_embedding_for_text(prompt)
                        vecs.append(vec)
                        with parent._lock:
                            parent.calls.append(
                                {
                                    "path": path,
                                    "model": str(body.get("model") or ""),
                                    "prompt": prompt,
                                    "vector": vec,
                                }
                            )
                    self._send_json(200, {"embeddings": vecs})
                    return

                if path == "/v1/embeddings":
                    inp = body.get("input", "")
                    inputs = inp if isinstance(inp, list) else [inp]
                    data = []
                    for idx, item in enumerate(inputs):
                        prompt = str(item or "")
                        vec = deterministic_embedding_for_text(prompt)
                        data.append({"object": "embedding", "index": idx, "embedding": vec})
                        with parent._lock:
                            parent.calls.append(
                                {
                                    "path": path,
                                    "model": str(body.get("model") or ""),
                                    "prompt": prompt,
                                    "vector": vec,
                                }
                            )
                    self._send_json(200, {"object": "list", "data": data})
                    return

                self._send_json(404, {"error": f"Unknown endpoint: {path}"})

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        class _ReusableServer(ThreadingHTTPServer):
            allow_reuse_address = True

        self._server = _ReusableServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._server.server_address[1])
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def call_count(self) -> int:
        """Return total number of embedding texts requested."""
        with self._lock:
            return len(self.calls)

    def reset(self) -> None:
        """Clear recorded call history."""
        with self._lock:
            self.calls.clear()

    def __enter__(self) -> MockEmbeddingServer:
        self._thread.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self._server.shutdown()
        self._server.server_close()
