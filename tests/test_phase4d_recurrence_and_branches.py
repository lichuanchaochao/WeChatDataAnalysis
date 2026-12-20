from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from wechat_decrypt_tool.automation_store import (
    add_auto_reply_takeover,
    create_run_if_absent,
    ensure_journey_job,
    get_job,
    get_journey_auto_config,
    get_run,
    list_jobs,
    save_governor_config,
    save_journey_auto_config,
)
from wechat_decrypt_tool.broadcast_service import (
    _finalize_job_if_done,
    compute_next_recurrence_ts,
    confirm_broadcast,
    create_broadcast_job,
    tick_due_runs,
)
from wechat_decrypt_tool.crm_store import get_crm_contact, upsert_crm_contact
from wechat_decrypt_tool.journey_scheduler import preview_journey, scan_journey_once


def _fake_send_ok(**kwargs):
    return {
        "ok": True,
        "status": "success",
        "item": {"state": "accepted"},
        "operationId": kwargs.get("operation_id") or "op-test",
        "message": "ok",
    }


def test_compute_next_recurrence_ts_weekly_and_monthly_clamp():
    jan31_2025 = datetime(2025, 1, 31, 9, 30, 0).timestamp()
    nxt_week = datetime.fromtimestamp(compute_next_recurrence_ts(jan31_2025, "weekly", 2))
    assert (nxt_week.year, nxt_week.month, nxt_week.day, nxt_week.hour, nxt_week.minute) == (
        2025, 2, 14, 9, 30
    )

    nxt_month_non_leap = datetime.fromtimestamp(compute_next_recurrence_ts(jan31_2025, "monthly", 1))
    assert (
        nxt_month_non_leap.year,
        nxt_month_non_leap.month,
        nxt_month_non_leap.day,
        nxt_month_non_leap.hour,
        nxt_month_non_leap.minute,
    ) == (2025, 2, 28, 9, 30)

    jan31_2024 = datetime(2024, 1, 31, 14, 15, 0).timestamp()
    nxt_month_leap = datetime.fromtimestamp(compute_next_recurrence_ts(jan31_2024, "monthly", 1))
    assert (nxt_month_leap.year, nxt_month_leap.month, nxt_month_leap.day) == (2024, 2, 29)


def test_recurring_calendar_task_spawns_draft_and_respects_max_runs(tmp_path: Path):
    acc = "wxid_rec_test"
    save_governor_config(acc, {"interval_min_seconds": 1.0, "interval_max_seconds": 1.0}, root=tmp_path)
    upsert_crm_contact(acc, "wxid_c1", display_name="张姐", pool="nurture", journey_stage="new_icebreak", root=tmp_path)

    base_ts = float(int(time.time())) + 60.0
    created = create_broadcast_job(
        acc,
        {
            "title": "每周五案例提醒",
            "text": "{displayName}您好，本周新案例来啦。",
            "filters": {"usernames": ["wxid_c1"]},
            "schedule_mode": "calendar",
            "scheduled_at": base_ts,
            "recurrence_type": "weekly",
            "recurrence_interval": 1,
            "recurrence_max_runs": 2,
            "recurrence_auto_confirm": False,
        },
        kind="calendar_task",
        root=tmp_path,
        now_ts=base_ts - 60.0,
    )
    job1_id = created["job"]["id"]
    assert created["job"]["config"]["recurrence_type"] == "weekly"
    assert created["job"]["config"]["occurrence_index"] == 1

    confirm_broadcast(job1_id, root=tmp_path, now_ts=base_ts - 30.0)
    stats = tick_due_runs(now_ts=base_ts + 120.0, account=acc, root=tmp_path, send_fn=_fake_send_ok)
    assert stats["sent"] == 1

    job1 = get_job(job1_id, root=tmp_path)
    assert job1["status"] == "completed"
    job2_id = job1["config"].get("next_occurrence_job_id")
    assert job2_id

    # Idempotency: calling finalize again must not spawn a duplicate
    _finalize_job_if_done(job1_id, root=tmp_path, now_ts=base_ts + 40.0)
    cal_jobs = list_jobs(acc, kind="calendar_task", root=tmp_path)
    assert len(cal_jobs) == 2

    job2 = get_job(job2_id, root=tmp_path)
    assert job2["status"] == "draft"
    assert job2["config"]["occurrence_index"] == 2
    assert job2["config"]["recurrence_parent_id"] == job1_id
    expected_next_ts = compute_next_recurrence_ts(base_ts, "weekly", 1)
    assert abs(float(job2["config"]["scheduled_at"]) - expected_next_ts) < 2.0

    # Complete occurrence #2 -> max_runs=2 reached, must NOT spawn occurrence #3
    confirm_broadcast(job2_id, root=tmp_path, now_ts=expected_next_ts - 10.0)
    stats2 = tick_due_runs(
        now_ts=expected_next_ts + 120.0, account=acc, root=tmp_path, send_fn=_fake_send_ok
    )
    assert stats2["sent"] == 1
    job2_done = get_job(job2_id, root=tmp_path)
    assert job2_done["status"] == "completed"
    assert not job2_done["config"].get("next_occurrence_job_id")
    assert len(list_jobs(acc, kind="calendar_task", root=tmp_path)) == 2


def test_recurring_calendar_task_auto_confirm_spawns_active_next(tmp_path: Path):
    acc = "wxid_rec_auto"
    save_governor_config(acc, {"interval_min_seconds": 1.0, "interval_max_seconds": 1.0}, root=tmp_path)
    upsert_crm_contact(acc, "wxid_c2", display_name="李总", pool="nurture", journey_stage="diagnose", root=tmp_path)

    base_ts = float(int(time.time())) + 60.0
    created = create_broadcast_job(
        acc,
        {
            "title": "月度复购关怀",
            "text": "{displayName}您好，月度回访。",
            "filters": {"usernames": ["wxid_c2"]},
            "schedule_mode": "calendar",
            "scheduled_at": base_ts,
            "recurrence_type": "monthly",
            "recurrence_interval": 1,
            "recurrence_max_runs": 3,
            "recurrence_auto_confirm": True,
        },
        kind="calendar_task",
        root=tmp_path,
        now_ts=base_ts - 60.0,
    )
    job1_id = created["job"]["id"]
    confirm_broadcast(job1_id, root=tmp_path, now_ts=base_ts - 30.0)
    tick_due_runs(now_ts=base_ts + 120.0, account=acc, root=tmp_path, send_fn=_fake_send_ok)

    job1 = get_job(job1_id, root=tmp_path)
    job2_id = job1["config"].get("next_occurrence_job_id")
    assert job2_id
    job2 = get_job(job2_id, root=tmp_path)
    assert job2["status"] == "active"
    assert job2["config"]["occurrence_index"] == 2


def test_journey_branch_rules_suggest_apply_and_exit_precedence(tmp_path: Path):
    acc = "wxid_branch_test"
    now = float(int(time.time()))

    # Contact A: new_icebreak + A_high -> should auto-jump to diagnose
    upsert_crm_contact(
        acc, "wxid_a", display_name="高意向王姐", pool="nurture",
        journey_stage="new_icebreak", intent_tier="A_high", root=tmp_path,
    )
    # Contact B: quoted + no reply for 8 days -> suggest jump to dormant
    upsert_crm_contact(
        acc, "wxid_b", display_name="沉默陈总", pool="nurture",
        journey_stage="quoted", intent_tier="B_following", root=tmp_path,
    )
    # Contact C: quoted + DB unreadable (reply_fn returns None) -> must NOT trigger no_reply_days
    upsert_crm_contact(
        acc, "wxid_c", display_name="无库赵哥", pool="nurture",
        journey_stage="quoted", intent_tier="B_following", root=tmp_path,
    )
    # Contact D: new_icebreak + A_high, but in human takeover -> exit rule must block branch jump
    upsert_crm_contact(
        acc, "wxid_d", display_name="接管刘总", pool="nurture",
        journey_stage="new_icebreak", intent_tier="A_high", root=tmp_path,
    )
    add_auto_reply_takeover(acc, "wxid_d", reason="manual_takeover", root=tmp_path)

    cfg = save_journey_auto_config(
        acc,
        {
            "enabled": True,
            "stage_modes": {"new_icebreak": "draft", "diagnose": "draft", "quoted": "draft", "dormant": "draft"},
            "branch_rules": [
                {
                    "id": "r_high_jump",
                    "enabled": True,
                    "name": "高意向快进诊断",
                    "from_stage": "new_icebreak",
                    "condition": "intent_tier_in",
                    "condition_tiers": ["A_high"],
                    "to_stage": "diagnose",
                    "mode": "apply",
                },
                {
                    "id": "r_no_reply",
                    "enabled": True,
                    "name": "报价7天无回复建议转沉默",
                    "from_stage": "quoted",
                    "condition": "no_reply_days",
                    "condition_days": 7,
                    "to_stage": "dormant",
                    "mode": "suggest",
                },
            ],
        },
        root=tmp_path,
    )
    assert len(cfg["branch_rules"]) == 2
    assert len(get_journey_auto_config(acc, root=tmp_path)["branch_rules"]) == 2

    # Pre-seed an old pending journey run for wxid_a to verify transition cancels it
    jjob = ensure_journey_job(acc, root=tmp_path)
    old_run, _ = create_run_if_absent(
        jjob["id"],
        "journey:wxid_a:new_icebreak:old_step:1",
        planned_at=0.0,
        status="pending_approval",
        target={"username": "wxid_a", "displayName": "高意向王姐", "journeyStage": "new_icebreak"},
        root=tmp_path,
    )

    def fake_reply(account: str, username: str, since_ts: int) -> bool | None:
        if username == "wxid_b":
            return False
        if username == "wxid_c":
            return None
        return False

    future_now = now + 8 * 86400
    prev = preview_journey(acc, now_ts=future_now, root=tmp_path, has_reply_fn=fake_reply)
    by_user = {m["username"]: m for m in prev["branchMatches"]}
    assert set(by_user.keys()) == {"wxid_a", "wxid_b"}
    assert by_user["wxid_a"]["toStage"] == "diagnose"
    assert by_user["wxid_b"]["toStage"] == "dormant"
    assert "wxid_c" not in by_user
    assert "wxid_d" not in by_user
    # Preview must not mutate contact stage
    assert get_crm_contact(acc, "wxid_a", root=tmp_path)["journeyStage"] == "new_icebreak"

    scan = scan_journey_once(acc, now_ts=future_now, root=tmp_path, has_reply_fn=fake_reply)
    assert len(scan["branchTransitions"]) == 1
    assert scan["branchTransitions"][0]["username"] == "wxid_a"
    assert scan["branchTransitions"][0]["toStage"] == "diagnose"
    assert scan["branchTransitions"][0]["cancelledOldRuns"] == 1
    assert len(scan["branchSuggestions"]) == 1
    assert scan["branchSuggestions"][0]["username"] == "wxid_b"

    # Contact A moved to diagnose and old journey run was cancelled; B & D stayed unchanged
    assert get_crm_contact(acc, "wxid_a", root=tmp_path)["journeyStage"] == "diagnose"
    assert get_run(old_run["id"], root=tmp_path)["status"] == "cancelled"
    assert get_crm_contact(acc, "wxid_b", root=tmp_path)["journeyStage"] == "quoted"
    assert get_crm_contact(acc, "wxid_d", root=tmp_path)["journeyStage"] == "new_icebreak"


def test_has_contact_replied_since_ignores_self_sent_rows(tmp_path: Path, monkeypatch):
    from wechat_decrypt_tool import journey_scheduler as js
    from wechat_decrypt_tool import wcdb_realtime as wr

    acc_dir = tmp_path / "wxid_dir_alias"
    acc_dir.mkdir()
    monkeypatch.setattr(js, "get_output_databases_dir", lambda: tmp_path)

    class FakeConn:
        native_wxid = "wxid_native_me"
        account = "wxid_dir_alias"
        handle = 1

    rows = [
        # Self message identified only by real_sender_id == 2 (no sender_username, no is_sender)
        {"local_id": 11, "create_time": 2005, "real_sender_id": 2, "message_content": "我发的跟进"},
        # Self message identified by sender_username == native_wxid (no is_sender)
        {"local_id": 12, "create_time": 2010, "sender_username": "wxid_native_me", "message_content": "我再发一句"},
    ]
    monkeypatch.setattr(wr.WCDB_REALTIME, "ensure_connected", lambda d: FakeConn())
    monkeypatch.setattr(wr, "get_messages", lambda handle, target, limit=30, offset=0: list(rows))

    assert js._has_contact_replied_since("wxid_dir_alias", "wxid_customer", 2000) is False

    # Adding an actual customer message must return True
    rows.append({"local_id": 13, "create_time": 2020, "sender_username": "wxid_customer", "real_sender_id": 9, "message_content": "好的谢谢"})
    assert js._has_contact_replied_since("wxid_dir_alias", "wxid_customer", 2000) is True
