"""DocGraph v4 self-updating automations, self-heal pipelines, and cron scheduler."""

from __future__ import annotations

from docgraph.automations.code_graph import resolve_docs_for_symbols
from docgraph.automations.models import (
    ApprovalRequiredError,
    AutomationConfig,
    AutomationRunResult,
    RunStatus,
    TriggerType,
)
from docgraph.automations.pipelines import (
    approve_automation_run,
    execute_automation,
    reject_automation_run,
    run_changelog_generation,
    run_self_heal_from_feedback,
    run_update_from_code,
)
from docgraph.automations.scheduler import get_due_automations, matches_cron
from docgraph.automations.store import AutomationStore

__all__ = [
    "ApprovalRequiredError",
    "AutomationConfig",
    "AutomationRunResult",
    "AutomationStore",
    "RunStatus",
    "TriggerType",
    "approve_automation_run",
    "execute_automation",
    "get_due_automations",
    "matches_cron",
    "reject_automation_run",
    "resolve_docs_for_symbols",
    "run_changelog_generation",
    "run_self_heal_from_feedback",
    "run_update_from_code",
]
