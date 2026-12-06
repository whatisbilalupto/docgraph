"""DocGraph Auto-Fix package: confidence-gated link repair and XML normalizers."""

from docgraph.autofix.fixer import fix_broken_link, list_autofix_history, log_autofix
from docgraph.autofix.normalizer import (
    fix_empty_topics,
    fix_heading_hierarchy,
    normalize_whitespace,
)

__all__ = [
    "fix_broken_link",
    "fix_empty_topics",
    "fix_heading_hierarchy",
    "list_autofix_history",
    "log_autofix",
    "normalize_whitespace",
]
