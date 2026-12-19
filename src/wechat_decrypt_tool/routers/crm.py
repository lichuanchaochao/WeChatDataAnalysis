from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from ..ai.providers import ProviderFailure
from ..ai.recent_messages import read_recent_messages_list
from ..ai.service import get_ai_service
from ..chat_helpers import _resolve_account_dir
from ..copilot_store import list_promises
from ..crm_store import (
    CUSTOMER_POOLS,
    DEFAULT_CLASSIFY_PROMPT,
    INTENT_TIERS,
    JOURNEY_STAGES,
    MEMORY_CATEGORIES,
    REJECT_REASONS,
    add_memory,
    batch_assign_pool,
    batch_delete_crm_contacts,
    bucket_silent_days,
    complete_journey_step,
    compute_journey_due_tasks,
    compute_operation_calendar,
    compute_weekly_review,
    create_content_asset,
    delete_content_asset,
    delete_crm_contact,
    delete_memory,
    get_active_snooze_map,
    get_crm_contact,
    get_crm_contacts_map,
    get_guardrails,
    get_journey_sops,
    get_recent_touch_counts,
    get_silent_rules,
    is_non_customer_account,
    list_completed_journey_steps,
    list_content_assets,
    list_crm_contacts,
    list_memories,
    record_touch_log,
    save_guardrails,
    save_journey_sops,
    save_silent_rules,
    score_nba_candidate,
    set_contact_snooze,
    split_into_human_bubbles,
    strip_forbidden_opening_phrases,
    update_memory_status,
    upsert_crm_contact,
)
from ..persona_store import extract_json_object, list_subjects
from ..tag_store import (
    apply_ai_tag_update,
    apply_manual_tag_update,
    get_tag_locks,
    list_intent_tiers,
    list_tag_audit,
    set_tag_lock,
)
from ..auto_tag_service import auto_tag_contact
from .ai import local_only
from .ai_copilot import _list_recent_sessions_for_copilot

router = APIRouter(prefix="/api/crm", dependencies=[Depends(local_only)])


class UpsertCrmContactRequest(BaseModel):
    account: Optional[str] = None
    display_name: Optional[str] = None
    avatar: Optional[str] = None
    pool: Optional[str] = None
    journey_stage: Optional[str] = None
    intent_tier: Optional[str] = None
    tags: Optional[list[str]] = None
    milestone_text: Optional[str] = None
    milestone_date: Optional[str] = None
    next_touch_at: Optional[int] = None
    last_touch_at: Optional[int] = None


class ManualTagUpdateRequest(BaseModel):
    account: Optional[str] = None
    display_name: str = ""
    intent_tier: Optional[str] = None
    journey_stage: Optional[str] = None
    pool: Optional[str] = None
    manual_tags: Optional[list[str]] = None
    note: str = ""
    lock_changed: bool = False


class TagLockRequest(BaseModel):
    account: Optional[str] = None
    field: str
    locked: bool = True


class BatchPoolRequest(BaseModel):
    account: Optional[str] = None
    pool: str
    items: list[dict[str, str]]


class BatchDeleteRequest(BaseModel):
    account: Optional[str] = None
    usernames: list[str]
    clear_memories: bool = False


class SilentRulesUpdateRequest(BaseModel):
    account: Optional[str] = None
    master_enabled: bool = True
    rules: list[dict[str, Any]]


class JourneySopsUpdateRequest(BaseModel):
    account: Optional[str] = None
    sops: dict[str, list[dict[str, Any]]]


class CompleteJourneyStepRequest(BaseModel):
    account: Optional[str] = None
    username: str
    stage: str
    step_id: str


class SnoozeContactRequest(BaseModel):
    account: Optional[str] = None
    days: int = 7
    reason: str = "稍后联系"


class AiClassifyRequest(BaseModel):
    account: Optional[str] = None
    display_name: str = ""
    avatar: str = ""
    profile_id: str = ""
    model_id: str = ""


class IcebreakerRequest(BaseModel):
    account: Optional[str] = None
    display_name: str = ""
    custom_note: str = ""
    profile_id: str = ""
    model_id: str = ""


class GuardrailsUpdateRequest(BaseModel):
    account: Optional[str] = None
    price_floor_rule: str = ""
    forbidden_promises: str = ""
    handoff_triggers: Optional[list[dict[str, Any]]] = None
    classify_prompt: Optional[str] = None


class CreateMemoryRequest(BaseModel):
    account: Optional[str] = None
    username: str
    category: str = "fact"
    content: str
    quote: str = ""
    anchor_id: str = ""
    msg_time: int = 0
    target_date: str = ""
    confidence: str = "high"
    status: str = "confirmed"


class UpdateMemoryRequest(BaseModel):
    status: Optional[str] = None
    content: Optional[str] = None
    target_date: Optional[str] = None


class ExtractMemoriesRequest(BaseModel):
    account: Optional[str] = None
    display_name: str = ""
    max_messages: int = 1000
    profile_id: str = ""
    model_id: str = ""


class CreateContentAssetRequest(BaseModel):
    account: Optional[str] = None
    title: str
    body: str
    stance: str = "价值洞察"
    stage: str = ""
    pool: str = ""
    channel: str = "1v1"


class RecordTouchLogRequest(BaseModel):
    account: Optional[str] = None
    username: str
    display_name: str = ""
    channel: str = "1v1"
    action_type: str = "nba"
    content_snapshot: str = ""
    asset_id: str = ""
    outcome: str = "sent"
    reject_reason: str = ""
    redline_hit: bool = False


def _scan_today_nba_sync(
    account: str,
    base_url: str,
    request: Request | None,
    *,
    max_sessions: int = 80,
) -> dict[str, Any]:
    account_dir = _resolve_account_dir(account)
    acc = account_dir.name
    now_ts = int(time.time())
    crm_map = get_crm_contacts_map(acc)
    guardrails = get_guardrails(acc)
    snooze_map = get_active_snooze_map(acc, now_ts=now_ts)
    touch_counts = get_recent_touch_counts(acc, days=7, now_ts=now_ts)
    all_promises = list_promises(acc)
    promises_by_user: dict[str, list[dict[str, Any]]] = {}
    for p in all_promises:
        promises_by_user.setdefault(p["username"], []).append(p)

    all_confirmed_memories = list_memories(acc, status="confirmed")
    memories_by_user: dict[str, list[dict[str, Any]]] = {}
    for m in all_confirmed_memories:
        memories_by_user.setdefault(m["username"], []).append(m)

    candidates = _list_recent_sessions_for_copilot(account_dir, acc, base_url, limit=max_sessions, request=request)
    cards: list[dict[str, Any]] = []
    isolated_count = 0
    snoozed_count = 0

    for c in candidates:
        uname = str(c.get("username") or "").strip()
        dname = str(c.get("displayName") or "").strip()
        if not uname or bool(c.get("isGroup")) or uname.endswith("@chatroom") or is_non_customer_account(uname, dname):
            continue
        crm = crm_map.get(uname)
        if crm and crm.get("pool") in {"dnd", "acquaintance"}:
            isolated_count += 1
            continue
        if uname in snooze_map:
            snoozed_count += 1
            continue
        try:
            recent = read_recent_messages_list(acc, uname, count=12)
        except Exception:
            recent = []
        if not recent:
            continue
        card = score_nba_candidate(
            username=uname,
            display_name=(crm or {}).get("displayName") or str(c.get("displayName") or uname),
            avatar=(crm or {}).get("avatar") or str(c.get("avatar") or ""),
            crm_contact=crm,
            recent_messages=recent,
            confirmed_memories=memories_by_user.get(uname, []),
            promises=promises_by_user.get(uname, []),
            guardrails=guardrails,
            snooze_info=snooze_map.get(uname),
            touches_last_7d=touch_counts.get(uname, 0),
            now_ts=now_ts,
        )
        if card is not None:
            cards.append(card)

    # 合并今日到期的「客户旅途 SOP」任务（优先级 86，仅次于红线人工接管与真漏待回；若同一客户已有更高优卡片则附上 sopStep 提示）
    due_sops = compute_journey_due_tasks(acc, now_ts=now_ts)
    card_by_user = {c["username"]: c for c in cards}
    for task in due_sops:
        uname = task["username"]
        existing_card = card_by_user.get(uname)
        if existing_card is not None:
            existing_card["sopStep"] = task
            continue
        overdue_txt = f"（已逾期 {task['overdueDays']} 天）" if task["overdueDays"] > 0 else "（今日到期）"
        new_card = {
            "username": uname,
            "displayName": task["displayName"],
            "avatar": task["avatar"],
            "pool": task["pool"],
            "journeyStage": task["journeyStage"],
            "score": 86,
            "category": "journey_sop",
            "priorityTag": f"旅途 · {task['stepTitle'][:10]}",
            "whyNow": f"旅途 SOP 到期{overdue_txt}：{task['stepTitle']}",
            "suggestedAction": task["content"] or "点击右侧查看对话并发送本阶段跟进内容",
            "evidenceRef": {"quote": task["content"][:160], "anchorId": "", "msgTime": now_ts},
            "forbiddenHints": ["禁用「在吗/忙吗/考虑得怎么样/有优惠」"],
            "handoffPack": None,
            "sopStep": task,
            "confidence": "high",
            "aiNotice": "旅途 SOP 到期 · 建议人工确认后发送（未发送）",
        }
        cards.append(new_card)
        card_by_user[uname] = new_card

    cards.sort(key=lambda x: (-int(x["score"]), -int((x.get("evidenceRef") or {}).get("msgTime") or 0)))
    handoff_count = sum(1 for x in cards if x["category"] == "handoff")
    anchor_count = sum(1 for x in cards if x["category"] == "time_anchor")
    reply_count = sum(1 for x in cards if x["category"] == "need_reply")
    sop_count = sum(1 for x in cards if x["category"] == "journey_sop")

    return {
        "status": "success",
        "account": acc,
        "summary": {
            "totalCards": len(cards),
            "handoffCount": handoff_count,
            "needReplyCount": reply_count,
            "timeAnchorCount": anchor_count,
            "journeySopCount": sop_count,
            "isolatedCount": isolated_count,
            "snoozedCount": snoozed_count,
        },
        "rejectReasons": REJECT_REASONS,
        "cards": cards[:50],
    }


def _scan_silent_radar_sync(
    account: str,
    base_url: str,
    request: Request | None,
    *,
    min_days: int = 15,
    max_sessions: int = 120,
) -> dict[str, Any]:
    account_dir = _resolve_account_dir(account)
    acc = account_dir.name
    now_ts = int(time.time())
    crm_map = get_crm_contacts_map(acc)
    snooze_map = get_active_snooze_map(acc, now_ts=now_ts)

    candidates = _list_recent_sessions_for_copilot(account_dir, acc, base_url, limit=max_sessions, request=request)
    items: list[dict[str, Any]] = []
    bucket_counts = {"15d": 0, "30d": 0, "60d": 0, "90d": 0, "180d": 0}
    silent_cfg = get_silent_rules(acc)
    rules = silent_cfg.get("rules") or []
    sorted_rules = sorted(rules, key=lambda r: int(r.get("minutes") or 0))
    tier_hits: dict[str, list[dict[str, Any]]] = {str(r.get("id") or ""): [] for r in sorted_rules}

    for c in candidates:
        uname = str(c.get("username") or "").strip()
        dname = str(c.get("displayName") or "").strip()
        if not uname or bool(c.get("isGroup")) or uname.endswith("@chatroom") or is_non_customer_account(uname, dname):
            continue
        crm = crm_map.get(uname)
        pool = (crm or {}).get("pool", "nurture")
        if pool in {"acquaintance", "dnd"} or uname in snooze_map:
            continue

        try:
            recent = read_recent_messages_list(acc, uname, count=5)
        except Exception:
            recent = []
        if not recent:
            continue
        last_msg = recent[-1]
        last_ts = int(last_msg.get("time") or 0)
        if last_ts <= 0 or last_ts > now_ts:
            continue
        silent_minutes = max(0, int((now_ts - last_ts) // 60))
        days, bucket = bucket_silent_days(last_ts, now_ts=now_ts)

        entry = {
            "username": uname,
            "displayName": (crm or {}).get("displayName") or dname or uname,
            "avatar": (crm or {}).get("avatar") or str(c.get("avatar") or ""),
            "pool": pool,
            "journeyStage": (crm or {}).get("journeyStage", "dormant"),
            "tags": (crm or {}).get("tags", []),
            "milestoneText": (crm or {}).get("milestoneText", ""),
            "milestoneDate": (crm or {}).get("milestoneDate", ""),
            "milestoneDaysLeft": (crm or {}).get("milestoneDaysLeft"),
            "silentDays": days,
            "silentMinutes": silent_minutes,
            "bucket": bucket,
            "lastMsgTime": last_ts,
            "lastMsgText": str(last_msg.get("text") or "").strip()[:140],
            "lastMsgIsSelf": bool(last_msg.get("is_self")),
        }

        if (crm or {}).get("journeyStage") != "won" and silent_cfg.get("masterEnabled"):
            matched_rule_id = ""
            for r in sorted_rules:
                if r.get("enabled") and silent_minutes >= int(r.get("minutes") or 0):
                    matched_rule_id = str(r.get("id") or "")
            if matched_rule_id:
                tier_hits.setdefault(matched_rule_id, []).append(entry)

        if not bucket:
            continue
        bucket_counts[bucket] = bucket_counts.get(bucket, 0) + 1
        if days < min_days:
            continue
        items.append(entry)

    items.sort(key=lambda x: (-x["silentDays"], -x["lastMsgTime"]))
    for rid in tier_hits:
        tier_hits[rid].sort(key=lambda x: -x["silentMinutes"])
    return {
        "status": "success",
        "account": acc,
        "bucketCounts": bucket_counts,
        "silentConfig": silent_cfg,
        "tierHits": tier_hits,
        "items": items,
    }


_NBA_CACHE: dict[tuple[str, int], tuple[float, dict[str, Any]]] = {}
_NBA_CACHE_TTL_SECONDS = 25.0


def _invalidate_nba_cache(account: str) -> None:
    for key in [k for k in _NBA_CACHE if k[0] == account]:
        _NBA_CACHE.pop(key, None)


@router.get("/today-nba", summary="今日作战台：按机会窗口排序的下一步行动推荐卡（带证据/红线接管包/频控）")
async def api_get_today_nba(
    request: Request,
    account: Optional[str] = None,
    max_sessions: int = Query(80, ge=10, le=200),
    force: bool = Query(False),
):
    acc = _resolve_account_dir(account).name
    cache_key = (acc, int(max_sessions))
    now_mono = time.monotonic()
    if not force:
        cached = _NBA_CACHE.get(cache_key)
        if cached and (now_mono - cached[0]) <= _NBA_CACHE_TTL_SECONDS:
            return cached[1]
    base_url = str(request.base_url).rstrip("/")
    res = await asyncio.to_thread(_scan_today_nba_sync, acc, base_url, request, max_sessions=max_sessions)
    _NBA_CACHE[cache_key] = (time.monotonic(), res)
    return res


@router.get("/workspace", summary="获取私域工作台总览（7大客户池、旅途统计、临期日子、CRM档案）")
def api_get_crm_workspace(account: Optional[str] = None):
    acc = _resolve_account_dir(account).name
    contacts = list_crm_contacts(acc)
    pool_counts = {p["id"]: 0 for p in CUSTOMER_POOLS}
    stage_counts = {s["id"]: 0 for s in JOURNEY_STAGES}
    upcoming_milestones: list[dict[str, Any]] = []

    for c in contacts:
        pool_counts[c["pool"]] = pool_counts.get(c["pool"], 0) + 1
        stage_counts[c["journeyStage"]] = stage_counts.get(c["journeyStage"], 0) + 1
        days_left = c.get("milestoneDaysLeft")
        if days_left is not None and -7 <= days_left <= 30 and c.get("milestoneText"):
            upcoming_milestones.append(c)

    upcoming_milestones.sort(key=lambda x: x.get("milestoneDaysLeft") if x.get("milestoneDaysLeft") is not None else 999)
    return {
        "status": "success",
        "account": acc,
        "pools": CUSTOMER_POOLS,
        "stages": JOURNEY_STAGES,
        "intentTiers": list_intent_tiers(),
        "memoryCategories": MEMORY_CATEGORIES,
        "rejectReasons": REJECT_REASONS,
        "poolCounts": pool_counts,
        "stageCounts": stage_counts,
        "upcomingMilestones": upcoming_milestones[:20],
        "contacts": contacts,
        "journeySops": get_journey_sops(acc),
        "completedJourneySteps": [f"{u}|{st}|{sid}" for (u, st, sid) in list_completed_journey_steps(acc)],
        "guardrails": get_guardrails(acc),
    }


@router.get("/silent-radar", summary="零Token本地扫描 15/30/60/90/180天 沉默老客户")
async def api_get_silent_radar(
    request: Request,
    account: Optional[str] = None,
    min_days: int = Query(15, ge=7, le=365),
    max_sessions: int = Query(120, ge=20, le=300),
):
    acc = _resolve_account_dir(account).name
    base_url = str(request.base_url).rstrip("/")
    return await asyncio.to_thread(
        _scan_silent_radar_sync,
        acc,
        base_url,
        request,
        min_days=min_days,
        max_sessions=max_sessions,
    )


@router.put("/contacts/{username}", summary="更新私域客户所属池子、旅途阶段、标签与关键日子")
def api_upsert_crm_contact(username: str, req: UpsertCrmContactRequest):
    acc = _resolve_account_dir(req.account).name
    item = upsert_crm_contact(
        acc,
        username,
        display_name=req.display_name,
        avatar=req.avatar,
        pool=req.pool,
        journey_stage=req.journey_stage,
        intent_tier=req.intent_tier,
        tags=req.tags,
        milestone_text=req.milestone_text,
        milestone_date=req.milestone_date,
        next_touch_at=req.next_touch_at,
        last_touch_at=req.last_touch_at,
    )
    _invalidate_nba_cache(acc)
    return {"status": "success", "contact": item}


@router.post("/contacts/{username}/snooze", summary="设置联系人稍后提醒 / 不打扰冷却期")
def api_snooze_contact(username: str, req: SnoozeContactRequest):
    acc = _resolve_account_dir(req.account).name
    res = set_contact_snooze(acc, username, days=req.days, reason=req.reason)
    return {"status": "success", "snooze": res}


@router.post("/contacts/batch-pool", summary="批量将联系人归入指定客户池（如一键归入熟人池屏蔽）")
def api_batch_assign_pool(req: BatchPoolRequest):
    acc = _resolve_account_dir(req.account).name
    try:
        updated = batch_assign_pool(acc, req.items, req.pool)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "success", "updated": updated}


@router.delete("/contacts/{username}", summary="从私域客户池移出/删除联系人（绝不动原始微信聊天记录）")
def api_delete_crm_contact(
    username: str,
    account: Optional[str] = None,
    clear_memories: bool = Query(False),
):
    acc = _resolve_account_dir(account).name
    delete_crm_contact(acc, username, clear_memories=clear_memories)
    _invalidate_nba_cache(acc)
    return {"status": "success", "deleted": True, "username": username}


@router.post("/contacts/batch-delete", summary="批量将配错/非客户联系人移出私域")
def api_batch_delete_crm_contacts(req: BatchDeleteRequest):
    acc = _resolve_account_dir(req.account).name
    deleted = batch_delete_crm_contacts(acc, req.usernames, clear_memories=req.clear_memories)
    return {"status": "success", "deleted": deleted}


@router.get("/silent-rules", summary="获取春阳阶梯式沉默激活规则配置")
def api_get_silent_rules(account: Optional[str] = None):
    acc = _resolve_account_dir(account).name
    return {"status": "success", "config": get_silent_rules(acc)}


@router.put("/silent-rules", summary="保存春阳阶梯式沉默激活规则与总开关")
def api_save_silent_rules(req: SilentRulesUpdateRequest):
    acc = _resolve_account_dir(req.account).name
    saved = save_silent_rules(acc, master_enabled=req.master_enabled, rules=req.rules)
    return {"status": "success", "config": saved}


@router.get("/journey-sops", summary="获取各客户旅途阶段的自动化跟进 SOP 模板")
def api_get_journey_sops(account: Optional[str] = None):
    acc = _resolve_account_dir(account).name
    return {"status": "success", "account": acc, "sops": get_journey_sops(acc)}


@router.put("/journey-sops", summary="保存各客户旅途阶段的跟进 SOP 模板")
def api_save_journey_sops(req: JourneySopsUpdateRequest):
    acc = _resolve_account_dir(req.account).name
    saved = save_journey_sops(acc, req.sops)
    _invalidate_nba_cache(acc)
    return {"status": "success", "account": acc, "sops": saved}


@router.post("/journey-steps/complete", summary="标记客户某条旅途 SOP 步骤已完成，自动推进到下一步")
def api_complete_journey_step(req: CompleteJourneyStepRequest):
    acc = _resolve_account_dir(req.account).name
    try:
        done = complete_journey_step(acc, req.username, req.stage, req.step_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    _invalidate_nba_cache(acc)
    return {"status": "success", "completed": done}


@router.get("/calendar", summary="私域运营日历（支持单月或 180 天 6 个月总览）")
def api_get_operation_calendar(
    account: Optional[str] = None,
    year: int = Query(default=0),
    month: int = Query(default=0),
    span_months: int = Query(default=1, ge=1, le=12),
):
    acc = _resolve_account_dir(account).name
    now_dt = datetime.now()
    y = year if 2020 <= year <= 2100 else now_dt.year
    m = month if 1 <= month <= 12 else now_dt.month
    promises = list_promises(acc)
    data = compute_operation_calendar(acc, year=y, month=m, span_months=span_months, promises=promises)
    automation_tasks = []
    try:
        from ..automation_store import list_jobs

        for j in list_jobs(acc, kind="calendar_task", limit=100):
            cfg = j.get("config") or {}
            scheduled_at = float(cfg.get("scheduled_at") or 0)
            if scheduled_at <= 0:
                continue
            if j.get("status") == "cancelled":
                continue
            automation_tasks.append(
                {
                    "id": j["id"],
                    "title": str(cfg.get("title") or "自动排期触达"),
                    "scheduledAt": scheduled_at,
                    "status": j.get("status") or "draft",
                    "scheduleMode": j.get("scheduleMode") or "calendar",
                }
            )
    except Exception:
        automation_tasks = []
    return {
        "status": "success",
        "account": acc,
        **data,
        "automationTasks": automation_tasks,
    }


# ==================== 五类结构化记忆库 API ====================

@router.get("/memories", summary="获取客户五类结构化记忆列表（待确认/已确认）")
def api_list_memories(
    account: Optional[str] = None,
    username: str = "",
    status: str = "",
    category: str = "",
):
    acc = _resolve_account_dir(account).name
    return {
        "status": "success",
        "categories": MEMORY_CATEGORIES,
        "memories": list_memories(acc, username=username, status=status, category=category),
    }


@router.post("/memories", summary="手动新增一条已确认客户记忆")
def api_create_memory(req: CreateMemoryRequest):
    acc = _resolve_account_dir(req.account).name
    try:
        mem = add_memory(
            acc,
            req.username,
            category=req.category,
            content=req.content,
            quote=req.quote,
            anchor_id=req.anchor_id,
            msg_time=req.msg_time,
            target_date=req.target_date,
            confidence=req.confidence,
            status=req.status,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "success", "memory": mem}


@router.patch("/memories/{memory_id}", summary="确认、修订或驳回候选记忆")
def api_update_memory(memory_id: str, req: UpdateMemoryRequest):
    updated = update_memory_status(memory_id, status=req.status, content=req.content, target_date=req.target_date)
    if updated is None:
        raise HTTPException(404, "记忆条目不存在。")
    return {"status": "success", "memory": updated}


@router.delete("/memories/{memory_id}", summary="删除单条客户记忆")
def api_delete_memory(memory_id: str):
    if not delete_memory(memory_id):
        raise HTTPException(404, "记忆条目不存在。")
    return {"status": "success", "deleted": True}


@router.post("/memories/{username}/extract", summary="全量扫描历史消息（突破300条上限）抽取五类候选记忆进入待确认区")
async def api_extract_memories(username: str, req: ExtractMemoriesRequest):
    acc = _resolve_account_dir(req.account).name
    scan_limit = max(200, min(1000, int(req.max_messages or 1000)))
    msgs = await asyncio.to_thread(read_recent_messages_list, acc, username, scan_limit)
    if not msgs:
        raise HTTPException(400, "该联系人暂无可分析的聊天记录。")

    # Preserve both earliest anchor messages AND recent messages so earliest promises/milestones are never truncated!
    text_msgs = [m for m in msgs if str(m.get("text") or "").strip()]
    if len(text_msgs) > 220:
        sampled = text_msgs[:80] + text_msgs[-140:]
    else:
        sampled = text_msgs

    lines = []
    idx_map: dict[int, dict[str, Any]] = {}
    for idx, m in enumerate(sampled, start=1):
        t_str = datetime.fromtimestamp(int(m.get("time") or 0)).strftime("%Y-%m-%d") if m.get("time") else ""
        who = "我" if m.get("is_self") else "对方"
        lines.append(f"[M{idx}] ({t_str}) {who}: {str(m.get('text') or '').strip()[:200]}")
        idx_map[idx] = m

    today = datetime.now().strftime("%Y-%m-%d")
    prompt = (
        f"你是严谨的私域记忆抽取助手。今天是 {today}。请从我与「{req.display_name or username}」的完整历史记录中，"
        "抽取 5 类高价值记忆，每条必须引用真实原话编号 `msgRef`，严禁编造：\n"
        "- `fact`（硬事实：身份/行业/户型/预算/家庭情况）\n"
        "- `concern`（顾虑痛点：嫌贵/怕没效果/担心售后/卡点）\n"
        "- `promise`（历史承诺：我方或对方答应过的事）\n"
        "- `time_anchor`（时间锚：交房/婚期/开学/孕周/续约，尽量换算为 YYYY-MM-DD 填在 targetDate）\n"
        "- `taboo`（否定偏好/禁忌：不喜欢长语音/别催/最怕甲醛等）\n"
        '严格输出 JSON：{"memories":[{"category":"fact|concern|promise|time_anchor|taboo","content":"简明结论","msgRef":12,"quote":"原文简短摘录","targetDate":"YYYY-MM-DD或空","confidence":"high|medium"}]}\n\n'
        "<历史聊天记录>\n" + "\n".join(lines) + "\n</历史聊天记录>"
    )

    ai_svc = get_ai_service()
    try:
        profile = ai_svc.models.resolve_for_task("crm_memory", id=req.profile_id, model_id=req.model_id)
        client = ai_svc.models.client(profile)
        resp = await asyncio.to_thread(client.invoke, prompt)
        parsed = extract_json_object(str(getattr(resp, "content", resp) or ""))
    except ProviderFailure as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"抽取五类记忆失败，请检查 AI 模型配置：{exc}") from exc

    existing_contents = {m["content"] for m in list_memories(acc, username=username)}
    created = []
    for item in (parsed.get("memories") or [])[:20]:
        if not isinstance(item, dict):
            continue
        content = str(item.get("content") or "").strip()
        if not content or content in existing_contents:
            continue
        ref = item.get("msgRef")
        matched = idx_map.get(int(ref)) if isinstance(ref, int) else None
        mem = add_memory(
            acc,
            username,
            category=str(item.get("category") or "fact"),
            content=content,
            quote=str(item.get("quote") or (matched.get("text") if matched else "") or "")[:240],
            anchor_id=str(matched.get("anchor") or "") if matched else "",
            msg_time=int(matched.get("time") or 0) if matched else 0,
            target_date=str(item.get("targetDate") or "").strip()[:10],
            confidence=str(item.get("confidence") or "medium"),
            status="pending_confirm",
        )
        existing_contents.add(content)
        created.append(mem)

    return {"status": "success", "scannedMessages": len(msgs), "extracted": created}


# ==================== AI 分层与四零件记忆破冰 ====================

@router.post("/contacts/{username}/ai-classify", summary="AI 翻历史记录给出带理由的客户池/旅途/标签建议（候选）")
async def api_ai_classify_contact(username: str, req: AiClassifyRequest):
    acc = _resolve_account_dir(req.account).name
    msgs = await asyncio.to_thread(read_recent_messages_list, acc, username, 240)
    if not msgs:
        raise HTTPException(400, "该联系人暂无可分析的聊天记录。")

    lines = []
    for m in msgs[-120:]:
        txt = str(m.get("text") or "").strip()
        if not txt:
            continue
        t_str = datetime.fromtimestamp(int(m.get("time") or 0)).strftime("%Y-%m-%d") if m.get("time") else ""
        who = "我" if m.get("is_self") else "对方"
        lines.append(f"({t_str}) {who}: {txt[:200]}")

    today = datetime.now().strftime("%Y-%m-%d")
    guardrails = get_guardrails(acc)
    base_tpl = str(guardrails.get("classifyPrompt") or "").strip() or DEFAULT_CLASSIFY_PROMPT
    rendered_head = base_tpl.replace("{today}", today).replace("{display_name}", req.display_name or username)
    prompt = (
        rendered_head
        + '\n\n请严格输出合法 JSON（不要输出其他解释文字）：'
        + '{"pool":"nurture","journeyStage":"diagnose","tags":["标签1","标签2"],"milestoneText":"如10月底交房","milestoneDate":"YYYY-MM-DD或空","reason":"一句话分类依据"}\n\n'
        + "<聊天记录>\n" + "\n".join(lines[-100:]) + "\n</聊天记录>"
    )

    ai_svc = get_ai_service()
    try:
        profile = ai_svc.models.resolve_for_task("crm_classify", id=req.profile_id, model_id=req.model_id)
        client = ai_svc.models.client(profile)
        resp = await asyncio.to_thread(client.invoke, prompt)
        parsed = extract_json_object(str(getattr(resp, "content", resp) or ""))
    except ProviderFailure as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"AI 分层失败，请先在「设置 → AI 服务」配置可用模型：{exc}") from exc

    suggestion = {
        "pool": str(parsed.get("pool") or ""),
        "journey_stage": str(parsed.get("journeyStage") or parsed.get("journey_stage") or ""),
        "intent_tier": str(parsed.get("intent_tier") or parsed.get("intentTier") or ""),
        "add_tags": parsed.get("add_tags") if isinstance(parsed.get("add_tags"), list) else None,
        "remove_tags": parsed.get("remove_tags") if isinstance(parsed.get("remove_tags"), list) else None,
        "tags": parsed.get("tags") if isinstance(parsed.get("tags"), list) else None,
        "reason": str(parsed.get("reason") or "").strip(),
        "evidence_quote": str(parsed.get("evidence_quote") or parsed.get("evidenceQuote") or "").strip(),
        "confidence": str(parsed.get("confidence") or "medium").strip(),
    }
    # Remove None delta keys so legacy 'tags' full-list path works correctly
    if suggestion["add_tags"] is None:
        suggestion.pop("add_tags", None)
    if suggestion["remove_tags"] is None:
        suggestion.pop("remove_tags", None)
    if suggestion["tags"] is None:
        suggestion.pop("tags", None)
    applied = apply_ai_tag_update(
        acc,
        username,
        suggestion,
        display_name=req.display_name or username,
        avatar=req.avatar or "",
        source="ai",
        reason=suggestion.get("reason") or "",
        evidence_quote=suggestion.get("evidence_quote") or "",
        confidence=suggestion.get("confidence") or "",
    )
    saved = applied["contact"]
    milestone_text = str(parsed.get("milestoneText") or "").strip()
    milestone_date = str(parsed.get("milestoneDate") or "").strip()[:10]
    if milestone_text or milestone_date:
        saved = upsert_crm_contact(
            acc,
            username,
            display_name=saved.get("displayName") or req.display_name or username,
            milestone_text=milestone_text,
            milestone_date=milestone_date,
        )
    _invalidate_nba_cache(acc)
    return {
        "status": "success",
        "contact": saved,
        "reason": str(parsed.get("reason") or "").strip(),
        "applied": applied["applied"],
        "changes": applied["changes"],
        "skipped": applied["skipped"],
        "audits": applied["audits"],
    }


@router.post("/contacts/{username}/ai-auto-tag", summary="AI 对话静默自动分层打标（双层标签 + 人工锁定保护 + 审计日志）")
async def api_ai_auto_tag_contact(username: str, req: AiClassifyRequest):
    acc = _resolve_account_dir(req.account).name
    try:
        res = await asyncio.to_thread(
            auto_tag_contact,
            acc,
            username,
            display_name=req.display_name or username,
            avatar=req.avatar or "",
            profile_id=req.profile_id,
            model_id=req.model_id,
        )
    except ProviderFailure as exc:
        raise HTTPException(400, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"AI 自动分层打标失败，请先检查 AI 模型设置：{exc}") from exc
    _invalidate_nba_cache(acc)
    return {"status": "success", **res}


@router.put("/contacts/{username}/manual-tags", summary="人工修改本地意向分层/标签（可自动锁定并从 AI 覆盖中保护）")
def api_manual_tag_update(username: str, req: ManualTagUpdateRequest):
    acc = _resolve_account_dir(req.account).name
    try:
        res = apply_manual_tag_update(
            acc,
            username,
            display_name=req.display_name or "",
            intent_tier=req.intent_tier,
            journey_stage=req.journey_stage,
            pool=req.pool,
            manual_tags=req.manual_tags,
            note=req.note or "人工修改",
            lock_changed=bool(req.lock_changed),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    _invalidate_nba_cache(acc)
    return {"status": "success", **res}


@router.get("/contacts/{username}/tag-locks", summary="读取联系人人工锁定字段与锁定标签")
def api_get_tag_locks(username: str, account: Optional[str] = None):
    acc = _resolve_account_dir(account).name
    return {"status": "success", "account": acc, "username": username, "locks": get_tag_locks(acc, username)}


@router.put("/contacts/{username}/tag-locks", summary="设置/解除人工锁定字段或标签（防止 AI 自动覆盖）")
def api_set_tag_lock(username: str, req: TagLockRequest):
    acc = _resolve_account_dir(req.account).name
    try:
        locks = set_tag_lock(acc, username, req.field, bool(req.locked))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "success", "account": acc, "username": username, "locks": locks}


@router.get("/tag-audit", summary="查询 AI/人工标签与分层变更审计日志")
def api_list_tag_audit(
    account: Optional[str] = None,
    username: str = "",
    limit: int = Query(80, ge=1, le=300),
    offset: int = Query(0, ge=0),
):
    acc = _resolve_account_dir(account).name
    data = list_tag_audit(acc, username=username.strip(), limit=limit, offset=offset)
    return {"status": "success", "account": acc, **data}


@router.post("/contacts/{username}/icebreaker", summary="「四零件记忆破冰」生成器（带代码级禁句拦截与已确认记忆引用）")
async def api_generate_icebreaker(username: str, req: IcebreakerRequest):
    acc = _resolve_account_dir(req.account).name
    msgs = await asyncio.to_thread(read_recent_messages_list, acc, username, 600)
    if not msgs:
        raise HTTPException(400, "该联系人暂无历史聊天记录，无法提取专属记忆。")

    crm = get_crm_contact(acc, username)
    # 严格原则：对外话术只引用【已确认】的五类记忆，绝不把未确认推断直接塞进开场白
    confirmed_mems = list_memories(acc, username=username, status="confirmed")
    mem_block = "\n".join(
        f"- [{m['category']}] {m['content']}" + (f" ({m['calcNote']})" if m.get("calcNote") else "")
        for m in confirmed_mems[:12]
    )

    persona_block = ""
    for subj in list_subjects(acc):
        if subj.get("username") == username:
            card = subj.get("card") or {}
            parts = []
            if card.get("summary"):
                parts.append(f"人物概述：{card['summary']}")
            if subj.get("notes"):
                parts.append(f"补充备注：{subj['notes'][:240]}")
            persona_block = "\n".join(parts)
            break

    # Keep earliest + latest so earliest anchors are preserved
    text_msgs = [m for m in msgs if str(m.get("text") or "").strip()]
    sampled = (text_msgs[:50] + text_msgs[-110:]) if len(text_msgs) > 160 else text_msgs
    lines = []
    for m in sampled:
        t_str = datetime.fromtimestamp(int(m.get("time") or 0)).strftime("%Y-%m-%d") if m.get("time") else ""
        who = "我" if m.get("is_self") else "对方"
        lines.append(f"({t_str}) {who}: {str(m.get('text') or '').strip()[:200]}")

    today = datetime.now().strftime("%Y-%m-%d")
    last_ts = int(msgs[-1].get("time") or 0)
    silent_days, _ = bucket_silent_days(last_ts)

    prompt = (
        f"你是顶级私域销冠。今天是 {today}，你已经大约 {silent_days} 天没有和「{req.display_name or username}」联系了。\n"
        "请严格按照【春阳破冰四零件公式】生成 2 套开场白，缺一不可：\n"
        "① fact（只有你们俩知道的具体事实）\n"
        "② calc（一次替他做的客观计算，如结合今天日期算还剩几天/节点倒推）\n"
        "③ value（一个哪怕不买也有用的小东西/避坑清单/资料）\n"
        "④ retreat（一句明确退让，如「现在不用急着定，先给您留个时间线」）\n\n"
        "【硬禁令】：绝对禁止出现「在吗」「忙吗」「考虑得怎么样」「最近有活动/优惠/立减」等群发废话！\n"
        "每套方案拆成 2~3 条自然微信短句（每条尽量 ≤34 字）。\n"
        f"已知关键节点：{(crm or {}).get('milestoneText') or '无'} {(crm or {}).get('milestoneDate') or ''}\n"
        f"用户补充要求：{req.custom_note.strip() or '无'}\n"
        + (f"\n<已确认的五类客户记忆（最高可信度）>\n{mem_block}\n</已确认的五类客户记忆>\n" if mem_block else "")
        + (f"\n<人物画像>\n{persona_block}\n</人物画像>\n" if persona_block else "")
        + "\n<历史聊天记录>\n"
        + "\n".join(lines)
        + "\n</历史聊天记录>\n\n"
        '请严格输出合法 JSON：{"memoryHook":"翻出的核心记忆点与算出的时间线","options":[{"title":"温情算日子版","parts":{"fact":"...","calc":"...","value":"...","retreat":"..."},"bubbles":["短句1","短句2"],"why":"为什么这样开口"},{"title":"干货轻价值版","parts":{"fact":"...","calc":"...","value":"...","retreat":"..."},"bubbles":["短句1","短句2"],"why":"为什么这样开口"}]}'
    )

    ai_svc = get_ai_service()
    try:
        profile = ai_svc.models.resolve_for_task("crm_icebreaker", id=req.profile_id, model_id=req.model_id)
        client = ai_svc.models.client(profile)
        resp = await asyncio.to_thread(client.invoke, prompt)
        parsed = extract_json_object(str(getattr(resp, "content", resp) or ""))
    except ProviderFailure as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"生成破冰开场白失败，请检查 AI 模型配置：{exc}") from exc

    options = []
    total_intercepted: list[str] = []
    for opt in parsed.get("options") or []:
        if not isinstance(opt, dict):
            continue
        raw_bubbles = opt.get("bubbles")
        if isinstance(raw_bubbles, list) and raw_bubbles:
            bubbles = [str(b).strip() for b in raw_bubbles if str(b).strip()][:3]
        else:
            bubbles = split_into_human_bubbles(str(opt.get("text") or ""))
        cleaned_bubbles, intercepted = strip_forbidden_opening_phrases(bubbles)
        total_intercepted.extend(intercepted)
        if not cleaned_bubbles:
            continue
        parts = opt.get("parts") if isinstance(opt.get("parts"), dict) else {}
        options.append(
            {
                "title": str(opt.get("title") or "四零件破冰"),
                "parts": {
                    "fact": str(parts.get("fact") or "").strip(),
                    "calc": str(parts.get("calc") or "").strip(),
                    "value": str(parts.get("value") or "").strip(),
                    "retreat": str(parts.get("retreat") or "").strip(),
                },
                "bubbles": cleaned_bubbles,
                "text": "\n".join(cleaned_bubbles),
                "why": str(opt.get("why") or "").strip(),
                "interceptedPhrases": intercepted,
            }
        )

    return {
        "status": "success",
        "silentDays": silent_days,
        "memoryHook": str(parsed.get("memoryHook") or "").strip(),
        "interceptedPhrases": list(dict.fromkeys(total_intercepted)),
        "usedConfirmedMemoriesCount": len(confirmed_mems),
        "options": options,
    }


# ==================== 内容资产库、触达回填与周复盘 API ====================

@router.get("/content-assets", summary="获取可复用私域内容资产库")
def api_list_content_assets(account: Optional[str] = None, channel: str = "", stage: str = ""):
    acc = _resolve_account_dir(account).name
    return {"status": "success", "assets": list_content_assets(acc, channel=channel, stage=stage)}


@router.post("/content-assets", summary="新增私域内容资产（1v1/朋友圈/社群）")
def api_create_content_asset(req: CreateContentAssetRequest):
    acc = _resolve_account_dir(req.account).name
    try:
        asset = create_content_asset(
            acc,
            title=req.title,
            body=req.body,
            stance=req.stance,
            stage=req.stage,
            pool=req.pool,
            channel=req.channel,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "success", "asset": asset}


@router.delete("/content-assets/{asset_id}", summary="删除内容资产")
def api_delete_content_asset(asset_id: str):
    if not delete_content_asset(asset_id):
        raise HTTPException(404, "内容资产不存在。")
    return {"status": "success", "deleted": True}


@router.post("/touch-logs", summary="触达回填：记录人工已发送、客户回复、阶段推进或驳回建议原因")
def api_record_touch_log(req: RecordTouchLogRequest):
    acc = _resolve_account_dir(req.account).name
    log = record_touch_log(
        acc,
        req.username,
        display_name=req.display_name,
        channel=req.channel,
        action_type=req.action_type,
        content_snapshot=req.content_snapshot,
        asset_id=req.asset_id,
        outcome=req.outcome,
        reject_reason=req.reject_reason,
        redline_hit=req.redline_hit,
    )
    return {"status": "success", "log": log}


@router.get("/weekly-review", summary="私域周复盘看板（诚实数据口径，标注未知项）")
def api_get_weekly_review(account: Optional[str] = None, days: int = Query(7, ge=1, le=90)):
    acc = _resolve_account_dir(account).name
    return {"status": "success", "account": acc, **compute_weekly_review(acc, days=days)}


@router.get("/guardrails", summary="获取当前账号的私域销冠红线与价格底线配置")
def api_get_guardrails(account: Optional[str] = None):
    acc = _resolve_account_dir(account).name
    return {"status": "success", "guardrails": get_guardrails(acc)}


@router.put("/guardrails", summary="保存私域销冠红线与价格底线配置")
def api_save_guardrails(req: GuardrailsUpdateRequest):
    acc = _resolve_account_dir(req.account).name
    saved = save_guardrails(
        acc,
        price_floor_rule=req.price_floor_rule,
        forbidden_promises=req.forbidden_promises,
        handoff_triggers=req.handoff_triggers,
        classify_prompt=req.classify_prompt,
    )
    return {"status": "success", "guardrails": saved}
