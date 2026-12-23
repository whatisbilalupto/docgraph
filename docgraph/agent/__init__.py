"""Local LLM agent orchestration package for DocGraph."""

from __future__ import annotations

from docgraph.agent.client import LLMClient, LLMUnreachableError, test_llm_connection
from docgraph.agent.config import (
    LLMConfig,
    LLMProvider,
    load_llm_config,
    normalize_provider,
    parse_llm_config_dict,
    save_llm_config,
)
from docgraph.agent.editor_ai import run_editor_ai
from docgraph.agent.models import AgentProposal, EdgeCaseClassification
from docgraph.agent.service import DocGraphAgent

__all__ = [
    "AgentProposal",
    "DocGraphAgent",
    "EdgeCaseClassification",
    "LLMClient",
    "LLMConfig",
    "LLMProvider",
    "LLMUnreachableError",
    "load_llm_config",
    "normalize_provider",
    "parse_llm_config_dict",
    "run_editor_ai",
    "save_llm_config",
    "test_llm_connection",
]
