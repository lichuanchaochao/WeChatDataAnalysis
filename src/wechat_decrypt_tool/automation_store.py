from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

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


_DB_INIT_LOCK = threading.Lock()
_INITIALIZED_DB_PATHS: set[str] = set()


@contextmanager
def _connect(root: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Thread-safe SQLite connection context manager that closes after use and only
    runs WAL/schema initialization once per database file (avoids WAL lock storms)."""
    path = _db_path(root)
    key = str(path.resolve())
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=15000")
        if key not in _INITIALIZED_DB_PATHS or not path.exists():
            with _DB_INIT_LOCK:
                if key not in _INITIALIZED_DB_PATHS or not path.exists():
                    conn.execute("PRAGMA journal_mode=WAL")
                    _ensure_schema(conn)
                    conn.commit()
                    _INITIALIZED_DB_PATHS.add(key)
        yield conn
    finally:
        try:
            conn.close()
        except Exception:
            pass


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

        CREATE TABLE IF NOT EXISTS auto_reply_config (
            account TEXT PRIMARY KEY,
            enabled INTEGER NOT NULL DEFAULT 0,
            quiet_seconds REAL NOT NULL DEFAULT 8.0,
            countdown_seconds REAL NOT NULL DEFAULT 20.0,
            delay_min_seconds REAL NOT NULL DEFAULT 5.0,
            delay_max_seconds REAL NOT NULL DEFAULT 20.0,
            human_delay_enabled INTEGER NOT NULL DEFAULT 1,
            default_mode TEXT NOT NULL DEFAULT 'draft',
            tier_mode_map_json TEXT NOT NULL DEFAULT '{}',
            include_groups INTEGER NOT NULL DEFAULT 0,
            auto_tag_enabled INTEGER NOT NULL DEFAULT 0,
            auto_tag_quiet_seconds REAL NOT NULL DEFAULT 60.0,
            knowledge_base_id TEXT NOT NULL DEFAULT '',
            crm_contacts_only INTEGER NOT NULL DEFAULT 1,
            updated_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS auto_reply_contacts (
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            mode TEXT NOT NULL DEFAULT 'inherit',
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (account, username)
        );

        CREATE TABLE IF NOT EXISTS auto_reply_takeovers (
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT '',
            created_at INTEGER NOT NULL,
            PRIMARY KEY (account, username)
        );

        CREATE TABLE IF NOT EXISTS auto_reply_state (
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            last_local_id INTEGER NOT NULL DEFAULT 0,
            pending_texts_json TEXT NOT NULL DEFAULT '[]',
            pending_first_at REAL NOT NULL DEFAULT 0,
            pending_updated_at REAL NOT NULL DEFAULT 0,
            pending_msg_key TEXT NOT NULL DEFAULT '',
            pending_local_id INTEGER NOT NULL DEFAULT 0,
            last_tag_local_id INTEGER NOT NULL DEFAULT 0,
            last_tag_at REAL NOT NULL DEFAULT 0,
            last_incoming_at REAL NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (account, username)
        );

        CREATE TABLE IF NOT EXISTS auto_reply_events (
            id TEXT PRIMARY KEY,
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            message_key TEXT NOT NULL,
            incoming_text TEXT NOT NULL DEFAULT '',
            draft_text TEXT NOT NULL DEFAULT '',
            bubbles_json TEXT NOT NULL DEFAULT '[]',
            mode TEXT NOT NULL DEFAULT 'draft',
            status TEXT NOT NULL DEFAULT 'pending_approval',
            redline_json TEXT NOT NULL DEFAULT 'null',
            reason TEXT NOT NULL DEFAULT '',
            operation_id TEXT NOT NULL DEFAULT '',
            scheduled_at REAL NOT NULL DEFAULT 0,
            sent_at REAL NOT NULL DEFAULT 0,
            created_at REAL NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL DEFAULT 0,
            UNIQUE(account, username, message_key)
        );
        CREATE INDEX IF NOT EXISTS idx_auto_reply_events_account_status
            ON auto_reply_events(account, status, created_at DESC);

        CREATE TABLE IF NOT EXISTS journey_auto_config (
            account TEXT PRIMARY KEY,
            enabled INTEGER NOT NULL DEFAULT 0,
            stage_modes_json TEXT NOT NULL DEFAULT '{}',
            branch_rules_json TEXT NOT NULL DEFAULT '[]',
            auto_enroll_new_friends INTEGER NOT NULL DEFAULT 0,
            delay_min_seconds REAL NOT NULL DEFAULT 5.0,
            delay_max_seconds REAL NOT NULL DEFAULT 20.0,
            updated_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS friend_auto_config (
            account TEXT PRIMARY KEY,
            enabled INTEGER NOT NULL DEFAULT 0,
            interval_seconds REAL NOT NULL DEFAULT 30.0,
            max_per_round INTEGER NOT NULL DEFAULT 3,
            idle_seconds REAL NOT NULL DEFAULT 10.0,
            updated_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_jobs_account_kind
            ON automation_jobs(account, kind, status);
        CREATE INDEX IF NOT EXISTS idx_runs_job_status_planned
            ON automation_runs(job_id, status, planned_at);
        CREATE INDEX IF NOT EXISTS idx_runs_status_planned
            ON automation_runs(status, planned_at);
        """
    )
    j_cols = {
        r[1] for r in conn.execute("PRAGMA table_info(journey_auto_config)").fetchall()
    }
    if "branch_rules_json" not in j_cols:
        conn.execute(
            "ALTER TABLE journey_auto_config ADD COLUMN branch_rules_json TEXT NOT NULL DEFAULT '[]'"
        )
    ar_cols = {
        r[1] for r in conn.execute("PRAGMA table_info(auto_reply_config)").fetchall()
    }
    if "knowledge_base_id" not in ar_cols:
        conn.execute(
            "ALTER TABLE auto_reply_config ADD COLUMN knowledge_base_id TEXT NOT NULL DEFAULT ''"
        )
    if "crm_contacts_only" not in ar_cols:
        conn.execute(
            "ALTER TABLE auto_reply_config ADD COLUMN crm_contacts_only INTEGER NOT NULL DEFAULT 1"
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
    - Sending runs are marked outcome_unknown and their jobs paused.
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
            sending_jobs = [
                str(r["job_id"])
                for r in conn.execute(
                    "SELECT DISTINCT r.job_id FROM automation_runs r "
                    "JOIN automation_jobs j ON j.id = r.job_id "
                    "WHERE j.account = ? AND r.status = 'sending'",
                    (str(account),),
                ).fetchall()
            ]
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
            sending_jobs = [
                str(r["job_id"])
                for r in conn.execute(
                    "SELECT DISTINCT job_id FROM automation_runs WHERE status = 'sending'"
                ).fetchall()
            ]
        runs_unknown = conn.execute(
            "UPDATE automation_runs SET status = 'outcome_unknown', "
            "error = 'interrupted_before_completion', finished_at = ? "
            "WHERE status = 'sending'",
            (now,),
        ).rowcount
        for jid in sending_jobs:
            conn.execute(
                "UPDATE automation_jobs SET status = 'paused', paused_reason = 'outcome_unknown', updated_at = ? "
                "WHERE id = ? AND status NOT IN ('cancelled', 'completed')",
                (now, jid),
            )
        conn.commit()
    return {
        "outcomeUnknownMarked": int(unknown_cnt or 0),
        "runningJobsPaused": int(paused_cnt or 0),
        "runsOutcomeUnknown": int(runs_unknown or 0),
    }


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


def _row_to_job(row: sqlite3.Row) -> dict[str, Any]:
    try:
        cfg = json.loads(row["config_json"] or "{}")
    except Exception:
        cfg = {}
    try:
        cur = json.loads(row["cursor_json"] or "{}")
    except Exception:
        cur = {}
    return {
        "id": row["id"],
        "account": row["account"],
        "kind": row["kind"],
        "status": row["status"],
        "scheduleMode": row["schedule_mode"],
        "nextRunAt": float(row["next_run_at"] or 0),
        "endsAt": float(row["ends_at"] or 0),
        "config": cfg if isinstance(cfg, dict) else {},
        "cursor": cur if isinstance(cur, dict) else {},
        "attempts": int(row["attempts"] or 0),
        "consecutiveFailures": int(row["consecutive_failures"] or 0),
        "pausedReason": row["paused_reason"],
        "createdAt": float(row["created_at"] or 0),
        "updatedAt": float(row["updated_at"] or 0),
    }


def get_job(job_id: str, root: Path | None = None) -> dict[str, Any] | None:
    with _connect(root) as conn:
        row = conn.execute("SELECT * FROM automation_jobs WHERE id = ?", (str(job_id),)).fetchone()
    return _row_to_job(row) if row else None


def list_jobs(
    account: str = "",
    *,
    kind: str = "",
    status: str = "",
    limit: int = 100,
    root: Path | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if account:
        clauses.append("account=?")
        params.append(str(account).strip())
    if kind:
        clauses.append("kind=?")
        params.append(str(kind).strip())
    if status:
        clauses.append("status=?")
        params.append(str(status).strip())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    lim = max(1, min(500, int(limit or 100)))
    with _connect(root) as conn:
        rows = conn.execute(
            f"SELECT * FROM automation_jobs {where} ORDER BY created_at DESC, rowid DESC LIMIT ?",
            [*params, lim],
        ).fetchall()
    return [_row_to_job(r) for r in rows]


def update_job(job_id: str, *, root: Path | None = None, **fields: Any) -> dict[str, Any] | None:
    mapping = {
        "kind": "kind",
        "status": "status",
        "scheduleMode": "schedule_mode",
        "nextRunAt": "next_run_at",
        "endsAt": "ends_at",
        "config": "config_json",
        "cursor": "cursor_json",
        "attempts": "attempts",
        "consecutiveFailures": "consecutive_failures",
        "pausedReason": "paused_reason",
    }
    sets: list[str] = ["updated_at=?"]
    params: list[Any] = [float(time.time())]
    for k, v in fields.items():
        col = mapping.get(k)
        if not col:
            continue
        if k in {"config", "cursor"}:
            v = json.dumps(v if isinstance(v, dict) else {}, ensure_ascii=False)
        sets.append(f"{col}=?")
        params.append(v)
    params.append(str(job_id))
    with _connect(root) as conn:
        conn.execute(f"UPDATE automation_jobs SET {', '.join(sets)} WHERE id=?", params)
        conn.commit()
    return get_job(job_id, root=root)


def delete_job(job_id: str, root: Path | None = None) -> bool:
    with _connect(root) as conn:
        conn.execute("DELETE FROM automation_runs WHERE job_id=?", (str(job_id),))
        cur = conn.execute("DELETE FROM automation_jobs WHERE id=?", (str(job_id),))
        conn.commit()
    return cur.rowcount > 0


def delete_runs_for_job(
    job_id: str, *, statuses: list[str] | None = None, root: Path | None = None
) -> int:
    with _connect(root) as conn:
        if statuses:
            ph = ",".join("?" for _ in statuses)
            cur = conn.execute(
                f"DELETE FROM automation_runs WHERE job_id=? AND status IN ({ph})",
                [str(job_id), *[str(s) for s in statuses]],
            )
        else:
            cur = conn.execute("DELETE FROM automation_runs WHERE job_id=?", (str(job_id),))
        conn.commit()
    return int(cur.rowcount or 0)


def _row_to_run(row: sqlite3.Row) -> dict[str, Any]:
    keys = set(row.keys())
    try:
        target = json.loads(row["target_json"] or "{}")
    except Exception:
        target = {}
    try:
        result = json.loads(row["result_json"] or "{}")
    except Exception:
        result = {}
    out: dict[str, Any] = {
        "id": row["id"],
        "jobId": row["job_id"],
        "plannedAt": float(row["planned_at"] or 0),
        "runKey": row["run_key"],
        "status": row["status"],
        "startedAt": float(row["started_at"] or 0),
        "finishedAt": float(row["finished_at"] or 0),
        "operationId": row["operation_id"],
        "target": target if isinstance(target, dict) else {},
        "result": result if isinstance(result, dict) else {},
        "error": row["error"],
    }
    if "job_account" in keys:
        out["jobAccount"] = row["job_account"]
        out["jobKind"] = row["job_kind"]
        out["jobStatus"] = row["job_status"]
        out["jobScheduleMode"] = row["job_schedule_mode"]
        try:
            jc = json.loads(row["job_config_json"] or "{}")
        except Exception:
            jc = {}
        out["jobConfig"] = jc if isinstance(jc, dict) else {}
    return out


def get_run(run_id: str, root: Path | None = None) -> dict[str, Any] | None:
    with _connect(root) as conn:
        row = conn.execute("SELECT * FROM automation_runs WHERE id=?", (str(run_id),)).fetchone()
    return _row_to_run(row) if row else None


def get_run_by_key(job_id: str, run_key: str, root: Path | None = None) -> dict[str, Any] | None:
    with _connect(root) as conn:
        row = conn.execute(
            "SELECT * FROM automation_runs WHERE job_id=? AND run_key=?",
            (str(job_id), str(run_key)),
        ).fetchone()
    return _row_to_run(row) if row else None


def list_runs(
    job_id: str, *, status: str = "", limit: int = 500, root: Path | None = None
) -> list[dict[str, Any]]:
    clauses = ["job_id=?"]
    params: list[Any] = [str(job_id)]
    if status:
        clauses.append("status=?")
        params.append(str(status).strip())
    lim = max(1, min(2000, int(limit or 500)))
    with _connect(root) as conn:
        rows = conn.execute(
            f"SELECT * FROM automation_runs WHERE {' AND '.join(clauses)} "
            f"ORDER BY planned_at ASC, rowid ASC LIMIT ?",
            [*params, lim],
        ).fetchall()
    return [_row_to_run(r) for r in rows]


def create_runs_bulk(
    job_id: str, runs: list[dict[str, Any]], *, root: Path | None = None
) -> int:
    """Insert runs idempotently using UNIQUE(job_id, run_key). Returns inserted count."""
    now = float(time.time())
    inserted = 0
    with _connect(root) as conn:
        for item in runs or []:
            if not isinstance(item, dict):
                continue
            run_key = str(item.get("runKey") or item.get("run_key") or "").strip()
            if not run_key:
                continue
            exists = conn.execute(
                "SELECT 1 FROM automation_runs WHERE job_id=? AND run_key=?",
                (str(job_id), run_key),
            ).fetchone()
            if exists:
                continue
            target = item.get("target") if isinstance(item.get("target"), dict) else {}
            result = item.get("result") if isinstance(item.get("result"), dict) else {}
            rid = uuid.uuid4().hex
            conn.execute(
                """
                INSERT INTO automation_runs(
                    id, job_id, planned_at, run_key, status, started_at, finished_at,
                    operation_id, target_json, result_json, error
                ) VALUES(?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?)
                """,
                (
                    rid,
                    str(job_id),
                    float(item.get("plannedAt") or item.get("planned_at") or 0.0),
                    run_key,
                    str(item.get("status") or "scheduled"),
                    str(item.get("operationId") or item.get("operation_id") or ""),
                    json.dumps(target, ensure_ascii=False),
                    json.dumps(result, ensure_ascii=False),
                    str(item.get("error") or ""),
                ),
            )
            inserted += 1
        conn.commit()
    return inserted


def create_run_if_absent(
    job_id: str,
    run_key: str,
    *,
    planned_at: float = 0.0,
    status: str = "pending_approval",
    target: dict[str, Any] | None = None,
    operation_id: str = "",
    result: dict[str, Any] | None = None,
    error: str = "",
    root: Path | None = None,
) -> tuple[dict[str, Any], bool]:
    key = str(run_key or "").strip()
    if not key:
        raise ValueError("run_key required")
    existing = get_run_by_key(job_id, key, root=root)
    if existing:
        return existing, False
    rid = uuid.uuid4().hex
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO automation_runs(
                id, job_id, planned_at, run_key, status, started_at, finished_at,
                operation_id, target_json, result_json, error
            ) VALUES(?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?)
            """,
            (
                rid,
                str(job_id),
                float(planned_at or 0.0),
                key,
                str(status or "pending_approval"),
                str(operation_id or ""),
                json.dumps(target or {}, ensure_ascii=False),
                json.dumps(result or {}, ensure_ascii=False),
                str(error or ""),
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM automation_runs WHERE job_id=? AND run_key=?",
            (str(job_id), key),
        ).fetchone()
    return _row_to_run(row), (str(row["id"]) == rid)


def update_run(run_id: str, *, root: Path | None = None, **fields: Any) -> dict[str, Any] | None:
    mapping = {
        "plannedAt": "planned_at",
        "status": "status",
        "startedAt": "started_at",
        "finishedAt": "finished_at",
        "operationId": "operation_id",
        "target": "target_json",
        "result": "result_json",
        "error": "error",
    }
    sets: list[str] = []
    params: list[Any] = []
    for k, v in fields.items():
        col = mapping.get(k)
        if not col:
            continue
        if k in {"target", "result"}:
            v = json.dumps(v if isinstance(v, dict) else {}, ensure_ascii=False)
        sets.append(f"{col}=?")
        params.append(v)
    if not sets:
        return get_run(run_id, root=root)
    params.append(str(run_id))
    with _connect(root) as conn:
        conn.execute(f"UPDATE automation_runs SET {', '.join(sets)} WHERE id=?", params)
        conn.commit()
    return get_run(run_id, root=root)


def list_due_runs(
    now_ts: float, account: str | None = None, *, root: Path | None = None
) -> list[dict[str, Any]]:
    clauses = ["j.status = 'active'", "r.status = 'scheduled'", "r.planned_at <= ?"]
    params: list[Any] = [float(now_ts)]
    if account:
        clauses.append("j.account = ?")
        params.append(str(account).strip())
    with _connect(root) as conn:
        rows = conn.execute(
            f"""
            SELECT r.*, j.account AS job_account, j.kind AS job_kind, j.status AS job_status,
                   j.schedule_mode AS job_schedule_mode, j.config_json AS job_config_json
            FROM automation_runs r
            JOIN automation_jobs j ON j.id = r.job_id
            WHERE {' AND '.join(clauses)}
            ORDER BY r.planned_at ASC, r.rowid ASC
            LIMIT 100
            """,
            params,
        ).fetchall()
    return [_row_to_run(r) for r in rows]


def count_runs_by_status(job_id: str, root: Path | None = None) -> dict[str, int]:
    with _connect(root) as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM automation_runs WHERE job_id=? GROUP BY status",
            (str(job_id),),
        ).fetchall()
    counts: dict[str, int] = {}
    for r in rows:
        counts[str(r["status"])] = int(r["cnt"] or 0)
    counts["total"] = sum(v for k, v in counts.items() if k != "total")
    return counts


def cancel_pending_runs_for_contact(
    account: str,
    username: str,
    *,
    reason: str = "exit",
    kinds: list[str] | set[str] | None = None,
    root: Path | None = None,
) -> int:
    acc = str(account or "").strip()
    uname = str(username or "").strip()
    if not acc or not uname:
        return 0
    kind_set = {str(k).strip() for k in (kinds or []) if str(k).strip()}
    with _connect(root) as conn:
        rows = conn.execute(
            """
            SELECT r.id, r.target_json, j.kind FROM automation_runs r
            JOIN automation_jobs j ON j.id = r.job_id
            WHERE j.account = ? AND r.status IN ('scheduled', 'pending_approval')
            """,
            (acc,),
        ).fetchall()
        ids: list[str] = []
        for r in rows:
            if kind_set and str(r["kind"] or "") not in kind_set:
                continue
            try:
                target = json.loads(r["target_json"] or "{}")
            except Exception:
                target = {}
            if str((target or {}).get("username") or "").strip() == uname:
                ids.append(str(r["id"]))
        for rid in ids:
            conn.execute(
                "UPDATE automation_runs SET status='cancelled', error=?, result_json=? WHERE id=?",
                (
                    str(reason)[:300],
                    json.dumps({"reason": str(reason)[:300]}, ensure_ascii=False),
                    rid,
                ),
            )
        conn.commit()
    return len(ids)


# ---------------------------------------------------------------------------
# Journey Auto Configuration (Phase 3)
# ---------------------------------------------------------------------------

JOURNEY_STAGE_MODES = {"off", "draft", "auto"}
JOURNEY_BRANCH_CONDITIONS = {"intent_tier_in", "replied_after_enter", "no_reply_days"}
JOURNEY_BRANCH_MODES = {"suggest", "apply"}
DEFAULT_JOURNEY_AUTO_CONFIG: dict[str, Any] = {
    "enabled": False,
    "stage_modes": {},
    "branch_rules": [],
    "auto_enroll_new_friends": False,
    "delay_min_seconds": 5.0,
    "delay_max_seconds": 20.0,
}


def _sanitize_branch_rules(raw_rules: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_rules, list):
        return []
    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_rules[:30]):
        if not isinstance(item, dict):
            continue
        cond = str(item.get("condition") or "").strip()
        if cond not in JOURNEY_BRANCH_CONDITIONS:
            continue
        from_stage = str(item.get("from_stage") or "*").strip() or "*"
        to_stage = str(item.get("to_stage") or "").strip()
        if not to_stage or to_stage == from_stage:
            continue
        mode = str(item.get("mode") or "suggest").strip().lower()
        if mode not in JOURNEY_BRANCH_MODES:
            mode = "suggest"
        rid = str(item.get("id") or f"branch_{idx + 1}").strip()[:40]
        if not rid or rid in seen_ids:
            rid = f"branch_{idx + 1}_{uuid.uuid4().hex[:6]}"
        seen_ids.add(rid)
        tiers_raw = item.get("condition_tiers")
        tiers: list[str] = []
        if isinstance(tiers_raw, list):
            for t in tiers_raw:
                ts = str(t or "").strip()
                if ts and ts not in tiers:
                    tiers.append(ts)
        try:
            days = max(1, min(180, int(item.get("condition_days") or 7)))
        except (TypeError, ValueError):
            days = 7
        out.append(
            {
                "id": rid,
                "enabled": bool(item.get("enabled", True)),
                "name": str(item.get("name") or "").strip()[:80],
                "from_stage": from_stage,
                "condition": cond,
                "condition_tiers": tiers,
                "condition_days": days,
                "to_stage": to_stage,
                "mode": mode,
            }
        )
    return out


def _sanitize_journey_auto_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    base = dict(DEFAULT_JOURNEY_AUTO_CONFIG)
    base["stage_modes"] = {}
    base["branch_rules"] = []
    if not isinstance(raw, dict):
        return base
    base["enabled"] = bool(raw.get("enabled", False))
    base["auto_enroll_new_friends"] = bool(raw.get("auto_enroll_new_friends", False))
    try:
        lo = max(1.0, float(raw.get("delay_min_seconds", 5.0)))
    except (TypeError, ValueError):
        lo = 5.0
    try:
        hi = max(lo, float(raw.get("delay_max_seconds", 20.0)))
    except (TypeError, ValueError):
        hi = max(lo, 20.0)
    base["delay_min_seconds"] = lo
    base["delay_max_seconds"] = hi
    modes = raw.get("stage_modes")
    if isinstance(modes, dict):
        clean: dict[str, str] = {}
        for k, v in modes.items():
            ks = str(k or "").strip()
            vs = str(v or "").strip()
            if ks and vs in JOURNEY_STAGE_MODES:
                clean[ks] = vs
        base["stage_modes"] = clean
    base["branch_rules"] = _sanitize_branch_rules(raw.get("branch_rules"))
    return base


def get_journey_auto_config(account: str, root: Path | None = None) -> dict[str, Any]:
    acc = str(account or "").strip()
    with _connect(root) as conn:
        row = conn.execute(
            "SELECT * FROM journey_auto_config WHERE account=?", (acc,)
        ).fetchone()
    if not row:
        return _sanitize_journey_auto_config(None)
    try:
        modes = json.loads(row["stage_modes_json"] or "{}")
    except Exception:
        modes = {}
    try:
        branches = json.loads(row["branch_rules_json"] or "[]")
    except Exception:
        branches = []
    return _sanitize_journey_auto_config(
        {
            "enabled": bool(row["enabled"]),
            "stage_modes": modes,
            "branch_rules": branches,
            "auto_enroll_new_friends": bool(row["auto_enroll_new_friends"]),
            "delay_min_seconds": float(row["delay_min_seconds"] or 5.0),
            "delay_max_seconds": float(row["delay_max_seconds"] or 20.0),
        }
    )


def get_journey_job(account: str, root: Path | None = None) -> dict[str, Any] | None:
    with _connect(root) as conn:
        row = conn.execute(
            "SELECT * FROM automation_jobs WHERE account=? AND kind='journey_auto' "
            "ORDER BY created_at ASC, rowid ASC LIMIT 1",
            (str(account or "").strip(),),
        ).fetchone()
    return _row_to_job(row) if row else None


def ensure_journey_job(account: str, root: Path | None = None) -> dict[str, Any]:
    acc = str(account or "").strip()
    cfg = get_journey_auto_config(acc, root=root)
    job = get_journey_job(acc, root=root)
    if job:
        return job
    return create_job(
        acc,
        "journey_auto",
        schedule_mode="t_plus_n",
        status="active" if cfg.get("enabled") else "paused",
        config=cfg,
        root=root,
    )


def save_journey_auto_config(
    account: str, raw: dict[str, Any], root: Path | None = None
) -> dict[str, Any]:
    acc = str(account or "").strip()
    cur = get_journey_auto_config(acc, root=root)
    merged = dict(cur)
    merged["stage_modes"] = dict(cur.get("stage_modes") or {})
    merged["branch_rules"] = list(cur.get("branch_rules") or [])
    if isinstance(raw, dict):
        for key in ("enabled", "auto_enroll_new_friends"):
            if key in raw and raw[key] is not None:
                merged[key] = bool(raw[key])
        for key in ("delay_min_seconds", "delay_max_seconds"):
            if key in raw and raw[key] is not None:
                try:
                    merged[key] = float(raw[key])
                except (TypeError, ValueError):
                    pass
        if isinstance(raw.get("stage_modes"), dict):
            for k, v in raw["stage_modes"].items():
                ks = str(k or "").strip()
                vs = str(v or "").strip()
                if ks and vs in JOURNEY_STAGE_MODES:
                    merged["stage_modes"][ks] = vs
        if "branch_rules" in raw and isinstance(raw.get("branch_rules"), list):
            merged["branch_rules"] = raw["branch_rules"]
    cfg = _sanitize_journey_auto_config(merged)
    now = int(time.time())
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO journey_auto_config(
                account, enabled, stage_modes_json, branch_rules_json, auto_enroll_new_friends,
                delay_min_seconds, delay_max_seconds, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(account) DO UPDATE SET
                enabled=excluded.enabled,
                stage_modes_json=excluded.stage_modes_json,
                branch_rules_json=excluded.branch_rules_json,
                auto_enroll_new_friends=excluded.auto_enroll_new_friends,
                delay_min_seconds=excluded.delay_min_seconds,
                delay_max_seconds=excluded.delay_max_seconds,
                updated_at=excluded.updated_at
            """,
            (
                acc,
                1 if cfg["enabled"] else 0,
                json.dumps(cfg["stage_modes"], ensure_ascii=False),
                json.dumps(cfg["branch_rules"], ensure_ascii=False),
                1 if cfg["auto_enroll_new_friends"] else 0,
                cfg["delay_min_seconds"],
                cfg["delay_max_seconds"],
                now,
            ),
        )
        conn.commit()
    job = get_journey_job(acc, root=root)
    if cfg["enabled"]:
        if not job:
            create_job(
                acc,
                "journey_auto",
                schedule_mode="t_plus_n",
                status="active",
                config=cfg,
                root=root,
            )
        elif job["status"] in {"paused", "draft", "cancelled"} and job.get("pausedReason") in {
            "journey_disabled",
            "interrupted_before_completion",
            "manual_pause",
            "",
        }:
            update_job(job["id"], status="active", pausedReason="", config=cfg, root=root)
        else:
            update_job(job["id"], config=cfg, root=root)
    elif job:
        update_job(job["id"], status="paused", pausedReason="journey_disabled", config=cfg, root=root)
    return cfg


def list_enabled_journey_accounts(root: Path | None = None) -> list[str]:
    with _connect(root) as conn:
        rows = conn.execute(
            "SELECT account FROM journey_auto_config WHERE enabled=1 ORDER BY account ASC"
        ).fetchall()
    return [str(r["account"]) for r in rows if str(r["account"] or "").strip()]


# ---------------------------------------------------------------------------
# Friend Request Auto-Accept Configuration (Phase 4)
# ---------------------------------------------------------------------------

DEFAULT_FRIEND_AUTO_CONFIG: dict[str, Any] = {
    "enabled": False,
    "interval_seconds": 30.0,
    "max_per_round": 3,
    "idle_seconds": 10.0,
}


def _sanitize_friend_auto_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    base = dict(DEFAULT_FRIEND_AUTO_CONFIG)
    if not isinstance(raw, dict):
        return base
    base["enabled"] = bool(raw.get("enabled", False))
    try:
        base["interval_seconds"] = max(5.0, float(raw.get("interval_seconds", 30.0)))
    except (TypeError, ValueError):
        base["interval_seconds"] = 30.0
    try:
        base["max_per_round"] = max(1, min(10, int(raw.get("max_per_round", 3))))
    except (TypeError, ValueError):
        base["max_per_round"] = 3
    try:
        base["idle_seconds"] = max(0.0, float(raw.get("idle_seconds", 10.0)))
    except (TypeError, ValueError):
        base["idle_seconds"] = 10.0
    return base


def get_friend_auto_config(account: str, root: Path | None = None) -> dict[str, Any]:
    acc = str(account or "").strip()
    with _connect(root) as conn:
        row = conn.execute(
            "SELECT * FROM friend_auto_config WHERE account=?", (acc,)
        ).fetchone()
    if not row:
        return _sanitize_friend_auto_config(None)
    return _sanitize_friend_auto_config(
        {
            "enabled": bool(row["enabled"]),
            "interval_seconds": float(row["interval_seconds"] or 30.0),
            "max_per_round": int(row["max_per_round"] or 3),
            "idle_seconds": 10.0
            if row["idle_seconds"] is None
            else float(row["idle_seconds"]),
        }
    )


def save_friend_auto_config(
    account: str, raw: dict[str, Any], root: Path | None = None
) -> dict[str, Any]:
    acc = str(account or "").strip()
    cur = get_friend_auto_config(acc, root=root)
    merged = dict(cur)
    if isinstance(raw, dict):
        if "enabled" in raw and raw["enabled"] is not None:
            merged["enabled"] = bool(raw["enabled"])
        for key in ("interval_seconds", "max_per_round", "idle_seconds"):
            if key in raw and raw[key] is not None:
                merged[key] = raw[key]
    cfg = _sanitize_friend_auto_config(merged)
    now = int(time.time())
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO friend_auto_config(
                account, enabled, interval_seconds, max_per_round, idle_seconds, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?)
            ON CONFLICT(account) DO UPDATE SET
                enabled=excluded.enabled,
                interval_seconds=excluded.interval_seconds,
                max_per_round=excluded.max_per_round,
                idle_seconds=excluded.idle_seconds,
                updated_at=excluded.updated_at
            """,
            (
                acc,
                1 if cfg["enabled"] else 0,
                cfg["interval_seconds"],
                cfg["max_per_round"],
                cfg["idle_seconds"],
                now,
            ),
        )
        conn.commit()
    return cfg


def list_enabled_friend_auto_accounts(root: Path | None = None) -> list[str]:
    with _connect(root) as conn:
        rows = conn.execute(
            "SELECT account FROM friend_auto_config WHERE enabled=1 ORDER BY account ASC"
        ).fetchall()
    return [str(r["account"]) for r in rows if str(r["account"] or "").strip()]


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


DEFAULT_AUTO_REPLY_CONFIG: dict[str, Any] = {
    "enabled": False,
    "quiet_seconds": 8.0,
    "countdown_seconds": 20.0,
    "delay_min_seconds": 5.0,
    "delay_max_seconds": 20.0,
    "human_delay_enabled": True,
    "default_mode": "draft",
    "tier_mode_map": {
        "A_high": "draft",
        "B_following": "countdown",
        "C_observing": "draft",
        "won": "draft",
        "invalid": "off",
        "default": "draft",
    },
    "include_groups": False,
    "auto_tag_enabled": False,
    "auto_tag_quiet_seconds": 60.0,
    "knowledge_base_id": "",
    "crm_contacts_only": True,
}

AUTO_REPLY_MODES = {"off", "draft", "countdown", "auto"}
AUTO_REPLY_EVENT_STATUSES = {
    "pending_approval",
    "countdown",
    "auto_queued",
    "sending",
    "sent",
    "outcome_unknown",
    "blocked_redline",
    "human_takeover",
    "rejected",
    "cancelled",
    "skipped",
    "failed",
}


def _sanitize_auto_reply_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    cfg = dict(DEFAULT_AUTO_REPLY_CONFIG)
    cfg["tier_mode_map"] = dict(DEFAULT_AUTO_REPLY_CONFIG["tier_mode_map"])
    if not isinstance(raw, dict):
        return cfg
    for k, v in raw.items():
        if k not in DEFAULT_AUTO_REPLY_CONFIG:
            continue
        if k == "tier_mode_map" and isinstance(v, dict):
            tmap = dict(DEFAULT_AUTO_REPLY_CONFIG["tier_mode_map"])
            for tk, tv in v.items():
                m = str(tv or "").strip()
                if tk in {"A_high", "B_following", "C_observing", "won", "invalid", "default"} and m in AUTO_REPLY_MODES:
                    tmap[tk] = m
            cfg["tier_mode_map"] = tmap
            continue
        if k == "default_mode":
            m = str(v or "").strip()
            cfg[k] = m if m in AUTO_REPLY_MODES and m != "off" else "draft"
        elif k == "knowledge_base_id":
            cfg[k] = str(v or "").strip()[:120]
        elif isinstance(DEFAULT_AUTO_REPLY_CONFIG[k], bool):
            cfg[k] = bool(v)
        elif isinstance(DEFAULT_AUTO_REPLY_CONFIG[k], (int, float)):
            try:
                num = float(v)
                cfg[k] = max(0.0, round(num, 2))
            except (TypeError, ValueError):
                pass
    if cfg["delay_max_seconds"] < cfg["delay_min_seconds"]:
        cfg["delay_max_seconds"] = cfg["delay_min_seconds"]
    cfg["countdown_seconds"] = max(5.0, min(120.0, float(cfg["countdown_seconds"] or 20.0)))
    cfg["quiet_seconds"] = max(0.0, min(60.0, float(cfg["quiet_seconds"] or 8.0)))
    return cfg


def get_auto_reply_config(account: str, root: Path | None = None) -> dict[str, Any]:
    acc = str(account or "").strip()
    with _connect(root) as conn:
        row = conn.execute("SELECT * FROM auto_reply_config WHERE account=?", (acc,)).fetchone()
    if not row:
        return _sanitize_auto_reply_config({})
    row_keys = set(row.keys())
    raw = {
        "enabled": bool(row["enabled"]),
        "quiet_seconds": float(row["quiet_seconds"] or 0.0),
        "countdown_seconds": float(row["countdown_seconds"] or 0.0),
        "delay_min_seconds": float(row["delay_min_seconds"] or 0.0),
        "delay_max_seconds": float(row["delay_max_seconds"] or 0.0),
        "human_delay_enabled": bool(row["human_delay_enabled"]),
        "default_mode": str(row["default_mode"] or "draft"),
        "include_groups": bool(row["include_groups"]),
        "auto_tag_enabled": bool(row["auto_tag_enabled"]),
        "auto_tag_quiet_seconds": float(row["auto_tag_quiet_seconds"] or 0.0),
        "knowledge_base_id": str(row["knowledge_base_id"] or "") if "knowledge_base_id" in row_keys else "",
        "crm_contacts_only": bool(row["crm_contacts_only"]) if "crm_contacts_only" in row_keys else True,
    }
    try:
        raw["tier_mode_map"] = json.loads(row["tier_mode_map_json"] or "{}")
    except Exception:
        raw["tier_mode_map"] = {}
    return _sanitize_auto_reply_config(raw)


def save_auto_reply_config(
    account: str, patch: dict[str, Any], root: Path | None = None
) -> dict[str, Any]:
    acc = str(account or "").strip()
    cur = get_auto_reply_config(acc, root=root)
    merged = dict(cur)
    if isinstance(patch, dict):
        for k, v in patch.items():
            if k in DEFAULT_AUTO_REPLY_CONFIG and v is not None:
                if k == "tier_mode_map" and isinstance(v, dict):
                    tm = dict(cur.get("tier_mode_map") or {})
                    tm.update(v)
                    merged[k] = tm
                else:
                    merged[k] = v
    cfg = _sanitize_auto_reply_config(merged)
    now = int(time.time())
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO auto_reply_config(
                account, enabled, quiet_seconds, countdown_seconds, delay_min_seconds, delay_max_seconds,
                human_delay_enabled, default_mode, tier_mode_map_json, include_groups,
                auto_tag_enabled, auto_tag_quiet_seconds, knowledge_base_id, crm_contacts_only, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(account) DO UPDATE SET
                enabled=excluded.enabled,
                quiet_seconds=excluded.quiet_seconds,
                countdown_seconds=excluded.countdown_seconds,
                delay_min_seconds=excluded.delay_min_seconds,
                delay_max_seconds=excluded.delay_max_seconds,
                human_delay_enabled=excluded.human_delay_enabled,
                default_mode=excluded.default_mode,
                tier_mode_map_json=excluded.tier_mode_map_json,
                include_groups=excluded.include_groups,
                auto_tag_enabled=excluded.auto_tag_enabled,
                auto_tag_quiet_seconds=excluded.auto_tag_quiet_seconds,
                knowledge_base_id=excluded.knowledge_base_id,
                crm_contacts_only=excluded.crm_contacts_only,
                updated_at=excluded.updated_at
            """,
            (
                acc,
                1 if cfg["enabled"] else 0,
                float(cfg["quiet_seconds"]),
                float(cfg["countdown_seconds"]),
                float(cfg["delay_min_seconds"]),
                float(cfg["delay_max_seconds"]),
                1 if cfg["human_delay_enabled"] else 0,
                str(cfg["default_mode"]),
                json.dumps(cfg["tier_mode_map"], ensure_ascii=False),
                1 if cfg["include_groups"] else 0,
                1 if cfg["auto_tag_enabled"] else 0,
                float(cfg["auto_tag_quiet_seconds"]),
                str(cfg.get("knowledge_base_id") or ""),
                1 if cfg.get("crm_contacts_only", True) else 0,
                now,
            ),
        )
        conn.commit()
    return get_auto_reply_config(acc, root=root)


def list_enabled_auto_reply_accounts(root: Path | None = None) -> list[str]:
    with _connect(root) as conn:
        rows = conn.execute("SELECT account FROM auto_reply_config WHERE enabled=1").fetchall()
    return [str(r["account"]) for r in rows if str(r["account"] or "").strip()]


def list_auto_reply_contact_settings(account: str, root: Path | None = None) -> dict[str, dict[str, Any]]:
    with _connect(root) as conn:
        rows = conn.execute(
            "SELECT username, enabled, mode FROM auto_reply_contacts WHERE account=?",
            (str(account or "").strip(),),
        ).fetchall()
    return {
        str(r["username"]): {"enabled": bool(r["enabled"]), "mode": str(r["mode"] or "inherit")}
        for r in rows
    }


def set_auto_reply_contact_setting(
    account: str,
    username: str,
    *,
    enabled: bool | None = None,
    mode: str | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    acc = str(account or "").strip()
    uname = str(username or "").strip()
    if not acc or not uname:
        raise ValueError("缺少 account 或 username")
    now = int(time.time())
    with _connect(root) as conn:
        row = conn.execute(
            "SELECT enabled, mode FROM auto_reply_contacts WHERE account=? AND username=?",
            (acc, uname),
        ).fetchone()
        cur_enabled = bool(row["enabled"]) if row else True
        cur_mode = str(row["mode"] or "inherit") if row else "inherit"
        next_enabled = cur_enabled if enabled is None else bool(enabled)
        next_mode = cur_mode
        if mode is not None:
            m = str(mode or "").strip()
            next_mode = m if m in (AUTO_REPLY_MODES | {"inherit"}) else "inherit"
        conn.execute(
            """
            INSERT INTO auto_reply_contacts(account, username, enabled, mode, updated_at)
            VALUES(?, ?, ?, ?, ?)
            ON CONFLICT(account, username) DO UPDATE SET
                enabled=excluded.enabled, mode=excluded.mode, updated_at=excluded.updated_at
            """,
            (acc, uname, 1 if next_enabled else 0, next_mode, now),
        )
        conn.commit()
    return {"account": acc, "username": uname, "enabled": next_enabled, "mode": next_mode}


def list_auto_reply_takeovers(account: str, root: Path | None = None) -> list[dict[str, Any]]:
    with _connect(root) as conn:
        rows = conn.execute(
            "SELECT * FROM auto_reply_takeovers WHERE account=? ORDER BY created_at DESC",
            (str(account or "").strip(),),
        ).fetchall()
    return [
        {
            "username": r["username"],
            "reason": r["reason"],
            "source": r["source"],
            "createdAt": int(r["created_at"] or 0),
        }
        for r in rows
    ]


def add_auto_reply_takeover(
    account: str, username: str, reason: str, *, source: str = "auto_reply", root: Path | None = None
) -> None:
    acc = str(account or "").strip()
    uname = str(username or "").strip()
    if not acc or not uname:
        return
    now = int(time.time())
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO auto_reply_takeovers(account, username, reason, source, created_at)
            VALUES(?, ?, ?, ?, ?)
            ON CONFLICT(account, username) DO UPDATE SET reason=excluded.reason, source=excluded.source, created_at=excluded.created_at
            """,
            (acc, uname, str(reason or "")[:240], str(source or "auto_reply"), now),
        )
        conn.commit()


def clear_auto_reply_takeover(account: str, username: str, root: Path | None = None) -> bool:
    with _connect(root) as conn:
        cur = conn.execute(
            "DELETE FROM auto_reply_takeovers WHERE account=? AND username=?",
            (str(account or "").strip(), str(username or "").strip()),
        )
        conn.commit()
    return cur.rowcount > 0


def get_auto_reply_state(account: str, username: str, root: Path | None = None) -> dict[str, Any] | None:
    with _connect(root) as conn:
        row = conn.execute(
            "SELECT * FROM auto_reply_state WHERE account=? AND username=?",
            (str(account or "").strip(), str(username or "").strip()),
        ).fetchone()
    if not row:
        return None
    try:
        texts = json.loads(row["pending_texts_json"] or "[]")
        if not isinstance(texts, list):
            texts = []
    except Exception:
        texts = []
    return {
        "account": row["account"],
        "username": row["username"],
        "lastLocalId": int(row["last_local_id"] or 0),
        "pendingTexts": texts,
        "pendingFirstAt": float(row["pending_first_at"] or 0.0),
        "pendingUpdatedAt": float(row["pending_updated_at"] or 0.0),
        "pendingMsgKey": str(row["pending_msg_key"] or ""),
        "pendingLocalId": int(row["pending_local_id"] or 0),
        "lastTagLocalId": int(row["last_tag_local_id"] or 0),
        "lastTagAt": float(row["last_tag_at"] or 0.0),
        "lastIncomingAt": float(row["last_incoming_at"] or 0.0),
        "updatedAt": int(row["updated_at"] or 0),
    }


def upsert_auto_reply_state(
    account: str, username: str, *, root: Path | None = None, **fields: Any
) -> dict[str, Any]:
    acc = str(account or "").strip()
    uname = str(username or "").strip()
    now = int(time.time())
    cur = get_auto_reply_state(acc, uname, root=root) or {
        "lastLocalId": 0,
        "pendingTexts": [],
        "pendingFirstAt": 0.0,
        "pendingUpdatedAt": 0.0,
        "pendingMsgKey": "",
        "pendingLocalId": 0,
        "lastTagLocalId": 0,
        "lastTagAt": 0.0,
        "lastIncomingAt": 0.0,
    }
    cur.update(fields)
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO auto_reply_state(
                account, username, last_local_id, pending_texts_json, pending_first_at,
                pending_updated_at, pending_msg_key, pending_local_id, last_tag_local_id, last_tag_at,
                last_incoming_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(account, username) DO UPDATE SET
                last_local_id=excluded.last_local_id,
                pending_texts_json=excluded.pending_texts_json,
                pending_first_at=excluded.pending_first_at,
                pending_updated_at=excluded.pending_updated_at,
                pending_msg_key=excluded.pending_msg_key,
                pending_local_id=excluded.pending_local_id,
                last_tag_local_id=excluded.last_tag_local_id,
                last_tag_at=excluded.last_tag_at,
                last_incoming_at=excluded.last_incoming_at,
                updated_at=excluded.updated_at
            """,
            (
                acc,
                uname,
                int(cur.get("lastLocalId") or 0),
                json.dumps(list(cur.get("pendingTexts") or []), ensure_ascii=False),
                float(cur.get("pendingFirstAt") or 0.0),
                float(cur.get("pendingUpdatedAt") or 0.0),
                str(cur.get("pendingMsgKey") or ""),
                int(cur.get("pendingLocalId") or 0),
                int(cur.get("lastTagLocalId") or 0),
                float(cur.get("lastTagAt") or 0.0),
                float(cur.get("lastIncomingAt") or 0.0),
                now,
            ),
        )
        conn.commit()
    return get_auto_reply_state(acc, uname, root=root) or cur


def _row_to_auto_reply_event(row: sqlite3.Row) -> dict[str, Any]:
    try:
        bubbles = json.loads(row["bubbles_json"] or "[]")
        if not isinstance(bubbles, list):
            bubbles = []
    except Exception:
        bubbles = []
    try:
        redline = json.loads(row["redline_json"] or "null")
    except Exception:
        redline = None
    return {
        "id": row["id"],
        "account": row["account"],
        "username": row["username"],
        "displayName": row["display_name"],
        "messageKey": row["message_key"],
        "incomingText": row["incoming_text"],
        "draftText": row["draft_text"],
        "bubbles": bubbles,
        "mode": row["mode"],
        "status": row["status"],
        "redline": redline,
        "reason": row["reason"],
        "operationId": row["operation_id"],
        "scheduledAt": float(row["scheduled_at"] or 0.0),
        "sentAt": float(row["sent_at"] or 0.0),
        "createdAt": float(row["created_at"] or 0.0),
        "updatedAt": float(row["updated_at"] or 0.0),
    }


def create_auto_reply_event(
    *,
    account: str,
    username: str,
    display_name: str,
    message_key: str,
    incoming_text: str,
    draft_text: str = "",
    bubbles: list[str] | None = None,
    mode: str = "draft",
    status: str = "pending_approval",
    redline: Any = None,
    reason: str = "",
    scheduled_at: float = 0.0,
    operation_id: str = "",
    created_at: float | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    eid = uuid.uuid4().hex
    now = float(created_at if created_at is not None else time.time())
    acc = str(account or "").strip()
    uname = str(username or "").strip()
    with _connect(root) as conn:
        existing = conn.execute(
            "SELECT * FROM auto_reply_events WHERE account=? AND username=? AND message_key=?",
            (acc, uname, str(message_key)),
        ).fetchone()
        if existing:
            return _row_to_auto_reply_event(existing)
        conn.execute(
            """
            INSERT INTO auto_reply_events(
                id, account, username, display_name, message_key, incoming_text,
                draft_text, bubbles_json, mode, status, redline_json, reason,
                operation_id, scheduled_at, sent_at, created_at, updated_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                eid,
                acc,
                uname,
                str(display_name or uname),
                str(message_key or ""),
                str(incoming_text or "")[:2000],
                str(draft_text or "")[:2000],
                json.dumps(list(bubbles or []), ensure_ascii=False),
                str(mode or "draft"),
                str(status or "pending_approval"),
                json.dumps(redline, ensure_ascii=False),
                str(reason or "")[:500],
                str(operation_id or f"ar-{eid}"),
                float(scheduled_at or 0.0),
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM auto_reply_events WHERE id=?", (eid,)).fetchone()
    return _row_to_auto_reply_event(row)


def get_auto_reply_event(event_id: str, root: Path | None = None) -> dict[str, Any] | None:
    with _connect(root) as conn:
        row = conn.execute("SELECT * FROM auto_reply_events WHERE id=?", (str(event_id),)).fetchone()
    return _row_to_auto_reply_event(row) if row else None


def update_auto_reply_event(event_id: str, *, root: Path | None = None, **fields: Any) -> dict[str, Any] | None:
    mapping = {
        "draftText": "draft_text",
        "bubbles": "bubbles_json",
        "status": "status",
        "reason": "reason",
        "scheduledAt": "scheduled_at",
        "sentAt": "sent_at",
        "operationId": "operation_id",
        "displayName": "display_name",
        "redline": "redline_json",
        "incomingText": "incoming_text",
    }
    sets = ["updated_at=?"]
    params: list[Any] = [float(time.time())]
    for k, v in fields.items():
        col = mapping.get(k)
        if not col:
            continue
        if k in {"bubbles", "redline"}:
            v = json.dumps(v, ensure_ascii=False)
        sets.append(f"{col}=?")
        params.append(v)
    params.append(str(event_id))
    with _connect(root) as conn:
        conn.execute(f"UPDATE auto_reply_events SET {', '.join(sets)} WHERE id=?", params)
        conn.commit()
    return get_auto_reply_event(event_id, root=root)


def list_auto_reply_events(
    account: str | None = None,
    *,
    status: str = "",
    limit: int = 100,
    offset: int = 0,
    root: Path | None = None,
) -> dict[str, Any]:
    lim = max(1, min(300, int(limit or 100)))
    off = max(0, int(offset or 0))
    clauses: list[str] = []
    params: list[Any] = []
    if account:
        clauses.append("account=?")
        params.append(str(account))
    if status:
        clauses.append("status=?")
        params.append(str(status))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _connect(root) as conn:
        total = int(conn.execute(f"SELECT COUNT(*) FROM auto_reply_events {where}", params).fetchone()[0])
        rows = conn.execute(
            f"SELECT * FROM auto_reply_events {where} ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
            [*params, lim, off],
        ).fetchall()
    return {"items": [_row_to_auto_reply_event(r) for r in rows], "total": total}


def list_due_auto_reply_events(now_ts: float, account: str | None = None, root: Path | None = None) -> list[dict[str, Any]]:
    clauses = ["status IN ('countdown', 'auto_queued')", "scheduled_at <= ?"]
    params: list[Any] = [float(now_ts)]
    if account:
        clauses.append("account=?")
        params.append(str(account))
    with _connect(root) as conn:
        rows = conn.execute(
            f"SELECT * FROM auto_reply_events WHERE {' AND '.join(clauses)} ORDER BY scheduled_at ASC LIMIT 50",
            params,
        ).fetchall()
    return [_row_to_auto_reply_event(r) for r in rows]


def cancel_pending_events_for_contact(
    account: str, username: str, *, reason: str = "already_replied", root: Path | None = None
) -> int:
    now = float(time.time())
    with _connect(root) as conn:
        cur = conn.execute(
            """
            UPDATE auto_reply_events
            SET status='cancelled', reason=?, updated_at=?
            WHERE account=? AND username=? AND status IN ('countdown', 'auto_queued')
            """,
            (str(reason), now, str(account or "").strip(), str(username or "").strip()),
        )
        conn.commit()
    return int(cur.rowcount or 0)


def cancel_pending_events_for_account(account: str, *, reason: str = "auto_reply_disabled", root: Path | None = None) -> int:
    now = float(time.time())
    with _connect(root) as conn:
        cur = conn.execute(
            """
            UPDATE auto_reply_events
            SET status='cancelled', reason=?, updated_at=?
            WHERE account=? AND status IN ('pending_approval', 'countdown', 'auto_queued')
            """,
            (str(reason), now, str(account or "").strip()),
        )
        conn.commit()
    return int(cur.rowcount or 0)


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
