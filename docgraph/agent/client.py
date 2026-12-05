"""HTTP client for local OpenAI-compatible runtimes and cloud LLM APIs."""

from __future__ import annotations

from typing import Any

import httpx

from docgraph.agent.config import LLMConfig, LLMProvider


class LLMUnreachableError(ConnectionError):
    """Raised when the configured LLM endpoint cannot be reached or times out."""


class LLMClient:
    """Thin, synchronous httpx client supporting OpenAI-compatible and Anthropic APIs."""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config

    def _unreachable_message(self, detail: str = "") -> str:
        if self.config.is_local:
            return (
                f"Local LLM not reachable at {self.config.base_url} - "
                "Start Ollama or switch to Rule-based mode in Settings"
            )
        suffix = f": {detail}" if detail else ""
        return f"LLM provider '{self.config.provider.value}' not reachable at {self.config.base_url}{suffix}"

    def _build_headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.config.provider == LLMProvider.ANTHROPIC:
            headers["anthropic-version"] = "2023-06-01"
            if self.config.api_key:
                headers["x-api-key"] = self.config.api_key
        elif self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return headers

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        """Send a chat completion request and return the assistant text content."""
        if self.config.provider == LLMProvider.RULE_BASED:
            raise LLMUnreachableError("LLM client cannot be called in rule-based mode.")
        if not self.config.base_url:
            raise LLMUnreachableError(
                f"Base URL is not configured for provider '{self.config.provider.value}'."
            )

        temp = self.config.temperature if temperature is None else temperature
        tokens = self.config.max_tokens if max_tokens is None else max_tokens
        headers = self._build_headers()
        base = self.config.base_url.rstrip("/")

        if self.config.provider == LLMProvider.ANTHROPIC:
            url = base if base.endswith("/messages") else f"{base}/messages"
            system_parts = [m["content"] for m in messages if m.get("role") == "system" and m.get("content")]
            non_system = [m for m in messages if m.get("role") != "system"]
            payload: dict[str, Any] = {
                "model": self.config.model,
                "max_tokens": tokens,
                "temperature": temp,
                "messages": non_system,
            }
            if system_parts:
                payload["system"] = "\n\n".join(system_parts)
        else:
            url = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
            payload = {
                "model": self.config.model,
                "messages": messages,
                "temperature": temp,
                "max_tokens": tokens,
            }

        try:
            with httpx.Client(timeout=float(self.config.timeout)) as client:
                response = client.post(url, headers=headers, json=payload)
                response.raise_for_status()
                data = response.json()
        except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError, OSError) as exc:
            raise LLMUnreachableError(self._unreachable_message(str(exc))) from exc
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code >= 500:
                raise LLMUnreachableError(
                    self._unreachable_message(f"HTTP {exc.response.status_code}")
                ) from exc
            raise RuntimeError(
                f"LLM API error ({exc.response.status_code}): {exc.response.text[:300]}"
            ) from exc

        return self._extract_text(data)

    def _extract_text(self, data: dict[str, Any]) -> str:
        if self.config.provider == LLMProvider.ANTHROPIC:
            blocks = data.get("content") or []
            texts = [
                str(block.get("text", ""))
                for block in blocks
                if isinstance(block, dict) and block.get("type") == "text"
            ]
            return "\n".join(t for t in texts if t).strip()

        choices = data.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            return ""
        message = choices[0].get("message") or {}
        return str(message.get("content") or "").strip()


def test_llm_connection(config: LLMConfig) -> dict[str, Any]:
    """Probe the configured LLM endpoint and return a structured status dictionary."""
    if config.provider == LLMProvider.RULE_BASED:
        return {
            "ok": True,
            "provider": config.provider.value,
            "base_url": config.base_url,
            "message": "Rule-based mode active (offline, deterministic).",
        }

    base = config.base_url.rstrip("/")
    if not base:
        return {
            "ok": False,
            "provider": config.provider.value,
            "base_url": "",
            "message": "Base URL is required to test connection.",
        }

    probe_url = base if base.endswith("/models") else f"{base}/models"
    headers = LLMClient(config)._build_headers()
    timeout = min(float(config.timeout), 5.0)

    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(probe_url, headers=headers)
            if resp.status_code < 400:
                return {
                    "ok": True,
                    "provider": config.provider.value,
                    "base_url": config.base_url,
                    "message": f"Connected ({resp.status_code}) to {probe_url}",
                }
            if resp.status_code in (401, 403, 405):
                return {
                    "ok": True,
                    "provider": config.provider.value,
                    "base_url": config.base_url,
                    "message": f"Endpoint reachable (HTTP {resp.status_code}) at {probe_url}",
                }
            return {
                "ok": False,
                "provider": config.provider.value,
                "base_url": config.base_url,
                "message": f"HTTP {resp.status_code} from {probe_url}",
            }
    except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError, OSError) as exc:
        if config.is_local:
            msg = (
                f"Local LLM not reachable at {config.base_url} - "
                "Start Ollama or switch to Rule-based mode in Settings"
            )
        else:
            msg = f"Connection failed: {exc}"
        return {
            "ok": False,
            "provider": config.provider.value,
            "base_url": config.base_url,
            "message": msg,
        }
