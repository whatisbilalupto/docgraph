"""In-memory topic presence tracking (no Redis, no WebSockets)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any

_PRESENCE_LOCK = Lock()
_PRESENCE: dict[tuple[str, str], dict[str, Any]] = {}


def set_presence(
    topic_id: str,
    user: str,
    *,
    status: str = "viewing",
    ttl_seconds: int = 300,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record or refresh in-memory presence for a user on topic_id."""
    if not str(topic_id).strip():
        raise ValueError("topic_id is required")
    if not str(user).strip():
        raise ValueError("user is required")

    ts = now or datetime.now(timezone.utc)
    expires = ts + timedelta(seconds=max(1, int(ttl_seconds)))
    entry = {
        "topic_id": str(topic_id).strip(),
        "user": str(user).strip(),
        "status": str(status or "viewing").strip(),
        "updated_at": ts.isoformat(),
        "expires_at": expires.isoformat(),
    }
    with _PRESENCE_LOCK:
        _PRESENCE[(entry["topic_id"], entry["user"])] = entry
    return dict(entry)


def get_presence(
    topic_id: str | None = None,
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Return active non-expired presence entries, optionally filtered by topic_id."""
    ts = now or datetime.now(timezone.utc)
    active: list[dict[str, Any]] = []
    expired_keys: list[tuple[str, str]] = []

    with _PRESENCE_LOCK:
        for key, entry in _PRESENCE.items():
            exp_dt = datetime.fromisoformat(entry["expires_at"])
            if exp_dt <= ts:
                expired_keys.append(key)
                continue
            if topic_id is None or entry["topic_id"] == str(topic_id).strip():
                active.append(dict(entry))
        for k in expired_keys:
            _PRESENCE.pop(k, None)

    return sorted(active, key=lambda e: (e["topic_id"], e["user"]))


def clear_presence(topic_id: str | None = None, user: str | None = None) -> int:
    """Clear presence entries matching topic_id and/or user (or all if omitted)."""
    with _PRESENCE_LOCK:
        if topic_id is None and user is None:
            cnt = len(_PRESENCE)
            _PRESENCE.clear()
            return cnt
        to_remove = [
            k
            for k in _PRESENCE
            if (topic_id is None or k[0] == str(topic_id).strip())
            and (user is None or k[1] == str(user).strip())
        ]
        for k in to_remove:
            _PRESENCE.pop(k, None)
        return len(to_remove)
