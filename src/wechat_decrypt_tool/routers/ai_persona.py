from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..ai.recent_messages import read_recent_messages_list
from ..ai.providers import ProviderFailure
from ..ai.service import get_ai_service
from ..chat_helpers import _resolve_account_dir
from ..persona_store import (
    compute_zero_token_stats,
    create_or_get_subject,
    delete_fact,
    delete_subject,
    extract_json_object,
    get_subject_detail,
    list_subjects,
    replace_subject_facts,
    update_subject,
)
from .ai import local_only

router = APIRouter(prefix="/api/ai/persona", dependencies=[Depends(local_only)])


class CreateSubjectRequest(BaseModel):
    account: Optional[str] = None
    username: str
    display_name: str = ""
    avatar: str = ""
    notes: str = ""


class UpdateSubjectRequest(BaseModel):
    notes: Optional[str] = None
    card: Optional[dict[str, Any]] = None


class AnalyzeSubjectRequest(BaseModel):
    max_messages: int = 300
    profile_id: str = ""
    model_id: str = ""


def _read_contact_messages_for_persona(account: str, username: str, limit: int = 300) -> list[dict[str, Any]]:
    try:
        return read_recent_messages_list(account, username, count=max(50, min(1000, int(limit))))
    except Exception:
        return []


@router.get("/subjects", summary="获取人物画像主体列表")
def api_list_persona_subjects(account: Optional[str] = None):
    acc = _resolve_account_dir(account).name
    return {"status": "success", "account": acc, "subjects": list_subjects(acc)}


@router.post("/subjects", summary="新建人物画像主体并计算零 Token 统计")
async def api_create_persona_subject(req: CreateSubjectRequest):
    acc = _resolve_account_dir(req.account).name
    username = str(req.username or "").strip()
    if not username:
        raise HTTPException(400, "缺少联系人 username。")
    msgs = await asyncio.to_thread(_read_contact_messages_for_persona, acc, username, 600)
    stats = compute_zero_token_stats(msgs)
    subject = create_or_get_subject(
        acc,
        username,
        display_name=req.display_name or username,
        avatar=req.avatar,
        notes=req.notes,
        stats=stats,
    )
    return {"status": "success", "subject": subject}


@router.get("/subjects/{subject_id}", summary="获取人物画像详情（含统计、卡片与事实锚点）")
async def api_get_persona_subject(subject_id: str):
    detail = get_subject_detail(subject_id)
    if detail is None:
        raise HTTPException(404, "人物档案不存在。")
    if not (detail.get("stats") or {}).get("totalMessages"):
        msgs = await asyncio.to_thread(_read_contact_messages_for_persona, detail["account"], detail["username"], 600)
        if msgs:
            stats = compute_zero_token_stats(msgs)
            updated = update_subject(subject_id, stats=stats)
            if updated is not None:
                detail = updated
    return {"status": "success", "subject": detail}


@router.patch("/subjects/{subject_id}", summary="更新人物画像备注或手动修订卡片")
def api_update_persona_subject(subject_id: str, req: UpdateSubjectRequest):
    updated = update_subject(subject_id, notes=req.notes, card=req.card)
    if updated is None:
        raise HTTPException(404, "人物档案不存在。")
    return {"status": "success", "subject": updated}


@router.delete("/subjects/{subject_id}", summary="删除人物画像主体")
def api_delete_persona_subject(subject_id: str):
    ok = delete_subject(subject_id)
    if not ok:
        raise HTTPException(404, "人物档案不存在。")
    return {"status": "success", "deleted": True}


@router.delete("/facts/{fact_id}", summary="移除不准确的人物事实条目")
def api_delete_persona_fact(fact_id: str):
    ok = delete_fact(fact_id)
    if not ok:
        raise HTTPException(404, "事实条目不存在。")
    return {"status": "success", "deleted": True}


@router.post("/subjects/{subject_id}/analyze", summary="调用用户自配模型生成/刷新人物画像卡片")
async def api_analyze_persona_subject(subject_id: str, req: AnalyzeSubjectRequest):
    detail = get_subject_detail(subject_id)
    if detail is None:
        raise HTTPException(404, "人物档案不存在。")

    acc = detail["account"]
    username = detail["username"]
    display_name = detail["displayName"]
    user_notes = detail["notes"]

    msgs = await asyncio.to_thread(_read_contact_messages_for_persona, acc, username, req.max_messages)
    stats = compute_zero_token_stats(msgs)
    if not msgs:
        updated = update_subject(subject_id, stats=stats)
        return {"status": "success", "subject": updated, "message": "暂无可分析的文本聊天记录，已更新基础统计。"}

    # Build compact numbered transcript with anchor map
    lines: list[str] = []
    idx_to_msg: dict[int, dict[str, Any]] = {}
    for m in msgs[-250:]:
        text = str(m.get("text") or "").strip()
        if not text:
            continue
        idx = len(lines) + 1
        ts = int(m.get("time") or 0)
        t_str = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else ""
        speaker = "我" if m.get("is_self") else "对方"
        lines.append(f"[M{idx}] ({t_str}) {speaker}: {text[:240]}")
        idx_to_msg[idx] = m

    if not lines:
        updated = update_subject(subject_id, stats=stats)
        return {"status": "success", "subject": updated, "message": "未提取到有效文本消息。"}

    prompt = (
        f"你是一位严谨的个人关系与客户复盘助手。请仅根据下方我与「{display_name}」的真实聊天记录（以及用户补充背景），"
        "提炼结构化人物画像卡片。严禁编造没有证据的结论。\n"
        f"用户补充背景：{user_notes or '无'}\n\n"
        "请严格输出合法 JSON（不要输出其他解释文字），格式如下：\n"
        "{\n"
        '  "summary": "两三句话概括此人与双方的关系定位",\n'
        '  "background": ["身份/职业/生活背景要点..."],\n'
        '  "communicationStyle": ["沟通风格、回复习惯与性格特征..."],\n'
        '  "preferencesAndTaboos": ["兴趣偏好、关注点或需要注意的雷区..."],\n'
        '  "keyEventsAndPromises": ["关键往来事件、已达成约定或待跟进事项..."],\n'
        '  "suggestions": ["后续相处或商务沟通建议..."],\n'
        '  "facts": [\n'
        '    {"aspect": "身份|偏好|约定|事件|性格", "content": "具体事实结论", "msgRef": 12, "quote": "原文简短摘录", "confidence": "high|medium"}\n'
        "  ]\n"
        "}\n\n"
        "<聊天记录>\n" + "\n".join(lines[-200:]) + "\n</聊天记录>"
    )

    ai_svc = get_ai_service()
    try:
        profile = ai_svc.models.resolve_for_task("persona_analyze", id=req.profile_id, model_id=req.model_id)
        client = ai_svc.models.client(profile)
    except ProviderFailure as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"请先在「设置 → AI 服务」配置可用模型：{exc}") from exc

    try:
        resp = await asyncio.to_thread(client.invoke, prompt)
        raw_text = str(getattr(resp, "content", resp) or "")
    except Exception as exc:
        raise HTTPException(502, f"调用 AI 模型失败：{exc}") from exc

    parsed = extract_json_object(raw_text)
    if not parsed:
        parsed = {"summary": raw_text.strip()[:1200]}

    card = {
        "summary": str(parsed.get("summary") or "").strip(),
        "background": [str(x).strip() for x in (parsed.get("background") or []) if str(x).strip()][:10],
        "communicationStyle": [str(x).strip() for x in (parsed.get("communicationStyle") or []) if str(x).strip()][:10],
        "preferencesAndTaboos": [str(x).strip() for x in (parsed.get("preferencesAndTaboos") or []) if str(x).strip()][:10],
        "keyEventsAndPromises": [str(x).strip() for x in (parsed.get("keyEventsAndPromises") or []) if str(x).strip()][:12],
        "suggestions": [str(x).strip() for x in (parsed.get("suggestions") or []) if str(x).strip()][:8],
        "model": str(profile.get("model") or ""),
    }

    facts_to_save: list[dict[str, Any]] = []
    for f in parsed.get("facts") or []:
        if not isinstance(f, dict):
            continue
        content = str(f.get("content") or "").strip()
        if not content:
            continue
        ref_idx = f.get("msgRef")
        matched_msg = idx_to_msg.get(int(ref_idx)) if isinstance(ref_idx, int) else None
        facts_to_save.append(
            {
                "aspect": str(f.get("aspect") or "general"),
                "content": content,
                "quote": str(f.get("quote") or (matched_msg.get("text") if matched_msg else "") or "")[:240],
                "anchorId": str(matched_msg.get("anchor") or "") if matched_msg else "",
                "username": username,
                "createTime": int(matched_msg.get("time") or 0) if matched_msg else 0,
                "confidence": str(f.get("confidence") or "medium"),
            }
        )

    replace_subject_facts(subject_id, facts_to_save)
    updated = update_subject(subject_id, card=card, stats=stats, analyzed=True)
    return {"status": "success", "subject": updated}
