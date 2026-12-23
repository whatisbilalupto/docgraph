"""SQLite knowledge graph storage and query package."""

from docgraph.graph.migrate import V4_TABLES, MigrationResult, migrate_to_v4, migrate_v1_to_v2
from docgraph.graph.models import (
    EdgeType,
    make_federated_node_key,
    make_node_key,
    normalize_path,
    parse_federated_node_key,
)
from docgraph.graph.remote import GraphBackend, RemoteGraphStore, open_graph_store
from docgraph.graph.store import GraphStore

__all__ = [
    "EdgeType",
    "GraphBackend",
    "GraphStore",
    "MigrationResult",
    "RemoteGraphStore",
    "V4_TABLES",
    "make_federated_node_key",
    "make_node_key",
    "migrate_to_v4",
    "migrate_v1_to_v2",
    "normalize_path",
    "open_graph_store",
    "parse_federated_node_key",
]
