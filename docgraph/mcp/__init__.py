"""Model Context Protocol (MCP) server and tool definitions for DocGraph."""

from docgraph.mcp.server import DocGraphMCPServer, serve_stdio
from docgraph.mcp.tools import (
    TOOL_DEFINITIONS,
    apply_change,
    call_tool,
    find_impacted_topics,
    find_orphans,
    get_replacement,
    get_topic_graph,
    suggest_placement,
)
from docgraph.placement import ApprovalRequiredError

__all__ = [
    "ApprovalRequiredError",
    "DocGraphMCPServer",
    "TOOL_DEFINITIONS",
    "apply_change",
    "call_tool",
    "find_impacted_topics",
    "find_orphans",
    "get_replacement",
    "get_topic_graph",
    "serve_stdio",
    "suggest_placement",
]
