"""Configuration models and YAML loader/saver for DocGraph's LLM agent."""

from __future__ import annotations

from enum import Enum
import os
from pathlib import Path
import re
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator
import yaml


class LLMProvider(str, Enum):
    """Supported LLM providers and deterministic offline fallback mode."""

    OLLAMA = "ollama"
    LM_STUDIO = "lm-studio"
    VLLM = "vllm"
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    RULE_BASED = "rule-based"


_PROVIDER_ALIASES: dict[str, LLMProvider] = {
    "ollama": LLMProvider.OLLAMA,
    "lm-studio": LLMProvider.LM_STUDIO,
    "lm_studio": LLMProvider.LM_STUDIO,
    "vllm": LLMProvider.VLLM,
    "openai": LLMProvider.OPENAI,
    "anthropic": LLMProvider.ANTHROPIC,
    "gemini": LLMProvider.GEMINI,
    "rule-based": LLMProvider.RULE_BASED,
    "rule_based": LLMProvider.RULE_BASED,
    "none": LLMProvider.RULE_BASED,
    "llama.cpp": LLMProvider.OLLAMA,
    "openai-compatible": LLMProvider.OLLAMA,
}

_LOCAL_PROVIDERS: frozenset[LLMProvider] = frozenset(
    {LLMProvider.OLLAMA, LLMProvider.LM_STUDIO, LLMProvider.VLLM}
)

_ENV_API_KEY_MAP: dict[LLMProvider, str] = {
    LLMProvider.OPENAI: "OPENAI_API_KEY",
    LLMProvider.ANTHROPIC: "ANTHROPIC_API_KEY",
    LLMProvider.GEMINI: "GEMINI_API_KEY",
}

_DEFAULT_BASE_URLS: dict[LLMProvider, str] = {
    LLMProvider.OLLAMA: "http://localhost:11434/v1",
    LLMProvider.LM_STUDIO: "http://localhost:1234/v1",
    LLMProvider.VLLM: "http://localhost:8001/v1",
    LLMProvider.OPENAI: "https://api.openai.com/v1",
    LLMProvider.ANTHROPIC: "https://api.anthropic.com/v1",
    LLMProvider.GEMINI: "https://generativelanguage.googleapis.com/v1beta/openai",
    LLMProvider.RULE_BASED: "",
}


def normalize_provider(value: str | LLMProvider) -> LLMProvider:
    """Normalize provider names and aliases to a canonical LLMProvider."""
    if isinstance(value, LLMProvider):
        return value
    key = str(value or "").strip().lower()
    if key in _PROVIDER_ALIASES:
        return _PROVIDER_ALIASES[key]
    raise ValueError(
        f"Unsupported LLM provider '{value}'. Expected one of: "
        f"{', '.join(p.value for p in LLMProvider)}"
    )


_ENV_VAR_REF_RE = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")


class LLMConfig(BaseModel):
    """Configuration for connecting to a local or cloud LLM provider."""

    provider: LLMProvider = LLMProvider.OLLAMA
    base_url: str = "http://localhost:11434/v1"
    model: str = "llama3.1:8b"
    api_key: str | None = Field(default=None)
    temperature: float = 0.1
    max_tokens: int = 2000
    timeout: float = 60.0

    @model_validator(mode="before")
    @classmethod
    def _accept_timeout_seconds_alias(cls, data: Any) -> Any:
        if isinstance(data, dict) and "timeout" not in data and "timeout_seconds" in data:
            copied = dict(data)
            copied["timeout"] = copied.pop("timeout_seconds")
            return copied
        return data

    @field_validator("provider", mode="before")
    @classmethod
    def _validate_provider(cls, value: Any) -> LLMProvider:
        if value is None or str(value).strip() == "":
            return LLMProvider.OLLAMA
        return normalize_provider(value)

    @field_validator("base_url", mode="before")
    @classmethod
    def _normalize_base_url(cls, value: Any) -> str:
        if value is None:
            return ""
        return str(value).strip().rstrip("/")

    @field_validator("api_key", mode="before")
    @classmethod
    def _normalize_api_key(cls, value: Any) -> str | None:
        if value is None:
            return None
        stripped = str(value).strip()
        if not stripped:
            return None
        match = _ENV_VAR_REF_RE.match(stripped)
        if match:
            env_val = os.environ.get(match.group(1), "").strip()
            return env_val if env_val else None
        return stripped

    @model_validator(mode="after")
    def _apply_defaults_and_env_key(self) -> LLMConfig:
        if not self.base_url and self.provider != LLMProvider.RULE_BASED:
            self.base_url = _DEFAULT_BASE_URLS.get(self.provider, "")
        if self.api_key is None:
            env_var = _ENV_API_KEY_MAP.get(self.provider)
            if env_var:
                env_val = os.environ.get(env_var, "").strip()
                if env_val:
                    self.api_key = env_val
        return self

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LLMConfig:
        """Create an LLMConfig from a dictionary."""
        return parse_llm_config_dict(data)

    @property
    def is_local(self) -> bool:
        """Return True when configured for a local LLM runtime."""
        return self.provider in _LOCAL_PROVIDERS


def parse_llm_config_dict(data: dict[str, Any]) -> LLMConfig:
    """Parse and validate an LLMConfig from a dictionary."""
    if not isinstance(data, dict):
        raise ValueError("LLM config data must be a dictionary.")
    return LLMConfig.model_validate(data)


def load_llm_config(path: Path | str | None = None) -> LLMConfig:
    """Load LLMConfig from a YAML file, falling back to config/llm.yaml(.example) or defaults."""
    target: Path | None = None
    if path is not None:
        target = Path(path)
        if not target.exists():
            raise FileNotFoundError(f"LLM config file not found: '{target}'")
    else:
        for candidate in (Path("config/llm.yaml"), Path("config/llm.yaml.example")):
            if candidate.exists():
                target = candidate
                break

    if target is None:
        return LLMConfig()

    raw_text = target.read_text(encoding="utf-8")
    loaded = yaml.safe_load(raw_text) or {}
    if not isinstance(loaded, dict):
        raise ValueError(f"LLM config file '{target}' must contain a YAML mapping.")
    return parse_llm_config_dict(loaded)


def save_llm_config(config: LLMConfig, path: Path | str) -> Path:
    """Persist an LLMConfig to disk as YAML (without writing unset secrets)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = config.model_dump(mode="json", exclude_none=True)
    target.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return target
