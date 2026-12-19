from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from wechat_decrypt_tool.api import app
from wechat_decrypt_tool.auto_reply_service import process_account_once, resolve_contact_mode
from wechat_decrypt_tool.auto_tag_service import auto_tag_contact
from wechat_decrypt_tool.automation_store import (
    cancel_pending_events_for_account,
    clear_auto_reply_takeover,
    get_auto_reply_config,
    get_auto_reply_state,
    list_auto_reply_contact_settings,
    list_auto_reply_events,
    list_auto_reply_takeovers,
    save_auto_reply_config,
    set_auto_reply_contact_setting,
)
from wechat_decrypt_tool.crm_store import get_crm_contact, upsert_crm_contact
from wechat_decrypt_tool.tag_store import (
    apply_ai_tag_update,
    apply_manual_tag_update,
    get_tag_locks,
    list_tag_audit,
    set_tag_lock,
)


def test_phase2_routes_registered() -> None:
    paths = {getattr(r, "path", "") for r in app.routes}
    for expected in (
        "/api/automation/auto-reply/settings",
        "/api/automation/auto-reply/events",
        "/api/automation/auto-reply/events/{event_id}/approve",
        "/api/automation/auto-reply/events/{event_id}/reject",
        "/api/automation/auto-reply/events/{event_id}/cancel",
        "/api/automation/auto-reply/contacts/{username}",
        "/api/automation/auto-reply/takeovers",
        "/api/automation/auto-reply/takeovers/{username}/clear",
        "/api/automation/auto-reply/process-now",
        "/api/crm/contacts/{username}/ai-auto-tag",
        "/api/crm/contacts/{username}/manual-tags",
        "/api/crm/contacts/{username}/tag-locks",
        "/api/crm/tag-audit",
    ):
        assert expected in paths


def test_dual_layer_tags_locks_and_audit(tmp_path: Path) -> None:
    # 1. Manual tags preserved separately from AI tags
    contact = upsert_crm_contact(
        "wxid_me", "wxid_cust", display_name="张姐", pool="nurture", journey_stage="new_icebreak",
        tags=["老客转介绍"], root=tmp_path,
    )
    assert contact["manualTags"] == ["老客转介绍"]
    assert contact["aiTags"] == []
    assert contact["tags"] == ["老客转介绍"]
    assert contact["intentTier"] == ""

    # 2. AI update applied to unlocked fields + add/remove AI tags, writes audit
    res = apply_ai_tag_update(
        "wxid_me",
        "wxid_cust",
        {
            "intent_tier": "A_high",
            "journey_stage": "diagnose",
            "pool": "nurture",
            "add_tags": ["价格敏感", "急交房"],
            "remove_tags": ["不存在"],
            "reason": "客户明确问报价和时间",
            "evidence_quote": "下个月交房，想看报价",
            "confidence": "high",
        },
        reason="客户明确问报价和时间",
        evidence_quote="下个月交房，想看报价",
        confidence="high",
        root=tmp_path,
    )
    assert res["applied"] is True
    c = res["contact"]
    assert c["intentTier"] == "A_high"
    assert c["journeyStage"] == "diagnose"
    assert c["manualTags"] == ["老客转介绍"]
    assert c["aiTags"] == ["价格敏感", "急交房"]
    assert c["tags"] == ["老客转介绍", "价格敏感", "急交房"]
    audits = list_tag_audit("wxid_me", username="wxid_cust", root=tmp_path)["items"]
    assert any(a["field"] == "intent_tier" and a["source"] == "ai" and a["applied"] for a in audits)
    assert any(a["field"] == "ai_tags" and a["evidenceQuote"] == "下个月交房，想看报价" for a in audits)

    # 3. Manual lock on intent_tier blocks AI override but allows audit/skipped record
    locks = set_tag_lock("wxid_me", "wxid_cust", "intent_tier", True, root=tmp_path)
    assert locks["fields"].get("intent_tier") is True
    res2 = apply_ai_tag_update(
        "wxid_me",
        "wxid_cust",
        {"intent_tier": "C_observing", "remove_tags": ["价格敏感"], "add_tags": ["新标签"], "reason": "客户说再看看"},
        reason="客户说再看看",
        root=tmp_path,
    )
    assert res2["contact"]["intentTier"] == "A_high"  # locked: AI suggestion not applied
    assert any(s["field"] == "intent_tier" and s["reason"] == "manual_locked" for s in res2["skipped"])
    assert res2["contact"]["aiTags"] == ["急交房", "新标签"]
    # Locked field audit exists with applied=False
    audits2 = list_tag_audit("wxid_me", username="wxid_cust", root=tmp_path)["items"]
    assert any(a["field"] == "intent_tier" and not a["applied"] and "再看看" in a["reason"] for a in audits2)

    # 4. Individual tag lock prevents AI removing that tag
    set_tag_lock("wxid_me", "wxid_cust", "tag:新标签", True, root=tmp_path)
    res3 = apply_ai_tag_update(
        "wxid_me", "wxid_cust", {"remove_tags": ["新标签"], "add_tags": []}, root=tmp_path
    )
    assert "新标签" in res3["contact"]["aiTags"]
    assert any(s.get("tag") == "新标签" and s.get("reason") == "tag_locked" for s in res3["skipped"])

    # 5. Field-level tags lock blocks all AI tag changes
    set_tag_lock("wxid_me", "wxid_cust", "tags", True, root=tmp_path)
    before_ai = list(res3["contact"]["aiTags"])
    res4 = apply_ai_tag_update("wxid_me", "wxid_cust", {"add_tags": ["不该加"], "remove_tags": ["急交房"]}, root=tmp_path)
    assert res4["contact"]["aiTags"] == before_ai
    assert any(s["field"] == "ai_tags" and s["reason"] == "manual_locked" for s in res4["skipped"])

    # 6. Manual update with lock_changed=True writes manual audit and locks field
    mres = apply_manual_tag_update(
        "wxid_me", "wxid_cust", intent_tier="won", manual_tags=["VIP"], note="已成交人工改", lock_changed=True, root=tmp_path
    )
    assert mres["contact"]["intentTier"] == "won"
    assert mres["contact"]["manualTags"] == ["VIP"]
    assert mres["tagLocks"]["fields"].get("intent_tier") is True
    audits_final = list_tag_audit("wxid_me", username="wxid_cust", root=tmp_path)["items"]
    assert any(a["source"] == "manual" and a["field"] == "intent_tier" and a["after"] == "won" for a in audits_final)


def test_auto_tag_contact_with_fake_ai_respects_locks(tmp_path: Path) -> None:
    upsert_crm_contact("wxid_me", "wxid_tag", display_name="李总", root=tmp_path)
    set_tag_lock("wxid_me", "wxid_tag", "journey_stage", True, root=tmp_path)
    fake_reply = json.dumps(
        {
            "intent_tier": "B_following",
            "journey_stage": "quoted",
            "pool": "nurture",
            "add_tags": ["关注环保", "急交房"],
            "remove_tags": [],
            "reason": "询问环保材料与交房时间",
            "evidence_quote": "环保材料有没有",
            "confidence": "high",
            "need_human": False,
        },
        ensure_ascii=False,
    )
    res = auto_tag_contact(
        "wxid_me",
        "wxid_tag",
        display_name="李总",
        messages=[
            {"is_self": False, "text": "环保材料有没有", "time": int(time.time())},
            {"is_self": True, "text": "有的，发您资料", "time": int(time.time())},
        ],
        ai_call_fn=lambda prompt: fake_reply,
        root=tmp_path,
    )
    assert res["contact"]["intentTier"] == "B_following"
    assert res["contact"]["journeyStage"] == "new_icebreak"  # locked, not overwritten
    assert res["contact"]["aiTags"] == ["关注环保", "急交房"]
    assert any(s["field"] == "journey_stage" and s["reason"] == "manual_locked" for s in res["skipped"])
    assert res["reason"] == "询问环保材料与交房时间"


def test_auto_reply_coalesce_draft_redline_countdown_media_and_tag(tmp_path: Path, monkeypatch) -> None:
    from wechat_decrypt_tool import wcdb_realtime as wr
    from wechat_decrypt_tool import auto_reply_service as ars

    acc = "wxid_me"
    uname = "wxid_cust"
    acc_dir = tmp_path / "acc"
    acc_dir.mkdir()

    sessions_state = {"last_lid": 5, "last_ts": 900, "unread": 0}
    messages: list[dict] = [
        {
            "local_id": 5,
            "create_time": 900,
            "local_type": 1,
            "message_content": "历史旧消息",
            "sender_username": uname,
            "real_sender_id": 9,
        }
    ]

    class FakeConn:
        native_wxid = acc
        account = acc
        handle = 1

    monkeypatch.setattr(wr.WCDB_REALTIME, "ensure_connected", lambda d: FakeConn())
    monkeypatch.setattr(
        wr,
        "get_sessions",
        lambda handle: [
            {
                "username": uname,
                "last_msg_locald_id": sessions_state["last_lid"],
                "last_timestamp": sessions_state["last_ts"],
                "unread_count": sessions_state["unread"],
                "last_sender_display_name": "张姐",
            }
        ],
    )
    monkeypatch.setattr(wr, "get_messages", lambda handle, target, limit=8, offset=0: list(messages))

    def add_msg(lid: int, text: str, *, local_type: int = 1, sender: str = uname, real_sender: int = 9, ts: int = 1000):
        messages.append(
            {
                "local_id": lid,
                "create_time": ts,
                "local_type": local_type,
                "message_content": text,
                "sender_username": sender,
                "real_sender_id": real_sender,
            }
        )
        sessions_state["last_lid"] = max(sessions_state["last_lid"], lid)
        sessions_state["last_ts"] = ts
        sessions_state["unread"] = 1

    save_auto_reply_config(
        acc,
        {
            "enabled": True,
            "quiet_seconds": 8.0,
            "countdown_seconds": 20.0,
            "delay_min_seconds": 1.0,
            "delay_max_seconds": 1.0,
            "human_delay_enabled": False,
            "default_mode": "draft",
            "auto_tag_enabled": False,
        },
        root=tmp_path,
    )

    ai_calls: list[dict] = []

    def fake_ai(**kwargs):
        ai_calls.append(kwargs)
        return {"text": "您好，报价主要看具体需求，我先发您一份参考范围。", "bubbles": ["您好，报价主要看具体需求", "我先发您一份参考范围。"], "need_human": False}

    sent_calls: list[dict] = []

    def fake_send(**kwargs):
        sent_calls.append(kwargs)
        return {"ok": True, "status": "success", "item": {"state": "accepted"}, "message": "accepted"}

    tag_calls: list[str] = []

    def fake_tag(**kwargs):
        tag_calls.append(kwargs["username"])
        return {"applied": True}

    # 1. First scan establishes baseline only; never replies to old history
    st0 = process_account_once(acc, account_dir=acc_dir, now_ts=1000.0, root=tmp_path, ai_reply_fn=fake_ai, send_fn=fake_send, tag_fn=fake_tag)
    assert st0["eventsCreated"] == 0
    state = get_auto_reply_state(acc, uname, root=tmp_path)
    assert state["lastLocalId"] == 5
    assert ai_calls == []

    # 2. Two consecutive incoming messages coalesce within 8s quiet window
    add_msg(6, "你好，想问下报价", ts=1010)
    st1 = process_account_once(acc, account_dir=acc_dir, now_ts=1010.0, root=tmp_path, ai_reply_fn=fake_ai, send_fn=fake_send, tag_fn=fake_tag)
    assert st1["eventsCreated"] == 0
    add_msg(7, "大概多少钱", ts=1012)
    st2 = process_account_once(acc, account_dir=acc_dir, now_ts=1012.0, root=tmp_path, ai_reply_fn=fake_ai, send_fn=fake_send, tag_fn=fake_tag)
    assert st2["eventsCreated"] == 0
    state = get_auto_reply_state(acc, uname, root=tmp_path)
    assert state["pendingTexts"] == ["你好，想问下报价", "大概多少钱"]
    assert ai_calls == []

    # Still < 8s since last message -> no generation yet
    process_account_once(acc, account_dir=acc_dir, now_ts=1018.0, root=tmp_path, ai_reply_fn=fake_ai, send_fn=fake_send, tag_fn=fake_tag)
    assert ai_calls == []

    # 3. Quiet window elapsed -> generate draft event (default draft mode)
    st3 = process_account_once(acc, account_dir=acc_dir, now_ts=1021.0, root=tmp_path, ai_reply_fn=fake_ai, send_fn=fake_send, tag_fn=fake_tag)
    assert st3["eventsCreated"] == 1
    assert len(ai_calls) == 1
    assert ai_calls[0]["incoming_texts"] == ["你好，想问下报价", "大概多少钱"]
    evs = list_auto_reply_events(acc, root=tmp_path)["items"]
    assert len(evs) == 1
    ev_draft = evs[0]
    assert ev_draft["status"] == "pending_approval"
    assert ev_draft["mode"] == "draft"
    assert "报价" in ev_draft["draftText"]
    assert "你好，想问下报价" in ev_draft["incomingText"]
    assert fake_send is not None and sent_calls == []

    # 4. Redline -> blocked_redline + human takeover
    add_msg(8, "你们是骗子，我要退款投诉！", ts=1030)
    st4 = process_account_once(acc, account_dir=acc_dir, now_ts=1030.0, root=tmp_path, ai_reply_fn=fake_ai, send_fn=fake_send, tag_fn=fake_tag)
    assert st4["eventsCreated"] == 1
    evs = list_auto_reply_events(acc, root=tmp_path)["items"]
    assert any(e["status"] == "blocked_redline" for e in evs)
    assert uname in {t["username"] for t in list_auto_reply_takeovers(acc, root=tmp_path)}
    assert len(ai_calls) == 1  # redline did not call AI

    # 5. Clear takeover, per-contact override -> countdown mode, send when due
    clear_auto_reply_takeover(acc, uname, root=tmp_path)
    set_auto_reply_contact_setting(acc, uname, mode="countdown", root=tmp_path)
    add_msg(9, "那发我份案例看看", ts=1040)
    process_account_once(acc, account_dir=acc_dir, now_ts=1040.0, root=tmp_path, ai_reply_fn=fake_ai, send_fn=fake_send, tag_fn=fake_tag)
    st5 = process_account_once(acc, account_dir=acc_dir, now_ts=1049.0, root=tmp_path, ai_reply_fn=fake_ai, send_fn=fake_send, tag_fn=fake_tag)
    assert st5["eventsCreated"] == 1
    evs = list_auto_reply_events(acc, root=tmp_path)["items"]
    ev_cd = next(e for e in evs if e["status"] == "countdown")
    assert ev_cd["mode"] == "countdown"
    assert ev_cd["scheduledAt"] == pytest.approx(1069.0)
    # Not due yet
    st_not_due = process_account_once(acc, account_dir=acc_dir, now_ts=1060.0, root=tmp_path, ai_reply_fn=fake_ai, send_fn=fake_send, tag_fn=fake_tag)
    assert st_not_due["sent"] == 0
    assert sent_calls == []
    # Due -> sent via gateway with manual=True bypass_quiet=True
    st_due = process_account_once(acc, account_dir=acc_dir, now_ts=1069.0, root=tmp_path, ai_reply_fn=fake_ai, send_fn=fake_send, tag_fn=fake_tag)
    assert st_due["sent"] == 1
    assert len(sent_calls) == 1
    assert sent_calls[0]["target_username"] == uname
    assert sent_calls[0]["manual"] is True and sent_calls[0]["bypass_quiet"] is True
    evs = list_auto_reply_events(acc, root=tmp_path)["items"]
    assert any(e["id"] == ev_cd["id"] and e["status"] == "sent" for e in evs)

    # 6. Non-text media -> human_takeover
    set_auto_reply_contact_setting(acc, uname, mode="auto", root=tmp_path)
    add_msg(10, "[图片]", local_type=3, ts=1100)
    st_media = process_account_once(acc, account_dir=acc_dir, now_ts=1100.0, root=tmp_path, ai_reply_fn=fake_ai, send_fn=fake_send, tag_fn=fake_tag)
    assert st_media["eventsCreated"] == 1
    evs = list_auto_reply_events(acc, root=tmp_path)["items"]
    assert any(e["status"] == "human_takeover" and "非文本" in e["reason"] for e in evs)
    assert uname in {t["username"] for t in list_auto_reply_takeovers(acc, root=tmp_path)}

    # 7. Auto-tag after conversation quiet (enabled later)
    save_auto_reply_config(acc, {"auto_tag_enabled": True, "auto_tag_quiet_seconds": 10.0}, root=tmp_path)
    st_tag = process_account_once(acc, account_dir=acc_dir, now_ts=1115.0, root=tmp_path, ai_reply_fn=fake_ai, send_fn=fake_send, tag_fn=fake_tag)
    assert uname in st_tag["tagged"]
    assert uname in tag_calls


def test_resolve_contact_mode_and_auto_reply_config(tmp_path: Path) -> None:
    cfg = get_auto_reply_config("wxid_me", root=tmp_path)
    assert cfg["enabled"] is False
    assert cfg["quiet_seconds"] == 8.0
    assert cfg["tier_mode_map"]["B_following"] == "countdown"
    saved = save_auto_reply_config(
        "wxid_me",
        {"enabled": True, "quiet_seconds": 10, "countdown_seconds": 25, "default_mode": "auto"},
        root=tmp_path,
    )
    assert saved["enabled"] is True
    assert saved["quiet_seconds"] == 10.0
    assert saved["default_mode"] == "auto"

    contact = {"intentTier": "A_high"}
    assert resolve_contact_mode("wxid_me", "u1", contact, saved, {}) == "draft"
    assert resolve_contact_mode("wxid_me", "u1", contact, saved, {"mode": "inherit"}) == "draft"
    assert resolve_contact_mode("wxid_me", "u1", contact, saved, {"mode": "auto"}) == "auto"
    assert resolve_contact_mode("wxid_me", "u1", contact, saved, {"enabled": False}) == "off"
    assert resolve_contact_mode("wxid_me", "u1", {"intentTier": "B_following"}, saved, {}) == "countdown"
    assert resolve_contact_mode("wxid_me", "u1", {"intentTier": ""}, saved, {}) == "auto"
    assert resolve_contact_mode("wxid_me", "u1", {"intentTier": "invalid"}, saved, {}) == "off"

    # Cancel pending events when disabling
    created = list_auto_reply_events("wxid_me", root=tmp_path)["items"]
    assert isinstance(created, list)
    save_auto_reply_config("wxid_me", {"enabled": False}, root=tmp_path)
    assert cancel_pending_events_for_account("wxid_me", root=tmp_path) == 0
