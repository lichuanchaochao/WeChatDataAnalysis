from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

import pytest

from wechat_decrypt_tool import automation_governor as gov
from wechat_decrypt_tool import wechat_sender as ws
from wechat_decrypt_tool.api import app
from wechat_decrypt_tool.automation_store import (
    OutboxConflictError,
    compute_contact_insights,
    create_or_get_outbox,
    create_job,
    get_account_state,
    get_contact_insights,
    get_governor_config,
    get_job,
    get_outbox_item,
    list_outbox,
    recover_interrupted_state,
    reset_account_circuit,
    save_governor_config,
    update_outbox_state,
)
from wechat_decrypt_tool.automation_governor import (
    check_governor,
    compute_args_digest,
    is_quiet_hours,
    record_send_outcome,
)


def test_phase1_automation_routes_registered() -> None:
    paths = {getattr(r, "path", "") for r in app.routes}
    for expected in (
        "/api/automation/settings",
        "/api/automation/send",
        "/api/automation/outbox",
        "/api/automation/windows",
        "/api/automation/ocr-calibrate",
        "/api/automation/circuit/reset",
        "/api/contacts/insights",
        "/api/contacts/insights/refresh",
    ):
        assert expected in paths


def test_governor_config_persistence_and_sanitization(tmp_path: Path) -> None:
    default_cfg = get_governor_config("wxid_me", root=tmp_path)
    assert default_cfg["adapter_mode"] == "win_direct_ocr"
    assert default_cfg["quiet_hours_enabled"] is True
    assert default_cfg["quiet_start"] == "22:30"
    assert default_cfg["interval_min_seconds"] == 20.0
    assert default_cfg["interval_max_seconds"] == 60.0

    saved = save_governor_config(
        "wxid_me",
        {
            "adapter_mode": "invalid_mode",
            "interval_min_seconds": 80,
            "interval_max_seconds": 10,  # max should be clamped up to >= min
            "per_chat_hourly": 3,
            "title_region": {"x_start_ratio": 0.2, "x_end_ratio": 0.7},
        },
        root=tmp_path,
    )
    assert saved["adapter_mode"] == "win_direct_ocr"
    assert saved["interval_min_seconds"] == 80.0
    assert saved["interval_max_seconds"] == 80.0
    assert saved["per_chat_hourly"] == 3
    assert saved["title_region"]["x_start_ratio"] == 0.2
    assert get_governor_config("wxid_me", root=tmp_path)["per_chat_hourly"] == 3


def test_outbox_idempotency_replay_conflict_and_interrupted_recovery(tmp_path: Path, monkeypatch) -> None:
    calls = {"count": 0}

    def fake_clipboard(**kwargs):
        calls["count"] += 1
        return {
            "adapter": "clipboard_only",
            "state": "clipboard_ready",
            "attempted": False,
            "verified": False,
            "message": "ok",
        }

    monkeypatch.setattr(ws, "_adapter_clipboard_only", fake_clipboard)

    first = ws.send_via_gateway(
        account="wxid_me",
        target_username="filehelper",
        search_key="文件传输助手",
        text="你好",
        operation_id="op-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        adapter_override="clipboard_only",
        root=tmp_path,
    )
    assert first["ok"] is True
    assert first["status"] == "success"
    assert first["replayed"] is False
    assert calls["count"] == 1
    assert first["item"]["state"] == "clipboard_ready"

    # Same operation_id + same args -> idempotent replay without calling adapter again
    replay = ws.send_via_gateway(
        account="wxid_me",
        target_username="filehelper",
        search_key="文件传输助手",
        text="你好",
        operation_id="op-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        adapter_override="clipboard_only",
        root=tmp_path,
    )
    assert replay["status"] == "replayed"
    assert replay["replayed"] is True
    assert calls["count"] == 1

    # Same operation_id + different text -> 409 conflict
    conflict = ws.send_via_gateway(
        account="wxid_me",
        target_username="filehelper",
        search_key="文件传输助手",
        text="不一样的内容",
        operation_id="op-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        adapter_override="clipboard_only",
        root=tmp_path,
    )
    assert conflict["status"] == "conflict"
    assert conflict["code"] == "operation_conflict"

    # Direct store conflict raises OutboxConflictError
    with pytest.raises(OutboxConflictError):
        create_or_get_outbox(
            operation_id="op-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            account="wxid_other",
            adapter="clipboard_only",
            args_digest="different",
            root=tmp_path,
        )

    # Interrupted dispatched outbox + running job -> outcome_unknown / paused, NEVER auto-resend
    dispatched = ws.send_via_gateway(
        account="wxid_me",
        target_username="filehelper",
        search_key="文件传输助手",
        text="重要消息",
        operation_id="op-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        adapter_override="clipboard_only",
        root=tmp_path,
    )
    assert dispatched["ok"] is True
    assert calls["count"] == 2
    update_outbox_state("op-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "dispatched", root=tmp_path)
    job = create_job("wxid_me", "scheduled_broadcast", status="running", root=tmp_path)
    recovery = recover_interrupted_state("wxid_me", root=tmp_path)
    assert recovery["outcomeUnknownMarked"] == 1
    assert recovery["runningJobsPaused"] == 1
    assert get_outbox_item("op-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", root=tmp_path)["state"] == "outcome_unknown"
    assert get_job(job["id"], root=tmp_path)["status"] == "paused"
    assert get_job(job["id"], root=tmp_path)["pausedReason"] == "interrupted_before_completion"

    # Replaying an outcome_unknown operation returns replayed and does NOT call adapter again
    again = ws.send_via_gateway(
        account="wxid_me",
        target_username="filehelper",
        search_key="文件传输助手",
        text="重要消息",
        operation_id="op-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        adapter_override="clipboard_only",
        root=tmp_path,
    )
    assert again["status"] == "replayed"
    assert again["code"] == "idempotent_replay"
    assert calls["count"] == 2


def test_governor_quiet_hours_rate_limits_circuit_breaker_and_active_skip(tmp_path: Path, monkeypatch) -> None:
    cfg = get_governor_config("wxid_me", root=tmp_path)
    assert is_quiet_hours(cfg, datetime(2026, 12, 18, 23, 0)) is True
    assert is_quiet_hours(cfg, datetime(2026, 12, 19, 3, 0)) is True
    assert is_quiet_hours(cfg, datetime(2026, 12, 19, 12, 0)) is False

    now = int(time.time())
    # Quiet hours blocks proactive and manual unless bypass_quiet
    blocked = check_governor(
        "wxid_me",
        "filehelper",
        {"quiet_hours_enabled": True, "quiet_start": datetime.fromtimestamp(now).strftime("%H:%M"),
         "quiet_end": datetime.fromtimestamp(now + 3600).strftime("%H:%M")},
        now_ts=now,
        manual=True,
        root=tmp_path,
    )
    assert blocked["allowed"] is False
    assert blocked["code"] == "quiet_hours"
    bypassed = check_governor(
        "wxid_me",
        "filehelper",
        {"quiet_hours_enabled": True, "quiet_start": datetime.fromtimestamp(now).strftime("%H:%M"),
         "quiet_end": datetime.fromtimestamp(now + 3600).strftime("%H:%M")},
        now_ts=now,
        manual=True,
        bypass_quiet=True,
        root=tmp_path,
    )
    assert bypassed["allowed"] is True

    # Per-chat hourly limit
    for i in range(3):
        op = f"op-limit-{i:026d}"
        create_or_get_outbox(
            operation_id=op,
            account="wxid_rate",
            adapter="win_direct_ocr",
            target_username="wxid_target",
            args_digest=f"d{i}",
            root=tmp_path,
        )
        update_outbox_state(op, "accepted", root=tmp_path)
    res = check_governor(
        "wxid_rate",
        "wxid_target",
        {"per_chat_hourly": 3, "quiet_hours_enabled": False},
        now_ts=int(time.time()) + 1,
        manual=True,
        root=tmp_path,
    )
    assert res["allowed"] is False
    assert res["code"] == "per_chat_hourly_limit"

    # Active conversation skip (proactive only)
    monkeypatch.setattr(gov, "get_recent_conversation_last_ts", lambda *a, **k: int(time.time()) - 300)
    active_res = check_governor(
        "wxid_active",
        "wxid_target",
        {"quiet_hours_enabled": False, "active_conversation_skip_enabled": True, "active_conversation_skip_minutes": 120},
        manual=False,
        root=tmp_path,
    )
    assert active_res["allowed"] is False
    assert active_res["code"] == "active_conversation_recent"

    # Circuit breaker opens after threshold consecutive failures
    fail_cfg = {"failure_pause_threshold": 3, "quiet_hours_enabled": False}
    for _ in range(2):
        st = record_send_outcome("wxid_circuit", state_name="failed", succeeded=False, reason="timeout", cfg=fail_cfg, root=tmp_path)
        assert st["circuitOpen"] is False
    st3 = record_send_outcome("wxid_circuit", state_name="failed", succeeded=False, reason="timeout", cfg=fail_cfg, root=tmp_path)
    assert st3["circuitOpen"] is True
    assert st3["consecutiveFailures"] == 3
    blocked_cb = check_governor("wxid_circuit", "wxid_target", fail_cfg, manual=True, root=tmp_path)
    assert blocked_cb["allowed"] is False
    assert blocked_cb["code"] == "circuit_open"
    # Reset works and success resets consecutive failure count
    reset = reset_account_circuit("wxid_circuit", root=tmp_path)
    assert reset["circuitOpen"] is False and reset["consecutiveFailures"] == 0
    ok_state = record_send_outcome("wxid_circuit", state_name="accepted", succeeded=True, cfg=fail_cfg, root=tmp_path)
    assert ok_state["consecutiveFailures"] == 0


def test_send_gateway_validation_and_outbox_listing(tmp_path: Path, monkeypatch) -> None:
    empty = ws.send_via_gateway(account="wxid_me", target_username="filehelper", text="  ", root=tmp_path)
    assert empty["ok"] is False and empty["code"] == "empty_content"

    missing_file = ws.send_via_gateway(
        account="wxid_me",
        target_username="filehelper",
        text="hi",
        files=[str(tmp_path / "not_exist.png")],
        adapter_override="clipboard_only",
        root=tmp_path,
    )
    assert missing_file["ok"] is False and missing_file["code"] == "file_not_found"

    def fake_clipboard(**kwargs):
        return {"adapter": "clipboard_only", "state": "clipboard_ready", "verified": False}

    monkeypatch.setattr(ws, "_adapter_clipboard_only", fake_clipboard)
    res = ws.send_via_gateway(
        account="wxid_list",
        target_username="filehelper",
        text="一条测试消息",
        operation_id="op-list-000000000000000000000001",
        adapter_override="clipboard_only",
        root=tmp_path,
    )
    assert res["ok"] is True
    listed = list_outbox("wxid_list", root=tmp_path)
    assert listed["total"] == 1
    assert listed["items"][0]["contentPreview"] == "一条测试消息"


def test_contact_insights_baseline_and_diff(tmp_path: Path) -> None:
    t0 = int(datetime(2026, 12, 18, 10, 0, 0).timestamp())
    empty = get_contact_insights("wxid_ins", root=tmp_path)
    assert empty["baselineEstablished"] is False
    assert empty["changes"] == []

    # First refresh establishes baseline, never reports all contacts as newly added
    first = compute_contact_insights(
        "wxid_ins",
        [
            {"username": "wxid_a", "displayName": "张三", "remark": "张总", "nickname": "张三"},
            {"username": "wxid_b", "displayName": "李四", "remark": "", "nickname": "李四"},
            {"username": "123@chatroom", "displayName": "测试群", "type": "group"},
        ],
        source="provided",
        now_ts=t0,
        root=tmp_path,
    )
    assert first["isFirstBaseline"] is True
    assert first["baselineEstablished"] is False
    assert first["changes"] == []
    assert first["summary"]["total"] == 3
    assert first["summary"]["friends"] == 2
    assert first["summary"]["groups"] == 1

    # Second refresh: wxid_a remark updated, wxid_b removed, wxid_c added
    second = compute_contact_insights(
        "wxid_ins",
        [
            {"username": "wxid_a", "displayName": "张三", "remark": "张总A类", "nickname": "张三"},
            {"username": "wxid_c", "displayName": "王五", "remark": "", "nickname": "王五"},
            {"username": "123@chatroom", "displayName": "测试群", "type": "group"},
        ],
        source="provided",
        now_ts=t0 + 3600,
        root=tmp_path,
    )
    assert second["isFirstBaseline"] is False
    assert second["baselineEstablished"] is True
    assert second["latestChangeCounts"] == {"added": 1, "removed": 1, "updated": 1}
    events = {c["event"]: c for c in second["changes"]}
    assert events["added"]["wxid"] == "wxid_c"
    assert events["removed"]["wxid"] == "wxid_b"
    assert events["updated"]["changedFields"] == ["remark"]
    assert events["updated"]["after"]["remark"] == "张总A类"
    assert second["periodSummary"]["today"]["added"] >= 1
