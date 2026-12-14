from __future__ import annotations

import time
from typing import Any

from .messages import read_messages


def read_recent_messages_list(
    account: str,
    username: str,
    count: int = 300,
    start: int | None = None,
    end: int | None = None,
) -> list[dict[str, Any]]:
    """Safe wrapper around ai.messages.read_messages returning a normalized message list.

    Fixes two pitfalls when calling read_messages directly:
    1. Passing count with end=None raises TypeError in iter_message_pages.
    2. read_messages returns a dict {"messages": [...]}, not a list.
    Also normalizes `is_self` from `media.isSent` / `sender_id` so Persona and Copilot
    can reliably distinguish my messages vs the other party's messages.
    """
    safe_count = max(1, min(1000, int(count)))
    safe_end = int(end) if end is not None else int(time.time()) + 60
    result = read_messages(account, username, start=start, end=safe_end, count=safe_count)
    raw_list: list[Any]
    if isinstance(result, dict):
        raw_list = result.get("messages") or []
    elif isinstance(result, list):
        raw_list = result
    else:
        raw_list = []

    acc_norm = str(account or "").strip()
    normalized: list[dict[str, Any]] = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        media = item.get("media") if isinstance(item.get("media"), dict) else {}
        if "is_self" in item and item["is_self"] is not None:
            is_self = bool(item["is_self"])
        elif "isSent" in media and media["isSent"] is not None:
            is_self = bool(media["isSent"])
        else:
            sender_id = str(item.get("sender_id") or item.get("sender") or "").strip()
            is_self = bool(acc_norm and sender_id == acc_norm)

        row = dict(item)
        row["is_self"] = is_self
        normalized.append(row)
    return normalized
