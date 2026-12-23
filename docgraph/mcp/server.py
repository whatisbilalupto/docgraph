"""Pure-Python JSON-RPC 2.0 MCP stdio server for DocGraph."""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from docgraph import __version__
from docgraph.intent import IntentValidationError
from docgraph.mcp.tools import (
    AUTHORING_TOOL_DEFINITIONS,
    READER_TOOL_DEFINITIONS,
    _READER_TOOL_NAMES,
    call_tool,
)
from docgraph.placement import ApprovalRequiredError
from docgraph.validator import ConcurrentEditError

_SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26")
_DEFAULT_PROTOCOL_VERSION = "2024-11-05"
_VALID_MODES = frozenset({"reader", "authoring"})


def _jsonrpc_error(
    req_id: Any,
    code: int,
    message: str,
    data: Any = None,
) -> dict[str, Any]:
    """Build a JSON-RPC 2.0 error response object."""
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": err,
    }


def _tool_result(payload: dict[str, Any], *, is_error: bool = False) -> dict[str, Any]:
    """Wrap a JSON payload in the MCP CallToolResult content envelope."""
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(payload, indent=2),
            }
        ],
        "isError": is_error,
    }


class DocGraphMCPServer:
    """In-process JSON-RPC 2.0 handler for the DocGraph MCP tool surface."""

    def __init__(
        self,
        *,
        mode: str = "authoring",
        server_name: str = "docgraph-mcp",
        server_version: str = __version__,
    ) -> None:
        norm_mode = str(mode or "authoring").strip().lower()
        if norm_mode not in _VALID_MODES:
            raise ValueError(
                f"Invalid MCP server mode '{mode}'. Must be one of: {sorted(_VALID_MODES)}"
            )
        self.mode = norm_mode
        self.server_name = server_name
        self.server_version = server_version
        self.initialized = False

    def _active_tool_definitions(self) -> list[dict[str, Any]]:
        if self.mode == "reader":
            return READER_TOOL_DEFINITIONS
        return AUTHORING_TOOL_DEFINITIONS

    def handle_request(self, request: dict[str, Any]) -> dict[str, Any] | None:
        """Process one JSON-RPC 2.0 request and return a response dict, or None for notifications."""
        if not isinstance(request, dict):
            return _jsonrpc_error(None, -32600, "Invalid Request: payload must be a JSON object.")

        req_id = request.get("id")
        has_id = "id" in request and req_id is not None

        jsonrpc_ver = request.get("jsonrpc")
        if jsonrpc_ver is not None and jsonrpc_ver != "2.0":
            return _jsonrpc_error(req_id, -32600, f"Invalid JSON-RPC version: {jsonrpc_ver!r}")

        method = request.get("method")
        if not isinstance(method, str) or not method.strip():
            return _jsonrpc_error(req_id, -32600, "Invalid Request: 'method' must be a string.")

        if method == "notifications/initialized" or (
            method.startswith("notifications/") and not has_id
        ):
            if method == "notifications/initialized":
                self.initialized = True
            return None if not has_id else {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "initialize":
            params = request.get("params")
            if params is not None and not isinstance(params, dict):
                return _jsonrpc_error(req_id, -32602, "Invalid params: 'params' must be an object.")
            client_proto = params.get("protocolVersion") if isinstance(params, dict) else None
            proto = (
                client_proto
                if client_proto in _SUPPORTED_PROTOCOL_VERSIONS
                else _DEFAULT_PROTOCOL_VERSION
            )
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": proto,
                    "capabilities": {
                        "tools": {"listChanged": False},
                    },
                    "serverInfo": {
                        "name": self.server_name,
                        "version": self.server_version,
                    },
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "tools": self._active_tool_definitions(),
                },
            }

        if method == "tools/call":
            params = request.get("params")
            if not isinstance(params, dict):
                return _jsonrpc_error(req_id, -32602, "Invalid params: 'params' must be an object.")

            tool_name = params.get("name")
            if not isinstance(tool_name, str) or not tool_name.strip():
                return _jsonrpc_error(
                    req_id, -32602, "Invalid params: 'name' must be a non-empty string."
                )

            arguments = params.get("arguments")
            if arguments is None:
                arguments = {}
            elif not isinstance(arguments, dict):
                return _jsonrpc_error(
                    req_id, -32602, "Invalid params: 'arguments' must be an object."
                )

            if self.mode == "reader" and tool_name not in _READER_TOOL_NAMES:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": _tool_result(
                        {
                            "error": (
                                f"Tool '{tool_name}' is not allowed in reader mode. "
                                f"Allowed tools: {sorted(_READER_TOOL_NAMES)}"
                            ),
                            "error_type": "PermissionError",
                        },
                        is_error=True,
                    ),
                }

            try:
                payload = call_tool(tool_name, arguments)
            except IntentValidationError as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": _tool_result(
                        {
                            "error": exc.message,
                            "error_type": "IntentValidationError",
                            "code": exc.code,
                            "questions": exc.questions,
                        },
                        is_error=True,
                    ),
                }
            except (
                ApprovalRequiredError,
                FileNotFoundError,
                ValueError,
                ConcurrentEditError,
                NotImplementedError,
                TypeError,
            ) as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": _tool_result(
                        {
                            "error": str(exc),
                            "error_type": type(exc).__name__,
                        },
                        is_error=True,
                    ),
                }

            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": _tool_result(payload, is_error=False),
            }

        if not has_id:
            return None
        return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")


def serve_stdio(
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    *,
    server: DocGraphMCPServer | None = None,
    mode: str = "authoring",
) -> None:
    """Run the DocGraph MCP JSON-RPC 2.0 server over newline-delimited stdio."""
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    srv = server if server is not None else DocGraphMCPServer(mode=mode)

    while True:
        raw_line = in_stream.readline()
        if raw_line == "":
            break

        line = raw_line.strip()
        if not line:
            continue

        use_content_length = False
        if line.lower().startswith("content-length:"):
            use_content_length = True
            try:
                length = int(line.split(":", 1)[1].strip())
            except ValueError:
                err_resp = _jsonrpc_error(None, -32700, "Invalid Content-Length header.")
                out_stream.write(json.dumps(err_resp) + "\n")
                out_stream.flush()
                continue

            while True:
                hdr = in_stream.readline()
                if hdr == "" or hdr.strip() == "":
                    break
            body = in_stream.read(length)
            if not body:
                break
            payload_text = body
        else:
            payload_text = line

        try:
            msg = json.loads(payload_text)
        except json.JSONDecodeError as exc:
            err_resp = _jsonrpc_error(None, -32700, f"Parse error: {exc}")
            out_stream.write(json.dumps(err_resp) + "\n")
            out_stream.flush()
            continue

        try:
            response = srv.handle_request(msg)
        except Exception as exc:  # pragma: no cover - defensive server loop guard
            req_id = msg.get("id") if isinstance(msg, dict) else None
            response = _jsonrpc_error(req_id, -32603, f"Internal error: {exc}")

        if response is not None:
            encoded = json.dumps(response)
            if use_content_length:
                out_stream.write(
                    f"Content-Length: {len(encoded.encode('utf-8'))}\r\n\r\n{encoded}"
                )
            else:
                out_stream.write(encoded + "\n")
            out_stream.flush()
