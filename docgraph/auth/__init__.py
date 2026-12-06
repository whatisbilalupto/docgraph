"""DocGraph V2 RBAC and approval workflow governance package."""

from docgraph.auth.models import (
    ApprovalDecisionResult,
    ApprovalRecord,
    ChangeWorkflow,
    Role,
    WorkflowStatus,
)
from docgraph.auth.rbac import (
    check_approval_permission,
    create_or_update_workflow,
    ensure_rbac_tables,
    format_approval_chain,
    get_approval_chain,
    load_rbac_config,
    resolve_user_role,
    submit_approval,
    submit_rejection,
)

__all__ = [
    "ApprovalDecisionResult",
    "ApprovalRecord",
    "ChangeWorkflow",
    "Role",
    "WorkflowStatus",
    "check_approval_permission",
    "create_or_update_workflow",
    "ensure_rbac_tables",
    "format_approval_chain",
    "get_approval_chain",
    "load_rbac_config",
    "resolve_user_role",
    "submit_approval",
    "submit_rejection",
]
