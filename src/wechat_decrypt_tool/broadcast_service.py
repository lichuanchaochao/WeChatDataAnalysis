from __future__ import annotations

import asyncio
import calendar
import json
import logging
import random
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from .app_paths import get_output_databases_dir
from .automation_audience import resolve_audience, should_exit_journey
from .automation_governor import sample_proactive_interval_seconds
from .automation_store import (
    cancel_pending_runs_for_contact,
    count_runs_by_status,
    create_job,
    create_runs_bulk,
    delete_job,
    delete_runs_for_job,
    get_governor_config,
    get_job,
    get_run,
    list_due_runs,
    list_enabled_journey_accounts,
    list_jobs,
    list_runs,
    update_job,
    update_run,
)
from .crm_store import complete_journey_step, record_touch_log
from .message_compose import clean_file_paths
from .wechat_sender import send_via_gateway

logger = logging.getLogger(__name__)

PENDING_RUN_STATUSES = {"preview", "pending_approval", "scheduled", "sending"}
TERMINAL_RUN_STATUSES = {"done", "failed", "skipped", "cancelled", "rejected", "outcome_unknown"}
VALID_RECURRENCE_TYPES = {"none", "weekly", "monthly"}


def _normalize_recurrence(payload: dict[str, Any]) -> dict[str, Any]:
    rtype = str(payload.get("recurrence_type") or "none").strip().lower()
    if rtype not in VALID_RECURRENCE_TYPES:
        rtype = "none"
    try:
        interval = max(1, min(12, int(payload.get("recurrence_interval") or 1)))
    except (TypeError, ValueError):
        interval = 1
    until_ts = _to_ts(payload.get("recurrence_until"))
    try:
        max_runs = max(0, min(365, int(payload.get("recurrence_max_runs") or 0)))
    except (TypeError, ValueError):
        max_runs = 0
    try:
        occ_idx = max(1, int(payload.get("occurrence_index") or 1))
    except (TypeError, ValueError):
        occ_idx = 1
    return {
        "recurrence_type": rtype,
        "recurrence_interval": interval,
        "recurrence_until": until_ts,
        "recurrence_max_runs": max_runs,
        "recurrence_auto_confirm": bool(payload.get("recurrence_auto_confirm", False)),
        "occurrence_index": occ_idx,
        "recurrence_parent_id": str(payload.get("recurrence_parent_id") or "").strip(),
        "next_occurrence_job_id": str(payload.get("next_occurrence_job_id") or "").strip(),
    }


def compute_next_recurrence_ts(
    base_ts: float, recurrence_type: str, interval: int = 1
) -> float:
    ts = float(base_ts or 0.0)
    if ts <= 0:
        return 0.0
    rtype = str(recurrence_type or "none").strip().lower()
    step = max(1, min(12, int(interval or 1)))
    dt = datetime.fromtimestamp(ts)
    if rtype == "weekly":
        return float((dt + timedelta(weeks=step)).timestamp())
    if rtype == "monthly":
        total_months = (dt.year * 12 + (dt.month - 1)) + step
        target_year = total_months // 12
        target_month = (total_months % 12) + 1
        max_day = calendar.monthrange(target_year, target_month)[1]
        target_day = min(dt.day, max_day)
        nxt = dt.replace(year=target_year, month=target_month, day=target_day)
        return float(nxt.timestamp())
    return 0.0


def has_unfilled_placeholder(text: str) -> bool:
    t = str(text or "")
    return "[待填" in t or "待填:" in t or "待填：" in t


def render_template(template: str, target: dict[str, Any]) -> str:
    text = str(template or "")
    name = str(target.get("displayName") or target.get("username") or "").strip()
    short = name[:1] if name else ""
    for ph in ("{displayName}", "{name}", "{昵称}", "{称呼}"):
        text = text.replace(ph, name)
    text = text.replace("{shortName}", short)
    return text.strip()


def _default_rewrite_variant(text: str, target: dict[str, Any]) -> str:
    """Optional semantic-preserving rewrite via AI; always falls back to template on error."""
    try:
        from .ai.service import get_ai_service

        ai_svc = get_ai_service()
        profile = ai_svc.models.resolve_for_task("broadcast_variant")
        client = ai_svc.models.client(profile)
        name = str(target.get("displayName") or target.get("username") or "")
        prompt = (
            "把下面这条发给微信客户的消息做轻微拟人改写：语义、金额、日期、承诺和关键信息必须完全不变，"
            "只调整称呼/语气/措辞，不要加表情，不要编造，不要以「在吗/忙吗」开头。只输出改写后的正文。\n"
            f"客户称呼：{name}\n原消息：{text}"
        )
        resp = client.invoke(prompt)
        raw = str(getattr(resp, "content", resp) or "").strip()
        if raw and len(raw) <= 800 and not has_unfilled_placeholder(raw):
            return raw
    except Exception:
        pass
    return text


def _to_ts(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _estimate_schedule(account: str, count: int, start_ts: float, root: Path | None = None) -> dict[str, float]:
    cfg = get_governor_config(account, root=root)
    lo = max(1.0, _to_ts(cfg.get("interval_min_seconds")) or 20.0)
    hi = max(lo, _to_ts(cfg.get("interval_max_seconds")) or 60.0)
    avg = (lo + hi) / 2.0
    rest_every = int(cfg.get("rest_every_n") or 0)
    rest_avg = max(0.0, (_to_ts(cfg.get("rest_min_seconds")) + _to_ts(cfg.get("rest_max_seconds"))) / 2.0)
    t = float(start_ts)
    for i in range(max(0, int(count) - 1)):
        t += avg
        if rest_every > 0 and (i + 1) % rest_every == 0:
            t += rest_avg
    return {"firstAt": float(start_ts), "estimatedEndAt": float(t)}


def preview_broadcast(
    account: str,
    payload: dict[str, Any],
    *,
    root: Path | None = None,
    now_ts: float | None = None,
    variant_fn: Callable[[str, dict[str, Any]], str] | None = None,
) -> dict[str, Any]:
    acc = str(account or "").strip()
    if not acc:
        raise ValueError("缺少账号参数")
    now = float(now_ts if now_ts is not None else time.time())
    filters = payload.get("filters") if isinstance(payload.get("filters"), dict) else {}
    text = str(payload.get("text") or "").strip()
    files = clean_file_paths(payload.get("files") or [])
    ai_variant_enabled = bool(payload.get("ai_variant_enabled", False))
    schedule_mode = str(payload.get("schedule_mode") or "immediate").strip()
    scheduled_at = _to_ts(payload.get("scheduled_at"))

    audience = resolve_audience(acc, filters, root=root, now_ts=now)
    preview: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = list(audience.get("skipped") or [])

    for t in audience.get("eligible") or []:
        rendered = render_template(text, t)
        source = "template"
        if ai_variant_enabled and rendered:
            try:
                if variant_fn is not None:
                    v = str(variant_fn(rendered, t) or "").strip()
                else:
                    v = _default_rewrite_variant(rendered, t).strip()
                if v:
                    if v != rendered and not has_unfilled_placeholder(v):
                        source = "ai"
                    rendered = v
            except Exception:
                source = "template"
        if not rendered and not files:
            skipped.append(
                {
                    "username": t["username"],
                    "displayName": t.get("displayName") or t["username"],
                    "skipReason": "empty_content",
                }
            )
            continue
        if has_unfilled_placeholder(rendered):
            skipped.append(
                {
                    "username": t["username"],
                    "displayName": t.get("displayName") or t["username"],
                    "skipReason": "unfilled_placeholder",
                    "renderedText": rendered,
                }
            )
            continue
        preview.append(
            {
                "username": t["username"],
                "displayName": t.get("displayName") or t["username"],
                "avatar": t.get("avatar") or "",
                "type": t.get("type") or "friend",
                "pool": t.get("pool") or "",
                "journeyStage": t.get("journeyStage") or "",
                "intentTier": t.get("intentTier") or "",
                "tags": list(t.get("tags") or []),
                "renderedText": rendered,
                "variantSource": source,
                "skipReason": "",
            }
        )

    start_base = now
    if schedule_mode in {"calendar", "scheduled"} and scheduled_at > 0:
        start_base = max(now, scheduled_at)
    eta = _estimate_schedule(acc, len(preview), start_base, root=root)
    skipped_by_reason: dict[str, int] = {}
    for s in skipped:
        reason = str(s.get("skipReason") or "skipped")
        skipped_by_reason[reason] = skipped_by_reason.get(reason, 0) + 1

    variant_stats = {
        "ai": sum(1 for p in preview if p.get("variantSource") == "ai"),
        "template": sum(1 for p in preview if p.get("variantSource") == "template"),
        "manual": sum(1 for p in preview if p.get("variantSource") == "manual"),
        "total": len(preview),
    }
    group_count = sum(1 for p in preview if p.get("type") == "group")
    type_counts = {"group": group_count, "friend": len(preview) - group_count}

    return {
        "status": "success",
        "account": acc,
        "eligibleCount": len(preview),
        "skippedCount": len(skipped),
        "totalCandidates": len(preview) + len(skipped),
        "preview": preview,
        "skipped": skipped,
        "skippedByReason": skipped_by_reason,
        "variantStats": variant_stats,
        "targetTypeCounts": type_counts,
        "estimatedStartAt": eta["firstAt"],
        "estimatedEndAt": eta["estimatedEndAt"],
    }


def _job_payload_config(
    payload: dict[str, Any], *, title: str = "", kind: str = "broadcast", preview: dict[str, Any] | None = None
) -> dict[str, Any]:
    schedule_mode_raw = str(payload.get("schedule_mode") or "immediate").strip()
    if kind == "calendar_task" or schedule_mode_raw in {"calendar", "scheduled"}:
        schedule_mode = "calendar"
    else:
        schedule_mode = "immediate"
    rec = _normalize_recurrence(payload) if kind == "calendar_task" else {}
    cfg: dict[str, Any] = {
        "title": str(title or payload.get("title") or "").strip(),
        "filters": payload.get("filters") if isinstance(payload.get("filters"), dict) else {},
        "text": str(payload.get("text") or ""),
        "files": clean_file_paths(payload.get("files") or []),
        "ai_variant_enabled": bool(payload.get("ai_variant_enabled", False)),
        "schedule_mode": schedule_mode,
        "scheduled_at": _to_ts(payload.get("scheduled_at")),
        **rec,
    }
    if preview is not None:
        cfg["previewSkipped"] = list(preview.get("skipped") or [])[:200]
        cfg["previewSkippedByReason"] = dict(preview.get("skippedByReason") or {})
        cfg["estimatedStartAt"] = preview.get("estimatedStartAt") or 0.0
        cfg["estimatedEndAt"] = preview.get("estimatedEndAt") or 0.0
        cfg["totalCandidates"] = preview.get("totalCandidates") or 0
    return cfg


def create_broadcast_job(
    account: str,
    payload: dict[str, Any],
    *,
    kind: str = "broadcast",
    root: Path | None = None,
    now_ts: float | None = None,
    variant_fn: Callable[[str, dict[str, Any]], str] | None = None,
) -> dict[str, Any]:
    acc = str(account or "").strip()
    if not acc:
        raise ValueError("缺少账号参数")
    text = str(payload.get("text") or "").strip()
    files = clean_file_paths(payload.get("files") or [])
    if not text and not files:
        raise ValueError("发送文案或附件不能为空")
    schedule_mode = str(payload.get("schedule_mode") or "immediate").strip()
    scheduled_at = _to_ts(payload.get("scheduled_at"))
    if kind == "calendar_task" and scheduled_at <= 0:
        raise ValueError("日历排期任务必须设置 scheduled_at")

    preview = preview_broadcast(
        acc, payload, root=root, now_ts=now_ts, variant_fn=variant_fn
    )
    cfg = _job_payload_config(payload, kind=kind, preview=preview)
    job = create_job(
        acc,
        str(kind or "broadcast"),
        schedule_mode="calendar" if cfg["schedule_mode"] == "calendar" else "immediate",
        next_run_at=scheduled_at if cfg["schedule_mode"] == "calendar" else 0.0,
        config=cfg,
        status="draft",
        root=root,
    )
    runs_payload = [
        {
            "runKey": item["username"],
            "plannedAt": 0.0,
            "status": "preview",
            "target": {**item, "skipReason": ""},
        }
        for item in preview["preview"]
    ]
    if runs_payload:
        create_runs_bulk(job["id"], runs_payload, root=root)
    detail = serialize_job(job["id"], root=root)
    return {
        "status": "success",
        "account": acc,
        "job": detail,
        "preview": preview,
    }


def serialize_job(job_id: str, *, root: Path | None = None, include_runs: bool = True) -> dict[str, Any]:
    job = get_job(job_id, root=root)
    if not job:
        return {}
    runs = list_runs(job_id, root=root) if include_runs else []
    counts = count_runs_by_status(job_id, root=root)
    pending = sum(counts.get(s, 0) for s in PENDING_RUN_STATUSES)
    progress = {
        "total": counts.get("total", 0),
        "done": counts.get("done", 0),
        "failed": counts.get("failed", 0),
        "skipped": counts.get("skipped", 0),
        "cancelled": counts.get("cancelled", 0),
        "rejected": counts.get("rejected", 0),
        "outcomeUnknown": counts.get("outcome_unknown", 0),
        "pending": pending,
    }
    out = {**job, "progress": progress}
    if include_runs:
        out["runs"] = runs
    return out


def list_jobs_with_progress(
    account: str = "",
    *,
    kind: str = "",
    status: str = "",
    limit: int = 100,
    root: Path | None = None,
) -> list[dict[str, Any]]:
    jobs = list_jobs(account, kind=kind, status=status, limit=limit, root=root)
    return [serialize_job(j["id"], root=root, include_runs=False) for j in jobs]


def confirm_broadcast(
    job_id: str,
    *,
    run_edits: dict[str, str] | None = None,
    exclude_run_ids: list[str] | None = None,
    root: Path | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    job = get_job(job_id, root=root)
    if not job:
        raise ValueError("任务不存在")
    if job["status"] != "draft":
        raise ValueError("只有草稿任务可以确认排期")
    acc = str(job["account"] or "")
    cfg = dict(job.get("config") or {})
    now = float(now_ts if now_ts is not None else time.time())
    filters = cfg.get("filters") if isinstance(cfg.get("filters"), dict) else {}
    files = clean_file_paths(cfg.get("files") or [])
    edits = {str(k): str(v) for k, v in (run_edits or {}).items()}
    excludes = {str(x) for x in (exclude_run_ids or [])}

    fresh = resolve_audience(acc, filters, root=root, now_ts=now)
    eligible_map = {str(t["username"]): t for t in fresh.get("eligible") or []}
    skipped_map = {
        str(s.get("username") or ""): str(s.get("skipReason") or "skipped")
        for s in fresh.get("skipped") or []
    }

    runs = list_runs(job_id, root=root)
    gov_cfg = get_governor_config(acc, root=root)
    sched_at = _to_ts(cfg.get("scheduled_at"))
    if cfg.get("schedule_mode") == "calendar" and sched_at > 0:
        cursor_ts = max(now, sched_at)
    else:
        cursor_ts = now
    first_scheduled = True
    scheduled_count = 0
    rest_every = max(0, int(gov_cfg.get("rest_every_n") or 0))
    rest_min = max(0.0, _to_ts(gov_cfg.get("rest_min_seconds")))
    rest_max = max(rest_min, _to_ts(gov_cfg.get("rest_max_seconds")))
    skipped_entries: list[dict[str, Any]] = []

    for r in runs:
        if r["status"] != "preview":
            continue
        target = dict(r.get("target") or {})
        uname = str(target.get("username") or "")
        display = str(target.get("displayName") or uname)
        if r["id"] in excludes:
            update_run(
                r["id"],
                status="cancelled",
                error="excluded_by_user",
                target=target,
                result={"reason": "excluded_by_user"},
                root=root,
            )
            skipped_entries.append({"username": uname, "displayName": display, "skipReason": "excluded_by_user"})
            continue
        if r["id"] in edits:
            target["renderedText"] = edits[r["id"]].strip()
            target["variantSource"] = "manual"
        if uname in skipped_map:
            reason = skipped_map[uname]
            update_run(
                r["id"],
                status="cancelled",
                error=f"skip:{reason}",
                target=target,
                result={"reason": reason},
                root=root,
            )
            skipped_entries.append({"username": uname, "displayName": display, "skipReason": reason})
            continue
        if uname not in eligible_map:
            update_run(
                r["id"],
                status="cancelled",
                error="no_longer_eligible",
                target=target,
                result={"reason": "no_longer_eligible"},
                root=root,
            )
            skipped_entries.append({"username": uname, "displayName": display, "skipReason": "no_longer_eligible"})
            continue
        rendered = str(target.get("renderedText") or "").strip()
        if (not rendered and not files) or has_unfilled_placeholder(rendered):
            reason = "unfilled_placeholder" if has_unfilled_placeholder(rendered) else "empty_content"
            target["skipReason"] = reason
            update_run(
                r["id"],
                status="skipped",
                error=reason,
                target=target,
                result={"reason": reason},
                root=root,
            )
            skipped_entries.append({"username": uname, "displayName": display, "skipReason": reason})
            continue

        if first_scheduled:
            planned_at = cursor_ts
            first_scheduled = False
        else:
            interval = sample_proactive_interval_seconds(gov_cfg)
            cursor_ts += max(1.0, float(interval))
            planned_at = cursor_ts
        op_id = r.get("operationId") or f"job-{str(job_id)[:8]}-{str(r['id'])[:8]}"
        update_run(
            r["id"],
            status="scheduled",
            plannedAt=planned_at,
            operationId=op_id,
            target=target,
            error="",
            root=root,
        )
        scheduled_count += 1
        # Mirror preview ETA: after every rest_every_n scheduled targets, add a random rest window.
        if rest_every > 0 and rest_min > 0 and scheduled_count % rest_every == 0:
            rest_delay = rest_min if rest_max <= rest_min else random.uniform(rest_min, rest_max)
            cursor_ts += float(rest_delay)

    if scheduled_count == 0:
        updated_job = update_job(
            job_id, status="cancelled", pausedReason="no_eligible_targets", root=root
        )
        return {
            "status": "success",
            "job": serialize_job(job_id, root=root),
            "scheduledCount": 0,
            "skipped": skipped_entries,
            "message": "确认时没有可发送的目标（均已跳过或退出）",
        }

    next_at = min(
        float(r.get("plannedAt") or 0.0)
        for r in list_runs(job_id, status="scheduled", root=root)
    )
    cur = dict(job.get("cursor") or {})
    cur.update({"confirmedAt": now, "scheduledCount": scheduled_count})
    update_job(
        job_id,
        status="active",
        nextRunAt=next_at,
        pausedReason="",
        cursor=cur,
        root=root,
    )
    return {
        "status": "success",
        "job": serialize_job(job_id, root=root),
        "scheduledCount": scheduled_count,
        "skipped": skipped_entries,
    }


def pause_job(job_id: str, *, reason: str = "manual_pause", root: Path | None = None) -> dict[str, Any]:
    job = get_job(job_id, root=root)
    if not job:
        raise ValueError("任务不存在")
    if job["status"] not in {"active", "running", "paused"}:
        raise ValueError(f"当前状态 {job['status']} 不支持暂停")
    if job["status"] != "paused":
        update_job(job_id, status="paused", pausedReason=reason or "manual_pause", root=root)
    return serialize_job(job_id, root=root)


def resume_job(job_id: str, *, root: Path | None = None) -> dict[str, Any]:
    job = get_job(job_id, root=root)
    if not job:
        raise ValueError("任务不存在")
    if job["status"] != "paused":
        raise ValueError(f"当前状态 {job['status']} 不支持恢复")
    pending = [
        r
        for r in list_runs(job_id, root=root)
        if r["status"] in {"scheduled", "pending_approval"}
    ]
    next_at = min([float(r.get("plannedAt") or 0.0) for r in pending], default=0.0)
    update_job(job_id, status="active", pausedReason="", nextRunAt=next_at, root=root)
    return serialize_job(job_id, root=root)


def cancel_job(job_id: str, *, reason: str = "manual_cancel", root: Path | None = None) -> dict[str, Any]:
    job = get_job(job_id, root=root)
    if not job:
        raise ValueError("任务不存在")
    now = float(time.time())
    for r in list_runs(job_id, root=root):
        if r["status"] in PENDING_RUN_STATUSES:
            update_run(
                r["id"],
                status="cancelled",
                error=str(reason or "manual_cancel"),
                finishedAt=now,
                result={"reason": str(reason or "manual_cancel")},
                root=root,
            )
    update_job(job_id, status="cancelled", pausedReason="", root=root)
    return serialize_job(job_id, root=root)


def delete_job_if_allowed(job_id: str, root: Path | None = None) -> bool:
    job = get_job(job_id, root=root)
    if not job:
        return False
    if job["status"] not in {"draft", "cancelled", "completed"}:
        raise ValueError("只有草稿、已取消或已完成的任务可以删除")
    return delete_job(job_id, root=root)


def update_calendar_task(
    job_id: str,
    payload: dict[str, Any],
    *,
    root: Path | None = None,
    now_ts: float | None = None,
    variant_fn: Callable[[str, dict[str, Any]], str] | None = None,
) -> dict[str, Any]:
    job = get_job(job_id, root=root)
    if not job or job["kind"] != "calendar_task":
        raise ValueError("日历排期任务不存在")
    if job["status"] != "draft":
        raise ValueError("只有草稿排期可以修改")
    acc = str(job["account"] or "")
    old_cfg = job.get("config") or {}
    merged_payload = {
        "title": payload.get("title", old_cfg.get("title", "")),
        "filters": payload.get("filters", old_cfg.get("filters", {})),
        "text": payload.get("text", old_cfg.get("text", "")),
        "files": clean_file_paths(
            payload.get("files", old_cfg.get("files", []))
        ),
        "ai_variant_enabled": payload.get(
            "ai_variant_enabled", old_cfg.get("ai_variant_enabled", False)
        ),
        "schedule_mode": "calendar",
        "scheduled_at": payload.get(
            "scheduled_at", old_cfg.get("scheduled_at", 0)
        ),
        "recurrence_type": payload.get(
            "recurrence_type", old_cfg.get("recurrence_type", "none")
        ),
        "recurrence_interval": payload.get(
            "recurrence_interval", old_cfg.get("recurrence_interval", 1)
        ),
        "recurrence_until": payload.get(
            "recurrence_until", old_cfg.get("recurrence_until", 0.0)
        ),
        "recurrence_max_runs": payload.get(
            "recurrence_max_runs", old_cfg.get("recurrence_max_runs", 0)
        ),
        "recurrence_auto_confirm": payload.get(
            "recurrence_auto_confirm", old_cfg.get("recurrence_auto_confirm", False)
        ),
        "occurrence_index": old_cfg.get("occurrence_index", 1),
        "recurrence_parent_id": old_cfg.get("recurrence_parent_id", ""),
    }
    if not str(merged_payload.get("text") or "").strip() and not merged_payload.get("files"):
        raise ValueError("发送文案或附件不能为空")
    if _to_ts(merged_payload.get("scheduled_at")) <= 0:
        raise ValueError("日历排期任务必须设置 scheduled_at")
    preview = preview_broadcast(acc, merged_payload, root=root, now_ts=now_ts, variant_fn=variant_fn)
    cfg = _job_payload_config(merged_payload, kind="calendar_task", preview=preview)
    delete_runs_for_job(job_id, statuses=["preview"], root=root)
    runs_payload = [
        {
            "runKey": item["username"],
            "plannedAt": 0.0,
            "status": "preview",
            "target": {**item, "skipReason": ""},
        }
        for item in preview["preview"]
    ]
    if runs_payload:
        create_runs_bulk(job_id, runs_payload, root=root)
    update_job(
        job_id,
        config=cfg,
        scheduleMode="calendar",
        nextRunAt=_to_ts(cfg.get("scheduled_at")),
        cursor={},
        root=root,
    )
    return {
        "status": "success",
        "account": acc,
        "job": serialize_job(job_id, root=root),
        "preview": preview,
    }


def _next_quiet_end_ts(cfg: dict[str, Any], now_ts: float) -> float:
    try:
        eh, em = [int(x) for x in str(cfg.get("quiet_end") or "08:00").split(":", 1)]
    except Exception:
        eh, em = 8, 0
    dt = datetime.fromtimestamp(float(now_ts))
    target = dt.replace(
        hour=max(0, min(23, eh)), minute=max(0, min(59, em)), second=0, microsecond=0
    )
    if target.timestamp() <= float(now_ts):
        target = target + timedelta(days=1)
    return float(target.timestamp())


def _resolve_account_dir(account: str) -> Path | None:
    try:
        p = get_output_databases_dir() / str(account or "").strip()
        return p if p.exists() else None
    except Exception:
        return None


def _spawn_next_recurring_calendar_job(
    completed_job: dict[str, Any],
    *,
    root: Path | None = None,
    now_ts: float | None = None,
) -> dict[str, Any] | None:
    if completed_job.get("kind") != "calendar_task":
        return None
    cfg = dict(completed_job.get("config") or {})
    rec = _normalize_recurrence(cfg)
    rtype = rec["recurrence_type"]
    if rtype not in {"weekly", "monthly"}:
        return None
    if rec["next_occurrence_job_id"]:
        return None
    if rec["recurrence_max_runs"] > 0 and rec["occurrence_index"] >= rec["recurrence_max_runs"]:
        return None
    base_ts = _to_ts(cfg.get("scheduled_at") or completed_job.get("nextRunAt"))
    if base_ts <= 0:
        return None
    next_ts = compute_next_recurrence_ts(base_ts, rtype, rec["recurrence_interval"])
    if next_ts <= 0:
        return None
    if rec["recurrence_until"] > 0 and next_ts > rec["recurrence_until"]:
        return None

    acc = str(completed_job.get("account") or "").strip()
    parent_id = rec["recurrence_parent_id"] or str(completed_job.get("id") or "")
    next_payload = {
        "title": str(cfg.get("title") or "").strip(),
        "filters": cfg.get("filters") if isinstance(cfg.get("filters"), dict) else {},
        "text": str(cfg.get("text") or ""),
        "files": clean_file_paths(cfg.get("files") or []),
        "ai_variant_enabled": bool(cfg.get("ai_variant_enabled", False)),
        "schedule_mode": "calendar",
        "scheduled_at": next_ts,
        "recurrence_type": rtype,
        "recurrence_interval": rec["recurrence_interval"],
        "recurrence_until": rec["recurrence_until"],
        "recurrence_max_runs": rec["recurrence_max_runs"],
        "recurrence_auto_confirm": rec["recurrence_auto_confirm"],
        "occurrence_index": rec["occurrence_index"] + 1,
        "recurrence_parent_id": parent_id,
    }
    try:
        created = create_broadcast_job(
            acc, next_payload, kind="calendar_task", root=root, now_ts=now_ts
        )
        new_job = created.get("job") or {}
        new_job_id = str(new_job.get("id") or "")
        if not new_job_id:
            return None
        cfg["next_occurrence_job_id"] = new_job_id
        update_job(completed_job["id"], config=cfg, root=root)
        if rec["recurrence_auto_confirm"] and (new_job.get("runs") or []):
            confirm_broadcast(new_job_id, root=root, now_ts=now_ts)
            new_job = serialize_job(new_job_id, root=root)
        return new_job
    except Exception:
        logger.exception("[calendar] failed to spawn next recurring occurrence for %s", completed_job.get("id"))
        return None


def _finalize_job_if_done(
    job_id: str, root: Path | None = None, *, now_ts: float | None = None
) -> dict[str, Any] | None:
    job = get_job(job_id, root=root)
    if not job:
        return None
    if job["kind"] in {"broadcast", "calendar_task"} and job["status"] in {"active", "running"}:
        counts = count_runs_by_status(job_id, root=root)
        pending = sum(counts.get(s, 0) for s in PENDING_RUN_STATUSES)
        if pending == 0:
            completed = update_job(job_id, status="completed", pausedReason="", root=root)
            if completed and completed.get("kind") == "calendar_task":
                _spawn_next_recurring_calendar_job(completed, root=root, now_ts=now_ts)
                completed = get_job(job_id, root=root) or completed
            return completed
    return job


def execute_run(
    run_id: str,
    *,
    approved_text: str | None = None,
    is_manual_approval: bool = False,
    root: Path | None = None,
    now_ts: float | None = None,
    send_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    now = float(now_ts if now_ts is not None else time.time())
    run = get_run(run_id, root=root)
    if not run:
        return {"ok": False, "skipped": True, "reason": "run_not_found"}
    if run["status"] in TERMINAL_RUN_STATUSES:
        return {"ok": True, "skipped": True, "reason": f"already_{run['status']}", "run": run}
    job = get_job(run["jobId"], root=root)
    if not job:
        return {"ok": False, "skipped": True, "reason": "job_not_found"}
    if job["status"] != "active":
        return {"ok": False, "skipped": True, "reason": f"job_{job['status']}", "run": run}
    if run["status"] not in {"scheduled", "pending_approval"}:
        return {"ok": False, "skipped": True, "reason": f"run_status_{run['status']}", "run": run}

    acc = str(job["account"] or "")
    target = dict(run.get("target") or {})
    uname = str(target.get("username") or "").strip()
    display = str(target.get("displayName") or uname).strip()
    if not uname:
        updated = update_run(
            run_id,
            status="skipped",
            error="missing_username",
            finishedAt=now,
            result={"reason": "missing_username"},
            root=root,
        )
        _finalize_job_if_done(run["jobId"], root=root)
        return {"ok": True, "skipped": True, "reason": "missing_username", "run": updated}

    final_text = str(
        approved_text if approved_text is not None else target.get("renderedText") or ""
    ).strip()
    if approved_text is not None:
        target["renderedText"] = final_text
        target["variantSource"] = "manual"
    files = clean_file_paths((job.get("config") or {}).get("files") or [])

    if has_unfilled_placeholder(final_text):
        updated = update_run(
            run_id,
            status="skipped",
            error="unfilled_placeholder",
            target=target,
            finishedAt=now,
            result={"reason": "unfilled_placeholder"},
            root=root,
        )
        _finalize_job_if_done(run["jobId"], root=root)
        return {"ok": True, "skipped": True, "reason": "unfilled_placeholder", "run": updated}
    if not final_text and not files:
        updated = update_run(
            run_id,
            status="skipped",
            error="empty_content",
            target=target,
            finishedAt=now,
            result={"reason": "empty_content"},
            root=root,
        )
        _finalize_job_if_done(run["jobId"], root=root)
        return {"ok": True, "skipped": True, "reason": "empty_content", "run": updated}

    # Re-check lifecycle/safety exits right before sending
    filters = (job.get("config") or {}).get("filters")
    fl = filters if isinstance(filters, dict) else {}
    exit_info = should_exit_journey(
        acc,
        uname,
        root=root,
        now_ts=now,
        allow_won=bool(fl.get("allow_won", False)),
        allow_invalid=bool(fl.get("allow_invalid", False)),
        allow_takeover=bool(fl.get("allow_takeover", False)),
        allow_snoozed=bool(fl.get("allow_snoozed", False)),
        allow_hard_isolated=bool(fl.get("allow_hard_isolated", False)),
    )
    if exit_info.get("exit"):
        reason = f"exit:{exit_info.get('reason')}"
        updated = update_run(
            run_id,
            status="cancelled",
            error=reason,
            finishedAt=now,
            result={"reason": reason},
            root=root,
        )
        _finalize_job_if_done(run["jobId"], root=root)
        return {"ok": True, "cancelled": True, "reason": reason, "run": updated}

    started_at = now
    op_id = run.get("operationId") or f"job-{str(run['jobId'])[:8]}-{str(run_id)[:8]}"
    update_run(run_id, status="sending", startedAt=started_at, operationId=op_id, target=target, root=root)

    sender = send_fn or send_via_gateway
    try:
        send_res = sender(
            account=acc,
            account_dir=_resolve_account_dir(acc),
            target_username=uname,
            search_key=display or uname,
            expect_title=display or uname,
            text=final_text,
            files=files,
            operation_id=op_id,
            manual=bool(is_manual_approval),
            bypass_quiet=bool(is_manual_approval),
            wait_idle=False if is_manual_approval else True,
            root=root,
        )
    except Exception as exc:
        send_res = {"ok": False, "status": "failed", "code": f"send_exception:{exc}", "message": str(exc)}
    if not isinstance(send_res, dict):
        send_res = {"ok": False, "status": "failed", "code": "invalid_send_result", "message": ""}

    item_state = str((send_res.get("item") or {}).get("state") or "")
    st = str(send_res.get("status") or "")
    code = str(send_res.get("code") or "")
    message = str(send_res.get("message") or "")

    if send_res.get("ok") and (item_state in {"accepted", "clipboard_ready"} or st in {"success", "replayed"}):
        updated = update_run(
            run_id,
            status="done",
            finishedAt=now,
            result={
                "sendStatus": st,
                "itemState": item_state,
                "operationId": op_id,
            },
            error="",
            root=root,
        )
        try:
            record_touch_log(
                acc,
                uname,
                display_name=display or uname,
                channel="group" if uname.endswith("@chatroom") else "1v1",
                action_type=str(job["kind"] or "broadcast"),
                content_snapshot=final_text[:240] or "[附件]",
                outcome="sent",
                root=root,
            )
        except Exception:
            pass
        if job["kind"] == "journey_auto":
            stage = str(target.get("journeyStage") or "")
            step_id = str(target.get("stepId") or "")
            if stage and step_id:
                try:
                    complete_journey_step(
                        acc, uname, stage, step_id, now_ts=int(now), root=root
                    )
                except Exception:
                    logger.exception("[broadcast] complete_journey_step failed for %s", uname)
        cfg_gov = get_governor_config(acc, root=root)
        threshold = int(cfg_gov.get("failure_pause_threshold") or 3)
        update_job(run["jobId"], consecutiveFailures=0, root=root)
        job_after = _finalize_job_if_done(run["jobId"], root=root)
        return {"ok": True, "sent": True, "run": updated, "job": job_after, "threshold": threshold}

    if st == "skipped":
        cfg_gov = get_governor_config(acc, root=root)
        if code in {"min_interval_active", "rest_interval_active"}:
            wait = max(
                1.0,
                _to_ts((send_res.get("governor") or {}).get("waitSeconds"))
                or _to_ts(send_res.get("waitSeconds"))
                or 5.0,
            )
            deferred = update_run(
                run_id,
                status="scheduled",
                plannedAt=now + wait,
                result={"deferred": code, "waitSeconds": wait},
                root=root,
            )
            return {"ok": True, "deferred": True, "code": code, "run": deferred}
        if code == "quiet_hours":
            next_ts = _next_quiet_end_ts(cfg_gov, now)
            deferred = update_run(
                run_id,
                status="scheduled",
                plannedAt=next_ts,
                result={"deferred": code, "nextAllowedAt": next_ts},
                root=root,
            )
            return {"ok": True, "deferred": True, "code": code, "run": deferred}
        if code in {"per_account_daily_limit", "circuit_open"}:
            update_job(run["jobId"], status="paused", pausedReason=code, root=root)
            update_run(
                run_id,
                status="scheduled",
                result={"paused": code},
                root=root,
            )
            return {"ok": False, "paused": True, "code": code, "run": get_run(run_id, root=root)}
        # per-chat / active conversation / other skip code -> skip this target
        reason = code or "governor_skipped"
        updated = update_run(
            run_id,
            status="skipped",
            finishedAt=now,
            error=reason,
            result={"reason": reason, "governorCode": code},
            root=root,
        )
        _finalize_job_if_done(run["jobId"], root=root)
        return {"ok": True, "skipped": True, "reason": reason, "run": updated}

    # Failure path
    reason = message or code or st or "send_failed"
    updated = update_run(
        run_id,
        status="failed",
        finishedAt=now,
        error=reason[:300],
        result={"sendStatus": st, "code": code, "message": message[:300]},
        root=root,
    )
    cfg_gov = get_governor_config(acc, root=root)
    threshold = max(1, int(cfg_gov.get("failure_pause_threshold") or 3))
    job_fresh = get_job(run["jobId"], root=root) or job
    failures = int(job_fresh.get("consecutiveFailures") or 0) + 1
    if code == "outcome_unknown" or item_state == "outcome_unknown" or st == "outcome_unknown":
        update_run(
            run_id,
            status="outcome_unknown",
            error=reason[:300],
            result={"code": code or "outcome_unknown", "message": message[:300]},
            root=root,
        )
        job_after = update_job(
            run["jobId"],
            consecutiveFailures=failures,
            status="paused",
            pausedReason="outcome_unknown",
            root=root,
        )
        return {"ok": False, "outcomeUnknown": True, "run": get_run(run_id, root=root), "job": job_after}
    update_job(run["jobId"], consecutiveFailures=failures, root=root)
    if failures >= threshold:
        job_after = update_job(
            run["jobId"],
            status="paused",
            pausedReason="consecutive_failures",
            root=root,
        )
        return {"ok": False, "failed": True, "paused": True, "run": updated, "job": job_after}
    job_after = _finalize_job_if_done(run["jobId"], root=root)
    return {"ok": False, "failed": True, "run": updated, "job": job_after}


def approve_run(
    run_id: str,
    *,
    text: str | None = None,
    root: Path | None = None,
    now_ts: float | None = None,
    send_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    run = get_run(run_id, root=root)
    if not run:
        raise ValueError("任务条目不存")
    if run["status"] in TERMINAL_RUN_STATUSES:
        return {"ok": True, "skipped": True, "reason": f"already_{run['status']}", "run": run}
    job = get_job(run["jobId"], root=root)
    if not job:
        raise ValueError("任务不存在")
    if job["status"] != "active":
        raise ValueError("任务当前不是运行状态，请先恢复任务或确认草稿排期")
    target = dict(run.get("target") or {})
    final_text = str(text if text is not None else target.get("renderedText") or "").strip()
    files = clean_file_paths((job.get("config") or {}).get("files") or [])
    if not final_text and not files:
        raise ValueError("回复内容不能为空")
    if has_unfilled_placeholder(final_text):
        raise ValueError("回复仍包含未填写的占位符（如 [待填:价格]），请先补全后再发送。")
    return execute_run(
        run_id,
        approved_text=final_text if text is not None else None,
        is_manual_approval=True,
        root=root,
        now_ts=now_ts,
        send_fn=send_fn,
    )


def reject_run(
    run_id: str, *, reason: str = "manual_rejected", root: Path | None = None
) -> dict[str, Any]:
    run = get_run(run_id, root=root)
    if not run:
        raise ValueError("任务条目不存")
    if run["status"] in TERMINAL_RUN_STATUSES:
        return {"ok": True, "skipped": True, "run": run}
    updated = update_run(
        run_id,
        status="rejected",
        finishedAt=float(time.time()),
        error=str(reason or "manual_rejected")[:300],
        result={"reason": str(reason or "manual_rejected")[:300]},
        root=root,
    )
    _finalize_job_if_done(run["jobId"], root=root)
    return {"ok": True, "run": updated}


def tick_due_runs(
    now_ts: float | None = None,
    account: str | None = None,
    *,
    root: Path | None = None,
    send_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    now = float(now_ts if now_ts is not None else time.time())
    due = list_due_runs(now, account=account, root=root)
    stats = {
        "dueProcessed": 0,
        "sent": 0,
        "failed": 0,
        "skipped": 0,
        "cancelled": 0,
        "deferred": 0,
        "paused": 0,
        "outcomeUnknown": 0,
    }
    for r in due:
        res = execute_run(r["id"], root=root, now_ts=now, send_fn=send_fn)
        stats["dueProcessed"] += 1
        if res.get("sent"):
            stats["sent"] += 1
        elif res.get("deferred"):
            stats["deferred"] += 1
        elif res.get("cancelled"):
            stats["cancelled"] += 1
        elif res.get("skipped"):
            stats["skipped"] += 1
        elif res.get("paused") or res.get("outcomeUnknown"):
            stats["paused"] += 1
            if res.get("outcomeUnknown"):
                stats["outcomeUnknown"] += 1
        elif res.get("failed"):
            stats["failed"] += 1
    # Finalize active broadcast/calendar jobs whose pending runs were all cancelled/skipped externally
    for j in list_jobs(account or "", root=root, limit=200):
        if j["kind"] in {"broadcast", "calendar_task"} and j["status"] in {"active", "running"}:
            _finalize_job_if_done(j["id"], root=root)
    return {"now": now, **stats}


def run_scheduler_tick(
    now_ts: float | None = None,
    *,
    root: Path | None = None,
    send_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """One full scheduler tick: T+N journey scan for enabled accounts + due run execution."""
    now = float(now_ts if now_ts is not None else time.time())
    from .journey_scheduler import scan_journey_once

    journey_stats: list[dict[str, Any]] = []
    for acc in list_enabled_journey_accounts(root=root):
        try:
            journey_stats.append(scan_journey_once(acc, now_ts=now, root=root))
        except Exception:
            logger.exception("[scheduler] journey scan failed for %s", acc)
    friend_stats: list[dict[str, Any]] = []
    try:
        from .friend_request_service import process_friend_auto_accounts

        friend_stats = process_friend_auto_accounts(now_ts=now, root=root)
    except Exception:
        logger.exception("[scheduler] friend request auto loop failed")
    due_stats = tick_due_runs(now, root=root, send_fn=send_fn)
    return {
        "ok": True,
        "journey": journey_stats,
        "friendAuto": friend_stats,
        **due_stats,
    }


class AutomationScheduler:
    """Background loop (3s) for T+N journey scanning and due broadcast/calendar/journey run execution."""

    def __init__(self, interval_seconds: float = 3.0) -> None:
        self.interval_seconds = max(1.0, float(interval_seconds))
        self._task: asyncio.Task | None = None
        self._stop_event: asyncio.Event | None = None

    def start(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._task and not self._task.done():
            return
        self._stop_event = asyncio.Event()
        self._task = loop.create_task(self._run(), name="wda-automation-scheduler")

    async def stop(self) -> None:
        if self._stop_event:
            self._stop_event.set()
        if self._task and not self._task.done():
            try:
                await asyncio.wait_for(self._task, timeout=3.0)
            except Exception:
                self._task.cancel()
        self._task = None
        self._stop_event = None

    def status(self) -> dict[str, Any]:
        return {
            "running": bool(self._task and not self._task.done()),
            "intervalSeconds": self.interval_seconds,
        }

    async def _run(self) -> None:
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            try:
                await asyncio.to_thread(run_scheduler_tick)
            except Exception:
                logger.exception("[scheduler] tick error")
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.interval_seconds)
            except asyncio.TimeoutError:
                pass


AUTOMATION_SCHEDULER = AutomationScheduler()
