"""DocGraph V2.4 Multi-Repository Federation package."""

from docgraph.federation.models import (
    ATOMIC_UNSUPPORTED_WARNING,
    ApprovalRequiredError,
    FederatedEdge,
    FederatedNode,
    MAX_FILES_PER_PR,
    MultiRepoPRPlan,
    MultiRepoStepResult,
    PARTIAL_FAILURE_WARNING,
    PRStepPlan,
    RepoConfig,
    format_federated_ref,
    node_key_metadata,
)
from docgraph.federation.registry import (
    FederationRegistry,
    execute_multi_repo_pr_step,
    load_repos_config,
    plan_multi_repo_pr,
)

__all__ = [
    "ATOMIC_UNSUPPORTED_WARNING",
    "ApprovalRequiredError",
    "FederatedEdge",
    "FederatedNode",
    "FederationRegistry",
    "MAX_FILES_PER_PR",
    "MultiRepoPRPlan",
    "MultiRepoStepResult",
    "PARTIAL_FAILURE_WARNING",
    "PRStepPlan",
    "RepoConfig",
    "execute_multi_repo_pr_step",
    "format_federated_ref",
    "load_repos_config",
    "node_key_metadata",
    "plan_multi_repo_pr",
]
