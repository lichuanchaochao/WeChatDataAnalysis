from __future__ import annotations

import json
import sqlite3
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .app_paths import get_output_dir

# ---------------------------------------------------------------------------
# Defaults & constants
# ---------------------------------------------------------------------------

ADAPTER_MODES = {"clipboard_only", "win_direct_ocr", "wecom_api"}

DEFAULT_TITLE_REGION: dict[str, float] = {
    "x_start_ratio": 0.30,
    "x_end_ratio": 0.68,
    "y_start_ratio": 0.02,
    "y_end_ratio": 0.10,
}

DEFAULT_GOVERNOR_CONFIG: dict[str, Any] = {
    "adapter_mode": "win_direct_ocr",
    "bound_pid": 0,
    "bound_hwnd": 0,
    "title_region": dict(DEFAULT_TITLE_REGION),
    "idle_yield_enabled": True,
    "idle_seconds": 5.0,
    "interval_min_seconds": 20.0,
    "interval_max_seconds": 60.0,
    "rest_every_n": 18,
    "rest_min_seconds": 180.0,
    "rest_max_seconds": 300.0,
    "per_chat_hourly": 6,
    "per_chat_daily": 30,
    "per_account_daily": 80,
    "quiet_hours_enabled": True,
    "quiet_start": "22:30",
    "quiet_end": "08:00",
    "failure_pause_threshold": 3,
    "active_conversation_skip_enabled": True,
    "active_conversation_skip_minutes": 120,
    "readback_timeout_seconds": 6.0,
    "ai_micro_variant_enabled": True,
    "wecom_api_base_url": "",
    "wecom_api_token": "",
    "wecom_corp_id": "",
}


class OutboxConflictError(ValueError):
    """Raised when the same operation_id is replayed with different account or args."""


def _db_path(root: Path | None = None) -> Path:
    base = Path(root) if root is not None else get_output_dir()
    path = base / "automation" / "automation.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _connect(root: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(_db_path(root)), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    _ensure_schema(conn)
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS automation_governor_config (
            account TEXT PRIMARY KEY,
            config_json TEXT NOT NULL DEFAULT '{}',
            updated_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS automation_account_state (
            account TEXT PRIMARY KEY,
            consecutive_failures INTEGER NOT NULL DEFAULT 0,
            circuit_open INTEGER NOT NULL DEFAULT 0,
            circuit_reason TEXT NOT NULL DEFAULT '',
            last_sent_at REAL NOT NULL DEFAULT 0,
            sends_since_rest INTEGER NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS automation_outbox (
            operation_id TEXT PRIMARY KEY,
            account TEXT NOT NULL,
            adapter TEXT NOT NULL DEFAULT '',
            target_username TEXT NOT NULL DEFAULT '',
            search_key TEXT NOT NULL DEFAULT '',
            target_title TEXT NOT NULL DEFAULT '',
            message_types_json TEXT NOT NULL DEFAULT '[]',
            content_preview TEXT NOT NULL DEFAULT '',
            args_digest TEXT NOT NULL DEFAULT '',
            state TEXT NOT NULL DEFAULT 'intent',
            adapter_result_json TEXT NOT NULL DEFAULT '{}',
            readback_msg_id INTEGER NOT NULL DEFAULT 0,
            error TEXT NOT NULL DEFAULT '',
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_outbox_account_time
            ON automation_outbox(account, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_outbox_account_target_time
            ON automation_outbox(account, target_username, created_at DESC);

        CREATE TABLE IF NOT EXISTS automation_jobs (
            id TEXT PRIMARY KEY,
            account TEXT NOT NULL,
            kind TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'draft',
            schedule_mode TEXT NOT NULL DEFAULT 'immediate',
            next_run_at REAL NOT NULL DEFAULT 0,
            ends_at REAL NOT NULL DEFAULT 0,
            config_json TEXT NOT NULL DEFAULT '{}',
            cursor_json TEXT NOT NULL DEFAULT '{}',
            attempts INTEGER NOT NULL DEFAULT 0,
            consecutive_failures INTEGER NOT NULL DEFAULT 0,
            paused_reason TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS automation_runs (
            id TEXT PRIMARY KEY,
            job_id TEXT NOT NULL,
            planned_at REAL NOT NULL DEFAULT 0,
            run_key TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending',
            started_at REAL NOT NULL DEFAULT 0,
            finished_at REAL NOT NULL DEFAULT 0,
            operation_id TEXT NOT NULL DEFAULT '',
            target_json TEXT NOT NULL DEFAULT '{}',
            result_json TEXT NOT NULL DEFAULT '{}',
            error TEXT NOT NULL DEFAULT '',
            UNIQUE(job_id, run_key)
        );

        CREATE TABLE IF NOT EXISTS contact_insights_state (
            account TEXT PRIMARY KEY,
            snapshot_json TEXT NOT NULL DEFAULT '{}',
            changes_json TEXT NOT NULL DEFAULT '[]',
            snapshot_source TEXT NOT NULL DEFAULT '',
            first_baseline_at INTEGER NOT NULL DEFAULT 0,
            last_refreshed_at INTEGER NOT NULL DEFAULT 0
        );
        """
    )


# ---------------------------------------------------------------------------
# Governor Config
# ---------------------------------------------------------------------------


def _sanitize_config(raw: dict[str, Any]) -> dict[str, Any]:
    cfg = dict(DEFAULT_GOVERNOR_CONFIG)
    cfg["title_region"] = dict(DEFAULT_TITLE_REGION)
    if not isinstance(raw, dict):
        return cfg
    for key, val in raw.items():
        if key not in DEFAULT_GOVERNOR_CONFIG:
            continue
        if key == "title_region" and isinstance(val, dict):
            region = dict(DEFAULT_TITLE_REGION)
            for rk in region:
                try:
                    v = float(val.get(rk, region[rk]))
                    region[rk] = max(0.0, min(1.0, v))
                except (TypeError, ValueError):
                    pass
            if region["x_end_ratio"] <= region["x_start_ratio"]:
                region["x_start_ratio"], region["x_end_ratio"] = 0.30, 0.68
            if region["y_end_ratio"] <= region["y_start_ratio"]:
                region["y_start_ratio"], region["y_end_ratio"] = 0.02, 0.10
            cfg["title_region"] = region
            continue
        if key == "adapter_mode":
            s = str(val or "").strip()
            cfg[key] = s if s in ADAPTER_MODES else DEFAULT_GOVERNOR_CONFIG["adapter_mode"]
            continue
        if isinstance(DEFAULT_GOVERNOR_CONFIG[key], bool):
            cfg[key] = bool(val)
        elif isinstance(DEFAULT_GOVERNOR_CONFIG[key], (int, float)):
            try:
                num = float(val)
                if isinstance(DEFAULT_GOVERNOR_CONFIG[key], int):
                    if any(t in key for t in ("pid", "hwnd", "every", "limit", "hourly", "daily", "threshold", "minutes")):
                        cfg[key] = max(0, int(num))
                    else:
                        cfg[key] = max(0, int(round(num)))
                else:
                    cfg[key] = max(0.0, num)
            except (TypeError, ValueError):
                pass
        else:
            cfg[key] = str(val or "")
    if cfg["interval_max_seconds"] < cfg["interval_min_seconds"]:
        cfg["interval_max_seconds"] = cfg["interval_min_seconds"]
    if cfg["rest_max_seconds"] < cfg["rest_min_seconds"]:
        cfg["rest_max_seconds"] = cfg["rest_min_seconds"]
    return cfg


def get_governor_config(account: str, root: Path | None = None) -> dict[str, Any]:
    acc = str(account or "").strip()
    with _connect(root) as conn:
        row = conn.execute(
            "SELECT config_json FROM automation_governor_config WHERE account = ?", (acc,)
        ).fetchone()
    if not row:
        return _sanitize_config({})
    try:
        stored = json.loads(row["config_json"] or "{}")
    except Exception:
        stored = {}
    return _sanitize_config(stored)


def save_governor_config(
    account: str, patch: dict[str, Any], root: Path | None = None
) -> dict[str, Any]:
    acc = str(account or "").strip()
    current = get_governor_config(acc, root=root)
    if isinstance(patch, dict):
        merged = dict(current)
        merged.update({k: v for k, v in patch.items() if k in DEFAULT_GOVERNOR_CONFIG})
        if isinstance(patch.get("title_region"), dict):
            reg = dict(current.get("title_region") or DEFAULT_TITLE_REGION)
            reg.update(patch["title_region"])
            merged["title_region"] = reg
        cfg = _sanitize_config(merged)
    else:
        cfg = current
    now = int(time.time())
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO automation_governor_config(account, config_json, updated_at)
            VALUES(?, ?, ?)
            ON CONFLICT(account) DO UPDATE SET config_json = excluded.config_json, updated_at = excluded.updated_at
            """,
            (acc, json.dumps(cfg, ensure_ascii=False), now),
        )
        conn.commit()
    return cfg


# ---------------------------------------------------------------------------
# Account runtime state / circuit breaker
# ---------------------------------------------------------------------------


def get_account_state(account: str, root: Path | None = None) -> dict[str, Any]:
    acc = str(account or "").strip()
    with _connect(root) as conn:
        row = conn.execute(
            "SELECT * FROM automation_account_state WHERE account = ?", (acc,)
        ).fetchone()
    if not row:
        return {
            "account": acc,
            "consecutiveFailures": 0,
            "circuitOpen": False,
            "circuitReason": "",
            "lastSentAt": 0.0,
            "sendsSinceRest": 0,
            "updatedAt": 0,
        }
    return {
        "account": row["account"],
        "consecutiveFailures": int(row["consecutive_failures"] or 0),
        "circuitOpen": bool(row["circuit_open"]),
        "circuitReason": str(row["circuit_reason"] or ""),
        "lastSentAt": float(row["last_sent_at"] or 0.0),
        "sendsSinceRest": int(row["sends_since_rest"] or 0),
        "updatedAt": int(row["updated_at"] or 0),
    }


def _upsert_account_state(account: str, *, root: Path | None = None, **fields: Any) -> dict[str, Any]:
    acc = str(account or "").strip()
    now = int(time.time())
    current = get_account_state(acc, root=root)
    current.update(fields)
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO automation_account_state(
                account, consecutive_failures, circuit_open, circuit_reason,
                last_sent_at, sends_since_rest, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(account) DO UPDATE SET
                consecutive_failures = excluded.consecutive_failures,
                circuit_open = excluded.circuit_open,
                circuit_reason = excluded.circuit_reason,
                last_sent_at = excluded.last_sent_at,
                sends_since_rest = excluded.sends_since_rest,
                updated_at = excluded.updated_at
            """,
            (
                acc,
                int(current.get("consecutiveFailures") or 0),
                1 if current.get("circuitOpen") else 0,
                str(current.get("circuitReason") or ""),
                float(current.get("lastSentAt") or 0.0),
                int(current.get("sendsSinceRest") or 0),
                now,
            ),
        )
        conn.commit()
    return get_account_state(acc, root=root)


def reset_account_circuit(account: str, root: Path | None = None) -> dict[str, Any]:
    return _upsert_account_state(
        account,
        root=root,
        consecutiveFailures=0,
        circuitOpen=False,
        circuitReason="",
    )


# ---------------------------------------------------------------------------
# Outbox ledger
# ---------------------------------------------------------------------------


def _row_to_outbox(row: sqlite3.Row) -> dict[str, Any]:
    try:
        msg_types = json.loads(row["message_types_json"] or "[]")
    except Exception:
        msg_types = []
    try:
        adapter_result = json.loads(row["adapter_result_json"] or "{}")
    except Exception:
        adapter_result = {}
    return {
        "operationId": row["operation_id"],
        "account": row["account"],
        "adapter": row["adapter"],
        "targetUsername": row["target_username"],
        "searchKey": row["search_key"],
        "targetTitle": row["target_title"],
        "messageTypes": msg_types,
        "contentPreview": row["content_preview"],
        "argsDigest": row["args_digest"],
        "state": row["state"],
        "adapterResult": adapter_result,
        "readbackMsgId": int(row["readback_msg_id"] or 0),
        "error": row["error"],
        "createdAt": int(row["created_at"] or 0),
        "updatedAt": int(row["updated_at"] or 0),
    }


def get_outbox_item(operation_id: str, root: Path | None = None) -> dict[str, Any] | None:
    op = str(operation_id or "").strip()
    if not op:
        return None
    with _connect(root) as conn:
        row = conn.execute(
            "SELECT * FROM automation_outbox WHERE operation_id = ?", (op,)
        ).fetchone()
    return _row_to_outbox(row) if row else None


def create_or_get_outbox(
    *,
    operation_id: str,
    account: str,
    adapter: str,
    target_username: str = "",
    search_key: str = "",
    target_title: str = "",
    message_types: list[str] | None = None,
    content_preview: str = "",
    args_digest: str = "",
    root: Path | None = None,
) -> tuple[dict[str, Any], bool, bool]:
    """Insert a new intent row, or return existing row when operation_id is replayed.

    Returns (item, created, replayed).
    Raises OutboxConflictError if same operation_id has mismatched account/args.
    """
    op = str(operation_id or "").strip()
    if not op:
        op = uuid.uuid4().hex
    acc = str(account or "").strip()
    now = int(time.time())
    existing = get_outbox_item(op, root=root)
    if existing is not None:
        if existing["account"] != acc or existing["argsDigest"] != str(args_digest or ""):
            raise OutboxConflictError(
                f"operation_conflict: operationId={op} was created with different account or payload"
            )
        return existing, False, True
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO automation_outbox(
                operation_id, account, adapter, target_username, search_key, target_title,
                message_types_json, content_preview, args_digest, state,
                adapter_result_json, readback_msg_id, error, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, 'intent', '{}', 0, '', ?, ?)
            """,
            (
                op,
                acc,
                str(adapter or ""),
                str(target_username or ""),
                str(search_key or ""),
                str(target_title or ""),
                json.dumps(list(message_types or []), ensure_ascii=False),
                str(content_preview or "")[:500],
                str(args_digest or ""),
                now,
                now,
            ),
        )
        conn.commit()
    item = get_outbox_item(op, root=root)
    assert item is not None
    return item, True, False


def update_outbox_state(
    operation_id: str,
    state: str,
    *,
    adapter_result: dict[str, Any] | None = None,
    readback_msg_id: int = 0,
    error: str = "",
    root: Path | None = None,
) -> dict[str, Any] | None:
    op = str(operation_id or "").strip()
    now = int(time.time())
    updates = ["state = ?", "updated_at = ?"]
    params: list[Any] = [str(state), now]
    if adapter_result is not None:
        updates.append("adapter_result_json = ?")
        params.append(json.dumps(adapter_result, ensure_ascii=False, default=str))
    if readback_msg_id:
        updates.append("readback_msg_id = ?")
        params.append(int(readback_msg_id))
    if error:
        updates.append("error = ?")
        params.append(str(error)[:1000])
    params.append(op)
    with _connect(root) as conn:
        conn.execute(
            f"UPDATE automation_outbox SET {', '.join(updates)} WHERE operation_id = ?",
            params,
        )
        conn.commit()
    return get_outbox_item(op, root=root)


def list_outbox(
    account: str | None = None,
    *,
    limit: int = 80,
    offset: int = 0,
    root: Path | None = None,
) -> dict[str, Any]:
    lim = max(1, min(500, int(limit or 80)))
    off = max(0, int(offset or 0))
    where = ""
    params: list[Any] = []
    if account:
        where = "WHERE account = ?"
        params.append(str(account))
    with _connect(root) as conn:
        total = int(
            conn.execute(f"SELECT COUNT(*) FROM automation_outbox {where}", params).fetchone()[0]
        )
        rows = conn.execute(
            f"SELECT * FROM automation_outbox {where} ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
            [*params, lim, off],
        ).fetchall()
    return {"items": [_row_to_outbox(r) for r in rows], "total": total}


def count_outbox_in_window(
    account: str,
    since_ts: int,
    *,
    target_username: str | None = None,
    exclude_operation_id: str = "",
    root: Path | None = None,
) -> int:
    acc = str(account or "").strip()
    clauses = ["account = ?", "created_at >= ?", "state IN ('dispatched', 'accepted', 'outcome_unknown')"]
    params: list[Any] = [acc, int(since_ts)]
    if target_username:
        clauses.append("target_username = ?")
        params.append(str(target_username))
    if exclude_operation_id:
        clauses.append("operation_id != ?")
        params.append(str(exclude_operation_id))
    with _connect(root) as conn:
        row = conn.execute(
            f"SELECT COUNT(*) FROM automation_outbox WHERE {' AND '.join(clauses)}", params
        ).fetchone()
    return int(row[0] or 0)


def count_account_sends(account: str, *, exclude_operation_id: str = "", root: Path | None = None) -> int:
    acc = str(account or "").strip()
    clauses = ["account = ?", "state IN ('dispatched', 'accepted', 'outcome_unknown')"]
    params: list[Any] = [acc]
    if exclude_operation_id:
        clauses.append("operation_id != ?")
        params.append(str(exclude_operation_id))
    with _connect(root) as conn:
        row = conn.execute(
            f"SELECT COUNT(*) FROM automation_outbox WHERE {' AND '.join(clauses)}", params
        ).fetchone()
    return int(row[0] or 0)


def recover_interrupted_state(account: str | None = None, root: Path | None = None) -> dict[str, int]:
    """Startup recovery:
    - Dispatched outbox items are marked outcome_unknown (NEVER auto-resend).
    - Running jobs are paused with paused_reason=interrupted_before_completion.
    """
    now = int(time.time())
    with _connect(root) as conn:
        if account:
            unknown_cnt = conn.execute(
                "UPDATE automation_outbox SET state = 'outcome_unknown', updated_at = ? "
                "WHERE account = ? AND state = 'dispatched'",
                (now, str(account)),
            ).rowcount
            paused_cnt = conn.execute(
                "UPDATE automation_jobs SET status = 'paused', paused_reason = 'interrupted_before_completion', updated_at = ? "
                "WHERE account = ? AND status = 'running'",
                (now, str(account)),
            ).rowcount
        else:
            unknown_cnt = conn.execute(
                "UPDATE automation_outbox SET state = 'outcome_unknown', updated_at = ? "
                "WHERE state = 'dispatched'",
                (now,),
            ).rowcount
            paused_cnt = conn.execute(
                "UPDATE automation_jobs SET status = 'paused', paused_reason = 'interrupted_before_completion', updated_at = ? "
                "WHERE status = 'running'",
                (now,),
            ).rowcount
        conn.commit()
    return {"outcomeUnknownMarked": int(unknown_cnt or 0), "runningJobsPaused": int(paused_cnt or 0)}


# ---------------------------------------------------------------------------
# Jobs / Runs minimal helpers (foundation for Phase 3)
# ---------------------------------------------------------------------------


def create_job(
    account: str,
    kind: str,
    *,
    schedule_mode: str = "immediate",
    next_run_at: float = 0.0,
    ends_at: float = 0.0,
    config: dict[str, Any] | None = None,
    status: str = "draft",
    root: Path | None = None,
) -> dict[str, Any]:
    jid = uuid.uuid4().hex
    now = time.time()
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO automation_jobs(
                id, account, kind, status, schedule_mode, next_run_at, ends_at,
                config_json, cursor_json, attempts, consecutive_failures, paused_reason,
                created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, '{}', 0, 0, '', ?, ?)
            """,
            (
                jid,
                str(account or ""),
                str(kind or ""),
                str(status or "draft"),
                str(schedule_mode or "immediate"),
                float(next_run_at or 0),
                float(ends_at or 0),
                json.dumps(config or {}, ensure_ascii=False),
                now,
                now,
            ),
        )
        conn.commit()
    return get_job(jid, root=root) or {"id": jid}


def get_job(job_id: str, root: Path | None = None) -> dict[str, Any] | None:
    with _connect(root) as conn:
        row = conn.execute("SELECT * FROM automation_jobs WHERE id = ?", (str(job_id),)).fetchone()
    if not row:
        return None
    return {
        "id": row["id"],
        "account": row["account"],
        "kind": row["kind"],
        "status": row["status"],
        "scheduleMode": row["schedule_mode"],
        "nextRunAt": float(row["next_run_at"] or 0),
        "endsAt": float(row["ends_at"] or 0),
        "config": json.loads(row["config_json"] or "{}"),
        "cursor": json.loads(row["cursor_json"] or "{}"),
        "attempts": int(row["attempts"] or 0),
        "consecutiveFailures": int(row["consecutive_failures"] or 0),
        "pausedReason": row["paused_reason"],
        "createdAt": float(row["created_at"] or 0),
        "updatedAt": float(row["updated_at"] or 0),
    }


# ---------------------------------------------------------------------------
# Contact Insights (snapshot diff)
# ---------------------------------------------------------------------------


def _normalize_contact_row(row: dict[str, Any]) -> dict[str, Any]:
    username = str(
        row.get("username")
        or row.get("wxid")
        or row.get("userName")
        or row.get("user_name")
        or ""
    ).strip()
    remark = str(row.get("remark") or row.get("remarkName") or "").strip()
    nickname = str(row.get("nickname") or row.get("nickName") or row.get("nick_name") or "").strip()
    alias = str(row.get("alias") or "").strip()
    display = str(
        row.get("displayName")
        or row.get("display_name")
        or remark
        or nickname
        or username
    ).strip()
    ctype = str(row.get("type") or "").strip()
    if not ctype:
        if username.endswith("@chatroom"):
            ctype = "group"
        elif username.startswith("gh_"):
            ctype = "official"
        elif username.startswith(("filehelper", "weixin", "fmessage", "newsapp", "medianote", "qmessage")):
            ctype = "system"
        else:
            ctype = "friend"
    return {
        "wxid": username,
        "type": ctype,
        "displayName": display,
        "remark": remark,
        "nickname": nickname,
        "alias": alias,
    }


def _contact_summary(snapshot: dict[str, dict[str, Any]]) -> dict[str, int]:
    total = len(snapshot)
    friends = sum(1 for v in snapshot.values() if v.get("type") == "friend")
    groups = sum(1 for v in snapshot.values() if v.get("type") == "group")
    officials = sum(1 for v in snapshot.values() if v.get("type") == "official")
    others = total - friends - groups - officials
    return {
        "total": total,
        "friends": friends,
        "groups": groups,
        "officials": officials,
        "others": max(0, others),
    }


def _period_bounds(now_ts: int) -> dict[str, tuple[int, int]]:
    dt = datetime.fromtimestamp(now_ts)
    start_today = int(dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    start_week = start_today - dt.weekday() * 86400
    start_month = int(dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp())
    # last month
    first_this = dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    last_month_end = first_this - timedelta(seconds=1)
    last_month_start = int(last_month_end.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp())
    return {
        "today": (start_today, now_ts + 1),
        "thisWeek": (start_week, now_ts + 1),
        "thisMonth": (start_month, now_ts + 1),
        "lastMonth": (last_month_start, int(first_this.timestamp())),
    }


def compute_contact_insights(
    account: str,
    contacts: list[dict[str, Any]],
    *,
    source: str = "local",
    now_ts: int | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    acc = str(account or "").strip()
    now = int(now_ts or time.time())
    fresh: dict[str, dict[str, Any]] = {}
    for row in contacts or []:
        if not isinstance(row, dict):
            continue
        norm = _normalize_contact_row(row)
        if norm["wxid"]:
            fresh[norm["wxid"]] = norm

    with _connect(root) as conn:
        prev_row = conn.execute(
            "SELECT * FROM contact_insights_state WHERE account = ?", (acc,)
        ).fetchone()

    try:
        old_snap: dict[str, dict[str, Any]] = (
            json.loads(prev_row["snapshot_json"] or "{}") if prev_row else {}
        )
    except Exception:
        old_snap = {}
    try:
        old_changes: list[dict[str, Any]] = (
            json.loads(prev_row["changes_json"] or "[]") if prev_row else []
        )
    except Exception:
        old_changes = []
    first_baseline_at = int(prev_row["first_baseline_at"] or 0) if prev_row else 0

    is_first = not bool(prev_row and prev_row["snapshot_json"] and old_snap)
    new_changes: list[dict[str, Any]] = []
    if not is_first:
        for wxid, cur in fresh.items():
            if wxid not in old_snap:
                new_changes.append(
                    {
                        "event": "added",
                        "wxid": wxid,
                        "displayName": cur["displayName"],
                        "observedAt": now,
                        "after": cur,
                        "before": None,
                    }
                )
            else:
                prev = old_snap[wxid]
                changed_fields = [
                    f
                    for f in ("displayName", "remark", "nickname", "alias", "type")
                    if str(prev.get(f) or "") != str(cur.get(f) or "")
                ]
                if changed_fields:
                    new_changes.append(
                        {
                            "event": "updated",
                            "wxid": wxid,
                            "displayName": cur["displayName"],
                            "observedAt": now,
                            "changedFields": changed_fields,
                            "before": {f: prev.get(f, "") for f in changed_fields},
                            "after": {f: cur.get(f, "") for f in changed_fields},
                        }
                    )
        for wxid, prev in old_snap.items():
            if wxid not in fresh:
                new_changes.append(
                    {
                        "event": "removed",
                        "wxid": wxid,
                        "displayName": prev.get("displayName") or wxid,
                        "observedAt": now,
                        "before": prev,
                        "after": None,
                    }
                )

    changes = [*old_changes, *new_changes][-2000:]
    first_at = first_baseline_at or now
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO contact_insights_state(
                account, snapshot_json, changes_json, snapshot_source,
                first_baseline_at, last_refreshed_at
            ) VALUES(?, ?, ?, ?, ?, ?)
            ON CONFLICT(account) DO UPDATE SET
                snapshot_json = excluded.snapshot_json,
                changes_json = excluded.changes_json,
                snapshot_source = excluded.snapshot_source,
                first_baseline_at = excluded.first_baseline_at,
                last_refreshed_at = excluded.last_refreshed_at
            """,
            (
                acc,
                json.dumps(fresh, ensure_ascii=False),
                json.dumps(changes, ensure_ascii=False),
                str(source or "local"),
                first_at,
                now,
            ),
        )
        conn.commit()

    return _build_insights_response(
        account=acc,
        snapshot=fresh,
        changes=changes,
        source=str(source or "local"),
        first_baseline_at=first_at,
        last_refreshed_at=now,
        baseline_established=not is_first,
        is_first_baseline=is_first,
        new_changes=new_changes,
        limit=80,
        offset=0,
        now_ts=now,
    )


def _build_insights_response(
    *,
    account: str,
    snapshot: dict[str, dict[str, Any]],
    changes: list[dict[str, Any]],
    source: str,
    first_baseline_at: int,
    last_refreshed_at: int,
    baseline_established: bool,
    is_first_baseline: bool,
    new_changes: list[dict[str, Any]],
    limit: int,
    offset: int,
    now_ts: int,
) -> dict[str, Any]:
    bounds = _period_bounds(now_ts)
    period_summary: dict[str, dict[str, int]] = {}
    for pname, (start, end) in bounds.items():
        bucket = {"added": 0, "removed": 0, "updated": 0}
        for ch in changes:
            ts = int(ch.get("observedAt") or 0)
            ev = ch.get("event")
            if start <= ts < end and ev in bucket:
                bucket[ev] += 1
        period_summary[pname] = bucket

    newest_first = list(reversed(changes))
    return {
        "account": account,
        "baselineEstablished": baseline_established,
        "isFirstBaseline": is_first_baseline,
        "summary": _contact_summary(snapshot),
        "periodSummary": period_summary,
        "changes": newest_first[offset : offset + limit],
        "totalChanges": len(changes),
        "latestChangeCounts": {
            "added": sum(1 for c in new_changes if c.get("event") == "added"),
            "removed": sum(1 for c in new_changes if c.get("event") == "removed"),
            "updated": sum(1 for c in new_changes if c.get("event") == "updated"),
        },
        "snapshotSource": source,
        "firstBaselineAt": first_baseline_at,
        "lastRefreshedAt": last_refreshed_at,
    }


def get_contact_insights(
    account: str,
    *,
    limit: int = 80,
    offset: int = 0,
    now_ts: int | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    acc = str(account or "").strip()
    lim = max(1, min(300, int(limit or 80)))
    off = max(0, int(offset or 0))
    now = int(now_ts or time.time())
    with _connect(root) as conn:
        row = conn.execute(
            "SELECT * FROM contact_insights_state WHERE account = ?", (acc,)
        ).fetchone()
    if not row:
        return {
            "account": acc,
            "baselineEstablished": False,
            "isFirstBaseline": True,
            "summary": _contact_summary({}),
            "periodSummary": {
                "today": {"added": 0, "removed": 0, "updated": 0},
                "thisWeek": {"added": 0, "removed": 0, "updated": 0},
                "thisMonth": {"added": 0, "removed": 0, "updated": 0},
                "lastMonth": {"added": 0, "removed": 0, "updated": 0},
            },
            "changes": [],
            "totalChanges": 0,
            "latestChangeCounts": {"added": 0, "removed": 0, "updated": 0},
            "snapshotSource": "",
            "firstBaselineAt": 0,
            "lastRefreshedAt": 0,
        }
    try:
        snapshot = json.loads(row["snapshot_json"] or "{}")
    except Exception:
        snapshot = {}
    try:
        changes = json.loads(row["changes_json"] or "[]")
    except Exception:
        changes = []
    return _build_insights_response(
        account=acc,
        snapshot=snapshot,
        changes=changes,
        source=str(row["snapshot_source"] or ""),
        first_baseline_at=int(row["first_baseline_at"] or 0),
        last_refreshed_at=int(row["last_refreshed_at"] or 0),
        baseline_established=bool(snapshot),
        is_first_baseline=False,
        new_changes=[],
        limit=lim,
        offset=off,
        now_ts=now,
    )
