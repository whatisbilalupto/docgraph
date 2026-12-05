"""New topic placement, duplicate detection, orphan discovery, and map insertion package."""

from docgraph.placement.engine import (
    compute_text_similarity,
    extract_topic_entities,
    find_orphans,
    insert_topicref,
    suggest_placement,
)
from docgraph.placement.models import (
    ApprovalRequiredError,
    DuplicateMatch,
    InsertResult,
    MapSuggestion,
    OrphanTopic,
    PlacementProposal,
)

__all__ = [
    "ApprovalRequiredError",
    "DuplicateMatch",
    "InsertResult",
    "MapSuggestion",
    "OrphanTopic",
    "PlacementProposal",
    "compute_text_similarity",
    "extract_topic_entities",
    "find_orphans",
    "insert_topicref",
    "suggest_placement",
]
