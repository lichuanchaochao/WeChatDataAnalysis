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
from ..crm_store import (
    CUSTOMER_POOLS,
    JOURNEY_STAGES,
    batch_assign_pool,
    bucket_silent_days,
    get_crm_contact,
    get_crm_contacts_map,
    get_guardrails,
    list_crm_contacts,
    save_guardrails,
    split_into_human_bubbles,
    upsert_crm_contact,
)
from ..persona_store import extract_json_object, list_subjects
from .ai import local_only
from .ai_copilot import _list_recent_sessions_for_copilot

router = APIRouter(prefix="/api/crm", dependencies=[Depends(local_only)])


class UpsertCrmContactRequest(BaseModel):
    account: Optional[str] = None
    display_name: Optional[str] = None
    avatar: Optional[str] = None
    pool: Optional[str] = None
    journey_stage: Optional[str] = None
    tags: Optional[list[str]] = None
    milestone_text: Optional[str] = None
    milestone_date: Optional[str] = None
    next_touch_at: Optional[int] = None
    last_touch_at: Optional[int] = None


class BatchPoolRequest(BaseModel):
    account: Optional[str] = None
    pool: str
    items: list[dict[str, str]]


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

    candidates = _list_recent_sessions_for_copilot(account_dir, acc, base_url, limit=max_sessions, request=request)
    items: list[dict[str, Any]] = []
    bucket_counts = {"15d": 0, "30d": 0, "60d": 0, "90d": 0, "180d": 0}

    for c in candidates:
        uname = str(c.get("username") or "").strip()
        if not uname or bool(c.get("isGroup")) or uname.endswith("@chatroom"):
            continue
        crm = crm_map.get(uname)
        pool = (crm or {}).get("pool", "nurture")
        # 春阳铁律：熟人池与勿扰池不进入沉默营销激活
        if pool in {"acquaintance", "dnd"}:
            continue

        try:
            recent = read_recent_messages_list(acc, uname, count=5)
        except Exception:
            recent = []
        if not recent:
            continue
        last_msg = recent[-1]
        last_ts = int(last_msg.get("time") or 0)
        days, bucket = bucket_silent_days(last_ts, now_ts=now_ts)
        if not bucket:
            continue
        bucket_counts[bucket] = bucket_counts.get(bucket, 0) + 1
        if days < min_days:
            continue
        items.append(
            {
                "username": uname,
                "displayName": (crm or {}).get("displayName") or str(c.get("displayName") or uname),
                "avatar": (crm or {}).get("avatar") or str(c.get("avatar") or ""),
                "pool": pool,
                "journeyStage": (crm or {}).get("journeyStage", "dormant"),
                "tags": (crm or {}).get("tags", []),
                "milestoneText": (crm or {}).get("milestoneText", ""),
                "milestoneDate": (crm or {}).get("milestoneDate", ""),
                "milestoneDaysLeft": (crm or {}).get("milestoneDaysLeft"),
                "silentDays": days,
                "bucket": bucket,
                "lastMsgTime": last_ts,
                "lastMsgText": str(last_msg.get("text") or "").strip()[:140],
                "lastMsgIsSelf": bool(last_msg.get("is_self")),
            }
        )

    items.sort(key=lambda x: (-x["silentDays"], -x["lastMsgTime"]))
    return {
        "status": "success",
        "account": acc,
        "bucketCounts": bucket_counts,
        "items": items,
    }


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
        "poolCounts": pool_counts,
        "stageCounts": stage_counts,
        "upcomingMilestones": upcoming_milestones[:20],
        "contacts": contacts,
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
        tags=req.tags,
        milestone_text=req.milestone_text,
        milestone_date=req.milestone_date,
        next_touch_at=req.next_touch_at,
        last_touch_at=req.last_touch_at,
    )
    return {"status": "success", "contact": item}


@router.post("/contacts/batch-pool", summary="批量将联系人归入指定客户池（如一键归入熟人池屏蔽）")
def api_batch_assign_pool(req: BatchPoolRequest):
    acc = _resolve_account_dir(req.account).name
    try:
        updated = batch_assign_pool(acc, req.items, req.pool)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "success", "updated": updated}


@router.post("/contacts/{username}/ai-classify", summary="AI 翻历史记录自动建议客户池、旅途阶段、标签与关键日子")
async def api_ai_classify_contact(username: str, req: AiClassifyRequest):
    acc = _resolve_account_dir(req.account).name
    msgs = await asyncio.to_thread(read_recent_messages_list, acc, username, 180)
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
    prompt = (
        f"你是私域 CRM 客户分层专家。今天是 {today}。请根据下方我与「{req.display_name or username}」的聊天记录，"
        "判断其所属的私域客户池、客户旅途阶段、3~5个高价值标签，以及对方提过的关键时间节点（如交房日期、婚期、开学、项目上线等，没有就留空）。\n"
        "pool 可选值：nurture(培育池), activate(激活池), repurchase(复购池), care(关怀池), long_term(长期跟进池), dnd(勿扰池), acquaintance(熟人池)\n"
        "journeyStage 可选值：new_icebreak(新加破冰), diagnose(需求诊断), quoted(方案报价), closing(临门成交), won(已成交复购), dormant(沉默待激活)\n"
        '严格输出合法 JSON：{"pool":"nurture","journeyStage":"diagnose","tags":["标签1","标签2"],"milestoneText":"如10月底交房","milestoneDate":"YYYY-MM-DD或空","reason":"一句话分类依据"}\n\n'
        "<聊天记录>\n" + "\n".join(lines[-100:]) + "\n</聊天记录>"
    )

    ai_svc = get_ai_service()
    try:
        profile = ai_svc.models.resolve_turn(id=req.profile_id, model_id=req.model_id)
        client = ai_svc.models.client(profile)
        resp = await asyncio.to_thread(client.invoke, prompt)
        parsed = extract_json_object(str(getattr(resp, "content", resp) or ""))
    except ProviderFailure as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"AI 分层失败，请先在「设置 → AI 服务」配置可用模型：{exc}") from exc

    saved = upsert_crm_contact(
        acc,
        username,
        display_name=req.display_name or username,
        avatar=req.avatar or "",
        pool=str(parsed.get("pool") or "nurture"),
        journey_stage=str(parsed.get("journeyStage") or "new_icebreak"),
        tags=[str(t).strip() for t in (parsed.get("tags") or []) if str(t).strip()][:8],
        milestone_text=str(parsed.get("milestoneText") or "").strip(),
        milestone_date=str(parsed.get("milestoneDate") or "").strip()[:10],
    )
    return {"status": "success", "contact": saved, "reason": str(parsed.get("reason") or "").strip()}


@router.post("/contacts/{username}/icebreaker", summary="「先翻一年历史算日子」沉默客户记忆破冰开场白生成")
async def api_generate_icebreaker(username: str, req: IcebreakerRequest):
    acc = _resolve_account_dir(req.account).name
    msgs = await asyncio.to_thread(read_recent_messages_list, acc, username, 300)
    if not msgs:
        raise HTTPException(400, "该联系人暂无历史聊天记录，无法提取专属记忆。")

    crm = get_crm_contact(acc, username)
    persona_block = ""
    for subj in list_subjects(acc):
        if subj.get("username") == username:
            card = subj.get("card") or {}
            parts = []
            if card.get("summary"):
                parts.append(f"人物概述：{card['summary']}")
            if card.get("keyEventsAndPromises"):
                parts.append("历史事件与约定：" + "；".join(card["keyEventsAndPromises"][:5]))
            if card.get("preferencesAndTaboos"):
                parts.append("偏好与雷区：" + "；".join(card["preferencesAndTaboos"][:4]))
            if subj.get("notes"):
                parts.append(f"补充备注：{subj['notes'][:240]}")
            persona_block = "\n".join(parts)
            break

    lines = []
    for m in msgs[-180:]:
        txt = str(m.get("text") or "").strip()
        if not txt:
            continue
        t_str = datetime.fromtimestamp(int(m.get("time") or 0)).strftime("%Y-%m-%d") if m.get("time") else ""
        who = "我" if m.get("is_self") else "对方"
        lines.append(f"({t_str}) {who}: {txt[:220]}")

    today = datetime.now().strftime("%Y-%m-%d")
    last_ts = int(msgs[-1].get("time") or 0)
    silent_days, _ = bucket_silent_days(last_ts)

    prompt = (
        f"你是顶级私域销冠。今天是 {today}，你已经大约 {silent_days} 天没有和「{req.display_name or username}」联系了。\n"
        "请严格执行【私域沉默激活开场白定律】：\n"
        "1. 绝对禁止出现「在吗」「忙吗」「考虑得怎么样了」「最近有优惠/活动」这四类零信息废话！\n"
        "2. 必须先翻完下方历史记录，找出【只有你们俩知道的具体细节】（如孩子年龄、装修交房、婚期、上次顾虑或随口提过的小事），并结合今天日期帮对方「算日子」。\n"
        "3. 不逼单、不推销、像真人老朋友顺口发微信一样，每套方案拆成 1~2 条简短自然的消息（单条尽量 ≤35 字）。\n"
        f"已知关键节点：{(crm or {}).get('milestoneText') or '无'} {(crm or {}).get('milestoneDate') or ''}\n"
        f"用户补充要求：{req.custom_note.strip() or '无'}\n"
        + (f"\n<人物画像>\n{persona_block}\n</人物画像>\n" if persona_block else "")
        + "\n<历史聊天记录>\n"
        + "\n".join(lines[-140:])
        + "\n</历史聊天记录>\n\n"
        '请严格输出合法 JSON：{"memoryHook":"你从历史记录里翻出的核心记忆点与算出的时间线","options":[{"title":"温情算日子版","bubbles":["短句1","短句2"],"why":"为什么这样开口"},{"title":"干货轻价值版","bubbles":["短句1","短句2"],"why":"为什么这样开口"}]}'
    )

    ai_svc = get_ai_service()
    try:
        profile = ai_svc.models.resolve_turn(id=req.profile_id, model_id=req.model_id)
        client = ai_svc.models.client(profile)
        resp = await asyncio.to_thread(client.invoke, prompt)
        parsed = extract_json_object(str(getattr(resp, "content", resp) or ""))
    except ProviderFailure as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"生成破冰开场白失败，请检查 AI 模型配置：{exc}") from exc

    options = []
    for opt in parsed.get("options") or []:
        if not isinstance(opt, dict):
            continue
        raw_bubbles = opt.get("bubbles")
        if isinstance(raw_bubbles, list) and raw_bubbles:
            bubbles = [str(b).strip() for b in raw_bubbles if str(b).strip()][:3]
        else:
            bubbles = split_into_human_bubbles(str(opt.get("text") or ""))
        if not bubbles:
            continue
        options.append(
            {
                "title": str(opt.get("title") or "专属破冰"),
                "bubbles": bubbles,
                "text": "\n".join(bubbles),
                "why": str(opt.get("why") or "").strip(),
            }
        )

    return {
        "status": "success",
        "silentDays": silent_days,
        "memoryHook": str(parsed.get("memoryHook") or "").strip(),
        "options": options,
    }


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
    )
    return {"status": "success", "guardrails": saved}
