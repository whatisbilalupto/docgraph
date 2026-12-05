"""Pydantic response models for DocGraph's LLM agent proposals and classifications."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class AgentProposal(BaseModel):
    """Structured proposal returned by DocGraphAgent.propose_change (never edits files)."""

    status: Literal["proposed", "needs_clarification", "blocked_hallucination", "error"]
    blocked: bool = False
    change_yaml_draft: str = ""
    intent: dict[str, Any] | None = None
    impact_preview: dict[str, Any] | None = None
    questions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: str = ""
    confidence: float = 1.0
    mode: Literal["llm", "rule-based"] = "llm"
    fallback_used: bool = False
    needs_review: bool = False
    labels: list[str] = Field(default_factory=list)
    requires_pr_split: bool = False
    pr_batches_needed: int = 0


class EdgeCaseClassification(BaseModel):
    """Classification of an ambiguous DITA topic/element impact edge case."""

    classification: str
    reason: str
    confidence: float
    mode: str
    auto_fix_allowed: bool = False
    category: str = ""
    fallback_used: bool = False
    warnings: list[str] = Field(default_factory=list)
    fallback_warning: str = ""
