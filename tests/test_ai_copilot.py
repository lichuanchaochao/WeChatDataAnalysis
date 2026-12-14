from __future__ import annotations

from pathlib import Path

from wechat_decrypt_tool.copilot_store import (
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


def test_redact_and_placeholders() -> None:
    redacted = redact_sensitive_text("手机13812345678，邮箱 test@example.com，身份证11010519900101123X")
    assert "13812345678" not in redacted
    assert "test@example.com" not in redacted
    assert "11010519900101123X" not in redacted
    assert "[手机号]" in redacted and "[邮箱]" in redacted and "[证件号]" in redacted

    phs = extract_placeholders("明天 [待填:时间] 给您发方案，报价大约 [待填:价格] 元，[待填:时间] 再确认。")
    assert len(phs) == 2
    assert phs[0] == {"token": "[待填:时间]", "label": "时间"}
    assert phs[1] == {"token": "[待填:价格]", "label": "价格"}


def test_session_state_machine_and_three_tier_classification(tmp_path: Path) -> None:
    now = 1700100000
    st = upsert_session_state("wxid_me", "wxid_vip", priority="high", stage="报价中", root=tmp_path)
    assert st["priority"] == "high"
    assert get_session_states_map("wxid_me", root=tmp_path)["wxid_vip"]["stage"] == "报价中"

    # Tier 1: other spoke last -> need_reply
    item1 = classify_followup_session(
        username="wxid_vip",
        display_name="张总",
        avatar="",
        is_group=False,
        last_msg_time=now - 7200,
        last_msg_is_self=False,
        last_msg_text="报价发了吗",
        last_self_time=now - 86400,
        last_other_time=now - 7200,
        state=st,
        now_ts=now,
    )
    assert item1 is not None and item1["bucket"] == "need_reply"
    assert "2 小时" in item1["reason"]

    # Tier 2: self spoke last > 4h ago for VIP -> need_nudge
    item2 = classify_followup_session(
        username="wxid_vip",
        display_name="张总",
        avatar="",
        is_group=False,
        last_msg_time=now - 5 * 3600,
        last_msg_is_self=True,
        last_msg_text="报价已发请查收",
        last_self_time=now - 5 * 3600,
        last_other_time=now - 6 * 3600,
        state=st,
        now_ts=now,
    )
    assert item2 is not None and item2["bucket"] == "need_nudge"

    # Snoozed suppresses notification until newer message arrives
    st_snoozed = upsert_session_state(
        "wxid_me",
        "wxid_vip",
        status="snoozed",
        snooze_reason="无需回复",
        last_handled_msg_time=now - 7000,
        root=tmp_path,
    )
    assert (
        classify_followup_session(
            username="wxid_vip",
            display_name="张总",
            avatar="",
            is_group=False,
            last_msg_time=now - 7200,
            last_msg_is_self=False,
            last_msg_text="好的",
            last_self_time=now - 86400,
            last_other_time=now - 7200,
            state=st_snoozed,
            now_ts=now,
        )
        is None
    )


def test_promises_and_draft_cache_staleness(tmp_path: Path) -> None:
    p = create_promise("wxid_me", "wxid_vip", "周五前发最终报价", display_name="张总", owner="me", status="pending_confirm", root=tmp_path)
    assert len(list_promises("wxid_me", root=tmp_path)) == 1
    confirmed = update_promise(p["id"], status="active", root=tmp_path)
    assert confirmed is not None and confirmed["status"] == "active"
    assert delete_promise(p["id"], root=tmp_path) is True

    save_cached_draft("wxid_me", "wxid_vip", "auto", 1000, {"drafts": [{"text": "收到"}]}, root=tmp_path)
    fresh = get_cached_draft("wxid_me", "wxid_vip", "auto", 1000, root=tmp_path)
    assert fresh is not None and fresh["stale"] is False
    stale = get_cached_draft("wxid_me", "wxid_vip", "auto", 1050, root=tmp_path)
    assert stale is not None and stale["stale"] is True


def test_copilot_routes_registered() -> None:
    from wechat_decrypt_tool.api import app

    paths = {getattr(route, "path", "") for route in app.routes}
    assert "/api/copilot/queue" in paths
    assert "/api/copilot/reply-drafts" in paths
    assert "/api/copilot/promises" in paths
    assert "/api/copilot/promises/extract" in paths
