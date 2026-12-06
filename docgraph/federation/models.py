"""Pydantic data models and helpers for DocGraph V2.4 multi-repository federation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from docgraph.graph.models import (
    make_federated_node_key,
    make_node_key,
    normalize_path,
    parse_federated_node_key,
)
from docgraph.placement.models import ApprovalRequiredError

ATOMIC_UNSUPPORTED_WARNING = "Atomic multi-repo merge not supported in V2.4, merge in order shown"
PARTIAL_FAILURE_WARNING = "PR 1 merged, PR 2 failed - manual rollback needed"
MAX_FILES_PER_PR = 50


class _DictAccessMixin:
    """Allow dict-style lookup on Pydantic models for ergonomic caller access."""

    def __getitem__(self, key: str) -> Any:
        if hasattr(self, key):
            return getattr(self, key)
        raise KeyError(key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and hasattr(self, key)


class RepoConfig(_DictAccessMixin, BaseModel):
    """Configuration entry describing a single repository in a DocGraph federation."""

    name: str
    path: str
    url: str = ""
    dashboard_url: str = ""
    db_path: str | None = None

    def resolved_path(self) -> Path:
        """Return the repository root Path."""
        return Path(self.path)

    def resolved_db_path(self) -> Path:
        """Return the SQLite GraphStore path for this repository."""
        if self.db_path:
            return Path(self.db_path)
        return Path(self.path) / ".docgraph" / "docgraph.db"

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class FederatedNode(_DictAccessMixin, BaseModel):
    """Topic or map node enriched with repository identity and federated keys."""

    repo: str
    file_path: str
    product: str = ""
    version: str = ""
    node_key: str
    federated_key: str
    key: str = ""
    id: str = ""
    title: str = ""
    status: str = ""
    node_type: str = "topic"
    repo_url: str = ""
    repo_dashboard_url: str = ""
    short_ref: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class FederatedEdge(_DictAccessMixin, BaseModel):
    """Graph edge connecting two nodes within or across repositories."""

    source: str
    target: str
    source_repo: str
    target_repo: str
    edge_type: str
    cross_repo: bool = False
    source_file: str = ""
    target_file: str = ""
    target_element_id: str = ""
    line: int = 0
    resolution_rule: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class PRStepPlan(_DictAccessMixin, BaseModel):
    """Per-repository PR step inside a coordinated multi-repo PR plan."""

    step_number: int
    repo: str
    files: list[str] = Field(default_factory=list)
    file_count: int = 0
    batches: list[dict[str, Any]] = Field(default_factory=list)
    status: str = "pending"
    branch_name: str = ""
    pr_url: str = ""
    commit_sha: str = ""
    error: str = ""
    depends_on: list[str] = Field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class MultiRepoPRPlan(_DictAccessMixin, BaseModel):
    """Coordinated multi-repository PR plan (non-atomic; ordered by dependency)."""

    plan_id: str
    change_id: str = ""
    target_topic: str = ""
    target_repo: str = ""
    change_type: str = ""
    repo_files: dict[str, list[str]] = Field(default_factory=dict)
    repo_counts: dict[str, int] = Field(default_factory=dict)
    order: list[str] = Field(default_factory=list)
    pr_steps: list[PRStepPlan] = Field(default_factory=list)
    step_statuses: dict[str, str] = Field(default_factory=dict)
    total_prs: int = 0
    atomic: bool = False
    warning: str = ATOMIC_UNSUPPORTED_WARNING

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class MultiRepoStepResult(_DictAccessMixin, BaseModel):
    """Result of executing PR creation for a single repository step."""

    plan_id: str
    repo: str
    step_number: int = 1
    status: str = "created"
    files: list[str] = Field(default_factory=list)
    file_count: int = 0
    batches: list[dict[str, Any]] = Field(default_factory=list)
    pr_url: str = ""
    branch_name: str = ""
    commit_sha: str = ""
    dry_run: bool = False
    partial_failure: bool = False
    warning: str = ""
    error: str = ""
    rollback_steps: list[str] = Field(default_factory=list)
    step_statuses: dict[str, str] = Field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def format_federated_ref(
    repo: str,
    topic_id: str = "",
    file_path: str = "",
) -> str:
    """Return a concise federated reference label such as ``repo:topic_id``."""
    norm_repo = (repo or "default").strip() or "default"
    ident = (topic_id or "").strip() or normalize_path(file_path)
    return f"{norm_repo}:{ident}" if ident else norm_repo


def node_key_metadata(
    node: dict[str, Any] | FederatedNode | str,
    repo: str = "default",
) -> dict[str, str]:
    """Extract canonical federated key metadata (repo, file_path, product, version, keys)."""
    if isinstance(node, str):
        parsed_repo, file_path, product, version = parse_federated_node_key(node)
        eff_repo = parsed_repo if ":" in node else (repo or "default").strip() or "default"
        v1_key = make_node_key(file_path, product=product, version=version)
        fed_key = make_federated_node_key(eff_repo, file_path, product=product, version=version)
        return {
            "repo": eff_repo,
            "file_path": file_path,
            "product": product,
            "version": version,
            "node_key": v1_key,
            "federated_key": fed_key,
            "short_ref": format_federated_ref(eff_repo, file_path=file_path),
        }

    data = node.model_dump(mode="json") if isinstance(node, BaseModel) else dict(node)
    eff_repo = str(data.get("repo") or repo or "default").strip() or "default"
    file_path = normalize_path(str(data.get("file_path") or ""))
    product = str(data.get("product") or "").strip()
    version = str(data.get("version") or "").strip()
    v1_key = str(data.get("node_key") or make_node_key(file_path, product=product, version=version))
    fed_key = str(
        data.get("federated_key")
        or make_federated_node_key(eff_repo, file_path, product=product, version=version)
    )
    topic_id = str(data.get("id") or "").strip()
    return {
        "repo": eff_repo,
        "file_path": file_path,
        "product": product,
        "version": version,
        "node_key": v1_key,
        "federated_key": fed_key,
        "short_ref": format_federated_ref(eff_repo, topic_id=topic_id, file_path=file_path),
    }


__all__ = [
    "ATOMIC_UNSUPPORTED_WARNING",
    "ApprovalRequiredError",
    "FederatedEdge",
    "FederatedNode",
    "MAX_FILES_PER_PR",
    "MultiRepoPRPlan",
    "MultiRepoStepResult",
    "PARTIAL_FAILURE_WARNING",
    "PRStepPlan",
    "RepoConfig",
    "format_federated_ref",
    "node_key_metadata",
]
