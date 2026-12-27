from __future__ import annotations

import asyncio
import sqlite3
import time
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ..automation_governor import compute_args_digest, get_recent_conversation_last_ts
from ..automation_store import (
    AUTO_REPLY_MODES,
    _sanitize_config,
    cancel_pending_events_for_account,
    clear_auto_reply_takeover,
    compute_contact_insights,
    get_account_state,
    get_auto_reply_config,
    get_auto_reply_event,
    get_contact_insights,
    get_governor_config,
    list_auto_reply_contact_settings,
    list_auto_reply_events,
    list_auto_reply_takeovers,
    list_outbox,
    recover_interrupted_state,
    reset_account_circuit,
    save_auto_reply_config,
    save_governor_config,
    set_auto_reply_contact_setting,
    update_auto_reply_event,
)
from ..chat_helpers import _resolve_account_dir
from .ai import local_only

router = APIRouter(prefix="/api/automation", dependencies=[Depends(local_only)])
contacts_router = APIRouter(prefix="/api/contacts", dependencies=[Depends(local_only)])

_RECOVERED_ACCOUNTS: set[str] = set()


def _safe_account_dir(account: Optional[str]) -> Path | None:
    try:
        return _resolve_account_dir(account)
    except Exception:
        return None


def _ensure_recovered(account: str) -> None:
    acc = str(account or "").strip() or "__default__"
    if acc in _RECOVERED_ACCOUNTS:
        return
    try:
        recover_interrupted_state(account or None)
    except Exception:
        pass
    _RECOVERED_ACCOUNTS.add(acc)


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class GovernorConfigRequest(BaseModel):
    account: Optional[str] = None
    adapter_mode: Optional[str] = None
    bound_pid: Optional[int] = None
    bound_hwnd: Optional[int] = None
    title_region: Optional[dict[str, float]] = None
    idle_yield_enabled: Optional[bool] = None
    idle_seconds: Optional[float] = None
    interval_min_seconds: Optional[float] = None
    interval_max_seconds: Optional[float] = None
    rest_every_n: Optional[int] = None
    rest_min_seconds: Optional[float] = None
    rest_max_seconds: Optional[float] = None
    per_chat_hourly: Optional[int] = None
    per_chat_daily: Optional[int] = None
    per_account_daily: Optional[int] = None
    quiet_hours_enabled: Optional[bool] = None
    quiet_start: Optional[str] = None
    quiet_end: Optional[str] = None
    failure_pause_threshold: Optional[int] = None
    active_conversation_skip_enabled: Optional[bool] = None
    active_conversation_skip_minutes: Optional[int] = None
    ai_micro_variant_enabled: Optional[bool] = None
    readback_timeout_seconds: Optional[float] = None
    wecom_api_base_url: Optional[str] = None
    wecom_api_token: Optional[str] = None
    wecom_corp_id: Optional[str] = None


class AutomationSendRequest(BaseModel):
    account: Optional[str] = None
    target_username: str = ""
    search_key: str = ""
    expect_title: str = ""
    text: str = ""
    files: list[str] = []
    operation_id: str = ""
    adapter: str = ""
    manual: bool = True
    bypass_quiet: bool = False
    wait_idle: Optional[bool] = None
    message_type: str = ""
    mention_names: list[str] = []
    quoted_text: str = ""
    quoted_sender: str = ""


class CircuitResetRequest(BaseModel):
    account: Optional[str] = None


class OcrCalibrateRequest(BaseModel):
    account: Optional[str] = None
    pid: int = 0
    hwnd: int = 0


class ContactInsightsRefreshRequest(BaseModel):
    account: Optional[str] = None
    contacts: Optional[list[dict[str, Any]]] = None


class AutoReplyConfigRequest(BaseModel):
    account: Optional[str] = None
    enabled: Optional[bool] = None
    quiet_seconds: Optional[float] = None
    countdown_seconds: Optional[float] = None
    delay_min_seconds: Optional[float] = None
    delay_max_seconds: Optional[float] = None
    human_delay_enabled: Optional[bool] = None
    default_mode: Optional[str] = None
    tier_mode_map: Optional[dict[str, str]] = None
    include_groups: Optional[bool] = None
    auto_tag_enabled: Optional[bool] = None
    auto_tag_quiet_seconds: Optional[float] = None
    knowledge_base_id: Optional[str] = None
    crm_contacts_only: Optional[bool] = None


class AutoReplyContactRequest(BaseModel):
    account: Optional[str] = None
    enabled: Optional[bool] = None
    mode: Optional[str] = None


class AutoReplyApproveRequest(BaseModel):
    account: Optional[str] = None
    text: Optional[str] = None


class AutoReplyProcessRequest(BaseModel):
    account: Optional[str] = None


# ---------------------------------------------------------------------------
# Governor settings / windows / OCR calibration
# ---------------------------------------------------------------------------


@router.get("/settings", summary="获取账号级防风控总控配置、熔断状态与已检测微信窗口")
def api_get_automation_settings(account: Optional[str] = None):
    _ensure_recovered(account or "")
    acc = str(account or "").strip()
    cfg = get_governor_config(acc)
    state = get_account_state(acc)
    windows: list[dict[str, Any]] = []
    try:
        from ..wechat_sender import list_weixin_main_windows

        windows = [w.to_dict() for w in list_weixin_main_windows()]
    except Exception:
        windows = []
    return {
        "status": "success",
        "account": acc,
        "config": cfg,
        "state": state,
        "windows": windows,
    }


@router.put("/settings", summary="保存账号级防风控总控配置")
def api_save_automation_settings(req: GovernorConfigRequest):
    acc = str(req.account or "").strip()
    patch = req.model_dump(exclude_none=True)
    patch.pop("account", None)
    saved = save_governor_config(acc, patch)
    return {
        "status": "success",
        "account": acc,
        "config": saved,
        "state": get_account_state(acc),
    }


@router.post("/circuit/reset", summary="人工检查后重置账号连续失败熔断")
def api_reset_circuit(req: CircuitResetRequest):
    acc = str(req.account or "").strip()
    state = reset_account_circuit(acc)
    return {"status": "success", "account": acc, "state": state}


@router.get("/windows", summary="枚举当前 Weixin.exe 主窗口（支持多开绑定）")
def api_list_weixin_windows():
    from ..wechat_sender import list_weixin_main_windows

    wins = [w.to_dict() for w in list_weixin_main_windows()]
    return {"status": "success", "windows": wins, "count": len(wins)}


@router.post("/ocr-calibrate", summary="截取绑定微信窗口顶部标题栏并返回 WinRT OCR 识别结果，用于校准区域")
def api_ocr_calibrate(req: OcrCalibrateRequest):
    from ..wechat_sender import (
        activate_window,
        capture_title_strip,
        pick_target_window,
        run_winrt_ocr_lines,
    )

    acc = str(req.account or "").strip()
    cfg = get_governor_config(acc)
    win = pick_target_window(int(req.hwnd or cfg.get("bound_hwnd") or 0), int(req.pid or cfg.get("bound_pid") or 0))
    if not win:
        return {"status": "error", "ok": False, "message": "未找到正在运行的电脑端微信主窗口"}
    try:
        rect = activate_window(win.hwnd)
        crop = capture_title_strip(rect, cfg.get("title_region"), hwnd=win.hwnd)
        lines = run_winrt_ocr_lines(crop)
        text = "\n".join(str(x.get("text") or "") for x in lines).strip()
        try:
            crop.unlink(missing_ok=True)
        except Exception:
            pass
        return {
            "status": "success",
            "ok": True,
            "window": win.to_dict(),
            "titleRegion": cfg.get("title_region"),
            "ocrRaw": text,
            "lines": lines,
        }
    except Exception as exc:
        raise HTTPException(500, f"OCR 校准失败：{exc}") from exc


# ---------------------------------------------------------------------------
# Unified send gateway & outbox
# ---------------------------------------------------------------------------


@router.post("/send", summary="统一动作网关：按当前执行器发送文字/文件（幂等账本 + 防风控护栏）")
async def api_automation_send(req: AutomationSendRequest):
    from ..wechat_sender import send_via_gateway

    acc = str(req.account or "").strip()
    _ensure_recovered(acc)
    account_dir = _safe_account_dir(req.account)
    text = req.text
    files = list(req.files or [])
    composed: dict[str, Any] | None = None
    if str(req.message_type or "").strip():
        from ..message_compose import compose_message

        try:
            composed = compose_message(
                req.message_type,
                req.text,
                req.files,
                mention_names=req.mention_names,
                quoted_text=req.quoted_text,
                quoted_sender=req.quoted_sender,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        text = str(composed.get("text") or "")
        files = list(composed.get("files") or [])
    result = await asyncio.to_thread(
        send_via_gateway,
        account=acc,
        account_dir=account_dir,
        target_username=req.target_username,
        search_key=req.search_key,
        expect_title=req.expect_title,
        text=text,
        files=files,
        operation_id=req.operation_id,
        adapter_override=req.adapter,
        manual=req.manual,
        bypass_quiet=req.bypass_quiet,
        wait_idle=req.wait_idle,
    )
    if result.get("status") == "conflict":
        raise HTTPException(409, result.get("message") or "operation_conflict")
    out = {"status": "success", **result}
    if composed is not None:
        out["messageType"] = composed.get("messageType")
        out["messageNote"] = composed.get("note") or ""
    return out


@router.get("/outbox", summary="查询统一动作账本（Outbox）与回执状态")
def api_get_outbox(
    account: Optional[str] = None,
    limit: int = Query(80, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    data = list_outbox(account=account, limit=limit, offset=offset)
    return {"status": "success", "account": account or "", **data}


# ---------------------------------------------------------------------------
# Contact insights (snapshot diff)
# ---------------------------------------------------------------------------


def _load_live_contacts(account_dir: Path | None) -> tuple[list[dict[str, Any]], str]:
    if account_dir and Path(account_dir).exists():
        try:
            from .. import wcdb_realtime as wr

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


@contacts_router.get("/insights", summary="读取联系人变化记录（新增 / 移除 / 改备注）")
def api_get_contact_insights(
    account: Optional[str] = None,
    limit: int = Query(80, ge=1, le=300),
    offset: int = Query(0, ge=0),
):
    acc = str(account or "").strip()
    data = get_contact_insights(acc, limit=limit, offset=offset)
    return {"status": "success", **data}


@contacts_router.post("/insights/refresh", summary="刷新联系人快照并与上次基线做差分")
def api_refresh_contact_insights(req: ContactInsightsRefreshRequest):
    acc = str(req.account or "").strip()
    if isinstance(req.contacts, list) and req.contacts:
        rows = req.contacts
        source = "provided"
    else:
        account_dir = _safe_account_dir(req.account)
        rows, source = _load_live_contacts(account_dir)
    if not rows:
        return {
            "status": "success",
            "account": acc,
            "ok": False,
            "message": "未读取到联系人列表（请先解密或确认微信已登录），已保留上次基线未覆盖",
            **get_contact_insights(acc),
        }
    observed_at = int(time.time())
    data = compute_contact_insights(acc, rows, source=source, now_ts=observed_at)
    journey_enrolled: list[str] = []
    if not data.get("isFirstBaseline"):
        fresh_added = [
            ch
            for ch in (data.get("changes") or [])
            if isinstance(ch, dict)
            and ch.get("event") == "added"
            and int(ch.get("observedAt") or 0) == observed_at
        ]
        if fresh_added:
            try:
                from ..automation_store import get_journey_auto_config
                from ..journey_scheduler import enroll_friend_changes

                jcfg = get_journey_auto_config(acc)
                if jcfg.get("enabled") and jcfg.get("auto_enroll_new_friends"):
                    journey_enrolled = enroll_friend_changes(acc, fresh_added)
            except Exception:
                pass
    return {"status": "success", "ok": True, **data, "journeyEnrolled": journey_enrolled}


# ---------------------------------------------------------------------------
# Phase 2: 1v1 AI Auto-Reply (coalesce + 3 modes + redline handoff)
# ---------------------------------------------------------------------------


@router.get("/auto-reply/settings", summary="获取 1v1 AI 自动回复配置、联系人覆盖设置与人工接管列表")
def api_get_auto_reply_settings(account: Optional[str] = None):
    acc = str(account or "").strip()
    cfg = get_auto_reply_config(acc)
    return {
        "status": "success",
        "account": acc,
        "config": cfg,
        "contactSettings": list_auto_reply_contact_settings(acc),
        "takeovers": list_auto_reply_takeovers(acc),
    }


@router.put("/auto-reply/settings", summary="保存 1v1 AI 自动回复配置（秒合并/倒计时/拟人延迟/自动打标）")
def api_save_auto_reply_settings(req: AutoReplyConfigRequest):
    acc = str(req.account or "").strip()
    patch = req.model_dump(exclude_none=True)
    patch.pop("account", None)
    saved = save_auto_reply_config(acc, patch)
    if patch.get("enabled") is False:
        try:
            cancel_pending_events_for_account(acc, reason="auto_reply_disabled")
        except Exception:
            pass
    return {
        "status": "success",
        "account": acc,
        "config": saved,
        "contactSettings": list_auto_reply_contact_settings(acc),
        "takeovers": list_auto_reply_takeovers(acc),
    }


@router.get("/auto-reply/events", summary="查询 1v1 AI 自动回复队列/草稿/倒计时/历史记录")
def api_list_auto_reply_events(
    account: Optional[str] = None,
    status: str = "",
    limit: int = Query(100, ge=1, le=300),
    offset: int = Query(0, ge=0),
):
    data = list_auto_reply_events(account=account, status=status.strip(), limit=limit, offset=offset)
    return {"status": "success", "account": account or "", **data}


@router.post("/auto-reply/events/{event_id}/approve", summary="人工通过 AI 草稿（或倒计时）并立即真实发送")
async def api_approve_auto_reply_event(event_id: str, req: AutoReplyApproveRequest):
    from ..crm_store import record_touch_log
    from ..wechat_sender import send_via_gateway

    ev = get_auto_reply_event(event_id)
    if not ev:
        raise HTTPException(404, "自动回复记录不存在。")
    if ev["status"] in {"sent", "rejected", "cancelled"}:
        return {"status": "success", "skipped": True, "message": f"该记录已处于 {ev['status']} 状态，无需重复发送", "item": ev}
    acc = str(ev.get("account") or req.account or "").strip()
    text = (req.text if req.text is not None else ev.get("draftText")) or ""
    text = text.strip()
    if not text:
        raise HTTPException(400, "回复内容不能为空。")
    from ..auto_reply_service import has_unfilled_placeholder

    if has_unfilled_placeholder(text):
        raise HTTPException(400, "回复仍包含未填写的占位符（如 [待填:价格]），请先补全后再发送。")
    account_dir = _safe_account_dir(acc)
    update_auto_reply_event(event_id, draftText=text, status="sending")
    send_res = await asyncio.to_thread(
        send_via_gateway,
        account=acc,
        account_dir=account_dir,
        target_username=ev["username"],
        search_key=ev.get("displayName") or ev["username"],
        expect_title=ev.get("displayName") or ev["username"],
        text=text,
        operation_id=ev.get("operationId") or f"ar-{event_id}",
        manual=True,
        bypass_quiet=True,
    )
    item_state = str((send_res.get("item") or {}).get("state") or "")
    st = str(send_res.get("status") or "")
    if send_res.get("ok") and (item_state in {"accepted", "clipboard_ready"} or st in {"success", "replayed"}):
        updated = update_auto_reply_event(event_id, status="sent", sentAt=time.time(), reason="")
        try:
            record_touch_log(
                acc,
                ev["username"],
                display_name=ev.get("displayName") or ev["username"],
                channel="1v1",
                action_type="auto_reply",
                content_snapshot=text[:240],
                outcome="sent",
            )
        except Exception:
            pass
    elif item_state == "outcome_unknown" or st == "outcome_unknown":
        updated = update_auto_reply_event(
            event_id,
            status="outcome_unknown",
            reason=str(send_res.get("message") or send_res.get("code") or "outcome_unknown"),
        )
    else:
        updated = update_auto_reply_event(
            event_id,
            status="failed",
            reason=str(send_res.get("message") or send_res.get("code") or st or "send_failed"),
        )
    return {"status": "success", "ok": bool(send_res.get("ok")), "item": updated, "sendResult": send_res}


@router.post("/auto-reply/events/{event_id}/reject", summary="驳回/放弃一条 AI 自动回复草稿或倒计时")
def api_reject_auto_reply_event(event_id: str):
    ev = get_auto_reply_event(event_id)
    if not ev:
        raise HTTPException(404, "自动回复记录不存在。")
    if ev["status"] == "sent":
        return {"status": "success", "skipped": True, "item": ev}
    updated = update_auto_reply_event(event_id, status="rejected", reason="manual_rejected")
    return {"status": "success", "item": updated}


@router.post("/auto-reply/events/{event_id}/cancel", summary="取消正在倒计时或排队中的自动回复")
def api_cancel_auto_reply_event(event_id: str):
    ev = get_auto_reply_event(event_id)
    if not ev:
        raise HTTPException(404, "自动回复记录不存在。")
    if ev["status"] == "sent":
        return {"status": "success", "skipped": True, "item": ev}
    updated = update_auto_reply_event(event_id, status="cancelled", reason="manual_cancelled")
    return {"status": "success", "item": updated}


@router.put("/auto-reply/contacts/{username}", summary="设置单个联系人的 1v1 自动回复开关与模式覆盖")
def api_set_auto_reply_contact(username: str, req: AutoReplyContactRequest):
    acc = str(req.account or "").strip()
    if req.mode is not None and req.mode not in (AUTO_REPLY_MODES | {"inherit"}):
        raise HTTPException(400, f"无效模式：{req.mode}")
    try:
        saved = set_auto_reply_contact_setting(acc, username, enabled=req.enabled, mode=req.mode)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "success", "setting": saved}


@router.get("/auto-reply/takeovers", summary="列出处于人工接管锁定的会话")
def api_list_auto_reply_takeovers(account: Optional[str] = None):
    acc = str(account or "").strip()
    return {"status": "success", "account": acc, "takeovers": list_auto_reply_takeovers(acc)}


@router.post("/auto-reply/takeovers/{username}/clear", summary="解除人工接管锁定，恢复该会话 AI 自动处理")
def api_clear_auto_reply_takeover(username: str, req: AutoReplyProcessRequest):
    acc = str(req.account or "").strip()
    cleared = clear_auto_reply_takeover(acc, username)
    return {"status": "success", "account": acc, "username": username, "cleared": cleared}


@router.post("/auto-reply/process-now", summary="立即执行一轮自动回复扫描（调试/手动触发）")
async def api_process_auto_reply_now(req: AutoReplyProcessRequest):
    from ..auto_reply_service import process_account_once

    acc = str(req.account or "").strip()
    account_dir = _safe_account_dir(req.account)
    stats = await asyncio.to_thread(process_account_once, acc, account_dir=account_dir)
    return {"status": "success", **stats}


# ---------------------------------------------------------------------------
# Phase 3: Broadcast draft preview, jobs/scheduler, T+N journey & calendar tasks
# ---------------------------------------------------------------------------


class BroadcastRequest(BaseModel):
    account: Optional[str] = None
    filters: dict[str, Any] = {}
    text: str = ""
    files: list[str] = []
    schedule_mode: str = "immediate"
    scheduled_at: float = 0.0
    title: str = ""
    ai_variant_enabled: bool = False


class BroadcastConfirmRequest(BaseModel):
    account: Optional[str] = None
    run_edits: dict[str, str] = {}
    exclude_run_ids: list[str] = []


class JobActionRequest(BaseModel):
    account: Optional[str] = None
    reason: str = ""


class RunApproveRequest(BaseModel):
    account: Optional[str] = None
    text: Optional[str] = None


class RunRejectRequest(BaseModel):
    account: Optional[str] = None
    reason: str = "manual_rejected"


class JourneySettingsRequest(BaseModel):
    account: Optional[str] = None
    enabled: Optional[bool] = None
    stage_modes: Optional[dict[str, str]] = None
    auto_enroll_new_friends: Optional[bool] = None
    delay_min_seconds: Optional[float] = None
    delay_max_seconds: Optional[float] = None
    branch_rules: Optional[list[dict[str, Any]]] = None


class JourneyRunRequest(BaseModel):
    account: Optional[str] = None
    force_enroll_scan: bool = False


class CalendarTaskRequest(BaseModel):
    account: Optional[str] = None
    title: str = ""
    filters: dict[str, Any] = {}
    text: str = ""
    files: list[str] = []
    scheduled_at: float = 0.0
    ai_variant_enabled: bool = False
    recurrence_type: str = "none"
    recurrence_interval: int = 1
    recurrence_until: float = 0.0
    recurrence_max_runs: int = 0
    recurrence_auto_confirm: bool = False


def _broadcast_payload(req: BaseModel) -> dict[str, Any]:
    if hasattr(req, "model_dump"):
        return req.model_dump()
    return req.dict()


@router.post("/broadcast/preview", summary="分层群发草稿预览（命中/跳过名单、渲染文案与 ETA）")
async def api_broadcast_preview(req: BroadcastRequest):
    from ..broadcast_service import preview_broadcast

    acc = str(req.account or "").strip()
    try:
        data = await asyncio.to_thread(
            preview_broadcast, acc, _broadcast_payload(req)
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return data


@router.post("/broadcast", summary="创建分层群发草稿任务（仅生成草稿预览，不发送）")
async def api_create_broadcast(req: BroadcastRequest):
    from ..broadcast_service import create_broadcast_job

    acc = str(req.account or "").strip()
    try:
        data = await asyncio.to_thread(
            create_broadcast_job, acc, _broadcast_payload(req), kind="broadcast"
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return data


@router.post("/broadcast/{job_id}/confirm", summary="确认群发草稿并生成排期（重新校验受众与安全退出）")
async def api_confirm_broadcast(job_id: str, req: BroadcastConfirmRequest):
    from ..broadcast_service import confirm_broadcast

    try:
        data = await asyncio.to_thread(
            confirm_broadcast,
            job_id,
            run_edits=req.run_edits or {},
            exclude_run_ids=req.exclude_run_ids or [],
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return data


@router.get("/jobs", summary="查询群发/旅程/日历自动化任务列表与进度")
def api_list_jobs(
    account: Optional[str] = None,
    kind: str = "",
    status: str = "",
    limit: int = Query(100, ge=1, le=300),
):
    from ..broadcast_service import list_jobs_with_progress

    acc = str(account or "").strip()
    items = list_jobs_with_progress(
        acc, kind=kind.strip(), status=status.strip(), limit=limit
    )
    return {"status": "success", "account": acc, "items": items, "total": len(items)}


@router.get("/jobs/{job_id}", summary="查询自动化任务详情与逐目标运行记录")
def api_get_job(job_id: str):
    from ..broadcast_service import serialize_job

    data = serialize_job(job_id)
    if not data:
        raise HTTPException(404, "任务不存在")
    return {"status": "success", "job": data, "item": data}


@router.post("/jobs/{job_id}/pause", summary="暂停自动化任务")
def api_pause_job(job_id: str, req: JobActionRequest):
    from ..broadcast_service import pause_job

    try:
        data = pause_job(job_id, reason=req.reason or "manual_pause")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "success", "job": data}


@router.post("/jobs/{job_id}/resume", summary="恢复自动化任务（不重发 outcome_unknown）")
def api_resume_job(job_id: str, req: JobActionRequest):
    from ..broadcast_service import resume_job

    try:
        data = resume_job(job_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "success", "job": data}


@router.post("/jobs/{job_id}/cancel", summary="取消自动化任务及未发送条目")
def api_cancel_job(job_id: str, req: JobActionRequest):
    from ..broadcast_service import cancel_job

    try:
        data = cancel_job(job_id, reason=req.reason or "manual_cancel")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "success", "job": data}


@router.delete("/jobs/{job_id}", summary="删除草稿/已取消/已完成任务")
def api_delete_job(job_id: str):
    from ..broadcast_service import delete_job_if_allowed

    try:
        deleted = delete_job_if_allowed(job_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not deleted:
        raise HTTPException(404, "任务不存在")
    return {"status": "success", "deleted": True, "jobId": job_id}


@router.post("/jobs/{job_id}/runs/{run_id}/approve", summary="人工批准（可编辑）一条旅程草稿并走网关发送")
async def api_approve_run(job_id: str, run_id: str, req: RunApproveRequest):
    from ..automation_store import get_run
    from ..broadcast_service import approve_run

    run = get_run(run_id)
    if not run or str(run.get("jobId")) != str(job_id):
        raise HTTPException(404, "任务条目不存")
    try:
        res = await asyncio.to_thread(approve_run, run_id, text=req.text)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "success", **res}


@router.post("/jobs/{job_id}/runs/{run_id}/reject", summary="驳回一条旅程草稿")
def api_reject_run(job_id: str, run_id: str, req: RunRejectRequest):
    from ..automation_store import get_run
    from ..broadcast_service import reject_run

    run = get_run(run_id)
    if not run or str(run.get("jobId")) != str(job_id):
        raise HTTPException(404, "任务条目不存")
    res = reject_run(run_id, reason=req.reason or "manual_rejected")
    return {"status": "success", **res}


@router.get("/journey/settings", summary="获取 T+N 旅程自动化配置（默认关闭）")
def api_get_journey_settings(account: Optional[str] = None):
    from ..automation_store import get_journey_auto_config, get_journey_job

    acc = str(account or "").strip()
    return {
        "status": "success",
        "account": acc,
        "config": get_journey_auto_config(acc),
        "job": get_journey_job(acc),
    }


@router.put("/journey/settings", summary="保存 T+N 旅程自动化配置（各阶段 off/draft/auto）")
def api_save_journey_settings(req: JourneySettingsRequest):
    from ..automation_store import get_journey_job, save_journey_auto_config

    acc = str(req.account or "").strip()
    raw = _broadcast_payload(req)
    raw.pop("account", None)
    cfg = save_journey_auto_config(acc, raw)
    return {
        "status": "success",
        "account": acc,
        "config": cfg,
        "job": get_journey_job(acc),
    }


@router.get("/journey/preview", summary="预览即将到期的 T+N 旅程任务与退出/跳过状态")
def api_journey_preview(account: Optional[str] = None, now_ts: Optional[float] = None):
    from ..journey_scheduler import preview_journey

    acc = str(account or "").strip()
    return preview_journey(acc, now_ts=now_ts)


@router.post("/journey/run-now", summary="立即执行一轮 T+N 旅程扫描并处理到期任务")
async def api_journey_run_now(req: JourneyRunRequest):
    from ..broadcast_service import tick_due_runs
    from ..journey_scheduler import scan_journey_once

    acc = str(req.account or "").strip()
    journey = await asyncio.to_thread(
        scan_journey_once, acc, force_enroll_scan=bool(req.force_enroll_scan)
    )
    due = await asyncio.to_thread(tick_due_runs, None, acc or None)
    return {"status": "success", "account": acc, "journey": journey, "due": due}


@router.get("/calendar-tasks", summary="查询自然日历排期任务列表")
def api_list_calendar_tasks(
    account: Optional[str] = None, limit: int = Query(100, ge=1, le=300)
):
    from ..broadcast_service import list_jobs_with_progress

    acc = str(account or "").strip()
    items = list_jobs_with_progress(acc, kind="calendar_task", limit=limit)
    return {"status": "success", "account": acc, "items": items, "total": len(items)}


@router.post("/calendar-tasks", summary="创建自然日历排期草稿（先预览后确认）")
async def api_create_calendar_task(req: CalendarTaskRequest):
    from ..broadcast_service import create_broadcast_job

    acc = str(req.account or "").strip()
    payload = _broadcast_payload(req)
    payload["schedule_mode"] = "calendar"
    try:
        data = await asyncio.to_thread(
            create_broadcast_job, acc, payload, kind="calendar_task"
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return data


@router.put("/calendar-tasks/{job_id}", summary="修改草稿日历排期任务（重算预览）")
async def api_update_calendar_task(job_id: str, req: CalendarTaskRequest):
    from ..broadcast_service import update_calendar_task

    payload = _broadcast_payload(req)
    payload["schedule_mode"] = "calendar"
    try:
        data = await asyncio.to_thread(update_calendar_task, job_id, payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return data


@router.delete("/calendar-tasks/{job_id}", summary="删除草稿/已取消/已完成日历排期任务")
def api_delete_calendar_task(job_id: str):
    from ..broadcast_service import delete_job_if_allowed

    try:
        deleted = delete_job_if_allowed(job_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not deleted:
        raise HTTPException(404, "任务不存在")
    return {"status": "success", "deleted": True, "jobId": job_id}


@router.get("/scheduler/status", summary="查询自动化调度器与任务队列状态")
def api_scheduler_status():
    from ..automation_store import list_jobs
    from ..broadcast_service import AUTOMATION_SCHEDULER, serialize_job

    jobs = list_jobs(limit=200)
    active = [j for j in jobs if j["status"] in {"active", "running"}]
    paused = [j for j in jobs if j["status"] == "paused"]
    drafts = [j for j in jobs if j["status"] == "draft"]
    return {
        "status": "success",
        **AUTOMATION_SCHEDULER.status(),
        "counts": {
            "active": len(active),
            "paused": len(paused),
            "draft": len(drafts),
            "total": len(jobs),
        },
        "activeJobIds": [j["id"] for j in active[:20]],
    }


# ---------------------------------------------------------------------------
# Phase 4: More WeChat actions — message capabilities, directory & friend requests
# ---------------------------------------------------------------------------


class FriendAutoConfigRequest(BaseModel):
    account: Optional[str] = None
    enabled: Optional[bool] = None
    interval_seconds: Optional[float] = None
    max_per_round: Optional[int] = None
    idle_seconds: Optional[float] = None


class FriendRequestScanRequest(BaseModel):
    account: Optional[str] = None
    restore_focus: bool = True


class FriendRequestAcceptRequest(BaseModel):
    account: Optional[str] = None
    max_count: int = 3
    confirm: bool = False


@router.get("/capabilities", summary="微信动作能力清单（零 Hook 边界下 supported / page_guard / 不支持）")
def api_action_capabilities():
    from ..message_compose import action_capabilities

    return {"status": "success", "capabilities": action_capabilities()}


@router.get("/directory/groups", summary="只读读取本地群聊列表（可用于群触达目标）")
def api_directory_groups(account: Optional[str] = None, q: str = "", limit: int = Query(300, ge=1, le=1000)):
    from ..wechat_directory import list_groups

    acc = str(account or "").strip()
    return list_groups(acc, query=q, limit=limit)


@router.get("/directory/groups/{chatroom}/members", summary="只读读取指定群聊的成员与群昵称")
def api_directory_group_members(chatroom: str, account: Optional[str] = None, limit: int = Query(500, ge=1, le=2000)):
    from ..wechat_directory import list_group_members

    acc = str(account or "").strip()
    try:
        return list_group_members(acc, chatroom, limit=limit)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/directory/groups/{chatroom}/info", summary="只读读取群资料（群主、群公告与成员数量）")
def api_directory_group_info(chatroom: str, account: Optional[str] = None):
    from ..wechat_directory import get_group_info

    acc = str(account or "").strip()
    try:
        return get_group_info(acc, chatroom)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/directory/contacts", summary="按手机号/微信号/备注/昵称只读检索本地联系人")
def api_directory_contacts(
    account: Optional[str] = None,
    q: str = "",
    limit: int = Query(50, ge=1, le=200),
):
    from ..wechat_directory import search_contacts

    acc = str(account or "").strip()
    return search_contacts(acc, q, limit=limit)


@router.get("/friend-requests/settings", summary="获取好友请求自动处理配置（默认关闭）")
def api_get_friend_auto_settings(account: Optional[str] = None):
    from ..automation_store import get_friend_auto_config

    acc = str(account or "").strip()
    return {"status": "success", "account": acc, "config": get_friend_auto_config(acc)}


@router.put("/friend-requests/settings", summary="保存好友请求自动处理配置（页面守护 + 键鼠空闲闸门）")
def api_save_friend_auto_settings(req: FriendAutoConfigRequest):
    from ..automation_store import save_friend_auto_config

    acc = str(req.account or "").strip()
    raw = _broadcast_payload(req)
    raw.pop("account", None)
    cfg = save_friend_auto_config(acc, raw)
    return {"status": "success", "account": acc, "config": cfg}


@router.post("/friend-requests/scan", summary="OCR 扫描当前微信窗口中的好友请求「接受/通过验证」按钮（不点击）")
async def api_scan_friend_requests(req: FriendRequestScanRequest):
    from ..friend_request_service import scan_friend_requests

    acc = str(req.account or "").strip()
    data = await asyncio.to_thread(
        scan_friend_requests, acc, restore_focus=bool(req.restore_focus)
    )
    return {"status": "success", **data}


@router.post("/friend-requests/accept", summary="安全通过好友请求（默认 dry-run，confirm=true 才点击）")
async def api_accept_friend_requests(req: FriendRequestAcceptRequest):
    from ..friend_request_service import accept_friend_requests

    acc = str(req.account or "").strip()
    data = await asyncio.to_thread(
        accept_friend_requests,
        acc,
        max_count=req.max_count,
        confirm=bool(req.confirm),
    )
    return {"status": "success", **data}


@router.post("/friend-requests/process-now", summary="立即执行一轮好友请求自动处理（需账号已开启自动处理）")
async def api_process_friend_requests_now():
    from ..friend_request_service import process_friend_auto_accounts

    data = await asyncio.to_thread(process_friend_auto_accounts)
    return {"status": "success", "results": data}
