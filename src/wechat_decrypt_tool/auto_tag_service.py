from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .ai.recent_messages import read_recent_messages_list
from .ai.service import get_ai_service
from .crm_store import (
    DEFAULT_CLASSIFY_PROMPT,
    INTENT_TIERS,
    JOURNEY_STAGES,
    CUSTOMER_POOLS,
    VALID_STAGE_IDS,
    get_crm_contact,
    get_guardrails,
)
from .persona_store import extract_json_object
from .tag_store import apply_ai_tag_update, get_tag_locks

AUTO_TAG_JSON_SCHEMA = (
    '请严格输出合法 JSON（不要输出其他解释文字）：'
    '{"intent_tier":"A_high|B_following|C_observing|won|invalid|空字符串",'
    '"journey_stage":"new_icebreak|diagnose|quoted|closing|won|dormant|空字符串",'
    '"pool":"nurture|activate|repurchase|care|long_term|dnd|acquaintance|空字符串",'
    '"add_tags":["新增特征标签1"],'
    '"remove_tags":["应移除的旧AI标签，无则空数组"],'
    '"reason":"一句话判断依据",'
    '"evidence_quote":"引用一句对方原话佐证",'
    '"confidence":"high|medium|low",'
    '"need_human":false}'
)


def build_auto_tag_prompt(
    account: str,
    username: str,
    display_name: str,
    messages: list[dict[str, Any]],
    *,
    root: Path | None = None,
) -> str:
    contact = get_crm_contact(account, username, root=root)
    locks = get_tag_locks(account, username, root=root)
    today = datetime.now().strftime("%Y-%m-%d")
    guardrails = get_guardrails(account, root=root)
    base_tpl = str(guardrails.get("classifyPrompt") or "").strip() or DEFAULT_CLASSIFY_PROMPT
    head = base_tpl.replace("{today}", today).replace("{display_name}", display_name or username)

    lines: list[str] = []
    for m in messages[-20:]:
        txt = str(m.get("text") or "").strip()
        if not txt:
            continue
        t_str = (
            datetime.fromtimestamp(int(m.get("time") or 0)).strftime("%Y-%m-%d %H:%M")
            if m.get("time")
            else ""
        )
        who = "我" if m.get("is_self") else "对方"
        lines.append(f"({t_str}) {who}: {txt[:220]}")

    tier_desc = "；".join(f"{t['id']}={t['label']}（{t['desc']}）" for t in INTENT_TIERS)
    stage_desc = "；".join(f"{s['id']}={s['label']}" for s in JOURNEY_STAGES)
    pool_desc = "；".join(f"{p['id']}={p['label']}" for p in CUSTOMER_POOLS)

    cur_info = []
    if contact:
        cur_info.append(f"当前意向分层：{contact.get('intentTier') or '未设置'}")
        cur_info.append(f"当前旅途阶段：{contact.get('journeyStage') or 'new_icebreak'}")
        cur_info.append(f"当前客户池：{contact.get('pool') or 'nurture'}")
        if contact.get("manualTags"):
            cur_info.append("人工标签：" + "、".join(contact["manualTags"][:12]))
        if contact.get("aiTags"):
            cur_info.append("已有 AI 标签：" + "、".join(contact["aiTags"][:12]))
    locked_fields = [k for k, v in (locks.get("fields") or {}).items() if v]
    locked_tags = list(locks.get("tags") or [])
    lock_line = ""
    if locked_fields or locked_tags:
        lock_line = (
            "\n【人工锁定提示】：以下字段/标签已由人工锁定，禁止覆盖或删除，但可在 reason 中说明若建议不同："
            + (f"锁定字段={','.join(locked_fields)}；" if locked_fields else "")
            + (f"锁定标签={','.join(locked_tags)}" if locked_tags else "")
        )

    return (
        f"{head}\n\n"
        "你是私域本地标签与意向分层分析引擎。请只根据真实聊天内容，判断该客户的：\n"
        f"- 互斥意向分层 intent_tier：{tier_desc}\n"
        f"- 生命周期阶段 journey_stage：{stage_desc}\n"
        f"- 客户池 pool：{pool_desc}\n"
        "- 多选特征标签 add_tags（2~6 个简短中文业务标签，如：价格敏感、关注环保、急交房、已加微信等）；\n"
        "- remove_tags 仅填写需要移除的旧 AI 标签（不确定时返回空数组）。\n"
        "严禁编造聊天中没有依据的信息；若信息不足，对应字段返回空字符串/空数组。\n"
        + (f"\n【当前档案】\n" + "\n".join(cur_info) + "\n" if cur_info else "")
        + lock_line
        + "\n\n请严格输出合法 JSON（不要输出其他解释文字）："
        + '{"intent_tier":"","journey_stage":"","pool":"","add_tags":[],"remove_tags":[],"reason":"","evidence_quote":"","confidence":"medium","need_human":false}\n\n'
        + "<聊天记录>\n"
        + "\n".join(lines[-20:])
        + "\n</聊天记录>"
    )


def default_ai_call(prompt: str, *, profile_id: str = "", model_id: str = "") -> str:
    ai_svc = get_ai_service()
    profile = ai_svc.models.resolve_for_task("crm_classify", id=profile_id, model_id=model_id)
    client = ai_svc.models.client(profile)
    resp = client.invoke(prompt)
    return str(getattr(resp, "content", resp) or "")


def generate_ai_tag_suggestion(
    account: str,
    username: str,
    *,
    display_name: str = "",
    messages: list[dict[str, Any]] | None = None,
    profile_id: str = "",
    model_id: str = "",
    ai_call_fn: Callable[[str], str] | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    uname = str(username or "").strip()
    if not uname:
        raise ValueError("缺少 username。")
    msgs = messages if messages is not None else read_recent_messages_list(account, uname, 24)
    text_msgs = [m for m in (msgs or []) if str(m.get("text") or "").strip()]
    if not text_msgs:
        raise ValueError("该联系人暂无可分析的聊天记录。")
    prompt = build_auto_tag_prompt(account, uname, display_name or uname, text_msgs, root=root)
    raw = (ai_call_fn(prompt) if ai_call_fn else default_ai_call(prompt, profile_id=profile_id, model_id=model_id)) or ""
    parsed = extract_json_object(str(raw))
    if not isinstance(parsed, dict):
        raise ValueError("AI 返回的分层结果不是合法 JSON。")
    # Normalize keys & validate values
    tier = str(parsed.get("intent_tier") or parsed.get("intentTier") or "").strip()
    stage = str(parsed.get("journey_stage") or parsed.get("journeyStage") or "").strip()
    pool = str(parsed.get("pool") or "").strip()
    suggestion: dict[str, Any] = {
        "intent_tier": tier,
        "journey_stage": stage,
        "pool": pool,
        "add_tags": [str(t).strip() for t in (parsed.get("add_tags") or parsed.get("tags") or []) if str(t).strip()][:12],
        "remove_tags": [str(t).strip() for t in (parsed.get("remove_tags") or []) if str(t).strip()][:12],
        "reason": str(parsed.get("reason") or "").strip()[:240],
        "evidence_quote": str(parsed.get("evidence_quote") or parsed.get("evidenceQuote") or "").strip()[:240],
        "confidence": str(parsed.get("confidence") or "medium").strip()[:16],
        "need_human": bool(parsed.get("need_human") or False),
    }
    return {"suggestion": suggestion, "raw": str(raw)[:2000]}


def auto_tag_contact(
    account: str,
    username: str,
    *,
    display_name: str = "",
    avatar: str = "",
    messages: list[dict[str, Any]] | None = None,
    profile_id: str = "",
    model_id: str = "",
    ai_call_fn: Callable[[str], str] | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Run AI analysis on recent messages and apply lock-aware local tier/tags with audit log."""
    gen = generate_ai_tag_suggestion(
        account,
        username,
        display_name=display_name,
        messages=messages,
        profile_id=profile_id,
        model_id=model_id,
        ai_call_fn=ai_call_fn,
        root=root,
    )
    sug = gen["suggestion"]
    applied = apply_ai_tag_update(
        account,
        username,
        sug,
        display_name=display_name,
        avatar=avatar,
        source="ai",
        reason=sug.get("reason") or "",
        evidence_quote=sug.get("evidence_quote") or "",
        confidence=sug.get("confidence") or "",
        root=root,
    )
    return {
        "status": "success",
        "contact": applied["contact"],
        "applied": applied["applied"],
        "changes": applied["changes"],
        "skipped": applied["skipped"],
        "audits": applied["audits"],
        "suggestion": sug,
        "reason": sug.get("reason") or "",
    }
