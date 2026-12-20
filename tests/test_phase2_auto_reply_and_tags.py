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
    upsert_crm_contact(acc, uname, display_name="张姐", pool="nurture", root=tmp_path)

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
    assert sent_calls[0]["wait_idle"] is True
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


def test_default_generate_reply_includes_normalized_recent_history(tmp_path: Path, monkeypatch) -> None:
    from types import SimpleNamespace

    from wechat_decrypt_tool import auto_reply_service as ars

    captured: dict = {}

    class FakeClient:
        def invoke(self, prompt: str):
            captured["prompt"] = prompt
            return SimpleNamespace(
                content='{"reply":"好的，我先发您资料","bubbles":["好的，我先发您资料"],"need_human":false,"reason":""}'
            )

    class FakeModels:
        def resolve_for_task(self, task: str, id: str = "", model_id: str = ""):
            captured["task"] = task
            return "profile"

        def client(self, profile):
            return FakeClient()

    class FakeSvc:
        models = FakeModels()

    monkeypatch.setattr(ars, "get_ai_service", lambda: FakeSvc())
    monkeypatch.setattr(
        ars,
        "read_recent_messages_list",
        lambda acc, uname, count=16: [
            {"text": "客户：你们用什么环保材料", "time": 1000, "is_self": False},
            {"text": "我：都是ENF级板材", "time": 1001, "is_self": True},
        ],
    )
    res = ars.default_generate_reply(
        account="wxid_me",
        username="wxid_cust",
        display_name="张姐",
        incoming_texts=["那报价呢"],
        root=tmp_path,
    )
    assert res["text"]
    prompt = captured["prompt"]
    assert captured["task"] == "copilot_reply"
    assert "<最近聊天记录>" in prompt
    assert "对方: 客户：你们用什么环保材料" in prompt
    assert "我: 我：都是ENF级板材" in prompt
    assert "那报价呢" in prompt


def test_auto_reply_burst_tail_not_self_cancelled_wait_idle_and_placeholder_downgrade(
    tmp_path: Path, monkeypatch
) -> None:
    from wechat_decrypt_tool import wcdb_realtime as wr

    acc = "wxid_me"
    uname = "wxid_cust"
    acc_dir = tmp_path / "acc"
    acc_dir.mkdir()
    upsert_crm_contact(acc, uname, display_name="张姐", pool="nurture", root=tmp_path)

    sessions_state = {"last_lid": 100, "last_ts": 900, "unread": 0}
    messages: list[dict] = [
        {
            "local_id": 100,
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

    def add_msg(lid: int, text: str, *, ts: int = 1000) -> None:
        messages.append(
            {
                "local_id": lid,
                "create_time": ts,
                "local_type": 1,
                "message_content": text,
                "sender_username": uname,
                "real_sender_id": 9,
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
            "default_mode": "countdown",
            "auto_tag_enabled": False,
        },
        root=tmp_path,
    )

    ai_calls: list[dict] = []
    ai_box = {
        "res": {
            "text": "好的，我发您参考报价。",
            "bubbles": ["好的，我发您参考报价。"],
            "need_human": False,
        }
    }

    def fake_ai(**kwargs):
        ai_calls.append(kwargs)
        return dict(ai_box["res"])

    sent_calls: list[dict] = []

    def fake_send(**kwargs):
        sent_calls.append(kwargs)
        return {"ok": True, "status": "success", "item": {"state": "accepted"}, "message": "accepted"}

    run = lambda now: process_account_once(  # noqa: E731
        acc, account_dir=acc_dir, now_ts=now, root=tmp_path, ai_reply_fn=fake_ai, send_fn=fake_send
    )

    # Baseline scan
    run(1000.0)
    assert get_auto_reply_state(acc, uname, root=tmp_path)["lastLocalId"] == 100

    # Three consecutive messages (101, 102, 103) coalesce across scans
    add_msg(101, "在吗", ts=1010)
    run(1010.0)
    add_msg(102, "想问下价格", ts=1012)
    run(1012.0)
    add_msg(103, "月底前能装吗", ts=1014)
    st_mid = run(1014.0)
    assert st_mid["eventsCreated"] == 0
    state = get_auto_reply_state(acc, uname, root=tmp_path)
    assert state["pendingMsgKey"].endswith("|103")
    assert state["pendingLocalId"] == 103
    assert ai_calls == []

    # Quiet elapsed -> AI called with normalized recent context (not raw WCDB rows)
    st_cd = run(1022.0)
    assert st_cd["eventsCreated"] == 1
    assert len(ai_calls) == 1
    recent = ai_calls[0]["recent_messages"]
    assert isinstance(recent, list) and recent
    assert all({"text", "time", "is_self"}.issubset(set(m.keys())) for m in recent)
    assert any(m["text"] == "历史旧消息" and m["is_self"] is False for m in recent)
    assert [m["text"] for m in recent if not m["is_self"]][-3:] == ["在吗", "想问下价格", "月底前能装吗"]
    assert [m["text"] for m in recent if m["is_self"]] == []

    evs = list_auto_reply_events(acc, root=tmp_path)["items"]
    ev_cd = next(e for e in evs if e["status"] == "countdown")
    assert ev_cd["messageKey"].endswith("|103")
    assert ev_cd["scheduledAt"] == pytest.approx(1042.0)

    # Due time: latest local_id (103) == burst tail (103) -> must NOT self-cancel
    st_due = run(1042.0)
    assert st_due["sent"] == 1
    assert len(sent_calls) == 1
    assert sent_calls[0]["manual"] is True and sent_calls[0]["bypass_quiet"] is True
    assert sent_calls[0]["wait_idle"] is True
    evs = list_auto_reply_events(acc, root=tmp_path)["items"]
    assert any(e["id"] == ev_cd["id"] and e["status"] == "sent" for e in evs)

    # A genuinely newer incoming message after countdown creation still cancels with new_incoming_message
    add_msg(104, "那下周方便发我案例吗", ts=1050)
    run(1050.0)
    add_msg(105, "想看同小区的", ts=1052)
    run(1052.0)
    st_cd2 = run(1061.0)
    assert st_cd2["eventsCreated"] == 1
    ev_cd2 = next(
        e for e in list_auto_reply_events(acc, root=tmp_path)["items"] if e["status"] == "countdown"
    )
    assert ev_cd2["messageKey"].endswith("|105")
    add_msg(106, "好的我先看看", ts=1070)
    run(1070.0)
    st_cancel = run(1085.0)
    assert st_cancel["sent"] == 0
    evs = list_auto_reply_events(acc, root=tmp_path)["items"]
    assert any(
        e["id"] == ev_cd2["id"] and e["status"] == "cancelled" and e["reason"] == "new_incoming_message"
        for e in evs
    )

    # Unfilled placeholder must be downgraded to pending_approval even in auto/countdown mode
    ai_box["res"] = {
        "text": "我们用[待填:板材品牌]环保板，放心。",
        "bubbles": ["我们用[待填:板材品牌]环保板，放心。"],
        "need_human": False,
    }
    add_msg(107, "你们用什么材料", ts=1100)
    run(1100.0)
    sent_before = len(sent_calls)
    st_ph = run(1110.0)
    assert st_ph["eventsCreated"] == 1
    evs = list_auto_reply_events(acc, root=tmp_path)["items"]
    ev_ph = next(e for e in evs if e["messageKey"].endswith("|107"))
    assert ev_ph["status"] == "pending_approval"
    assert ev_ph["scheduledAt"] == 0.0
    assert "占位符" in ev_ph["reason"]
    # Never auto-sends even long after due time
    run(1400.0)
    assert len(sent_calls) == sent_before
    evs = list_auto_reply_events(acc, root=tmp_path)["items"]
    assert any(e["id"] == ev_ph["id"] and e["status"] == "pending_approval" for e in evs)


def test_tag_audit_keeps_lock_skip_reason(tmp_path: Path) -> None:
    from wechat_decrypt_tool.auto_tag_service import auto_tag_contact

    upsert_crm_contact("wxid_me", "wxid_lock", display_name="王总", root=tmp_path)
    set_tag_lock("wxid_me", "wxid_lock", "intent_tier", True, root=tmp_path)
    fake_reply = json.dumps(
        {"intent_tier": "A_high", "need_human": False},
        ensure_ascii=False,
    )
    auto_tag_contact(
        "wxid_me",
        "wxid_lock",
        display_name="王总",
        messages=[{"is_self": False, "text": "报价多少", "time": int(time.time())}],
        ai_call_fn=lambda prompt: fake_reply,
        root=tmp_path,
    )
    audits = list_tag_audit("wxid_me", username="wxid_lock", root=tmp_path)["items"]
    locked = [a for a in audits if a["field"] == "intent_tier" and not a["applied"]]
    assert locked
    assert locked[0]["reason"] == "人工已锁定，AI 建议未覆盖"


def test_default_generate_reply_injects_knowledge_base_chunks(tmp_path: Path, monkeypatch) -> None:
    from wechat_decrypt_tool import auto_reply_service as ars

    acc = "wxid_me"
    uname = "wxid_kb_cust"
    upsert_crm_contact(acc, uname, display_name="赵姐", pool="nurture", root=tmp_path)
    saved = save_auto_reply_config(acc, {"knowledge_base_id": "kb_sales_01"}, root=tmp_path)
    assert saved["knowledge_base_id"] == "kb_sales_01"
    assert saved["crm_contacts_only"] is True

    captured: dict[str, object] = {}

    def fake_search_chunks(kb_id: str, query: str, limit: int = 3):
        captured["kb_id"] = kb_id
        captured["query"] = query
        captured["limit"] = limit
        return [
            {"title": "环保板材标准", "content": "全系标配 ENF 级无醛添加板材，质保 5 年。"},
            {"title": "工期说明", "content": "89 平标准整装工期 45 个工作日。"},
        ]

    class FakeClient:
        def invoke(self, prompt: str):
            captured["prompt"] = prompt
            return json.dumps(
                {"reply": "我们标配 ENF 级板材质保 5 年，89 平大约 45 个工作日。", "bubbles": [], "need_human": False},
                ensure_ascii=False,
            )

    class FakeModels:
        def resolve_for_task(self, task: str, **kwargs):
            return {"task": task}

        def client(self, profile):
            return FakeClient()

    class FakeAISvc:
        models = FakeModels()

    monkeypatch.setattr(ars, "search_chunks", fake_search_chunks)
    monkeypatch.setattr(ars, "get_ai_service", lambda: FakeAISvc())

    res = ars.default_generate_reply(
        account=acc,
        username=uname,
        display_name="赵姐",
        incoming_texts=["你们板材环保吗？89平工期多久？"],
        recent_messages=[{"text": "你们板材环保吗？", "time": "10:00", "is_self": False}],
        root=tmp_path,
    )
    assert captured["kb_id"] == "kb_sales_01"
    assert "环保" in str(captured["query"])
    assert captured["limit"] == 3
    prompt_text = str(captured["prompt"])
    assert "【知识库参考】" in prompt_text
    assert "ENF 级无醛添加板材" in prompt_text
    assert "45 个工作日" in prompt_text
    assert "ENF" in res["text"]


def test_auto_reply_hard_isolates_acquaintance_dnd_invalid_and_non_crm(
    tmp_path: Path, monkeypatch
) -> None:
    from wechat_decrypt_tool import wcdb_realtime as wr

    acc = "wxid_me"
    acc_dir = tmp_path / "acc"
    acc_dir.mkdir()

    # 1) acquaintance pool (hard isolated)
    upsert_crm_contact(acc, "wxid_mom", display_name="老妈", pool="acquaintance", root=tmp_path)
    # 2) dnd pool (hard isolated)
    upsert_crm_contact(acc, "wxid_dnd", display_name="勿扰客户", pool="dnd", root=tmp_path)
    # 3) invalid intent tier (hard isolated)
    upsert_crm_contact(acc, "wxid_inv", display_name="无效客户", pool="nurture", intent_tier="invalid", root=tmp_path)
    # 4) valid CRM nurture contact
    upsert_crm_contact(acc, "wxid_ok", display_name="意向客户", pool="nurture", root=tmp_path)
    # 5) wxid_stranger is NOT in CRM at all

    users = ["wxid_mom", "wxid_dnd", "wxid_inv", "wxid_ok", "wxid_stranger"]
    msgs_by_user: dict[str, list[dict]] = {
        u: [{"local_id": 10, "create_time": 900, "local_type": 1, "message_content": "历史", "sender_username": u, "real_sender_id": 9}]
        for u in users
    }
    last_lid = {u: 10 for u in users}

    class FakeConn:
        native_wxid = acc
        account = acc
        handle = 1

    monkeypatch.setattr(wr.WCDB_REALTIME, "ensure_connected", lambda d: FakeConn())
    monkeypatch.setattr(
        wr,
        "get_sessions",
        lambda handle: [
            {"username": u, "last_msg_locald_id": last_lid[u], "last_timestamp": 1000, "unread_count": 1, "last_sender_display_name": u}
            for u in users
        ],
    )
    monkeypatch.setattr(wr, "get_messages", lambda handle, target, limit=8, offset=0: list(msgs_by_user[target]))

    # Default crm_contacts_only=True
    save_auto_reply_config(
        acc,
        {"enabled": True, "quiet_seconds": 0.0, "default_mode": "draft"},
        root=tmp_path,
    )
    ai_seen: list[str] = []

    def fake_ai(**kwargs):
        ai_seen.append(kwargs["username"])
        return {"text": "收到，马上帮您核对。", "bubbles": [], "need_human": False}

    # Baseline scan
    process_account_once(acc, account_dir=acc_dir, now_ts=1000.0, root=tmp_path, ai_reply_fn=fake_ai)

    # All 5 send a new message
    for u in users:
        msgs_by_user[u].append(
            {"local_id": 11, "create_time": 1005, "local_type": 1, "message_content": "在吗咨询一下", "sender_username": u, "real_sender_id": 9}
        )
        last_lid[u] = 11

    process_account_once(acc, account_dir=acc_dir, now_ts=1010.0, root=tmp_path, ai_reply_fn=fake_ai)
    process_account_once(acc, account_dir=acc_dir, now_ts=1020.0, root=tmp_path, ai_reply_fn=fake_ai)
    # Only wxid_ok should get an AI draft; acquaintance, dnd, invalid, and non-CRM stranger must all be skipped
    assert ai_seen == ["wxid_ok"]

    # Now disable crm_contacts_only -> stranger should be allowed, while acquaintance/dnd/invalid stay hard-isolated
    save_auto_reply_config(acc, {"crm_contacts_only": False}, root=tmp_path)
    for u in users:
        msgs_by_user[u].append(
            {"local_id": 12, "create_time": 1025, "local_type": 1, "message_content": "再问一句", "sender_username": u, "real_sender_id": 9}
        )
        last_lid[u] = 12

    ai_seen.clear()
    process_account_once(acc, account_dir=acc_dir, now_ts=1026.0, root=tmp_path, ai_reply_fn=fake_ai)
    process_account_once(acc, account_dir=acc_dir, now_ts=1036.0, root=tmp_path, ai_reply_fn=fake_ai)
    assert set(ai_seen) == {"wxid_ok", "wxid_stranger"}
