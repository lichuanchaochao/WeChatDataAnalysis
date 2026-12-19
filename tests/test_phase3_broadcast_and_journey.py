from __future__ import annotations

import time
from pathlib import Path

import pytest

from wechat_decrypt_tool.api import app
from wechat_decrypt_tool.auto_reply_service import process_account_once
from wechat_decrypt_tool.automation_audience import resolve_audience, should_exit_journey
from wechat_decrypt_tool.automation_store import (
    add_auto_reply_takeover,
    cancel_pending_runs_for_contact,
    create_run_if_absent,
    get_auto_reply_config,
    get_job,
    get_journey_auto_config,
    get_journey_job,
    get_run,
    list_jobs,
    list_runs,
    recover_interrupted_state,
    save_auto_reply_config,
    save_governor_config,
    save_journey_auto_config,
    update_job,
    update_run,
)
from wechat_decrypt_tool.broadcast_service import (
    approve_run,
    cancel_job,
    confirm_broadcast,
    create_broadcast_job,
    delete_job_if_allowed,
    execute_run,
    pause_job,
    preview_broadcast,
    reject_run,
    resume_job,
    run_scheduler_tick,
    tick_due_runs,
    update_calendar_task,
)
from wechat_decrypt_tool.crm_store import (
    complete_journey_step,
    get_crm_contact,
    list_completed_journey_steps,
    save_journey_sops,
    set_contact_snooze,
    upsert_crm_contact,
)
from wechat_decrypt_tool.journey_scheduler import preview_journey, scan_journey_once
from wechat_decrypt_tool.tag_store import apply_ai_tag_update, apply_manual_tag_update


def _seed_contacts(acc: str, root: Path) -> None:
    upsert_crm_contact(
        acc,
        "c_normal",
        display_name="张姐",
        pool="nurture",
        journey_stage="new_icebreak",
        intent_tier="A_high",
        manual_tags=["老客转介绍"],
        ai_tags=["急交房"],
        root=root,
    )
    upsert_crm_contact(
        acc,
        "c_won",
        display_name="李总",
        pool="nurture",
        journey_stage="won",
        intent_tier="won",
        root=root,
    )
    upsert_crm_contact(
        acc,
        "c_invalid",
        display_name="赵先生",
        pool="nurture",
        journey_stage="new_icebreak",
        intent_tier="invalid",
        root=root,
    )
    upsert_crm_contact(
        acc, "c_dnd", display_name="王总", pool="dnd", journey_stage="new_icebreak", root=root
    )
    upsert_crm_contact(
        acc,
        "c_acquaintance",
        display_name="老同学",
        pool="acquaintance",
        journey_stage="new_icebreak",
        root=root,
    )
    upsert_crm_contact(
        acc,
        "c_takeover",
        display_name="接手客户",
        pool="nurture",
        journey_stage="new_icebreak",
        root=root,
    )
    upsert_crm_contact(
        acc,
        "c_snoozed",
        display_name="稍后客户",
        pool="nurture",
        journey_stage="new_icebreak",
        root=root,
    )
    upsert_crm_contact(
        acc, "filehelper", display_name="文件传输助手", pool="nurture", root=root
    )
    add_auto_reply_takeover(acc, "c_takeover", reason="redline", root=root)
    set_contact_snooze(acc, "c_snoozed", days=3, root=root)


def test_phase3_routes_registered() -> None:
    paths = {getattr(r, "path", "") for r in app.routes}
    for expected in (
        "/api/automation/broadcast/preview",
        "/api/automation/broadcast",
        "/api/automation/broadcast/{job_id}/confirm",
        "/api/automation/jobs",
        "/api/automation/jobs/{job_id}",
        "/api/automation/jobs/{job_id}/pause",
        "/api/automation/jobs/{job_id}/resume",
        "/api/automation/jobs/{job_id}/cancel",
        "/api/automation/jobs/{job_id}/runs/{run_id}/approve",
        "/api/automation/jobs/{job_id}/runs/{run_id}/reject",
        "/api/automation/journey/settings",
        "/api/automation/journey/preview",
        "/api/automation/journey/run-now",
        "/api/automation/calendar-tasks",
        "/api/automation/calendar-tasks/{job_id}",
        "/api/automation/scheduler/status",
    ):
        assert expected in paths


def test_audience_filtering_and_exit_rules(tmp_path: Path) -> None:
    acc = "wxid_me"
    _seed_contacts(acc, tmp_path)

    aud = resolve_audience(acc, {}, root=tmp_path, now_ts=time.time())
    eligible = {t["username"] for t in aud["eligible"]}
    assert "c_normal" in eligible
    skipped = {s["username"]: s["skipReason"] for s in aud["skipped"]}
    assert skipped["c_won"] == "intent_won"
    assert skipped["c_invalid"] == "intent_invalid"
    assert skipped["c_dnd"] == "hard_isolated_pool"
    assert skipped["c_acquaintance"] == "hard_isolated_pool"
    assert skipped["c_takeover"] == "human_takeover"
    assert skipped["c_snoozed"] == "snoozed"
    assert skipped["filehelper"] == "non_customer"
    assert aud["stats"]["eligibleCount"] >= 1
    assert aud["stats"]["skippedByReason"]["intent_won"] == 1

    # tags match manual + AI tags; allow_won bypasses won skip
    aud2 = resolve_audience(
        acc, {"tags_any": ["急交房"], "allow_won": True}, root=tmp_path, now_ts=time.time()
    )
    assert [t["username"] for t in aud2["eligible"]] == ["c_normal"]

    # should_exit_journey
    assert should_exit_journey(acc, "c_normal", root=tmp_path)["exit"] is False
    assert should_exit_journey(acc, "c_won", root=tmp_path)["reason"] == "intent_won"
    assert should_exit_journey(acc, "c_invalid", root=tmp_path)["reason"] == "intent_invalid"
    assert should_exit_journey(acc, "c_dnd", root=tmp_path)["reason"] == "hard_isolated_pool"
    assert should_exit_journey(acc, "c_takeover", root=tmp_path)["reason"] == "human_takeover"
    assert should_exit_journey(acc, "c_snoozed", root=tmp_path)["reason"] == "snoozed"
    apply_manual_tag_update(
        acc, "c_normal", manual_tags=["老客转介绍", "勿扰"], root=tmp_path
    )
    assert should_exit_journey(acc, "c_normal", root=tmp_path)["reason"] == "tag_dnd"


def test_broadcast_draft_preview_confirm_and_scheduled_send(tmp_path: Path) -> None:
    acc = "wxid_me"
    _seed_contacts(acc, tmp_path)
    upsert_crm_contact(
        acc,
        "c_normal2",
        display_name="王总",
        pool="nurture",
        journey_stage="new_icebreak",
        intent_tier="B_following",
        root=tmp_path,
    )
    save_governor_config(
        acc,
        {
            "interval_min_seconds": 1.0,
            "interval_max_seconds": 1.0,
            "failure_pause_threshold": 3,
            "quiet_hours_enabled": False,
            "rest_every_n": 0,
        },
        root=tmp_path,
    )

    payload = {
        "filters": {},
        "text": "您好{displayName}，周末发您一份同小区案例。",
        "files": [],
        "schedule_mode": "immediate",
    }
    prev = preview_broadcast(acc, payload, root=tmp_path, now_ts=2000.0)
    assert prev["eligibleCount"] == 2
    items = {p["username"]: p for p in prev["preview"]}
    assert items["c_normal"]["renderedText"] == "您好张姐，周末发您一份同小区案例。"
    assert items["c_normal"]["variantSource"] == "template"
    assert items["c_normal2"]["renderedText"] == "您好王总，周末发您一份同小区案例。"
    sk = {s["username"]: s["skipReason"] for s in prev["skipped"]}
    assert sk["c_won"] == "intent_won"
    assert sk["c_dnd"] == "hard_isolated_pool"
    assert sk["c_takeover"] == "human_takeover"

    # AI variant fallback + variant success
    prev_fb = preview_broadcast(
        acc,
        {**payload, "ai_variant_enabled": True},
        root=tmp_path,
        now_ts=2000.0,
        variant_fn=lambda text, target: (_ for _ in ()).throw(RuntimeError("ai down")),
    )
    assert all(p["variantSource"] == "template" for p in prev_fb["preview"])
    prev_ai = preview_broadcast(
        acc,
        {**payload, "ai_variant_enabled": True},
        root=tmp_path,
        now_ts=2000.0,
        variant_fn=lambda text, target: text + "（已改写）",
    )
    assert all(p["variantSource"] == "ai" for p in prev_ai["preview"])

    # placeholders are excluded from preview and never scheduled
    prev_ph = preview_broadcast(
        acc, {**payload, "text": "价格是[待填:价格]元"}, root=tmp_path, now_ts=2000.0
    )
    assert prev_ph["eligibleCount"] == 0
    ph_skips = {
        s["username"]: s["skipReason"] for s in prev_ph["skipped"] if s["username"] in {"c_normal", "c_normal2"}
    }
    assert ph_skips == {"c_normal": "unfilled_placeholder", "c_normal2": "unfilled_placeholder"}

    sent_calls: list[dict] = []

    def fake_send(**kwargs):
        sent_calls.append(kwargs)
        return {"ok": True, "status": "success", "item": {"state": "accepted"}, "message": "accepted"}

    created = create_broadcast_job(acc, payload, root=tmp_path, now_ts=2000.0)
    job = created["job"]
    assert job["status"] == "draft"
    runs = job["runs"]
    assert len(runs) == 2
    assert all(r["status"] == "preview" for r in runs)
    preview_fake = "c_normal2"
    edit_run = next(r for r in runs if r["target"]["username"] == preview_fake)

    # Draft is never executed before explicit confirm
    st_draft = tick_due_runs(2000.0, account=acc, root=tmp_path, send_fn=fake_send)
    assert st_draft["sent"] == 0 and sent_calls == []

    confirmed = confirm_broadcast(
        job["id"],
        run_edits={edit_run["id"]: "王总您好，周六把新版案例发您。"},
        root=tmp_path,
        now_ts=2000.0,
    )
    assert confirmed["scheduledCount"] == 2
    runs2 = sorted(confirmed["job"]["runs"], key=lambda r: r["plannedAt"])
    assert runs2[0]["plannedAt"] == pytest.approx(2000.0)
    assert runs2[1]["plannedAt"] == pytest.approx(2001.0)
    edited = next(r for r in runs2 if r["target"]["username"] == preview_fake)
    assert edited["target"]["variantSource"] == "manual"
    assert edited["target"]["renderedText"].startswith("王总您好")
    first_run, second_run = runs2[0], runs2[1]
    expected_text = {
        "c_normal": "您好张姐，周末发您一份同小区案例。",
        "c_normal2": "王总您好，周六把新版案例发您。",
    }

    # First due at 2000
    st1 = tick_due_runs(2000.0, account=acc, root=tmp_path, send_fn=fake_send)
    assert st1["sent"] == 1
    assert len(sent_calls) == 1
    c0 = sent_calls[0]
    assert c0["manual"] is False and c0["bypass_quiet"] is False and c0["wait_idle"] is True
    assert c0["target_username"] == first_run["target"]["username"]
    assert c0["text"] == expected_text[first_run["target"]["username"]]

    # Not yet due for second
    st_mid = tick_due_runs(2000.5, account=acc, root=tmp_path, send_fn=fake_send)
    assert st_mid["sent"] == 0
    # Due for second (edited text if c_normal2 is second)
    st2 = tick_due_runs(2001.0, account=acc, root=tmp_path, send_fn=fake_send)
    assert st2["sent"] == 1
    assert len(sent_calls) == 2
    assert sent_calls[1]["target_username"] == second_run["target"]["username"]
    assert sent_calls[1]["text"] == expected_text[second_run["target"]["username"]]
    assert {sent_calls[0]["target_username"], sent_calls[1]["target_username"]} == {"c_normal", "c_normal2"}
    job_after = get_job(job["id"], root=tmp_path)
    assert job_after["status"] == "completed"
    assert all(r["status"] == "done" for r in list_runs(job["id"], root=tmp_path))


def test_outcome_unknown_pauses_and_never_resends(tmp_path: Path) -> None:
    acc = "wxid_me"
    upsert_crm_contact(acc, "c_u", display_name="张姐", pool="nurture", root=tmp_path)
    save_governor_config(
        acc,
        {"interval_min_seconds": 1.0, "interval_max_seconds": 1.0, "rest_every_n": 0, "quiet_hours_enabled": False},
        root=tmp_path,
    )
    created = create_broadcast_job(
        acc, {"filters": {}, "text": "测试{displayName}", "schedule_mode": "immediate"}, root=tmp_path, now_ts=3000.0
    )
    job_id = created["job"]["id"]
    confirm_broadcast(job_id, root=tmp_path, now_ts=3000.0)

    calls = []

    def fake_unknown(**kwargs):
        calls.append(kwargs)
        return {
            "ok": False,
            "status": "outcome_unknown",
            "item": {"state": "outcome_unknown"},
            "message": "未回读",
        }

    st = tick_due_runs(3000.0, account=acc, root=tmp_path, send_fn=fake_unknown)
    assert st["outcomeUnknown"] == 1
    assert len(calls) == 1
    job = get_job(job_id, root=tmp_path)
    assert job["status"] == "paused"
    assert job["pausedReason"] == "outcome_unknown"
    run = list_runs(job_id, root=tmp_path)[0]
    assert run["status"] == "outcome_unknown"

    # Paused job is not retried
    tick_due_runs(3010.0, account=acc, root=tmp_path, send_fn=fake_unknown)
    assert len(calls) == 1

    # Manual resume does not resend the unknown run; job completes once no pending runs remain
    resumed = resume_job(job_id, root=tmp_path)
    assert resumed["status"] == "active"
    tick_due_runs(3011.0, account=acc, root=tmp_path, send_fn=fake_unknown)
    assert len(calls) == 1
    assert get_job(job_id, root=tmp_path)["status"] == "completed"


def test_consecutive_failures_pause_job_and_job_controls(tmp_path: Path) -> None:
    acc = "wxid_me"
    for i in range(3):
        upsert_crm_contact(acc, f"c{i}", display_name=f"客户{i}", pool="nurture", root=tmp_path)
    save_governor_config(
        acc,
        {"interval_min_seconds": 1.0, "interval_max_seconds": 1.0, "rest_every_n": 0, "quiet_hours_enabled": False, "failure_pause_threshold": 3},
        root=tmp_path,
    )
    created = create_broadcast_job(
        acc, {"filters": {}, "text": "hi {displayName}", "schedule_mode": "immediate"}, root=tmp_path, now_ts=4000.0
    )
    job_id = created["job"]["id"]
    confirm_broadcast(job_id, root=tmp_path, now_ts=4000.0)
    fail_calls = []

    def fake_fail(**kwargs):
        fail_calls.append(kwargs)
        return {"ok": False, "status": "failed", "code": "adapter_failed", "message": "boom"}

    for t in (4000.0, 4001.0, 4002.0):
        tick_due_runs(t, account=acc, root=tmp_path, send_fn=fake_fail)
    assert len(fail_calls) == 3
    job = get_job(job_id, root=tmp_path)
    assert job["status"] == "paused"
    assert job["pausedReason"] == "consecutive_failures"
    assert job["consecutiveFailures"] == 3

    # Pause/resume/cancel controls
    resume_job(job_id, root=tmp_path)
    pause_job(job_id, root=tmp_path)
    assert get_job(job_id, root=tmp_path)["status"] == "paused"
    cancelled = cancel_job(job_id, root=tmp_path)
    assert cancelled["status"] == "cancelled"
    assert delete_job_if_allowed(job_id, root=tmp_path) is True


def test_journey_t_plus_n_draft_auto_exit_placeholder_and_approval(tmp_path: Path) -> None:
    acc = "wxid_me"
    base_now = int(time.time())
    eval_now = base_now + 2 * 86400

    # Contact in diagnose stage entered today: D1 not due today, due at +2 days
    upsert_crm_contact(
        acc, "j_draft", display_name="张姐", pool="nurture", journey_stage="diagnose", root=tmp_path
    )
    preview_today = preview_journey(acc, now_ts=base_now, root=tmp_path)
    assert preview_today["dueCount"] == 0
    preview_due = preview_journey(acc, now_ts=eval_now, root=tmp_path)
    assert preview_due["dueCount"] == 1
    assert preview_due["tasks"][0]["stepId"] == "dg_d1"

    # Exit contacts should not create runs
    upsert_crm_contact(
        acc, "j_won", display_name="成交客户", pool="nurture", journey_stage="diagnose", intent_tier="won", root=tmp_path
    )
    upsert_crm_contact(
        acc, "j_manual", display_name="勿扰客户", pool="nurture", journey_stage="diagnose", manual_tags=["勿扰"], root=tmp_path
    )
    add_auto_reply_takeover(acc, "j_takeover", reason="redline", root=tmp_path)
    upsert_crm_contact(
        acc, "j_takeover", display_name="接管客户", pool="nurture", journey_stage="diagnose", root=tmp_path
    )

    # Default config disabled
    assert get_journey_auto_config(acc, root=tmp_path)["enabled"] is False
    res_off = scan_journey_once(acc, now_ts=eval_now, root=tmp_path)
    assert res_off["enabled"] is False and res_off["createdDraft"] == 0

    # Enable journey automation with draft mode for diagnose
    cfg = save_journey_auto_config(
        acc, {"enabled": True, "stage_modes": {"diagnose": "draft"}, "delay_min_seconds": 1, "delay_max_seconds": 1}, root=tmp_path
    )
    assert cfg["enabled"] is True
    job = get_journey_job(acc, root=tmp_path)
    assert job and job["status"] == "active"

    st = scan_journey_once(acc, now_ts=eval_now, root=tmp_path)
    assert st["createdDraft"] == 1
    assert st["createdAuto"] == 0
    assert st["exited"] == 3
    assert st["exitReasons"]["intent_won"] == 1

    runs = list_runs(job["id"], root=tmp_path)
    assert len(runs) == 1
    draft = runs[0]
    assert draft["status"] == "pending_approval"
    assert draft["target"]["username"] == "j_draft"
    assert draft["target"]["stepId"] == "dg_d1"

    # Scanning again is idempotent (run_key dedupes)
    st2 = scan_journey_once(acc, now_ts=eval_now + 5, root=tmp_path)
    assert st2["createdDraft"] == 0
    assert len(list_runs(job["id"], root=tmp_path)) == 1

    sent_calls = []

    def fake_send(**kwargs):
        sent_calls.append(kwargs)
        return {"ok": True, "status": "success", "item": {"state": "accepted"}, "message": "accepted"}

    # Draft not auto-sent by scheduler
    tick_due_runs(eval_now + 10, account=acc, root=tmp_path, send_fn=fake_send)
    assert sent_calls == []

    # Reject works
    reject_run(draft["id"], root=tmp_path)
    assert get_run(draft["id"], root=tmp_path)["status"] == "rejected"

    # Now auto mode + a second contact; draft approve flow separately
    upsert_crm_contact(
        acc, "j_auto", display_name="李总", pool="nurture", journey_stage="diagnose", root=tmp_path
    )
    save_journey_auto_config(acc, {"stage_modes": {"diagnose": "auto"}}, root=tmp_path)
    st3 = scan_journey_once(acc, now_ts=eval_now + 20, root=tmp_path)
    assert st3["createdAuto"] == 1
    auto_run = next(
        r for r in list_runs(job["id"], root=tmp_path) if r["target"]["username"] == "j_auto"
    )
    assert auto_run["status"] == "scheduled"
    assert auto_run["plannedAt"] == pytest.approx(eval_now + 21.0)

    # Before due: no send
    tick_due_runs(eval_now + 20.5, account=acc, root=tmp_path, send_fn=fake_send)
    assert sent_calls == []
    # Due: auto sends via gateway with manual=False, bypass_quiet=False, wait_idle=True
    st_due = tick_due_runs(eval_now + 25, account=acc, root=tmp_path, send_fn=fake_send)
    assert st_due["sent"] == 1
    assert len(sent_calls) == 1
    kw = sent_calls[0]
    assert kw["target_username"] == "j_auto"
    assert kw["manual"] is False and kw["bypass_quiet"] is False and kw["wait_idle"] is True
    assert get_run(auto_run["id"], root=tmp_path)["status"] == "done"
    assert ("j_auto", "diagnose", "dg_d1") in list_completed_journey_steps(acc, root=tmp_path)

    # Draft approve with placeholder is rejected; edited text sends and completes step
    upsert_crm_contact(
        acc, "j_approve", display_name="待批客户", pool="nurture", journey_stage="diagnose", root=tmp_path
    )
    save_journey_auto_config(acc, {"stage_modes": {"diagnose": "draft"}}, root=tmp_path)
    scan_journey_once(acc, now_ts=eval_now + 30, root=tmp_path)
    appr_run = next(
        r for r in list_runs(job["id"], root=tmp_path) if r["target"]["username"] == "j_approve"
    )
    with pytest.raises(ValueError):
        approve_run(appr_run["id"], text="价格是[待填:价格]", root=tmp_path, send_fn=fake_send)
    res_ok = approve_run(
        appr_run["id"], text="已为您整理好资料，稍后发您。", root=tmp_path, now_ts=eval_now + 40, send_fn=fake_send
    )
    assert res_ok.get("sent") is True
    assert sent_calls[-1]["text"] == "已为您整理好资料，稍后发您。"
    # Manual approval by human click must not stall on idle-yield or get skipped by active/quiet guards
    assert sent_calls[-1]["manual"] is True
    assert sent_calls[-1]["bypass_quiet"] is True
    assert sent_calls[-1]["wait_idle"] is False
    assert get_run(appr_run["id"], root=tmp_path)["status"] == "done"
    assert ("j_approve", "diagnose", "dg_d1") in list_completed_journey_steps(acc, root=tmp_path)

    # Placeholder SOP in auto mode is skipped and never sent
    acc_ph = "wxid_ph"
    upsert_crm_contact(
        acc_ph, "p1", display_name="占位客户", pool="nurture", journey_stage="diagnose", root=tmp_path
    )
    save_journey_sops(
        acc_ph,
        {
            "diagnose": [
                {
                    "id": "dg_ph",
                    "dayOffset": 1,
                    "title": "报价占位",
                    "channel": "1v1",
                    "content": "方案价格是[待填:价格]元",
                }
            ]
        },
        root=tmp_path,
    )
    save_journey_auto_config(acc_ph, {"enabled": True, "stage_modes": {"diagnose": "auto"}}, root=tmp_path)
    st_ph = scan_journey_once(acc_ph, now_ts=base_now + 2 * 86400, root=tmp_path)
    assert st_ph["createdSkipped"] == 1
    job_ph = get_journey_job(acc_ph, root=tmp_path)
    ph_runs = list_runs(job_ph["id"], root=tmp_path)
    assert ph_runs[0]["status"] == "skipped" and ph_runs[0]["error"] == "unfilled_placeholder"
    calls_before = len(sent_calls)
    tick_due_runs(base_now + 2 * 86400 + 100, account=acc_ph, root=tmp_path, send_fn=fake_send)
    assert len(sent_calls) == calls_before

    # Job paused by outcome_unknown stops journey scanning until resumed
    save_journey_auto_config(acc, {"stage_modes": {"diagnose": "auto"}}, root=tmp_path)
    job = get_journey_job(acc, root=tmp_path)
    update_job(job["id"], status="paused", pausedReason="outcome_unknown", root=tmp_path)
    st_paused = scan_journey_once(acc, now_ts=eval_now + 100, root=tmp_path)
    assert st_paused.get("skipped") is True and st_paused.get("jobStatus") == "paused"


def test_journey_auto_exit_hook_cancels_queued_runs(tmp_path: Path) -> None:
    acc = "wxid_me"
    upsert_crm_contact(
        acc, "h1", display_name="张姐", pool="nurture", journey_stage="diagnose", intent_tier="B_following", root=tmp_path
    )
    upsert_crm_contact(
        acc, "h2", display_name="李总", pool="nurture", journey_stage="diagnose", root=tmp_path
    )
    save_journey_auto_config(acc, {"enabled": True, "stage_modes": {"diagnose": "auto"}, "delay_min_seconds": 1, "delay_max_seconds": 1}, root=tmp_path)
    eval_now = int(time.time()) + 2 * 86400
    st = scan_journey_once(acc, now_ts=eval_now, root=tmp_path)
    assert st["createdAuto"] == 2
    job = get_journey_job(acc, root=tmp_path)
    # AI tag won -> queued run cancelled
    apply_ai_tag_update(
        acc, "h1", {"intent_tier": "won", "reason": "已成交"}, root=tmp_path
    )
    r1 = next(r for r in list_runs(job["id"], root=tmp_path) if r["target"]["username"] == "h1")
    assert r1["status"] == "cancelled"
    assert r1["error"] == "exit:intent_won"
    # Takeover -> queued run cancelled (direct add takeover hook is checked by scheduler too)
    add_auto_reply_takeover(acc, "h2", reason="redline", root=tmp_path)
    n = cancel_pending_runs_for_contact(acc, "h2", reason="exit:human_takeover", root=tmp_path)
    assert n == 1
    r2 = next(r for r in list_runs(job["id"], root=tmp_path) if r["target"]["username"] == "h2")
    assert r2["status"] == "cancelled"


def test_journey_auto_enroll_new_friend_creates_contact_and_d0_draft(tmp_path: Path, monkeypatch) -> None:
    from wechat_decrypt_tool import journey_scheduler as js

    acc = "wxid_me"
    save_journey_auto_config(
        acc,
        {"enabled": True, "auto_enroll_new_friends": True, "stage_modes": {"new_icebreak": "draft"}},
        root=tmp_path,
    )
    now1 = int(time.time())
    rows_box = {
        "rows": [
            {"username": "old_friend", "remark": "老朋友", "nick_name": "老朋友", "alias": "", "local_type": 1}
        ]
    }
    monkeypatch.setattr(js, "_load_live_contacts", lambda d: (list(rows_box["rows"]), "test"))
    st1 = scan_journey_once(acc, now_ts=now1, root=tmp_path, force_enroll_scan=True)
    assert st1["enrolled"] == []

    # New friend appears in contact snapshot
    now2 = now1 + 120
    rows_box["rows"].append(
        {"username": "new_friend", "remark": "新朋友", "nick_name": "新朋友", "alias": "", "local_type": 1}
    )
    st2 = scan_journey_once(acc, now_ts=now2, root=tmp_path, force_enroll_scan=True)
    assert st2["enrolled"] == ["new_friend"]
    crm = get_crm_contact(acc, "new_friend", root=tmp_path)
    assert crm and crm["pool"] == "nurture" and crm["journeyStage"] == "new_icebreak"
    # D0 new_icebreak draft generated (once)
    job = get_journey_job(acc, root=tmp_path)
    runs = list_runs(job["id"], root=tmp_path)
    assert any(r["target"]["username"] == "new_friend" and r["status"] == "pending_approval" for r in runs)
    st3 = scan_journey_once(acc, now_ts=now2 + 5, root=tmp_path, force_enroll_scan=True)
    assert st3["createdDraft"] == 0


def test_calendar_task_schedule_and_calendar_overlay(tmp_path: Path, monkeypatch) -> None:
    acc = "wxid_me"
    upsert_crm_contact(acc, "cal1", display_name="张姐", pool="nurture", root=tmp_path)
    save_governor_config(
        acc,
        {"interval_min_seconds": 1.0, "interval_max_seconds": 1.0, "rest_every_n": 0, "quiet_hours_enabled": False},
        root=tmp_path,
    )
    future_ts = 5000.0
    payload = {
        "title": "周五案例群发",
        "filters": {},
        "text": "{displayName}您好，周五给您发份新案例",
        "files": [],
        "scheduled_at": future_ts,
        "ai_variant_enabled": False,
    }
    created = create_broadcast_job(acc, payload, kind="calendar_task", root=tmp_path, now_ts=4500.0)
    job = created["job"]
    assert job["kind"] == "calendar_task"
    assert job["status"] == "draft"

    # update draft calendar task (changes title/text and recomputes preview)
    upd = update_calendar_task(
        job["id"],
        {**payload, "title": "周五案例群发（已改）", "text": "{displayName}您好，这是更新后的案例"},
        root=tmp_path,
        now_ts=4500.0,
    )
    assert upd["job"]["config"]["title"] == "周五案例群发（已改）"
    assert upd["preview"]["eligibleCount"] == 1

    confirm_broadcast(job["id"], root=tmp_path, now_ts=4500.0)
    run = list_runs(job["id"], root=tmp_path)[0]
    assert run["status"] == "scheduled"
    assert run["plannedAt"] == pytest.approx(future_ts)

    sent_calls = []

    def fake_send(**kwargs):
        sent_calls.append(kwargs)
        return {"ok": True, "status": "success", "item": {"state": "accepted"}, "message": "accepted"}

    tick_due_runs(4999.0, account=acc, root=tmp_path, send_fn=fake_send)
    assert sent_calls == []
    st = tick_due_runs(5000.0, account=acc, root=tmp_path, send_fn=fake_send)
    assert st["sent"] == 1 and len(sent_calls) == 1
    assert sent_calls[0]["text"] == "张姐您好，这是更新后的案例"
    assert get_job(job["id"], root=tmp_path)["status"] == "completed"

    # CRM calendar overlay includes automationTasks
    import wechat_decrypt_tool.automation_store as astore
    import wechat_decrypt_tool.routers.crm as crm_router

    monkeypatch.setattr(crm_router, "_resolve_account_dir", lambda a: Path("wxid_cal"))
    monkeypatch.setattr(crm_router, "list_promises", lambda a: [])
    monkeypatch.setattr(crm_router, "compute_operation_calendar", lambda *a, **k: {"days": []})
    monkeypatch.setattr(astore, "list_jobs", lambda *a, **k: [get_job(job["id"], root=tmp_path)])
    res = crm_router.api_get_operation_calendar(
        account="wxid_cal", year=2026, month=12, span_months=1
    )
    assert res["automationTasks"][0]["title"] == "周五案例群发（已改）"
    assert res["automationTasks"][0]["scheduledAt"] == pytest.approx(future_ts)


def test_recover_interrupted_sending_run_and_job(tmp_path: Path) -> None:
    acc = "wxid_me"
    upsert_crm_contact(acc, "r1", display_name="张姐", pool="nurture", root=tmp_path)
    created = create_broadcast_job(
        acc, {"filters": {}, "text": "hi", "schedule_mode": "immediate"}, root=tmp_path, now_ts=6000.0
    )
    job = created["job"]
    run_id = job["runs"][0]["id"]
    update_run(run_id, status="sending", operationId="op-1", root=tmp_path)
    update_job(job["id"], status="running", root=tmp_path)
    rec = recover_interrupted_state(account=acc, root=tmp_path)
    assert rec["runsOutcomeUnknown"] == 1
    assert get_run(run_id, root=tmp_path)["status"] == "outcome_unknown"
    assert get_job(job["id"], root=tmp_path)["status"] == "paused"
    assert get_job(job["id"], root=tmp_path)["pausedReason"] == "outcome_unknown"


def test_confirm_rest_cadence_aligns_eta_and_nested_governor_wait(tmp_path: Path) -> None:
    acc = "wxid_rest"
    for i in range(3):
        upsert_crm_contact(acc, f"r{i}", display_name=f"客户{i}", pool="nurture", root=tmp_path)
    save_governor_config(
        acc,
        {
            "interval_min_seconds": 1.0,
            "interval_max_seconds": 1.0,
            "rest_every_n": 2,
            "rest_min_seconds": 100.0,
            "rest_max_seconds": 100.0,
            "quiet_hours_enabled": False,
        },
        root=tmp_path,
    )
    payload = {"filters": {}, "text": "您好{displayName}", "schedule_mode": "immediate"}
    prev = preview_broadcast(acc, payload, root=tmp_path, now_ts=4000.0)
    assert prev["eligibleCount"] == 3
    assert prev["estimatedEndAt"] == pytest.approx(4102.0)

    created = create_broadcast_job(acc, payload, root=tmp_path, now_ts=4000.0)
    job_id = created["job"]["id"]
    confirmed = confirm_broadcast(job_id, root=tmp_path, now_ts=4000.0)
    runs = sorted(confirmed["job"]["runs"], key=lambda r: r["plannedAt"])
    assert [round(r["plannedAt"], 1) for r in runs] == [4000.0, 4001.0, 4102.0]

    # rest_interval_active defer must read nested governor.waitSeconds (not fallback to 5s)
    first_run_id = runs[0]["id"]

    def fake_rest_skip(**kwargs):
        return {
            "ok": False,
            "status": "skipped",
            "code": "rest_interval_active",
            "waitSeconds": 0.0,
            "item": {"state": "skipped"},
            "governor": {"code": "rest_interval_active", "waitSeconds": 240.0},
        }

    res = execute_run(first_run_id, root=tmp_path, now_ts=4000.0, send_fn=fake_rest_skip)
    assert res.get("deferred") is True
    deferred = get_run(first_run_id, root=tmp_path)
    assert deferred["status"] == "scheduled"
    assert deferred["plannedAt"] == pytest.approx(4240.0)
    assert deferred["result"]["waitSeconds"] == pytest.approx(240.0)
    # Confirm job still active and its existing schedule was not altered for the others
    assert get_job(job_id, root=tmp_path)["status"] == "active"
