"""DocGraph GraphRAG package: FTS5/LIKE indexing, graph retrieval, and extractive answering."""

from docgraph.rag.answer import answer, ask_with_logging, list_ask_gaps
from docgraph.rag.index import build_index, supports_fts5
from docgraph.rag.retriever import retrieve

__all__ = [
    "answer",
    "ask_with_logging",
    "build_index",
    "list_ask_gaps",
    "retrieve",
    "supports_fts5",
]
