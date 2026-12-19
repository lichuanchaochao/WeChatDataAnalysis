from __future__ import annotations

import logging
import random
import sqlite3
import time
from pathlib import Path
from typing import Any

from .app_paths import get_output_databases_dir
from .automation_audience import should_exit_journey
from .automation_store import (
    compute_contact_insights,
    create_run_if_absent,
    ensure_journey_job,
    get_journey_auto_config,
    get_journey_job,
    get_run_by_key,
    list_enabled_journey_accounts,
)
from .broadcast_service import has_unfilled_placeholder, render_template
from .crm_store import (
    compute_journey_due_tasks,
    get_crm_contact,
    is_non_customer_account,
    upsert_crm_contact,
)

logger = logging.getLogger(__name__)

_ENROLL_SCAN_INTERVAL_SEC = 60.0
_LAST_ENROLL_SCAN: dict[tuple[str, str], float] = {}


def _journey_run_key(
    username: str, stage: str, step_id: str, stage_entered_at: int
) -> str:
    return f"journey:{username}:{stage}:{step_id}:{int(stage_entered_at or 0)}"


def _load_live_contacts(account_dir: Path | None) -> tuple[list[dict[str, Any]], str]:
    if account_dir and Path(account_dir).exists():
        try:
            from . import wcdb_realtime as wr

            conn = wr.WCDB_REALTIME.ensure_connected(Path(account_dir))
            rows = wr.get_contacts_compact(conn.handle)
            if isinstance(rows, list) and rows:
                return rows, "live_wcdb"
        except Exception:
            pass
        db_path = Path(account_dir) / "contact.db"
        if db_path.exists():
            try:
                conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=3.0)
                conn.row_factory = sqlite3.Row
                cur = conn.cursor()
                cols = {r[1] for r in cur.execute("PRAGMA table_info(contact)").fetchall()}
                if cols:
                    sel_parts = []
                    for cand in ("username", "remark", "nick_name", "alias", "local_type"):
                        sel_parts.append(f"{cand} AS {cand}" if cand in cols else f"'' AS {cand}")
                    rows = [
                        dict(r)
                        for r in cur.execute(f"SELECT {', '.join(sel_parts)} FROM contact").fetchall()
                    ]
                    conn.close()
                    return rows, "local_contact_db"
                conn.close()
            except Exception:
                pass
    return [], "local_empty"


def enroll_friend_changes(
    account: str,
    changes: list[dict[str, Any]] | None,
    *,
    root: Path | None = None,
) -> list[str]:
    """Enroll newly added friend contacts into CRM nurture + new_icebreak journey.

    Requires journey automation enabled and auto_enroll_new_friends=true (both
    default off). Skips groups, official/system accounts, non-customer accounts,
    and contacts that already have a CRM record.
    """
    acc = str(account or "").strip()
    if not acc:
        return []
    cfg = get_journey_auto_config(acc, root=root)
    if not (cfg.get("enabled") and cfg.get("auto_enroll_new_friends")):
        return []
    enrolled: list[str] = []
    seen: set[str] = set()
    for ch in changes or []:
        if not isinstance(ch, dict) or ch.get("event") != "added":
            continue
        wxid = str(ch.get("wxid") or "").strip()
        if not wxid or wxid in seen or wxid.endswith("@chatroom"):
            continue
        seen.add(wxid)
        after = ch.get("after") if isinstance(ch.get("after"), dict) else {}
        if str(after.get("type") or "").strip() in {"group", "official", "system"}:
            continue
        display = str(after.get("displayName") or ch.get("displayName") or wxid).strip()
        if is_non_customer_account(wxid, display):
            continue
        if get_crm_contact(acc, wxid, root=root):
            continue
        upsert_crm_contact(
            acc,
            wxid,
            display_name=display or wxid,
            avatar="",
            pool="nurture",
            journey_stage="new_icebreak",
            root=root,
        )
        enrolled.append(wxid)
    return enrolled


def _enroll_new_friends(
    account: str,
    *,
    now_ts: float,
    root: Path | None = None,
    force: bool = False,
) -> list[str]:
    acc = str(account or "").strip()
    key = (str(root or ""), acc)
    last = _LAST_ENROLL_SCAN.get(key, 0.0)
    if not force and now_ts - last < _ENROLL_SCAN_INTERVAL_SEC:
        return []
    _LAST_ENROLL_SCAN[key] = now_ts
    try:
        acc_dir = get_output_databases_dir() / acc
    except Exception:
        acc_dir = None
    rows, source = _load_live_contacts(acc_dir)
    if not rows:
        return []
    try:
        data = compute_contact_insights(acc, rows, source=source, now_ts=int(now_ts), root=root)
    except Exception:
        logger.exception("[journey] contact insights refresh failed for %s", acc)
        return []
    if data.get("isFirstBaseline"):
        return []
    now_int = int(now_ts)
    fresh_added = [
        ch
        for ch in (data.get("changes") or [])
        if isinstance(ch, dict)
        and ch.get("event") == "added"
        and int(ch.get("observedAt") or 0) == now_int
    ]
    return enroll_friend_changes(acc, fresh_added, root=root)


def preview_journey(
    account: str,
    *,
    now_ts: float | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    acc = str(account or "").strip()
    now = float(now_ts if now_ts is not None else time.time())
    cfg = get_journey_auto_config(acc, root=root)
    job = get_journey_job(acc, root=root)
    due_tasks = compute_journey_due_tasks(acc, now_ts=int(now), root=root)
    items: list[dict[str, Any]] = []
    for task in due_tasks:
        uname = str(task.get("username") or "")
        stage = str(task.get("journeyStage") or "")
        step_id = str(task.get("stepId") or "")
        display = str(task.get("displayName") or uname)
        contact = get_crm_contact(acc, uname, root=root) or {}
        stage_entered = int(contact.get("stageEnteredAt") or 0)
        run_key = _journey_run_key(uname, stage, step_id, stage_entered)
        mode = str((cfg.get("stage_modes") or {}).get(stage) or "draft")
        exit_info = should_exit_journey(acc, uname, root=root, now_ts=now)
        existing = get_run_by_key(job["id"], run_key, root=root) if job else None
        content = str(task.get("content") or task.get("stepTitle") or "").strip()
        rendered = render_template(
            content, {"displayName": display, "username": uname}
        )
        if existing:
            action = f"already_{existing['status']}"
        elif exit_info.get("exit"):
            action = "exit"
        elif mode == "off":
            action = "off"
        elif mode == "auto":
            action = "will_auto"
        else:
            action = "will_draft"
        items.append(
            {
                **task,
                "displayName": display,
                "renderedText": rendered,
                "mode": mode,
                "runKey": run_key,
                "action": action,
                "exit": bool(exit_info.get("exit")),
                "exitReason": str(exit_info.get("reason") or ""),
                "existingRunId": existing["id"] if existing else "",
                "existingRunStatus": existing["status"] if existing else "",
                "placeholder": has_unfilled_placeholder(rendered),
            }
        )
    return {
        "status": "success",
        "account": acc,
        "config": cfg,
        "job": job,
        "tasks": items,
        "dueCount": len(items),
        "readyCount": sum(1 for it in items if it["action"] in {"will_draft", "will_auto"}),
    }


def scan_journey_once(
    account: str,
    *,
    now_ts: float | None = None,
    root: Path | None = None,
    force_enroll_scan: bool = False,
) -> dict[str, Any]:
    acc = str(account or "").strip()
    if not acc:
        return {"account": acc, "enabled": False, "reason": "missing_account"}
    cfg = get_journey_auto_config(acc, root=root)
    if not cfg.get("enabled"):
        return {
            "account": acc,
            "enabled": False,
            "scanned": 0,
            "createdDraft": 0,
            "createdAuto": 0,
            "createdSkipped": 0,
            "exited": 0,
            "enrolled": [],
        }
    now = float(now_ts if now_ts is not None else time.time())
    job = ensure_journey_job(acc, root=root)
    if job["status"] != "active":
        return {
            "account": acc,
            "enabled": True,
            "skipped": True,
            "jobStatus": job["status"],
            "pausedReason": job.get("pausedReason") or "",
            "scanned": 0,
            "createdDraft": 0,
            "createdAuto": 0,
            "createdSkipped": 0,
            "exited": 0,
            "enrolled": [],
        }

    enrolled: list[str] = []
    if cfg.get("auto_enroll_new_friends"):
        try:
            enrolled = _enroll_new_friends(
                acc, now_ts=now, root=root, force=force_enroll_scan
            )
        except Exception:
            logger.exception("[journey] auto-enroll failed for %s", acc)

    due_tasks = compute_journey_due_tasks(acc, now_ts=int(now), root=root)
    created_draft = 0
    created_auto = 0
    created_skipped = 0
    exited = 0
    exit_reasons: dict[str, int] = {}
    existing_count = 0
    created_keys: list[str] = []

    delay_lo = float(cfg.get("delay_min_seconds") or 5.0)
    delay_hi = max(delay_lo, float(cfg.get("delay_max_seconds") or 20.0))

    for task in due_tasks:
        uname = str(task.get("username") or "").strip()
        stage = str(task.get("journeyStage") or "").strip()
        step_id = str(task.get("stepId") or "").strip()
        if not uname or not stage or not step_id:
            continue
        mode = str((cfg.get("stage_modes") or {}).get(stage) or "draft")
        if mode == "off":
            continue
        contact = get_crm_contact(acc, uname, root=root) or {}
        stage_entered = int(contact.get("stageEnteredAt") or 0)
        run_key = _journey_run_key(uname, stage, step_id, stage_entered)
        if get_run_by_key(job["id"], run_key, root=root):
            existing_count += 1
            continue
        exit_info = should_exit_journey(acc, uname, root=root, now_ts=now)
        if exit_info.get("exit"):
            exited += 1
            reason = str(exit_info.get("reason") or "exit")
            exit_reasons[reason] = exit_reasons.get(reason, 0) + 1
            continue

        display = str(task.get("displayName") or uname)
        content = str(task.get("content") or task.get("stepTitle") or "").strip()
        rendered = render_template(content, {"displayName": display, "username": uname})
        placeholder = has_unfilled_placeholder(rendered)
        target = {
            "username": uname,
            "displayName": display,
            "avatar": str(task.get("avatar") or ""),
            "type": "friend",
            "pool": str(task.get("pool") or contact.get("pool") or ""),
            "journeyStage": stage,
            "intentTier": str(contact.get("intentTier") or ""),
            "stepId": step_id,
            "stepTitle": str(task.get("stepTitle") or ""),
            "stageEnteredAt": stage_entered,
            "dueDate": str(task.get("dueDate") or ""),
            "overdueDays": int(task.get("overdueDays") or 0),
            "channel": str(task.get("channel") or "1v1"),
            "renderedText": rendered,
            "variantSource": "journey_sop",
            "skipReason": "unfilled_placeholder" if placeholder else "",
        }

        if placeholder and mode == "auto":
            run, created = create_run_if_absent(
                job["id"],
                run_key,
                planned_at=0.0,
                status="skipped",
                target=target,
                error="unfilled_placeholder",
                result={"reason": "unfilled_placeholder"},
                root=root,
            )
            if created:
                created_skipped += 1
                created_keys.append(run_key)
            continue

        if mode == "draft":
            run, created = create_run_if_absent(
                job["id"],
                run_key,
                planned_at=0.0,
                status="pending_approval",
                target=target,
                root=root,
            )
            if created:
                created_draft += 1
                created_keys.append(run_key)
        else:
            delay = random.uniform(delay_lo, delay_hi)
            run, created = create_run_if_absent(
                job["id"],
                run_key,
                planned_at=now + delay,
                status="scheduled",
                target=target,
                root=root,
            )
            if created:
                created_auto += 1
                created_keys.append(run_key)

    return {
        "account": acc,
        "enabled": True,
        "scanned": len(due_tasks),
        "existing": existing_count,
        "createdDraft": created_draft,
        "createdAuto": created_auto,
        "createdSkipped": created_skipped,
        "createdKeys": created_keys,
        "exited": exited,
        "exitReasons": exit_reasons,
        "enrolled": enrolled,
    }


def scan_all_journey_accounts(
    *, now_ts: float | None = None, root: Path | None = None
) -> list[dict[str, Any]]:
    now = float(now_ts if now_ts is not None else time.time())
    return [
        scan_journey_once(acc, now_ts=now, root=root)
        for acc in list_enabled_journey_accounts(root=root)
    ]
