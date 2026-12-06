"""DocGraph Collaboration package: comments, in-memory presence, and TTL locks."""

from docgraph.collab.comments import add_comment, list_comments, resolve_comment
from docgraph.collab.locks import (
    DEFAULT_LOCK_TTL_SECONDS,
    acquire_lock,
    is_locked,
    release_lock,
)
from docgraph.collab.presence import clear_presence, get_presence, set_presence

__all__ = [
    "DEFAULT_LOCK_TTL_SECONDS",
    "acquire_lock",
    "add_comment",
    "clear_presence",
    "get_presence",
    "is_locked",
    "list_comments",
    "release_lock",
    "resolve_comment",
    "set_presence",
]
