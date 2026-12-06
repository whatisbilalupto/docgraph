"""Pydantic models for DocGraph V2 semantic embeddings and similarity results."""

from __future__ import annotations

import json
import os
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

_PROVIDER_ALIASES: dict[str, str] = {
    "ollama": "ollama",
    "lm_studio": "lm_studio",
    "lmstudio": "lm_studio",
    "lm-studio": "lm_studio",
    "openai": "openai",
}

_DEFAULT_BASE_URLS: dict[str, str] = {
    "ollama": "http://localhost:11434",
    "lm_studio": "http://localhost:1234",
    "openai": "https://api.openai.com/v1",
}

_DEFAULT_MODELS: dict[str, str] = {
    "ollama": "nomic-embed-text",
    "lm_studio": "nomic-embed-text",
    "openai": "text-embedding-3-small",
}


class EmbeddingsConfig(BaseModel):
    """Configuration for semantic embedding providers and similarity thresholds."""

    provider: str = "ollama"
    model: str = "nomic-embed-text"
    base_url: str = "http://localhost:11434"
    threshold: float = 0.85
    timeout: float = 10.0
    max_chunk_tokens: int = 2000
    openai_api_key_env: str = "OPENAI_API_KEY"
    api_key: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _apply_provider_defaults(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        copied = dict(data)
        raw_provider = str(copied.get("provider") or "ollama").strip().lower()
        norm_provider = _PROVIDER_ALIASES.get(raw_provider, raw_provider)
        if not copied.get("base_url") and norm_provider in _DEFAULT_BASE_URLS:
            copied["base_url"] = _DEFAULT_BASE_URLS[norm_provider]
        if not copied.get("model") and norm_provider in _DEFAULT_MODELS:
            copied["model"] = _DEFAULT_MODELS[norm_provider]
        return copied

    @field_validator("provider", mode="before")
    @classmethod
    def _validate_provider(cls, value: Any) -> str:
        raw = str(value or "ollama").strip().lower()
        if raw in _PROVIDER_ALIASES:
            return _PROVIDER_ALIASES[raw]
        raise ValueError(
            f"Unsupported embeddings provider '{value}'. Expected one of: ollama, lm_studio, openai"
        )

    @field_validator("base_url", mode="before")
    @classmethod
    def _normalize_base_url(cls, value: Any) -> str:
        return str(value or "").strip().rstrip("/")

    @field_validator("threshold")
    @classmethod
    def _validate_threshold(cls, value: float) -> float:
        if value < 0.0 or value > 1.0:
            raise ValueError("threshold must be between 0.0 and 1.0")
        return float(value)

    @model_validator(mode="after")
    def _resolve_api_key(self) -> EmbeddingsConfig:
        if self.provider == "openai" and not self.api_key:
            env_name = self.openai_api_key_env or "OPENAI_API_KEY"
            env_val = os.environ.get(env_name, "").strip()
            if env_val:
                self.api_key = env_val
        return self


class ReindexResult(BaseModel):
    """Result of indexing/re-indexing topic embeddings in SQLite."""

    indexed: int = 0
    skipped: int = 0
    total: int = 0
    model: str = ""
    provider: str = ""
    fallback_used: bool = False
    duration_ms: float = 0.0
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation."""
        return self.model_dump(mode="json")

    def to_json(self, indent: int = 2) -> str:
        """Serialize to formatted JSON."""
        return json.dumps(self.to_dict(), indent=indent)


class DuplicatePair(BaseModel):
    """A detected near-duplicate topic pair with semantic and lexical scores."""

    topic_a: str
    topic_b: str
    title_a: str = ""
    title_b: str = ""
    file_path_a: str = ""
    file_path_b: str = ""
    semantic_score: float | None = None
    lexical_score: float = 0.0
    similarity: float = 0.0
    merge_suggestion: dict[str, Any] = Field(default_factory=dict)


class DuplicatesResult(BaseModel):
    """Result of duplicate topic detection across the repository graph."""

    duplicates: list[DuplicatePair] = Field(default_factory=list)
    count: int = 0
    mode: str = "semantic"
    threshold: float = 0.85
    fallback_used: bool = False
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation."""
        return self.model_dump(mode="json")

    def to_json(self, indent: int = 2) -> str:
        """Serialize to formatted JSON."""
        return json.dumps(self.to_dict(), indent=indent)
