"""Semantic embedding, SQLite vector similarity, duplicate detection, and placement package."""

from docgraph.semantic.embeddings import (
    cosine_similarity,
    embed_topic,
    find_semantic_duplicates,
    load_embeddings_config,
    reindex_embeddings,
    suggest_placement_semantic,
)
from docgraph.semantic.models import (
    DuplicatePair,
    DuplicatesResult,
    EmbeddingsConfig,
    ReindexResult,
)

__all__ = [
    "DuplicatePair",
    "DuplicatesResult",
    "EmbeddingsConfig",
    "ReindexResult",
    "cosine_similarity",
    "embed_topic",
    "find_semantic_duplicates",
    "load_embeddings_config",
    "reindex_embeddings",
    "suggest_placement_semantic",
]
