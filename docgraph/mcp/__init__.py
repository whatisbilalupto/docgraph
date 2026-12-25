"""Model Context Protocol (MCP) server and tool definitions for DocGraph."""

from docgraph.mcp.installer import SUPPORTED_TARGETS, configure_mcp_clients
from docgraph.mcp.server import DocGraphMCPServer, serve_stdio
from docgraph.mcp.tools import (
    AUTHORING_TOOL_DEFINITIONS,
    READER_TOOL_DEFINITIONS,
    TOOL_DEFINITIONS,
    apply_change,
    call_tool,
    draft_topic,
    find_impacted_topics,
    find_orphans,
    get_replacement,
    get_section,
    get_topic_graph,
    preview_impact,
    propose_change,
    search_docs,
    suggest_placement,
    validate,
)
from docgraph.placement import ApprovalRequiredError

__all__ = [
    "AUTHORING_TOOL_DEFINITIONS",
    "ApprovalRequiredError",
    "DocGraphMCPServer",
    "READER_TOOL_DEFINITIONS",
    "SUPPORTED_TARGETS",
    "TOOL_DEFINITIONS",
    "apply_change",
    "call_tool",
    "configure_mcp_clients",
    "draft_topic",
    "find_impacted_topics",
    "find_orphans",
    "get_replacement",
    "get_section",
    "get_topic_graph",
    "preview_impact",
    "propose_change",
    "search_docs",
    "serve_stdio",
    "suggest_placement",
    "validate",
]
