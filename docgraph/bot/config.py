"""Configuration loader and RBAC resolution for the DocGraph PR bot."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, field_validator
import yaml

from docgraph.bot.models import RBACRole

_VALID_ROLES: frozenset[str] = frozenset(
    {RBACRole.WRITER.value, RBACRole.LEAD.value, RBACRole.ADMIN.value}
)


def _normalize_rbac_mapping(raw: Any) -> dict[str, str]:
    """Normalize a YAML RBAC structure ({user: role} or {users: {...}}) to {lower_user: lower_role}."""
    if not isinstance(raw, dict):
        return {}
    if "users" in raw and isinstance(raw["users"], dict):
        source = raw["users"]
    elif "roles" in raw and isinstance(raw["roles"], dict):
        source = raw["roles"]
    else:
        source = raw

    normalized: dict[str, str] = {}
    for user, role in source.items():
        if isinstance(role, dict):
            role_val = str(role.get("role") or "").strip().lower()
        else:
            role_val = str(role or "").strip().lower()
        user_key = str(user or "").strip().lower()
        if user_key and role_val:
            normalized[user_key] = role_val
    return normalized


class BotConfig(BaseModel):
    """Runtime configuration for DocGraph GitHub/GitLab webhook PR bot."""

    github_app_id: int = 123456
    webhook_secret_env: str = "GITHUB_WEBHOOK_SECRET"
    gitlab_token_env: str = "GITLAB_TOKEN"
    github_token_env: str = "GITHUB_TOKEN"
    gitlab_api_token_env: str = "GITLAB_API_TOKEN"
    github_api_base: str = "https://api.github.com"
    gitlab_api_base: str = "https://gitlab.com/api/v4"
    dashboard_base_url: str = "http://localhost:5173"
    max_pr_files: int = Field(default=50, ge=1)
    timeout_seconds: float = Field(default=120.0, gt=0)
    rbac: dict[str, str] = Field(default_factory=dict)
    rbac_path: str | None = None
    allow_payload_fallback: bool = False

    @field_validator("github_api_base", "gitlab_api_base", "dashboard_base_url", mode="before")
    @classmethod
    def _strip_trailing_slash(cls, value: Any) -> str:
        return str(value or "").strip().rstrip("/")

    @field_validator("rbac", mode="before")
    @classmethod
    def _validate_rbac(cls, value: Any) -> dict[str, str]:
        return _normalize_rbac_mapping(value)

    def get_github_webhook_secret(self) -> str:
        """Read the GitHub webhook HMAC secret strictly from the configured environment variable."""
        return os.environ.get(self.webhook_secret_env, "")

    def get_gitlab_webhook_token(self) -> str:
        """Read the GitLab webhook secret token strictly from the configured environment variable."""
        return os.environ.get(self.gitlab_token_env, "")

    def get_github_token(self) -> str:
        """Read the GitHub API token strictly from the configured environment variable."""
        return os.environ.get(self.github_token_env, "")

    def get_gitlab_api_token(self) -> str:
        """Read the GitLab API token from GITLAB_API_TOKEN or the configured gitlab_token_env."""
        return os.environ.get(self.gitlab_api_token_env, "") or os.environ.get(
            self.gitlab_token_env, ""
        )

    def get_github_api_base(self) -> str:
        """Return GitHub API base URL, honoring GITHUB_API_URL env override."""
        env_url = os.environ.get("GITHUB_API_URL", "").strip().rstrip("/")
        return env_url or self.github_api_base

    def get_gitlab_api_base(self) -> str:
        """Return GitLab API base URL, honoring GITLAB_API_URL env override."""
        env_url = os.environ.get("GITLAB_API_URL", "").strip().rstrip("/")
        return env_url or self.gitlab_api_base

    def get_timeout_seconds(self) -> float:
        """Return bot analysis timeout in seconds, honoring DOCGRAPH_BOT_TIMEOUT_SECONDS."""
        raw = os.environ.get("DOCGRAPH_BOT_TIMEOUT_SECONDS", "").strip()
        if raw:
            try:
                val = float(raw)
                if val > 0:
                    return val
            except ValueError:
                pass
        return self.timeout_seconds

    def load_rbac_map(self, repo_path: Path | str | None = None) -> dict[str, str]:
        """Return merged user -> role mapping from config.rbac, config/rbac.yaml, and DOCGRAPH_BOT_ROLES."""
        merged: dict[str, str] = {}

        candidates: list[Path] = []
        if self.rbac_path:
            p = Path(self.rbac_path)
            candidates.append(p)
            if repo_path is not None and not p.is_absolute():
                candidates.append(Path(repo_path) / p)
        if repo_path is not None:
            candidates.append(Path(repo_path) / "config" / "rbac.yaml")
        candidates.append(Path("config") / "rbac.yaml")

        for candidate in candidates:
            if candidate.is_file():
                try:
                    loaded = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
                except Exception:
                    continue
                merged.update(_normalize_rbac_mapping(loaded))
                break

        merged.update(self.rbac)

        env_roles_raw = os.environ.get("DOCGRAPH_BOT_ROLES", "").strip()
        if env_roles_raw:
            try:
                parsed_env = json.loads(env_roles_raw)
                merged.update(_normalize_rbac_mapping(parsed_env))
            except Exception:
                pass

        return merged

    def resolve_user_role(
        self,
        username: str | None,
        repo_path: Path | str | None = None,
    ) -> str:
        """Resolve a user's RBAC role ('writer', 'lead', or 'admin'; unknown defaults to 'writer')."""
        user_key = str(username or "").strip().lower()
        if not user_key:
            return RBACRole.WRITER.value
        rbac_map = self.load_rbac_map(repo_path=repo_path)
        role = rbac_map.get(user_key, RBACRole.WRITER.value)
        return role if role in _VALID_ROLES else RBACRole.WRITER.value

    def is_role_authorized(self, role: str, changed_file_count: int = 0) -> bool:
        """Return True if role is permitted to approve changes for the PR's file count."""
        norm = str(role or "").strip().lower()
        if changed_file_count > self.max_pr_files:
            return norm == RBACRole.ADMIN.value
        return norm in {RBACRole.LEAD.value, RBACRole.ADMIN.value}


def load_bot_config(
    path: Path | str | None = None,
    repo_path: Path | str | None = None,
) -> BotConfig:
    """Load BotConfig from YAML, falling back to config/bot.yaml(.example) or defaults."""
    target: Path | None = None
    if path is not None:
        target = Path(path)
        if not target.exists():
            raise FileNotFoundError(f"Bot config file not found: '{target}'")
    else:
        candidates: list[Path] = []
        if repo_path is not None:
            rp = Path(repo_path)
            candidates.extend([rp / "config" / "bot.yaml", rp / "config" / "bot.yaml.example"])
        candidates.extend([Path("config") / "bot.yaml", Path("config") / "bot.yaml.example"])
        for candidate in candidates:
            if candidate.is_file():
                target = candidate
                break

    if target is None:
        return BotConfig()

    loaded = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    if not isinstance(loaded, dict):
        raise ValueError(f"Bot config file '{target}' must contain a YAML mapping.")
    return BotConfig.model_validate(loaded)
