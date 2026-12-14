from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from .app_paths import get_output_dir

_COPILOT_LOCK = threading.RLock()

VALID_STATUSES = {"pending_reply", "waiting_other", "follow_up", "snoozed", "done"}
VALID_PRIORITIES = {"high", "normal", "low"}
VALID_STAGES = {"", "初次咨询", "报价中", "待签约", "售后", "熟人"}
VALID_PROMISE_STATUSES = {"pending_confirm", "active", "done", "dismissed"}

_PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")
_IDCARD_RE = re.compile(r"(?<!\d)([1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx])(?!\d)")
_BANK_RE = re.compile(r"(?<!\d)(\d{16,19})(?!\d)")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PLACEHOLDER_RE = re.compile(r"\[待填(?:[:：]\s*([^\]]+))?\]")


def _db_path(root: Optional[Path] = None) -> Path:
    base = Path(root) if root is not None else (get_output_dir() / "ai")
    base.mkdir(parents=True, exist_ok=True)
    return base / "ai.sqlite3"


def _connect(root: Optional[Path] = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(_db_path(root)), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS copilot_session_states (
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending_reply',
            snooze_reason TEXT NOT NULL DEFAULT '',
            priority TEXT NOT NULL DEFAULT 'normal',
            stage TEXT NOT NULL DEFAULT '',
            focus_group INTEGER NOT NULL DEFAULT 0,
            last_handled_msg_time INTEGER NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL,
            PRIMARY KEY (account, username)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS copilot_promises (
            id TEXT PRIMARY KEY,
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            owner TEXT NOT NULL DEFAULT 'me',
            content TEXT NOT NULL,
            due_at INTEGER NOT NULL DEFAULT 0,
            quote TEXT NOT NULL DEFAULT '',
            anchor_id TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending_confirm',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_copilot_promises_acc ON copilot_promises(account, status, due_at)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS copilot_draft_cache (
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            intent_key TEXT NOT NULL,
            last_msg_time INTEGER NOT NULL DEFAULT 0,
            payload_json TEXT NOT NULL,
            created_at REAL NOT NULL,
            PRIMARY KEY (account, username, intent_key)
        )
        """
    )
    return conn


def redact_sensitive_text(text: str) -> str:
    """Redact phone numbers, ID cards, bank cards, and emails before sending context to cloud LLMs."""
    s = str(text or "")
    if not s:
        return s
    s = _IDCARD_RE.sub("[证件号]", s)
    s = _BANK_RE.sub("[卡号]", s)
    s = _PHONE_RE.sub("[手机号]", s)
    s = _EMAIL_RE.sub("[邮箱]", s)
    return s


def extract_placeholders(text: str) -> list[dict[str, str]]:
    """Extract [待填: xxx] placeholders from a draft so the UI can intercept copy until filled."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for m in _PLACEHOLDER_RE.finditer(str(text or "")):
        raw = m.group(0)
        if raw in seen:
            continue
        seen.add(raw)
        label = str(m.group(1) or "待补充信息").strip()
        out.append({"token": raw, "label": label})
    return out


def format_wait_duration(seconds: int) -> str:
    sec = max(0, int(seconds))
    if sec < 60:
        return "刚刚"
    if sec < 3600:
        return f"{sec // 60} 分钟"
    if sec < 86400:
        return f"{sec // 3600} 小时"
    days = sec // 86400
    rem_hours = (sec % 86400) // 3600
    return f"{days} 天 {rem_hours} 小时" if rem_hours else f"{days} 天"


def get_session_states_map(account: str, *, root: Optional[Path] = None) -> dict[str, dict[str, Any]]:
    acc = str(account or "").strip()
    if not acc:
        return {}
    with _COPILOT_LOCK:
        conn = _connect(root)
        try:
            rows = conn.execute(
                "SELECT * FROM copilot_session_states WHERE account = ?",
                (acc,),
            ).fetchall()
            out: dict[str, dict[str, Any]] = {}
            for r in rows:
                uname = str(r["username"])
                out[uname] = {
                    "account": str(r["account"]),
                    "username": uname,
                    "status": str(r["status"] or "pending_reply"),
                    "snoozeReason": str(r["snooze_reason"] or ""),
                    "priority": str(r["priority"] or "normal"),
                    "stage": str(r["stage"] or ""),
                    "focusGroup": bool(r["focus_group"]),
                    "lastHandledMsgTime": int(r["last_handled_msg_time"] or 0),
                    "updatedAt": float(r["updated_at"] or 0),
                }
            return out
        finally:
            conn.close()


def upsert_session_state(
    account: str,
    username: str,
    *,
    status: Optional[str] = None,
    snooze_reason: Optional[str] = None,
    priority: Optional[str] = None,
    stage: Optional[str] = None,
    focus_group: Optional[bool] = None,
    last_handled_msg_time: Optional[int] = None,
    root: Optional[Path] = None,
) -> dict[str, Any]:
    acc = str(account or "").strip()
    uname = str(username or "").strip()
    if not acc or not uname:
        raise ValueError("缺少账号或会话标识。")
    now = time.time()
    with _COPILOT_LOCK:
        conn = _connect(root)
        try:
            existing = conn.execute(
                "SELECT * FROM copilot_session_states WHERE account = ? AND username = ?",
                (acc, uname),
            ).fetchone()
            cur_status = str(existing["status"]) if existing else "pending_reply"
            cur_reason = str(existing["snooze_reason"]) if existing else ""
            cur_prio = str(existing["priority"]) if existing else "normal"
            cur_stage = str(existing["stage"]) if existing else ""
            cur_focus = bool(existing["focus_group"]) if existing else False
            cur_handled = int(existing["last_handled_msg_time"]) if existing else 0

            next_status = status if (status in VALID_STATUSES) else cur_status
            next_reason = str(snooze_reason)[:200] if snooze_reason is not None else cur_reason
            next_prio = priority if (priority in VALID_PRIORITIES) else cur_prio
            next_stage = str(stage)[:40] if stage is not None else cur_stage
            next_focus = bool(focus_group) if focus_group is not None else cur_focus
            next_handled = int(last_handled_msg_time) if last_handled_msg_time is not None else cur_handled

            conn.execute(
                """
                INSERT INTO copilot_session_states
                    (account, username, status, snooze_reason, priority, stage, focus_group, last_handled_msg_time, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(account, username) DO UPDATE SET
                    status = excluded.status,
                    snooze_reason = excluded.snooze_reason,
                    priority = excluded.priority,
                    stage = excluded.stage,
                    focus_group = excluded.focus_group,
                    last_handled_msg_time = excluded.last_handled_msg_time,
                    updated_at = excluded.updated_at
                """,
                (acc, uname, next_status, next_reason, next_prio, next_stage, int(next_focus), next_handled, now),
            )
            conn.commit()
            return {
                "account": acc,
                "username": uname,
                "status": next_status,
                "snoozeReason": next_reason,
                "priority": next_prio,
                "stage": next_stage,
                "focusGroup": next_focus,
                "lastHandledMsgTime": next_handled,
                "updatedAt": now,
            }
        finally:
            conn.close()


def _row_to_promise(r: sqlite3.Row) -> dict[str, Any]:
    due = int(r["due_at"] or 0)
    return {
        "id": str(r["id"]),
        "account": str(r["account"]),
        "username": str(r["username"]),
        "displayName": str(r["display_name"] or r["username"]),
        "owner": str(r["owner"] or "me"),
        "content": str(r["content"]),
        "dueAt": due,
        "dueAtText": datetime.fromtimestamp(due).strftime("%Y-%m-%d %H:%M") if due > 0 else "",
        "quote": str(r["quote"] or ""),
        "anchorId": str(r["anchor_id"] or ""),
        "status": str(r["status"] or "pending_confirm"),
        "createdAt": float(r["created_at"] or 0),
        "updatedAt": float(r["updated_at"] or 0),
    }


def list_promises(account: str, *, status: Optional[str] = None, root: Optional[Path] = None) -> list[dict[str, Any]]:
    acc = str(account or "").strip()
    if not acc:
        return []
    with _COPILOT_LOCK:
        conn = _connect(root)
        try:
            if status and status in VALID_PROMISE_STATUSES:
                rows = conn.execute(
                    "SELECT * FROM copilot_promises WHERE account = ? AND status = ? ORDER BY CASE WHEN due_at > 0 THEN 0 ELSE 1 END, due_at ASC, created_at DESC",
                    (acc, status),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM copilot_promises WHERE account = ? AND status != 'dismissed' ORDER BY CASE status WHEN 'pending_confirm' THEN 0 WHEN 'active' THEN 1 ELSE 2 END, CASE WHEN due_at > 0 THEN 0 ELSE 1 END, due_at ASC, created_at DESC",
                    (acc,),
                ).fetchall()
            return [_row_to_promise(r) for r in rows]
        finally:
            conn.close()


def create_promise(
    account: str,
    username: str,
    content: str,
    *,
    display_name: str = "",
    owner: str = "me",
    due_at: int = 0,
    quote: str = "",
    anchor_id: str = "",
    status: str = "pending_confirm",
    root: Optional[Path] = None,
) -> dict[str, Any]:
    acc = str(account or "").strip()
    uname = str(username or "").strip()
    clean = str(content or "").strip()
    if not acc or not uname or not clean:
        raise ValueError("承诺内容与会话不能为空。")
    st = status if status in VALID_PROMISE_STATUSES else "pending_confirm"
    own = "other" if str(owner).strip().lower() == "other" else "me"
    now = time.time()
    pid = f"pr_{uuid.uuid4().hex[:12]}"
    with _COPILOT_LOCK:
        conn = _connect(root)
        try:
            conn.execute(
                """
                INSERT INTO copilot_promises
                    (id, account, username, display_name, owner, content, due_at, quote, anchor_id, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    acc,
                    uname,
                    str(display_name or uname)[:120],
                    own,
                    clean[:400],
                    int(due_at or 0),
                    str(quote or "")[:240],
                    str(anchor_id or "")[:120],
                    st,
                    now,
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM copilot_promises WHERE id = ?", (pid,)).fetchone()
            return _row_to_promise(row)
        finally:
            conn.close()


def update_promise(
    promise_id: str,
    *,
    status: Optional[str] = None,
    content: Optional[str] = None,
    due_at: Optional[int] = None,
    root: Optional[Path] = None,
) -> Optional[dict[str, Any]]:
    pid = str(promise_id or "").strip()
    if not pid:
        return None
    now = time.time()
    with _COPILOT_LOCK:
        conn = _connect(root)
        try:
            row = conn.execute("SELECT * FROM copilot_promises WHERE id = ?", (pid,)).fetchone()
            if row is None:
                return None
            sets = ["updated_at = ?"]
            params: list[Any] = [now]
            if status in VALID_PROMISE_STATUSES:
                sets.append("status = ?")
                params.append(status)
            if content is not None and str(content).strip():
                sets.append("content = ?")
                params.append(str(content).strip()[:400])
            if due_at is not None:
                sets.append("due_at = ?")
                params.append(int(due_at))
            params.append(pid)
            conn.execute(f"UPDATE copilot_promises SET {', '.join(sets)} WHERE id = ?", params)
            conn.commit()
            updated = conn.execute("SELECT * FROM copilot_promises WHERE id = ?", (pid,)).fetchone()
            return _row_to_promise(updated)
        finally:
            conn.close()


def delete_promise(promise_id: str, *, root: Optional[Path] = None) -> bool:
    pid = str(promise_id or "").strip()
    if not pid:
        return False
    with _COPILOT_LOCK:
        conn = _connect(root)
        try:
            cur = conn.execute("DELETE FROM copilot_promises WHERE id = ?", (pid,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def get_cached_draft(
    account: str,
    username: str,
    intent_key: str,
    current_last_msg_time: int,
    *,
    root: Optional[Path] = None,
) -> Optional[dict[str, Any]]:
    with _COPILOT_LOCK:
        conn = _connect(root)
        try:
            row = conn.execute(
                "SELECT * FROM copilot_draft_cache WHERE account = ? AND username = ? AND intent_key = ?",
                (account, username, intent_key),
            ).fetchone()
            if row is None:
                return None
            payload = json.loads(row["payload_json"] or "{}")
            cached_ts = int(row["last_msg_time"] or 0)
            payload["stale"] = bool(current_last_msg_time > cached_ts)
            payload["cachedLastMsgTime"] = cached_ts
            return payload
        except Exception:
            return None
        finally:
            conn.close()


def save_cached_draft(
    account: str,
    username: str,
    intent_key: str,
    last_msg_time: int,
    payload: dict[str, Any],
    *,
    root: Optional[Path] = None,
) -> None:
    now = time.time()
    with _COPILOT_LOCK:
        conn = _connect(root)
        try:
            conn.execute(
                """
                INSERT INTO copilot_draft_cache (account, username, intent_key, last_msg_time, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(account, username, intent_key) DO UPDATE SET
                    last_msg_time = excluded.last_msg_time,
                    payload_json = excluded.payload_json,
                    created_at = excluded.created_at
                """,
                (account, username, intent_key, int(last_msg_time), json.dumps(payload, ensure_ascii=False), now),
            )
            conn.commit()
        finally:
            conn.close()


def classify_followup_session(
    *,
    username: str,
    display_name: str,
    avatar: str,
    is_group: bool,
    last_msg_time: int,
    last_msg_is_self: bool,
    last_msg_text: str,
    last_self_time: int,
    last_other_time: int,
    state: Optional[dict[str, Any]],
    now_ts: int,
) -> Optional[dict[str, Any]]:
    """Classify a single session into 'need_reply' (真漏) or 'need_nudge' (该催) with human-readable reason."""
    st = state or {}
    status = str(st.get("status") or "")
    priority = str(st.get("priority") or "normal")
    stage = str(st.get("stage") or "")
    focus_group = bool(st.get("focusGroup", False))
    handled_ts = int(st.get("lastHandledMsgTime") or 0)

    # Groups are excluded by default unless explicitly marked as focus_group
    if is_group and not focus_group:
        return None
    if last_msg_time <= 0:
        return None
    # If snoozed and no newer message has arrived after snooze/handled timestamp
    if status == "snoozed" and last_msg_time <= handled_ts:
        return None

    wait_sec = max(0, now_ts - last_msg_time)

    # Tier 1: 对方最后发言 & 尚未处理 → 真漏（待我回复）
    if (not last_msg_is_self) and last_other_time > handled_ts:
        if status == "done" and last_other_time <= handled_ts:
            return None
        last_self_text = (
            datetime.fromtimestamp(last_self_time).strftime("%m-%d %H:%M") if last_self_time > 0 else "暂无历史回复"
        )
        reason = f"对方 {format_wait_duration(wait_sec)} 前发来消息，你最后回复在 {last_self_text}"
        return {
            "bucket": "need_reply",
            "username": username,
            "displayName": display_name or username,
            "avatar": avatar,
            "isGroup": is_group,
            "priority": priority,
            "stage": stage,
            "focusGroup": focus_group,
            "lastMsgTime": last_msg_time,
            "lastMsgTimeText": datetime.fromtimestamp(last_msg_time).strftime("%m-%d %H:%M"),
            "lastMsgText": str(last_msg_text or "")[:120],
            "waitSeconds": wait_sec,
            "waitText": format_wait_duration(wait_sec),
            "reason": reason,
        }

    # Tier 2: 我方最后发言 & 超过阈值对方仍未回 → 该催（自动在对方回复后取消）
    nudge_threshold = 4 * 3600 if priority == "high" else 24 * 3600
    if last_msg_is_self and wait_sec >= nudge_threshold and status not in {"done", "snoozed"}:
        reason = f"你 {format_wait_duration(wait_sec)} 前发出最后一条消息，对方尚未回复"
        return {
            "bucket": "need_nudge",
            "username": username,
            "displayName": display_name or username,
            "avatar": avatar,
            "isGroup": is_group,
            "priority": priority,
            "stage": stage,
            "focusGroup": focus_group,
            "lastMsgTime": last_msg_time,
            "lastMsgTimeText": datetime.fromtimestamp(last_msg_time).strftime("%m-%d %H:%M"),
            "lastMsgText": str(last_msg_text or "")[:120],
            "waitSeconds": wait_sec,
            "waitText": format_wait_duration(wait_sec),
            "reason": reason,
        }

    return None
