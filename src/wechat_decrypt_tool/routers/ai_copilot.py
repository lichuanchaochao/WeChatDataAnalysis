from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from ..ai.recent_messages import read_recent_messages_list
from ..ai.providers import ProviderFailure
from ..ai.service import get_ai_service
from ..chat_helpers import _resolve_account_dir
from ..copilot_store import (
    classify_followup_session,
    create_promise,
    delete_promise,
    extract_placeholders,
    get_cached_draft,
    get_session_states_map,
    list_promises,
    redact_sensitive_text,
    save_cached_draft,
    update_promise,
    upsert_session_state,
)
from ..knowledge_store import search_chunks
from ..persona_store import extract_json_object, list_subjects
from .ai import local_only

router = APIRouter(prefix="/api/copilot", dependencies=[Depends(local_only)])

_INTENT_LABELS = {
    "auto": "自动判断意图",
    "confirm": "确认收到并安抚对方",
    "quote": "回应报价/方案咨询（不确定金额用 [待填:价格] 占位）",
    "decline": "礼貌委婉拒绝但保持良好关系",
    "schedule": "主动约具体沟通或见面时间（不确定时间用 [待填:时间] 占位）",
    "later": "告知对方当前正忙，承诺稍后详细回复",
}


class SessionStateUpdateRequest(BaseModel):
    account: Optional[str] = None
    status: Optional[str] = None
    snooze_reason: Optional[str] = None
    priority: Optional[str] = None
    stage: Optional[str] = None
    focus_group: Optional[bool] = None
    last_handled_msg_time: Optional[int] = None


class ReplyDraftRequest(BaseModel):
    account: Optional[str] = None
    username: str
    intent: str = "auto"
    custom_note: str = ""
    knowledge_base_id: str = ""
    redact_sensitive: bool = True
    force_refresh: bool = False
    profile_id: str = ""
    model_id: str = ""


class CreatePromiseRequest(BaseModel):
    account: Optional[str] = None
    username: str
    display_name: str = ""
    owner: str = "me"
    content: str
    due_at: int = 0
    quote: str = ""
    anchor_id: str = ""
    status: str = "active"


class UpdatePromiseRequest(BaseModel):
    status: Optional[str] = None
    content: Optional[str] = None
    due_at: Optional[int] = None


class ExtractPromisesRequest(BaseModel):
    account: Optional[str] = None
    username: str
    display_name: str = ""
    profile_id: str = ""
    model_id: str = ""


def _scan_account_followup_queue(
    account: str,
    base_url: str,
    max_sessions: int = 60,
    request: Request | None = None,
) -> dict[str, Any]:
    account_dir = _resolve_account_dir(account)
    acc = account_dir.name
    states_map = get_session_states_map(acc)
    now_ts = int(time.time())

    candidates = _list_recent_sessions_for_copilot(account_dir, acc, base_url, limit=max_sessions, request=request)

    need_reply: list[dict[str, Any]] = []
    need_nudge: list[dict[str, Any]] = []

    for c in candidates:
        uname = str(c.get("username") or "").strip()
        if not uname:
            continue
        is_group = bool(c.get("isGroup") or uname.endswith("@chatroom"))
        st = states_map.get(uname)
        if is_group and not (st and st.get("focusGroup")):
            continue
        try:
            recent = read_recent_messages_list(acc, uname, count=10)
        except Exception:
            recent = []
        if not recent:
            continue
        last_msg = recent[-1]
        last_ts = int(last_msg.get("time") or 0)
        last_is_self = bool(last_msg.get("is_self"))
        last_text = str(last_msg.get("text") or "").strip()
        last_self_time = max((int(m.get("time") or 0) for m in recent if m.get("is_self")), default=0)
        last_other_time = max((int(m.get("time") or 0) for m in recent if not m.get("is_self")), default=0)

        entry = classify_followup_session(
            username=uname,
            display_name=str(c.get("displayName") or uname),
            avatar=str(c.get("avatar") or ""),
            is_group=is_group,
            last_msg_time=last_ts,
            last_msg_is_self=last_is_self,
            last_msg_text=last_text,
            last_self_time=last_self_time,
            last_other_time=last_other_time,
            state=st,
            now_ts=now_ts,
        )
        if entry is None:
            continue
        if entry["bucket"] == "need_reply":
            need_reply.append(entry)
        elif entry["bucket"] == "need_nudge":
            need_nudge.append(entry)

    prio_rank = {"high": 0, "normal": 1, "low": 2}
    need_reply.sort(key=lambda x: (prio_rank.get(x["priority"], 1), -x["lastMsgTime"]))
    need_nudge.sort(key=lambda x: (prio_rank.get(x["priority"], 1), -x["waitSeconds"]))

    promises = list_promises(acc)
    pending_promises = [p for p in promises if p["status"] == "pending_confirm"]
    active_promises = [p for p in promises if p["status"] == "active"]

    return {
        "status": "success",
        "account": acc,
        "summary": {
            "needReplyCount": len(need_reply),
            "needNudgeCount": len(need_nudge),
            "pendingPromiseCount": len(pending_promises),
            "activePromiseCount": len(active_promises),
        },
        "needReply": need_reply,
        "needNudge": need_nudge,
        "promises": promises,
        "states": states_map,
    }


def _list_recent_sessions_for_copilot(
    account_dir,
    account: str,
    base_url: str,
    limit: int = 60,
    request: Request | None = None,
) -> list[dict[str, Any]]:
    if request is not None:
        try:
            from .chat import list_chat_sessions

            res = list_chat_sessions(
                request=request,
                account=account,
                limit=max(20, int(limit)),
                include_hidden=False,
                include_official=False,
                preview="none",
            )
            sessions = res.get("sessions") if isinstance(res, dict) else []
            out: list[dict[str, Any]] = []
            for s in sessions or []:
                if not isinstance(s, dict):
                    continue
                u = str(s.get("username") or s.get("id") or "").strip()
                if not u or u.startswith("gh_") or u in {"weixin", "filehelper", "fmessage", "qmessage", "floatbottle", "newsapp"}:
                    continue
                out.append(
                    {
                        "username": u,
                        "displayName": str(s.get("name") or s.get("displayName") or u),
                        "avatar": str(s.get("avatar") or ""),
                        "isGroup": bool(s.get("isGroup") or u.endswith("@chatroom")),
                    }
                )
                if len(out) >= limit:
                    break
            if out:
                return out
        except Exception:
            pass
    return _fallback_list_recent_sessions(account_dir, base_url, limit=limit)


def _fallback_list_recent_sessions(account_dir, base_url: str, limit: int = 60) -> list[dict[str, Any]]:
    import sqlite3
    from .chat import _avatar_url_unified, _load_contact_rows, _pick_display_name, _query_head_image_usernames

    session_db = account_dir / "session.db"
    if not session_db.is_file():
        return []
    conn = sqlite3.connect(str(session_db), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT username, sort_timestamp, last_timestamp FROM SessionTable ORDER BY COALESCE(sort_timestamp, last_timestamp, 0) DESC LIMIT ?",
            (int(limit) * 2,),
        ).fetchall()
    except Exception:
        return []
    finally:
        conn.close()

    usernames = []
    for r in rows:
        u = str(r["username"] or "").strip()
        if not u or u.startswith("gh_") or u in {"weixin", "filehelper", "fmessage", "qmessage", "floatbottle", "newsapp"}:
            continue
        usernames.append(u)
        if len(usernames) >= limit:
            break

    contact_rows = _load_contact_rows(account_dir / "contact.db", usernames)
    local_avatars = _query_head_image_usernames(account_dir / "head_image.db", usernames)
    out = []
    for u in usernames:
        out.append(
            {
                "username": u,
                "displayName": _pick_display_name(contact_rows.get(u), u),
                "avatar": base_url + _avatar_url_unified(
                    account_dir=account_dir,
                    username=u,
                    local_avatar_usernames=local_avatars,
                ),
                "isGroup": u.endswith("@chatroom"),
            }
        )
    return out


@router.get("/queue", summary="获取三档防漏跟进队列（真漏 / 该催 / 承诺台账）")
async def api_get_followup_queue(
    request: Request,
    account: Optional[str] = None,
    max_sessions: int = Query(60, ge=10, le=150),
):
    acc = _resolve_account_dir(account).name
    base_url = str(request.base_url).rstrip("/")
    return await asyncio.to_thread(_scan_account_followup_queue, acc, base_url, max_sessions, request)


@router.put("/sessions/{username}/state", summary="更新会话跟进状态、重要度或客户阶段")
def api_update_session_state(username: str, req: SessionStateUpdateRequest):
    acc = _resolve_account_dir(req.account).name
    state = upsert_session_state(
        acc,
        username,
        status=req.status,
        snooze_reason=req.snooze_reason,
        priority=req.priority,
        stage=req.stage,
        focus_group=req.focus_group,
        last_handled_msg_time=req.last_handled_msg_time,
    )
    return {"status": "success", "state": state}


@router.get("/promises", summary="获取承诺追踪台账")
def api_list_promises(account: Optional[str] = None, status: Optional[str] = None):
    acc = _resolve_account_dir(account).name
    return {"status": "success", "account": acc, "promises": list_promises(acc, status=status)}


@router.post("/promises", summary="手动新建一条承诺/跟进事项")
def api_create_promise(req: CreatePromiseRequest):
    acc = _resolve_account_dir(req.account).name
    try:
        item = create_promise(
            acc,
            req.username,
            req.content,
            display_name=req.display_name,
            owner=req.owner,
            due_at=req.due_at,
            quote=req.quote,
            anchor_id=req.anchor_id,
            status=req.status,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "success", "promise": item}


@router.patch("/promises/{promise_id}", summary="确认、修改或标记兑现承诺")
def api_update_promise(promise_id: str, req: UpdatePromiseRequest):
    updated = update_promise(promise_id, status=req.status, content=req.content, due_at=req.due_at)
    if updated is None:
        raise HTTPException(404, "承诺记录不存在。")
    return {"status": "success", "promise": updated}


@router.delete("/promises/{promise_id}", summary="删除承诺记录")
def api_delete_promise(promise_id: str):
    if not delete_promise(promise_id):
        raise HTTPException(404, "承诺记录不存在。")
    return {"status": "success", "deleted": True}


@router.post("/promises/extract", summary="从会话最近记录抽取潜在承诺进入待确认区")
async def api_extract_promises(req: ExtractPromisesRequest):
    acc = _resolve_account_dir(req.account).name
    msgs = await asyncio.to_thread(read_recent_messages_list, acc, req.username, 40)
    if not msgs:
        return {"status": "success", "extracted": []}

    lines = []
    for i, m in enumerate(msgs[-30:], start=1):
        txt = str(m.get("text") or "").strip()
        if not txt:
            continue
        t_str = datetime.fromtimestamp(int(m.get("time") or 0)).strftime("%Y-%m-%d %H:%M") if m.get("time") else ""
        who = "我" if m.get("is_self") else "对方"
        lines.append(f"[M{i}] ({t_str}) {who}: {txt[:200]}")

    prompt = (
        "请从以下聊天记录中提取明确或隐含的「双方承诺 / 待兑现约定」（如发报价、发合同、回电话、下周见面、确认某事）。\n"
        "若没有明确约定，返回空数组。严格输出 JSON：\n"
        '{"promises":[{"owner":"me|other","content":"简明承诺内容","quote":"原文简短摘录","dueDate":"YYYY-MM-DD或空"}]}\n\n'
        "<聊天记录>\n" + "\n".join(lines) + "\n</聊天记录>"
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
        raise HTTPException(400, f"抽取承诺失败，请检查 AI 模型配置：{exc}") from exc

    created = []
    for p in parsed.get("promises") or []:
        if not isinstance(p, dict) or not str(p.get("content") or "").strip():
            continue
        due_ts = 0
        due_str = str(p.get("dueDate") or "").strip()
        if due_str:
            try:
                due_ts = int(datetime.strptime(due_str[:10], "%Y-%m-%d").timestamp()) + 18 * 3600
            except Exception:
                due_ts = 0
        item = create_promise(
            acc,
            req.username,
            str(p.get("content")),
            display_name=req.display_name or req.username,
            owner=str(p.get("owner") or "me"),
            due_at=due_ts,
            quote=str(p.get("quote") or ""),
            status="pending_confirm",
        )
        created.append(item)
    return {"status": "success", "extracted": created}


@router.post("/reply-drafts", summary="生成 3 种立场的半自动 AI 回复草稿（带来源依据与占位符检测）")
async def api_generate_reply_drafts(req: ReplyDraftRequest):
    acc = _resolve_account_dir(req.account).name
    uname = str(req.username or "").strip()
    if not uname:
        raise HTTPException(400, "缺少目标会话 username。")

    msgs = await asyncio.to_thread(read_recent_messages_list, acc, uname, 24)
    if not msgs:
        raise HTTPException(400, "当前会话暂无可用文本消息。")

    last_msg_time = int(msgs[-1].get("time") or 0)
    intent_key = f"{req.intent}:{req.knowledge_base_id}:{req.custom_note.strip()[:40]}:{int(req.redact_sensitive)}"

    if not req.force_refresh:
        cached = get_cached_draft(acc, uname, intent_key, last_msg_time)
        if cached and not cached.get("stale"):
            return {"status": "success", "cached": True, **cached}

    # Gather context: recent messages + Persona card (if exists) + optional Knowledge Base top-3
    recent_lines: list[str] = []
    for m in msgs[-20:]:
        txt = str(m.get("text") or "").strip()
        if not txt:
            continue
        if req.redact_sensitive:
            txt = redact_sensitive_text(txt)
        t_str = datetime.fromtimestamp(int(m.get("time") or 0)).strftime("%m-%d %H:%M") if m.get("time") else ""
        who = "我" if m.get("is_self") else "对方"
        recent_lines.append(f"({t_str}) {who}: {txt[:260]}")

    sources_used: list[str] = []
    persona_block = ""
    for subj in list_subjects(acc):
        if subj.get("username") == uname:
            card = subj.get("card") or {}
            notes = subj.get("notes") or ""
            parts = []
            if card.get("summary"):
                parts.append(f"关系概述：{card['summary']}")
            if card.get("preferencesAndTaboos"):
                parts.append("偏好与雷区：" + "；".join(card["preferencesAndTaboos"][:4]))
            if notes:
                parts.append(f"用户备注：{notes[:300]}")
            if parts:
                persona_block = "\n".join(parts)
                sources_used.append(f"人物画像（{subj.get('displayName') or uname}）")
            break

    kb_block = ""
    if req.knowledge_base_id:
        last_other_texts = " ".join(str(m.get("text") or "") for m in msgs[-5:] if not m.get("is_self"))
        query_seed = (req.custom_note + " " + last_other_texts).strip() or "回复"
        kb_hits = search_chunks(req.knowledge_base_id, query_seed, limit=3)
        if kb_hits:
            kb_block = "\n".join(f"- [{h.get('title')}] {str(h.get('content') or '')[:260]}" for h in kb_hits)
            sources_used.append(f"本地知识库命中 {len(kb_hits)} 条资料")

    if not sources_used:
        sources_used.append("仅基于最近聊天记录生成")

    intent_desc = _INTENT_LABELS.get(req.intent, _INTENT_LABELS["auto"])
    prompt = (
        "你是用户的个人微信会话副驾驶。请根据下方最近聊天记录（以及人物画像、知识库资料），先给出简短的 3 行内对话摘要，"
        "再生成 **3 条有明显决策立场差异、可直接复制发送的中文回复草稿**：\n"
        "1. 稳妥版（默认可直接发，礼貌稳重不越界）\n"
        "2. 推进版（积极推动下一步/约时间/促成进展）\n"
        "3. 简短商务版（一两句话，直奔主题高效率）\n\n"
        "【防幻觉硬规则】：凡是聊天记录和资料中未明确给出的具体金额、日期、地址或承诺细节，严禁编造，必须写成 `[待填:价格]`、`[待填:时间]` 等占位符，方便用户在复制前补全。\n"
        f"本次回复意图：{intent_desc}\n"
        f"用户补充要求：{req.custom_note.strip() or '无'}\n"
        + (f"\n<联系人画像>\n{persona_block}\n</联系人画像>\n" if persona_block else "")
        + (f"\n<本地知识库资料>\n{kb_block}\n</本地知识库资料>\n" if kb_block else "")
        + "\n<最近聊天记录>\n"
        + "\n".join(recent_lines)
        + "\n</最近聊天记录>\n\n"
        '请严格输出合法 JSON：{"summary":"2-3句简明摘要","drafts":[{"stance":"稳妥版","tag":"稳妥礼貌","text":"..."},{"stance":"推进版","tag":"积极推进","text":"..."},{"stance":"简短商务版","tag":"极简高效","text":"..."}]}'
    )

    ai_svc = get_ai_service()
    try:
        profile = ai_svc.models.resolve_turn(id=req.profile_id, model_id=req.model_id)
        client = ai_svc.models.client(profile)
        resp = await asyncio.to_thread(client.invoke, prompt)
        raw_text = str(getattr(resp, "content", resp) or "")
    except ProviderFailure as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"生成草稿失败，请先在「设置 → AI 服务」配置可用模型：{exc}") from exc

    parsed = extract_json_object(raw_text)
    raw_drafts = parsed.get("drafts") if isinstance(parsed.get("drafts"), list) else []
    drafts: list[dict[str, Any]] = []
    default_stances = [("稳妥版", "稳妥礼貌"), ("推进版", "积极推进"), ("简短商务版", "极简高效")]
    for idx, d in enumerate(raw_drafts[:3]):
        if not isinstance(d, dict):
            continue
        txt = str(d.get("text") or "").strip()
        if not txt:
            continue
        st_name, st_tag = default_stances[idx] if idx < 3 else ("备选", "备选")
        drafts.append(
            {
                "stance": str(d.get("stance") or st_name),
                "tag": str(d.get("tag") or st_tag),
                "text": txt,
                "placeholders": extract_placeholders(txt),
            }
        )

    if not drafts and raw_text.strip():
        txt = raw_text.strip()[:500]
        drafts.append({"stance": "稳妥版", "tag": "默认回复", "text": txt, "placeholders": extract_placeholders(txt)})

    payload = {
        "summary": str(parsed.get("summary") or "").strip(),
        "sources": sources_used,
        "redacted": bool(req.redact_sensitive),
        "lastMsgTime": last_msg_time,
        "stale": False,
        "model": str(profile.get("model") or ""),
        "drafts": drafts,
    }
    save_cached_draft(acc, uname, intent_key, last_msg_time, payload)
    return {"status": "success", "cached": False, **payload}
