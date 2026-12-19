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
    sample_proactive_interval_seconds,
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


# ---------------------------------------------------------------------------
# Hardening tests for the 5 safety patches
# ---------------------------------------------------------------------------


def test_patch1_desktop_send_lock_serializes_concurrent_sends(tmp_path: Path, monkeypatch) -> None:
    import threading

    active = {"now": 0, "max": 0}
    guard = threading.Lock()

    def slow_clipboard(**kwargs):
        with guard:
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
        time.sleep(0.08)
        with guard:
            active["now"] -= 1
        return {"adapter": "clipboard_only", "state": "clipboard_ready", "attempted": False, "verified": False}

    monkeypatch.setattr(ws, "_adapter_clipboard_only", slow_clipboard)

    results = []

    def worker(idx: int):
        r = ws.send_via_gateway(
            account="wxid_lock",
            target_username=f"u_{idx}",
            text=f"msg-{idx}",
            operation_id=f"op-lock-{idx:026d}",
            adapter_override="clipboard_only",
            root=tmp_path,
        )
        results.append(r)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert len(results) == 3
    assert all(r["ok"] for r in results)
    assert active["max"] == 1, "concurrent sends overlapped without desktop mutex!"


def test_patch2_readback_direction_and_prev_max_local_id(tmp_path: Path, monkeypatch) -> None:
    from wechat_decrypt_tool import wcdb_realtime as wr

    assert ws._is_self_sent_row({"sender_username": "wxid_self"}, {"wxid_self"}) is True
    assert ws._is_self_sent_row({"sender_username": "wxid_other"}, {"wxid_self"}) is False
    assert ws._is_self_sent_row({"sender_username": "", "real_sender_id": 2}, {"wxid_self"}) is True
    assert ws._is_self_sent_row({"sender_username": "", "real_sender_id": 5}, {"wxid_self"}) is False

    class FakeConn:
        native_wxid = "wxid_self"
        account = "wxid_self"
        handle = 123

    rows = [
        # customer just sent "好的" before we hit Enter (local_id=10) -> must be ignored
        {"local_id": 10, "create_time": int(time.time()), "message_content": "好的", "sender_username": "wxid_target", "real_sender_id": 9},
        # our old "好的" from before (local_id=9) -> must be ignored
        {"local_id": 9, "create_time": int(time.time()), "message_content": "好的", "sender_username": "wxid_self", "real_sender_id": 2},
        # our newly sent "好的" (local_id=11) -> must be accepted
        {"local_id": 11, "create_time": int(time.time()), "message_content": "好的", "sender_username": "wxid_self", "real_sender_id": 2},
    ]
    monkeypatch.setattr(wr.WCDB_REALTIME, "ensure_connected", lambda d: FakeConn())
    monkeypatch.setattr(wr, "get_messages", lambda handle, target, limit=8, offset=0: rows)

    acc_dir = tmp_path / "acc"
    acc_dir.mkdir()
    res = ws.poll_local_readback(acc_dir, "wxid_target", "好的", int(time.time()), prev_max_local_id=10, timeout_sec=0.8)
    assert res["verified"] is True
    assert res["localId"] == 11

    # If only customer's message after prev_max exists (no self-sent row), must NOT verify
    rows_no_self = [
        {"local_id": 12, "create_time": int(time.time()), "message_content": "好的", "sender_username": "wxid_target", "real_sender_id": 9},
    ]
    monkeypatch.setattr(wr, "get_messages", lambda handle, target, limit=8, offset=0: rows_no_self)
    res2 = ws.poll_local_readback(acc_dir, "wxid_target", "好的", int(time.time()), prev_max_local_id=10, timeout_sec=0.5)
    assert res2["verified"] is False


def test_patch2_search_ambiguity_exact_match_and_title_normalization(tmp_path: Path, monkeypatch) -> None:
    assert ws.normalize_title_exact("文 件 传 输 助 手") == "文件传输助手"
    assert ws.normalize_title_exact("张三装修沟通群 (12)") == "张三装修沟通群"
    assert ws.normalize_title_exact("张三装修沟通群（5）") == "张三装修沟通群"
    # Critical: '张三' exact match must NOT equal '张三装修沟通群'
    assert ws.normalize_title_exact("张三") != ws.normalize_title_exact("张三装修沟通群")

    clicked: list[tuple[int, int]] = []
    monkeypatch.setattr(ws, "click_screen_point", lambda x, y: clicked.append((x, y)))
    monkeypatch.setattr(ws.tempfile, "gettempdir", lambda: str(tmp_path))

    def fake_grab(x1, y1, x2, y2, save_path, scale=1.0):
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_bytes(b"png")
        return save_path

    monkeypatch.setattr(ws, "_grab_bbox", fake_grab)

    # Case A: fuzzy appears first, exact appears second -> must pick exact and clean temp PNG
    def ocr_exact(path):
        return [
            {"text": "搜索网络结果", "x": 10, "y": 10, "w": 80, "h": 20},
            {"text": "联系人", "x": 10, "y": 40, "w": 40, "h": 20},
            {"text": "张三装修沟通群", "x": 20, "y": 100, "w": 140, "h": 22},
            {"text": "张三", "x": 20, "y": 200, "w": 40, "h": 22},
        ]

    monkeypatch.setattr(ws, "run_winrt_ocr_lines", ocr_exact)
    r_exact = ws.locate_and_click_search_result((0, 0, 1000, 800), "张三", "张三")
    assert r_exact["clicked"] is True
    assert r_exact["picked"]["text"] == "张三"
    assert list(tmp_path.glob("wda_dropdown_*.png")) == []

    # Case B: two fuzzy matches, no exact -> target_ambiguous, no click
    clicked.clear()

    def ocr_ambiguous(path):
        return [
            {"text": "联系人", "x": 10, "y": 40, "w": 40, "h": 20},
            {"text": "张三装修沟通群", "x": 20, "y": 100, "w": 140, "h": 22},
            {"text": "张三房产群", "x": 20, "y": 180, "w": 120, "h": 22},
        ]

    monkeypatch.setattr(ws, "run_winrt_ocr_lines", ocr_ambiguous)
    r_amb = ws.locate_and_click_search_result((0, 0, 1000, 800), "张三", "张三")
    assert r_amb["clicked"] is False
    assert r_amb["ambiguous"] is True
    assert r_amb["reason"] == "target_ambiguous"
    assert clicked == []
    assert list(tmp_path.glob("wda_dropdown_*.png")) == []

    # Case C: two exact rows -> ambiguous too
    def ocr_two_exact(path):
        return [
            {"text": "联系人", "x": 10, "y": 40, "w": 40, "h": 20},
            {"text": "张三", "x": 20, "y": 100, "w": 40, "h": 22},
            {"text": "群聊", "x": 10, "y": 140, "w": 40, "h": 20},
            {"text": "张三", "x": 20, "y": 200, "w": 40, "h": 22},
        ]

    monkeypatch.setattr(ws, "run_winrt_ocr_lines", ocr_two_exact)
    r_two = ws.locate_and_click_search_result((0, 0, 1000, 800), "张三", "张三")
    assert r_two["clicked"] is False
    assert r_two["reason"] == "target_ambiguous"


def test_patch3_min_interval_active_and_random_jitter(tmp_path: Path, monkeypatch) -> None:
    cfg = {"quiet_hours_enabled": False, "interval_min_seconds": 20.0, "interval_max_seconds": 60.0}
    now = int(time.time())
    record_send_outcome("wxid_iv", state_name="accepted", succeeded=True, cfg=cfg, now_ts=now, root=tmp_path)

    gov = check_governor("wxid_iv", "wxid_target", cfg, now_ts=now + 5, manual=False, root=tmp_path)
    assert gov["allowed"] is False
    assert gov["code"] == "min_interval_active"
    assert gov["waitSeconds"] == pytest.approx(15.0)
    assert gov["intervalRange"] == [20.0, 60.0]
    assert 20.0 <= sample_proactive_interval_seconds(cfg) <= 60.0

    # Manual click still allowed even inside interval window
    manual_gov = check_governor("wxid_iv", "wxid_target", cfg, now_ts=now + 5, manual=True, root=tmp_path)
    assert manual_gov["allowed"] is True

    # Gateway must reject non-manual send with min_interval_active and never invoke adapter
    called = {"n": 0}
    monkeypatch.setattr(ws, "_adapter_win_direct_ocr", lambda **k: called.__setitem__("n", called["n"] + 1) or {"adapter": "win_direct_ocr", "state": "accepted"})
    save_governor_config("wxid_iv", cfg, root=tmp_path)
    # Temporarily patch time inside governor/sender to be 5s after last sent by setting lastSentAt now
    res = ws.send_via_gateway(
        account="wxid_iv",
        target_username="wxid_target",
        text="hi",
        operation_id="op-iv-00000000000000000000000001",
        adapter_override="win_direct_ocr",
        manual=False,
        wait_idle=False,
        root=tmp_path,
    )
    assert res["ok"] is False
    assert res["status"] == "skipped"
    assert res["code"] == "min_interval_active"
    assert res["waitSeconds"] > 0
    assert called["n"] == 0


def test_patch4_outcome_unknown_triggers_circuit_breaker(tmp_path: Path, monkeypatch) -> None:
    cfg = {"failure_pause_threshold": 3, "quiet_hours_enabled": False}
    for i in range(2):
        st = record_send_outcome("wxid_unk", state_name="outcome_unknown", succeeded=False, reason="readback_timeout", cfg=cfg, root=tmp_path)
        assert st["circuitOpen"] is False
        assert st["consecutiveFailures"] == i + 1
    st3 = record_send_outcome("wxid_unk", state_name="outcome_unknown", succeeded=False, reason="readback_timeout", cfg=cfg, root=tmp_path)
    assert st3["circuitOpen"] is True
    assert st3["consecutiveFailures"] == 3
    assert "结果未知" in st3["circuitReason"]

    # End-to-end gateway: 3 outcome_unknown send calls open circuit, 4th is blocked
    calls = {"n": 0}

    def fake_unknown(*, account_dir=None, target_username="", search_key="", expect_title="", **kwargs):
        calls["n"] += 1
        return {
            "adapter": "win_direct_ocr",
            "state": "outcome_unknown",
            "attempted": True,
            "verified": False,
            "reason": "readback_timeout",
            "window": {"pid": 1, "hwnd": 1},
        }

    monkeypatch.setattr(ws, "_adapter_win_direct_ocr", fake_unknown)
    save_governor_config("wxid_e2e_unk", {"failure_pause_threshold": 3, "quiet_hours_enabled": False}, root=tmp_path)
    for i in range(3):
        r = ws.send_via_gateway(
            account="wxid_e2e_unk",
            target_username="wxid_t",
            text=f"msg-{i}",
            operation_id=f"op-e2e-{i:026d}",
            adapter_override="win_direct_ocr",
            manual=True,
            bypass_quiet=True,
            wait_idle=False,
            root=tmp_path,
        )
        assert r["status"] == "outcome_unknown" or r["item"]["state"] == "outcome_unknown"
    assert calls["n"] == 3
    assert get_account_state("wxid_e2e_unk", root=tmp_path)["circuitOpen"] is True

    r4 = ws.send_via_gateway(
        account="wxid_e2e_unk",
        target_username="wxid_t",
        text="msg-3",
        operation_id="op-e2e-00000000000000000000000003",
        adapter_override="win_direct_ocr",
        manual=True,
        bypass_quiet=True,
        wait_idle=False,
        root=tmp_path,
    )
    assert r4["status"] == "skipped"
    assert r4["code"] == "circuit_open"
    assert calls["n"] == 3

