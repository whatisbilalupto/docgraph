"""DocGraph GraphRAG package: FTS5/LIKE indexing, graph retrieval, and extractive answering."""

from docgraph.rag.answer import answer
from docgraph.rag.index import build_index, supports_fts5
from docgraph.rag.retriever import retrieve

__all__ = [
    "answer",
    "build_index",
    "retrieve",
    "supports_fts5",
]
