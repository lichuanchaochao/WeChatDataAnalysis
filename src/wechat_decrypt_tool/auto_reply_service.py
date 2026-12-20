from __future__ import annotations

import asyncio
import logging
import random
import time
from pathlib import Path
from typing import Any, Callable

from .ai.recent_messages import read_recent_messages_list
from .ai.service import get_ai_service
from .app_paths import get_output_databases_dir
from .automation_store import (
    add_auto_reply_takeover,
    cancel_pending_events_for_contact,
    cancel_pending_runs_for_contact,
    create_auto_reply_event,
    get_auto_reply_config,
    get_auto_reply_state,
    list_auto_reply_contact_settings,
    list_auto_reply_takeovers,
    list_due_auto_reply_events,
    list_enabled_auto_reply_accounts,
    update_auto_reply_event,
    upsert_auto_reply_state,
)
from .auto_tag_service import auto_tag_contact
from .crm_store import (
    HARD_ISOLATED_POOLS,
    detect_redlines,
    get_crm_contact,
    get_guardrails,
    is_non_customer_account,
    list_memories,
    record_touch_log,
    split_into_human_bubbles,
    strip_forbidden_opening_phrases,
)
from .knowledge_store import search_chunks
from .persona_store import extract_json_object
from .wechat_sender import _decode_live_content, _is_self_sent_row, send_via_gateway

logger = logging.getLogger(__name__)


def _base_type(local_type: Any) -> int:
    try:
        return int(local_type or 0) & 0xFFFF
    except (TypeError, ValueError):
        return 0


def _normalize_live_recent_rows(
    rows: list[dict[str, Any]], self_ids: set[str], limit: int = 16
) -> list[dict[str, Any]]:
    """Normalize raw WCDB live rows into {text, time, is_self} for AI context.

    Raw wr.get_messages() rows use message_content/create_time/sender_username,
    which default_generate_reply does not understand directly.
    """
    out: list[dict[str, Any]] = []
    for r in (rows or [])[-max(1, limit):]:
        txt = _decode_live_content(r.get("message_content"))
        if not txt and r.get("compress_content"):
            txt = _decode_live_content(r.get("compress_content"))
        txt = str(txt or "").strip()
        if not txt:
            continue
        try:
            ctime = int(r.get("create_time") or 0)
        except (TypeError, ValueError):
            ctime = 0
        out.append(
            {
                "text": txt[:500],
                "time": ctime,
                "is_self": bool(_is_self_sent_row(r, self_ids)),
            }
        )
    return out


def has_unfilled_placeholder(text: str) -> bool:
    """Detect unfilled placeholders such as [待填:价格] that must never be auto-sent."""
    t = str(text or "")
    return "[待填" in t or "待填:" in t or "待填：" in t


def _resolve_account_dir(account: str, account_dir: Path | str | None = None) -> Path | None:
    if account_dir is not None:
        p = Path(account_dir)
        return p if p.exists() else p
    p = get_output_databases_dir() / str(account or "").strip()
    return p


def resolve_contact_mode(
    account: str,
    username: str,
    contact: dict[str, Any] | None,
    cfg: dict[str, Any],
    contact_setting: dict[str, Any] | None,
) -> str:
    cs = contact_setting or {}
    if cs.get("enabled") is False:
        return "off"
    override = str(cs.get("mode") or "inherit").strip()
    if override in {"off", "draft", "countdown", "auto"}:
        return override
    tier = str((contact or {}).get("intentTier") or "").strip()
    tmap = cfg.get("tier_mode_map") or {}
    if tier and tier in tmap:
        m = str(tmap.get(tier) or "").strip()
        if m in {"off", "draft", "countdown", "auto"}:
            return m
    default_mode = str(cfg.get("default_mode") or "draft").strip()
    return default_mode if default_mode in {"off", "draft", "countdown", "auto"} else "draft"


def _is_contact_isolated_for_auto_reply(
    contact: dict[str, Any] | None, cfg: dict[str, Any]
) -> bool:
    """Enforce hard isolation (acquaintance/dnd/invalid) and optional CRM-only scope."""
    if contact:
        pool = str(contact.get("pool") or "").strip()
        tier = str(contact.get("intentTier") or "").strip()
        if pool in HARD_ISOLATED_POOLS or tier == "invalid":
            return True
        return False
    return bool(cfg.get("crm_contacts_only", True))


def default_generate_reply(
    *,
    account: str,
    username: str,
    display_name: str = "",
    incoming_texts: list[str] | None = None,
    recent_messages: list[dict[str, Any]] | None = None,
    knowledge_base_id: str = "",
    profile_id: str = "",
    model_id: str = "",
    root: Path | None = None,
) -> dict[str, Any]:
    """Generate a single natural 1v1 reply using copilot_reply task model."""
    acc = str(account or "").strip()
    uname = str(username or "").strip()
    dname = str(display_name or uname).strip()
    msgs = recent_messages if recent_messages is not None else read_recent_messages_list(acc, uname, 16)
    msgs = list(msgs or [])
    # read_recent_messages_list returns chronological (oldest -> newest) normally
    lines: list[str] = []
    for m in msgs[-16:]:
        txt = str(m.get("text") or "").strip()
        if not txt:
            continue
        t_str = (
            str(m.get("time") or "")
            if not isinstance(m.get("time"), (int, float))
            else time.strftime("%m-%d %H:%M", time.localtime(int(m.get("time") or 0)))
        )
        who = "我" if m.get("is_self") else "对方"
        lines.append(f"({t_str}) {who}: {txt[:220]}")

    guardrails = get_guardrails(acc, root=root)
    crm = get_crm_contact(acc, uname, root=root)
    confirmed_mems = list_memories(acc, username=uname, status="confirmed", root=root)
    context_parts: list[str] = []
    if crm:
        context_parts.append(
            f"客户分层：{crm.get('intentTier') or '未分层'} / 阶段：{crm.get('journeyStage') or ''} / 池：{crm.get('pool') or ''}"
        )
        if crm.get("tags"):
            context_parts.append("标签：" + "、".join(crm["tags"][:10]))
    if confirmed_mems:
        context_parts.append(
            "已确认记忆：" + "；".join(f"[{m.get('category')}]{m.get('content')}" for m in confirmed_mems[:8])
        )

    incoming_block = "\n".join(f"- {t}" for t in (incoming_texts or [])[-8:] if str(t).strip())
    kb_id = str(knowledge_base_id or "").strip()
    if not kb_id:
        try:
            kb_id = str(get_auto_reply_config(acc, root=root).get("knowledge_base_id") or "").strip()
        except Exception:
            kb_id = ""
    kb_block = ""
    if kb_id:
        query_seed = " ".join(str(t).strip() for t in (incoming_texts or [])[-4:] if str(t).strip())
        if not query_seed:
            query_seed = " ".join(
                str(m.get("text") or "").strip() for m in msgs[-5:] if not m.get("is_self")
            ).strip()
        if query_seed:
            try:
                kb_hits = search_chunks(kb_id, query_seed, limit=3)
                if kb_hits:
                    kb_block = "\n".join(
                        f"- [{h.get('title')}] {str(h.get('content') or '')[:260]}"
                        for h in kb_hits
                    )
            except Exception:
                kb_block = ""

    prompt = (
        f"你是用户的微信私域销冠真人副驾驶。现在客户「{dname}」刚发来消息，请为『我』生成一条可直接回复对方的自然中文微信回复。\n"
        "【写作硬要求】：\n"
        "1. 像真人微信聊天，口语自然，不要客服腔，不要「亲」「您好很高兴为您服务」；最多拆成 2 条短气泡。\n"
        "2. 严禁编造聊天记录和资料中未明确给出的具体金额、日期、地址、优惠或承诺；不确定必须写 `[待填:价格]` 等占位符。\n"
        "3. 严禁以「在吗/忙吗/考虑得怎么样/最近有优惠」开头。\n"
        "4. 若客户情绪激动/投诉、明确砍价逼近底价、问退款/合同/付款、要求见面电话、或者你不确定如何回答，请将 need_human 设为 true 并返回空 reply。\n"
        f"【企业红线】：价格底线：{guardrails.get('priceFloorRule') or '严禁擅自编造优惠'}；严禁承诺：{guardrails.get('forbiddenPromises') or '不确定就说我确认一下再回您'}\n"
        + (("【知识库参考】\n" + kb_block + "\n") if kb_block else "")
        + (("【客户档案】\n" + "\n".join(context_parts) + "\n") if context_parts else "")
        + "\n<最近聊天记录>\n"
        + "\n".join(lines[-14:])
        + "\n</最近聊天记录>\n"
        + (f"\n<客户刚发来的消息>\n{incoming_block}\n</客户刚发来的消息>\n" if incoming_block else "")
        + '\n请严格输出合法 JSON：{"reply":"合并后的回复文本","bubbles":["短句1","短句2"],"need_human":false,"reason":""}'
    )

    ai_svc = get_ai_service()
    profile = ai_svc.models.resolve_for_task("copilot_reply", id=profile_id, model_id=model_id)
    client = ai_svc.models.client(profile)
    resp = client.invoke(prompt)
    raw_text = str(getattr(resp, "content", resp) or "")
    parsed = extract_json_object(raw_text)
    if not isinstance(parsed, dict) or not parsed:
        parsed = {"reply": raw_text.strip(), "bubbles": [], "need_human": False, "reason": ""}

    need_human = bool(parsed.get("need_human") or parsed.get("needHuman") or False)
    reply_text = str(parsed.get("reply") or parsed.get("text") or "").strip()
    raw_bubbles = parsed.get("bubbles")
    bubbles = (
        [str(b).strip() for b in raw_bubbles if str(b).strip()][:4]
        if isinstance(raw_bubbles, list)
        else []
    )
    if not bubbles and reply_text:
        bubbles = split_into_human_bubbles(reply_text)[:3]
    cleaned_bubbles, intercepted = strip_forbidden_opening_phrases(bubbles)
    if not cleaned_bubbles and reply_text:
        cleaned_bubbles, intercepted2 = strip_forbidden_opening_phrases([reply_text])
        intercepted = list(dict.fromkeys([*(intercepted or []), *(intercepted2 or [])]))
    cleaned_bubbles = [b for b in cleaned_bubbles if b.strip()][:4]
    final_text = "\n".join(cleaned_bubbles).strip() or ("" if need_human else reply_text)
    if need_human:
        final_text = ""
        cleaned_bubbles = []
    return {
        "text": final_text,
        "bubbles": cleaned_bubbles,
        "need_human": need_human,
        "reason": str(parsed.get("reason") or "").strip()[:240],
        "intercepted": intercepted,
    }


def _mark_takeover(acc: str, uname: str, *, reason: str, root: Any) -> None:
    add_auto_reply_takeover(acc, uname, reason=reason, source="auto_reply", root=root)
    try:
        cancel_pending_runs_for_contact(
            acc, uname, reason="exit:human_takeover", root=root
        )
    except Exception:
        pass


def _clear_pending_fields() -> dict[str, Any]:
    return {
        "pendingTexts": [],
        "pendingFirstAt": 0.0,
        "pendingUpdatedAt": 0.0,
        "pendingMsgKey": "",
        "pendingLocalId": 0,
    }


def process_account_once(
    account: str,
    *,
    account_dir: Path | str | None = None,
    now_ts: float | None = None,
    cfg: dict[str, Any] | None = None,
    root: Path | None = None,
    ai_reply_fn: Callable[..., dict[str, Any]] | None = None,
    send_fn: Callable[..., dict[str, Any]] | None = None,
    tag_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """One polling cycle for an account:
    - detect new incoming messages since cursor (baseline on first scan, never reply history)
    - coalesce consecutive customer messages for quiet_seconds (default 8s)
    - redline / non-text -> human takeover
    - generate AI reply -> draft (pending_approval) / countdown (scheduled) / auto (delayed)
    - process due countdown / auto sends via unified gateway
    - async AI auto-tagging after conversation quiet (when enabled)
    """
    acc = str(account or "").strip()
    if not acc:
        return {"account": acc, "processed": 0, "reason": "missing_account"}
    cfg = cfg if cfg is not None else get_auto_reply_config(acc, root=root)
    if not cfg.get("enabled"):
        return {"account": acc, "enabled": False, "processed": 0, "eventsCreated": 0, "dueProcessed": 0, "tagged": []}

    now = float(now_ts if now_ts is not None else time.time())
    acc_dir = _resolve_account_dir(acc, account_dir)
    if not acc_dir or not acc_dir.exists():
        return {"account": acc, "enabled": True, "processed": 0, "error": "account_dir_not_found", "eventsCreated": 0, "dueProcessed": 0, "tagged": []}

    try:
        from . import wcdb_realtime as wr

        conn = wr.WCDB_REALTIME.ensure_connected(acc_dir)
        sessions = wr.get_sessions(conn.handle) or []
    except Exception as exc:
        return {"account": acc, "enabled": True, "processed": 0, "error": f"wcdb_error:{exc}", "eventsCreated": 0, "dueProcessed": 0, "tagged": []}

    self_ids = {
        x.strip()
        for x in (
            str(getattr(conn, "native_wxid", "") or ""),
            str(getattr(conn, "account", "") or ""),
            acc,
        )
        if x and x.strip()
    }
    ai_reply_fn = ai_reply_fn or default_generate_reply
    send_fn = send_fn or send_via_gateway
    if tag_fn is None:
        def tag_fn(*, account: str, username: str, display_name: str = "", **_: Any) -> dict[str, Any]:
            return auto_tag_contact(account, username, display_name=display_name, root=root)

    contact_settings = list_auto_reply_contact_settings(acc, root=root)
    takeover_users = {t["username"] for t in list_auto_reply_takeovers(acc, root=root)}
    include_groups = bool(cfg.get("include_groups", False))
    quiet_seconds = max(0.0, float(cfg.get("quiet_seconds") or 0.0))

    events_created = 0
    replied_count = 0
    tagged: list[str] = []
    processed_sessions = 0

    for s in sessions:
        uname = str(s.get("username") or "").strip()
        if not uname:
            continue
        if uname.endswith("@chatroom") and not include_groups:
            continue
        if is_non_customer_account(uname):
            continue
        processed_sessions += 1
        cs = contact_settings.get(uname) or {}
        state = get_auto_reply_state(acc, uname, root=root)
        try:
            sess_last_lid = int(s.get("last_msg_locald_id") or 0)
        except (TypeError, ValueError):
            sess_last_lid = 0
        sess_last_ts = 0
        try:
            sess_last_ts = int(s.get("last_timestamp") or 0)
        except (TypeError, ValueError):
            sess_last_ts = 0

        if state is None:
            # First scan for this conversation: establish baseline only, never reply to old history
            try:
                rows = wr.get_messages(conn.handle, uname, limit=8, offset=0) or []
            except Exception:
                rows = []
            max_lid = max([int(r.get("local_id") or 0) for r in rows] + [sess_last_lid, 0])
            upsert_auto_reply_state(
                acc,
                uname,
                lastLocalId=max_lid,
                lastTagLocalId=max_lid,
                lastIncomingAt=0.0,
                root=root,
                **_clear_pending_fields(),
            )
            continue

        need_fetch = bool(state.get("pendingTexts")) or (sess_last_lid > state["lastLocalId"]) or (sess_last_lid <= 0)
        # Additional trigger: session has unread count and last timestamp newer than last incoming
        if not need_fetch and sess_last_ts and sess_last_ts > int(state.get("lastIncomingAt") or 0) and int(s.get("unread_count") or 0) > 0:
            need_fetch = True

        rows_sorted: list[dict[str, Any]] = []
        if need_fetch:
            try:
                raw_rows = wr.get_messages(conn.handle, uname, limit=10, offset=0) or []
            except Exception:
                raw_rows = []
            rows_sorted = sorted(raw_rows, key=lambda r: int(r.get("local_id") or 0))
            new_rows = [r for r in rows_sorted if int(r.get("local_id") or 0) > state["lastLocalId"]]
            contact = get_crm_contact(acc, uname, root=root)
            is_isolated = _is_contact_isolated_for_auto_reply(contact, cfg)
            is_disabled = (cs.get("mode") == "off") or (cs.get("enabled") is False) or is_isolated
            display_name = str((contact or {}).get("displayName") or s.get("last_sender_display_name") or uname)

            if new_rows:
                self_rows = [r for r in new_rows if _is_self_sent_row(r, self_ids)]
                incoming_rows = [r for r in new_rows if not _is_self_sent_row(r, self_ids)]
                new_max = max(int(r.get("local_id") or 0) for r in new_rows)
                if self_rows:
                    # User manually replied (or another sender already replied): clear pending & cancel queued countdown
                    if state.get("pendingTexts") or state.get("pendingUpdatedAt"):
                        cancel_pending_events_for_contact(acc, uname, reason="already_replied", root=root)
                    upsert_auto_reply_state(
                        acc, uname, lastLocalId=new_max, root=root, **_clear_pending_fields()
                    )
                elif incoming_rows:
                    incoming_lid_max = max(int(r.get("local_id") or 0) for r in incoming_rows)
                    if is_disabled:
                        upsert_auto_reply_state(
                            acc, uname, lastLocalId=new_max, lastIncomingAt=now, root=root, **_clear_pending_fields()
                        )
                    else:
                        non_text_types = [
                            _base_type(r.get("local_type"))
                            for r in incoming_rows
                            if _base_type(r.get("local_type")) != 1
                        ]
                        texts: list[str] = []
                        for r in incoming_rows:
                            if _base_type(r.get("local_type")) != 1:
                                continue
                            txt = _decode_live_content(r.get("message_content"))
                            if not txt and r.get("compress_content"):
                                txt = _decode_live_content(r.get("compress_content"))
                            txt = str(txt or "").strip()
                            if txt:
                                texts.append(txt[:500])
                        if non_text_types:
                            mode = resolve_contact_mode(acc, uname, contact, cfg, cs)
                            _mark_takeover(
                                acc,
                                uname,
                                reason=f"unsupported_media:{non_text_types[0]}",
                                root=root,
                            )
                            takeover_users.add(uname)
                            create_auto_reply_event(
                                account=acc,
                                username=uname,
                                display_name=display_name,
                                message_key=f"{uname}|{incoming_lid_max}",
                                incoming_text="\n".join(texts)[:500],
                                mode=mode,
                                status="human_takeover",
                                reason="收到图片/文件/语音等非文本消息，已转人工接管",
                                created_at=now,
                                root=root,
                            )
                            events_created += 1
                            upsert_auto_reply_state(
                                acc, uname, lastLocalId=new_max, lastIncomingAt=now, root=root, **_clear_pending_fields()
                            )
                        elif not texts:
                            upsert_auto_reply_state(
                                acc, uname, lastLocalId=new_max, lastIncomingAt=now, root=root, **_clear_pending_fields()
                            )
                        elif uname in takeover_users:
                            upsert_auto_reply_state(
                                acc, uname, lastLocalId=new_max, lastIncomingAt=now, root=root, **_clear_pending_fields()
                            )
                        else:
                            mode = resolve_contact_mode(acc, uname, contact, cfg, cs)
                            redlines = detect_redlines(
                                [{"is_self": False, "text": t} for t in texts], get_guardrails(acc, root=root)
                            )
                            if mode == "off":
                                upsert_auto_reply_state(
                                    acc, uname, lastLocalId=new_max, lastIncomingAt=now, root=root, **_clear_pending_fields()
                                )
                            elif redlines:
                                _mark_takeover(
                                    acc,
                                    uname,
                                    reason="redline:" + ",".join(str(x.get("id") or "") for x in redlines),
                                    root=root,
                                )
                                takeover_users.add(uname)
                                create_auto_reply_event(
                                    account=acc,
                                    username=uname,
                                    display_name=display_name,
                                    message_key=f"{uname}|{incoming_lid_max}",
                                    incoming_text="\n".join(texts)[:1000],
                                    mode=mode,
                                    status="blocked_redline",
                                    redline=redlines,
                                    reason="命中人工接管红线，已停止自动回复",
                                    created_at=now,
                                    root=root,
                                )
                                events_created += 1
                                upsert_auto_reply_state(
                                    acc, uname, lastLocalId=new_max, lastIncomingAt=now, root=root, **_clear_pending_fields()
                                )
                            else:
                                prev_pending = list(state.get("pendingTexts") or [])
                                pending_texts = (prev_pending + texts)[-20:]
                                pending_first_at = float(state.get("pendingFirstAt") or now)
                                # Always advance the coalesced burst marker to the latest incoming
                                # message; otherwise due-time recheck latest_lid > burst_lid would
                                # falsely cancel any burst with 2+ consecutive messages.
                                pending_msg_key = f"{uname}|{incoming_lid_max}"
                                pending_local_id = int(incoming_lid_max)
                                upsert_auto_reply_state(
                                    acc,
                                    uname,
                                    lastLocalId=new_max,
                                    pendingTexts=pending_texts,
                                    pendingFirstAt=pending_first_at,
                                    pendingUpdatedAt=now,
                                    pendingMsgKey=pending_msg_key,
                                    pendingLocalId=pending_local_id,
                                    lastIncomingAt=now,
                                    root=root,
                                )
            state = get_auto_reply_state(acc, uname, root=root) or state

        # ---- Quiet window expired -> generate AI reply for coalesced burst ----
        if (
            not ((cs.get("mode") == "off") or (cs.get("enabled") is False))
            and state
            and state.get("pendingTexts")
            and (now - float(state.get("pendingUpdatedAt") or 0.0)) >= quiet_seconds
        ):
            contact = get_crm_contact(acc, uname, root=root)
            display_name = str((contact or {}).get("displayName") or s.get("last_sender_display_name") or uname)
            mode = resolve_contact_mode(acc, uname, contact, cfg, cs)
            pending_texts = list(state.get("pendingTexts") or [])
            burst_key = str(state.get("pendingMsgKey") or f"{uname}|{state['lastLocalId']}")
            if mode == "off" or uname in takeover_users or _is_contact_isolated_for_auto_reply(contact, cfg):
                upsert_auto_reply_state(acc, uname, root=root, **_clear_pending_fields())
                state = get_auto_reply_state(acc, uname, root=root) or state
            else:
                ai_error = ""
                ai_res: dict[str, Any] = {}
                recent_ctx = _normalize_live_recent_rows(rows_sorted, self_ids)
                try:
                    ai_res = ai_reply_fn(
                        account=acc,
                        username=uname,
                        display_name=display_name,
                        incoming_texts=pending_texts,
                        recent_messages=recent_ctx if recent_ctx else None,
                        root=root,
                    ) or {}
                except Exception as exc:
                    ai_error = f"ai_error:{exc}"
                if ai_error:
                    create_auto_reply_event(
                        account=acc,
                        username=uname,
                        display_name=display_name,
                        message_key=burst_key,
                        incoming_text="\n".join(pending_texts)[:1000],
                        mode=mode,
                        status="failed",
                        reason=ai_error[:300],
                        created_at=now,
                        root=root,
                    )
                    events_created += 1
                    upsert_auto_reply_state(acc, uname, root=root, **_clear_pending_fields())
                    state = get_auto_reply_state(acc, uname, root=root) or state
                else:
                    need_human = bool(ai_res.get("need_human"))
                    raw_text = str(ai_res.get("text") or ai_res.get("reply") or "").strip()
                    raw_bubbles = [str(b).strip() for b in (ai_res.get("bubbles") or []) if str(b).strip()]
                    if not raw_bubbles and raw_text:
                        raw_bubbles = split_into_human_bubbles(raw_text)[:3]
                    cleaned_bubbles, _ = strip_forbidden_opening_phrases(raw_bubbles)
                    cleaned_bubbles = [b for b in cleaned_bubbles if b.strip()][:4]
                    final_text = "\n".join(cleaned_bubbles).strip() or ("" if need_human else raw_text)
                    if need_human:
                        reason = str(ai_res.get("reason") or "AI 判断需要人工接管")
                        add_auto_reply_takeover(acc, uname, reason=reason, source="auto_reply", root=root)
                        try:
                            cancel_pending_runs_for_contact(
                                acc, uname, reason="exit:human_takeover", root=root
                            )
                        except Exception:
                            pass
                        takeover_users.add(uname)
                        create_auto_reply_event(
                            account=acc,
                            username=uname,
                            display_name=display_name,
                            message_key=burst_key,
                            incoming_text="\n".join(pending_texts)[:1000],
                            mode=mode,
                            status="human_takeover",
                            reason=reason,
                            created_at=now,
                            root=root,
                        )
                        events_created += 1
                        upsert_auto_reply_state(acc, uname, root=root, **_clear_pending_fields())
                        state = get_auto_reply_state(acc, uname, root=root) or state
                    elif not final_text:
                        create_auto_reply_event(
                            account=acc,
                            username=uname,
                            display_name=display_name,
                            message_key=burst_key,
                            incoming_text="\n".join(pending_texts)[:1000],
                            mode=mode,
                            status="failed",
                            reason="empty_ai_reply",
                            created_at=now,
                            root=root,
                        )
                        events_created += 1
                        upsert_auto_reply_state(acc, uname, root=root, **_clear_pending_fields())
                        state = get_auto_reply_state(acc, uname, root=root) or state
                    else:
                        placeholder_blocked = has_unfilled_placeholder(final_text)
                        event_reason = ""
                        if placeholder_blocked:
                            # Hard safety gate: never countdown/auto-send unfilled placeholders
                            # such as [待填:价格]; downgrade to draft for manual completion.
                            status = "pending_approval"
                            scheduled_at = 0.0
                            event_reason = "回复含未填占位符，已降级为草稿待人工补填"
                        elif mode == "draft":
                            status = "pending_approval"
                            scheduled_at = 0.0
                        elif mode == "countdown":
                            status = "countdown"
                            scheduled_at = now + float(cfg.get("countdown_seconds") or 20.0)
                        else:
                            status = "auto_queued"
                            if cfg.get("human_delay_enabled", True):
                                lo = float(cfg.get("delay_min_seconds") or 5.0)
                                hi = max(lo, float(cfg.get("delay_max_seconds") or 20.0))
                                delay = random.uniform(lo, hi)
                            else:
                                delay = 0.0
                            scheduled_at = now + delay
                        create_auto_reply_event(
                            account=acc,
                            username=uname,
                            display_name=display_name,
                            message_key=burst_key,
                            incoming_text="\n".join(pending_texts)[:1000],
                            draft_text=final_text,
                            bubbles=cleaned_bubbles,
                            mode=mode,
                            status=status,
                            reason=event_reason,
                            scheduled_at=scheduled_at,
                            created_at=now,
                            root=root,
                        )
                        events_created += 1
                        upsert_auto_reply_state(acc, uname, root=root, **_clear_pending_fields())
                        state = get_auto_reply_state(acc, uname, root=root) or state

        # ---- Async AI auto-tagging after conversation quiet ----
        if cfg.get("auto_tag_enabled") and state:
            tag_quiet = max(1.0, float(cfg.get("auto_tag_quiet_seconds") or 60.0))
            last_incoming = float(state.get("lastIncomingAt") or 0.0)
            last_tag_at = float(state.get("lastTagAt") or 0.0)
            if (
                last_incoming > 0
                and state["lastLocalId"] > state["lastTagLocalId"]
                and (now - last_incoming) >= tag_quiet
                and (now - last_tag_at) >= max(15.0, tag_quiet)
            ):
                contact = get_crm_contact(acc, uname, root=root)
                display_name = str((contact or {}).get("displayName") or s.get("last_sender_display_name") or uname)
                try:
                    tag_fn(account=acc, username=uname, display_name=display_name)
                    upsert_auto_reply_state(
                        acc,
                        uname,
                        lastTagLocalId=state["lastLocalId"],
                        lastTagAt=now,
                        root=root,
                    )
                    tagged.append(uname)
                except Exception as exc:
                    logger.warning("[auto_reply] auto-tag failed for %s: %s", uname, exc)
                    upsert_auto_reply_state(acc, uname, lastTagAt=now, root=root)

    # ---- Process due countdown / auto_queued events ----
    due_events = list_due_auto_reply_events(now, account=acc, root=root)
    due_processed = 0
    sent_count = 0
    for ev in due_events:
        ev_id = str(ev["id"])
        uname = str(ev["username"])
        due_processed += 1
        cs = contact_settings.get(uname) or {}
        if cs.get("mode") == "off" or cs.get("enabled") is False:
            update_auto_reply_event(ev_id, status="cancelled", reason="contact_off", root=root)
            continue
        if uname in takeover_users:
            update_auto_reply_event(ev_id, status="cancelled", reason="human_takeover", root=root)
            continue

        # Before sending, re-check latest live message: if self replied or new incoming arrived -> cancel
        try:
            latest_rows = wr.get_messages(conn.handle, uname, limit=4, offset=0) or []
            latest_rows = sorted(latest_rows, key=lambda r: int(r.get("local_id") or 0))
            if latest_rows:
                latest_row = latest_rows[-1]
                latest_lid = int(latest_row.get("local_id") or 0)
                burst_lid = 0
                try:
                    burst_lid = int(str(ev.get("messageKey") or "").rsplit("|", 1)[-1])
                except (TypeError, ValueError):
                    burst_lid = 0
                if burst_lid and latest_lid > burst_lid:
                    if _is_self_sent_row(latest_row, self_ids):
                        update_auto_reply_event(ev_id, status="cancelled", reason="already_replied", root=root)
                        continue
                    update_auto_reply_event(ev_id, status="cancelled", reason="new_incoming_message", root=root)
                    continue
        except Exception:
            pass

        update_auto_reply_event(ev_id, status="sending", root=root)
        try:
            send_res = send_fn(
                account=acc,
                account_dir=acc_dir,
                target_username=uname,
                search_key=ev.get("displayName") or uname,
                expect_title=ev.get("displayName") or uname,
                text=ev.get("draftText") or "",
                operation_id=ev.get("operationId") or f"ar-{ev_id}",
                manual=True,
                bypass_quiet=True,
                wait_idle=True,
                root=root,
            )
        except Exception as exc:
            send_res = {"ok": False, "status": "failed", "code": f"send_exception:{exc}", "message": str(exc)}
        item_state = str((send_res.get("item") or {}).get("state") or "")
        st = str(send_res.get("status") or "")
        if send_res.get("ok") and (item_state in {"accepted", "clipboard_ready"} or st in {"success", "replayed"}):
            update_auto_reply_event(ev_id, status="sent", sentAt=time.time(), reason="", root=root)
            sent_count += 1
            replied_count += 1
            try:
                record_touch_log(
                    acc,
                    uname,
                    display_name=ev.get("displayName") or uname,
                    channel="1v1",
                    action_type="auto_reply",
                    content_snapshot=str(ev.get("draftText") or "")[:240],
                    outcome="sent",
                    root=root,
                )
            except Exception:
                pass
        elif item_state == "outcome_unknown" or st == "outcome_unknown":
            update_auto_reply_event(
                ev_id,
                status="outcome_unknown",
                reason=str(send_res.get("message") or send_res.get("code") or "outcome_unknown"),
                root=root,
            )
        else:
            update_auto_reply_event(
                ev_id,
                status="failed",
                reason=str(send_res.get("message") or send_res.get("code") or st or "send_failed"),
                root=root,
            )

    return {
        "account": acc,
        "enabled": True,
        "processed": processed_sessions,
        "eventsCreated": events_created,
        "dueProcessed": due_processed,
        "sent": sent_count,
        "replied": replied_count,
        "tagged": tagged,
    }


class AutoReplyService:
    """Background periodic scanner for all accounts with auto-reply enabled (disabled by default)."""

    def __init__(self, interval_seconds: float = 2.5) -> None:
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
        self._task = loop.create_task(self._run(), name="wda-auto-reply-service")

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

    async def _run(self) -> None:
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            try:
                accounts = await asyncio.to_thread(list_enabled_auto_reply_accounts)
                for acc in accounts:
                    if self._stop_event.is_set():
                        break
                    try:
                        await asyncio.to_thread(process_account_once, acc)
                    except Exception:
                        logger.exception("[auto_reply] account loop error for %s", acc)
            except Exception:
                logger.exception("[auto_reply] service loop error")
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.interval_seconds)
            except asyncio.TimeoutError:
                pass


AUTO_REPLY_SERVICE = AutoReplyService()
