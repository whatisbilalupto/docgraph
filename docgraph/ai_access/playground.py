"""SSRF-guarded HTTP playground proxy for interactive OpenAPI documentation."""

from __future__ import annotations

import ipaddress
import os
import socket
import time
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

_ALLOWED_SCHEMES = frozenset({"http", "https"})
_ALLOWED_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})
_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata.goog",
        "metadata",
        "169.254.169.254",
        "0.0.0.0",
        "::",
        "127.0.0.1",
        "::1",
    }
)


class SSRFBlockedError(ValueError):
    """Raised when a playground target URL is blocked by the SSRF guard."""


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip_obj.is_loopback
        or ip_obj.is_private
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def _validate_target_host(host: str, port: int | None, *, allow_local: bool) -> None:
    norm = host.strip().lower().strip("[]")
    if not norm:
        raise SSRFBlockedError("Target URL must include a hostname.")

    if allow_local:
        return

    if norm in _BLOCKED_HOSTNAMES or norm.endswith(".localhost"):
        raise SSRFBlockedError(f"SSRF guard blocked target host '{host}'.")

    # Reject literal IPv4/IPv6 addresses in private, loopback, link-local, or metadata ranges.
    try:
        ip_obj = ipaddress.ip_address(norm)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if _is_forbidden_ip(ip_obj):
            raise SSRFBlockedError(f"SSRF guard blocked private/local IP address '{host}'.")
        return

    # Also validate DNS resolution targets when resolvable.
    try:
        infos = socket.getaddrinfo(norm, port or 80, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return

    for info in infos:
        addr = info[4][0]
        try:
            resolved_ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if _is_forbidden_ip(resolved_ip):
            raise SSRFBlockedError(
                f"SSRF guard blocked host '{host}' resolving to private/local IP '{addr}'."
            )


def execute_playground_request(
    base_url: str,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: Any = None,
    allow_local: bool | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Execute an HTTP request for the OpenAPI playground with strict SSRF protection."""
    eff_allow_local = (
        bool(allow_local)
        if allow_local is not None
        else os.environ.get("DOCGRAPH_ALLOW_LOCAL_PLAYGROUND", "").strip().lower()
        in {"1", "true", "yes"}
    )

    eff_method = (method or "GET").strip().upper()
    if eff_method not in _ALLOWED_METHODS:
        raise ValueError(f"Unsupported HTTP method '{method}'.")

    raw_base = str(base_url or "").strip()
    if not raw_base:
        raise SSRFBlockedError("'base_url' is required.")

    base_parts = urlsplit(raw_base)
    if base_parts.scheme.lower() not in _ALLOWED_SCHEMES:
        raise SSRFBlockedError(
            f"Unsupported URL scheme '{base_parts.scheme}'. Only http and https are allowed."
        )
    if base_parts.username is not None or base_parts.password is not None:
        raise SSRFBlockedError("Credentials embedded in base_url are not allowed.")

    base_host = base_parts.hostname or ""
    _validate_target_host(base_host, base_parts.port, allow_local=eff_allow_local)

    raw_path = str(path or "/").strip()
    if raw_path.startswith("//") or "://" in raw_path:
        raise SSRFBlockedError("Request path must be relative to base_url.")

    joined_url = urljoin(raw_base.rstrip("/") + "/", raw_path.lstrip("/"))
    final_parts = urlsplit(joined_url)
    if final_parts.scheme.lower() not in _ALLOWED_SCHEMES:
        raise SSRFBlockedError("Resolved URL scheme must be http or https.")
    if (final_parts.hostname or "").lower() != base_host.lower():
        raise SSRFBlockedError("Request path attempted to redirect to a different host.")
    if final_parts.username is not None or final_parts.password is not None:
        raise SSRFBlockedError("Resolved URL must not contain embedded credentials.")

    req_headers = {str(k): str(v) for k, v in (headers or {}).items()}
    kwargs: dict[str, Any] = {"headers": req_headers}
    if body is not None and eff_method not in {"GET", "HEAD"}:
        if isinstance(body, (dict, list)):
            kwargs["json"] = body
        else:
            kwargs["content"] = str(body)

    start = time.perf_counter()
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        resp = client.request(eff_method, joined_url, **kwargs)
    elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)

    json_body: Any = None
    try:
        json_body = resp.json()
    except ValueError:
        json_body = None

    return {
        "method": eff_method,
        "url": joined_url,
        "status_code": resp.status_code,
        "reason_phrase": resp.reason_phrase,
        "headers": dict(resp.headers),
        "body": resp.text,
        "json_body": json_body,
        "elapsed_ms": elapsed_ms,
    }
