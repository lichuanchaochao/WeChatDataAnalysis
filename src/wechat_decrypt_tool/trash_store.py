"""Reversible soft-delete trash store for chat sessions & history messages.

Strictly adheres to the local read-only boundary: never modifies or deletes rows in
decrypted WeChat SQLite databases. Instead, stores soft-deleted sessions and optional
message-clear watermarks in `ai.sqlite3` (`chat_trash` table), allowing lossless
restoration of either the contact only OR both the contact and its chat history.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

from .app_paths import get_output_databases_dir


def _db_path(root: Path | None = None) -> Path:
    base = Path(root) if root is not None else get_output_databases_dir()
    base.mkdir(parents=True, exist_ok=True)
    return base / "ai.sqlite3"


def _connect(root: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(_db_path(root)), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    _ensure_schema(conn)
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS chat_trash (
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            avatar TEXT NOT NULL DEFAULT '',
            is_group INTEGER NOT NULL DEFAULT 0,
            clear_messages INTEGER NOT NULL DEFAULT 0,
            hidden_before_ts INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'trashed',
            deleted_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (account, username)
        );
        CREATE INDEX IF NOT EXISTS idx_chat_trash_acc_status
            ON chat_trash(account, status, deleted_at DESC);
        """
    )


def _row_to_item(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "account": row["account"],
        "username": row["username"],
        "displayName": row["display_name"] or row["username"],
        "avatar": row["avatar"] or "",
        "isGroup": bool(row["is_group"]),
        "clearMessages": bool(row["clear_messages"]),
        "hiddenBeforeTs": int(row["hidden_before_ts"] or 0),
        "status": row["status"],
        "deletedAt": int(row["deleted_at"] or 0),
        "updatedAt": int(row["updated_at"] or 0),
    }


def trash_session(
    account: str,
    username: str,
    *,
    display_name: str = "",
    avatar: str = "",
    is_group: bool = False,
    clear_messages: bool = False,
    now_ts: int | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    u = str(username or "").strip()
    if not u:
        raise ValueError("username 不能为空")
    now = int(now_ts or time.time())
    hidden_before = now if clear_messages else 0
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO chat_trash (
                account, username, display_name, avatar, is_group,
                clear_messages, hidden_before_ts, status, deleted_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 'trashed', ?, ?)
            ON CONFLICT(account, username) DO UPDATE SET
                display_name=CASE WHEN excluded.display_name != '' THEN excluded.display_name ELSE chat_trash.display_name END,
                avatar=CASE WHEN excluded.avatar != '' THEN excluded.avatar ELSE chat_trash.avatar END,
                is_group=excluded.is_group,
                clear_messages=excluded.clear_messages,
                hidden_before_ts=excluded.hidden_before_ts,
                status='trashed',
                deleted_at=excluded.deleted_at,
                updated_at=excluded.updated_at
            """,
            (
                account,
                u,
                str(display_name or u).strip(),
                str(avatar or "").strip(),
                1 if (is_group or u.endswith("@chatroom")) else 0,
                1 if clear_messages else 0,
                hidden_before,
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM chat_trash WHERE account=? AND username=?", (account, u)).fetchone()
    return _row_to_item(row)


def list_trash_items(account: str, root: Path | None = None) -> list[dict[str, Any]]:
    with _connect(root) as conn:
        rows = conn.execute(
            "SELECT * FROM chat_trash WHERE account=? AND status='trashed' ORDER BY deleted_at DESC",
            (account,),
        ).fetchall()
    return [_row_to_item(r) for r in rows]


def restore_session(
    account: str,
    username: str,
    *,
    restore_messages: bool = True,
    now_ts: int | None = None,
    root: Path | None = None,
) -> dict[str, Any] | None:
    u = str(username or "").strip()
    now = int(now_ts or time.time())
    with _connect(root) as conn:
        row = conn.execute("SELECT * FROM chat_trash WHERE account=? AND username=?", (account, u)).fetchone()
        if not row:
            return None
        if restore_messages:
            # 恢复联系人 + 恢复全部聊天记录：直接清除软删除记录
            conn.execute("DELETE FROM chat_trash WHERE account=? AND username=?", (account, u))
            conn.commit()
            item = _row_to_item(row)
            item["status"] = "restored_full"
            item["hiddenBeforeTs"] = 0
            return item
        # 仅恢复联系人到聊天界面，不恢复历史消息（保留/设定时间水位线隐藏旧消息）
        watermark = int(row["hidden_before_ts"] or 0) or int(row["deleted_at"] or 0) or now
        conn.execute(
            "UPDATE chat_trash SET status='restored_cleared', hidden_before_ts=?, updated_at=? WHERE account=? AND username=?",
            (watermark, now, account, u),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM chat_trash WHERE account=? AND username=?", (account, u)).fetchone()
    return _row_to_item(updated)


def purge_trash_item(account: str, username: str, root: Path | None = None) -> bool:
    """Remove entry from recycle bin UI (marks purged_hidden so exited groups stay hidden)."""
    u = str(username or "").strip()
    now = int(time.time())
    with _connect(root) as conn:
        cur = conn.execute(
            "UPDATE chat_trash SET status='purged_hidden', updated_at=? WHERE account=? AND username=?",
            (now, account, u),
        )
        conn.commit()
        return cur.rowcount > 0


def get_hidden_session_usernames(account: str, root: Path | None = None) -> set[str]:
    with _connect(root) as conn:
        rows = conn.execute(
            "SELECT username FROM chat_trash WHERE account=? AND status IN ('trashed', 'purged_hidden')",
            (account,),
        ).fetchall()
    return {str(r["username"]) for r in rows}


def get_cleared_before_ts(account: str, username: str, root: Path | None = None) -> int:
    with _connect(root) as conn:
        row = conn.execute(
            "SELECT hidden_before_ts, status FROM chat_trash WHERE account=? AND username=?",
            (account, str(username or "").strip()),
        ).fetchone()
    if not row:
        return 0
    if row["status"] in {"restored_cleared", "trashed", "purged_hidden"}:
        return int(row["hidden_before_ts"] or 0)
    return 0
