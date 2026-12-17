from __future__ import annotations

from pathlib import Path

from wechat_decrypt_tool.crm_store import (
    CUSTOMER_POOLS,
    JOURNEY_STAGES,
    add_memory,
    batch_assign_pool,
    bucket_silent_days,
    build_handoff_pack,
    compute_weekly_review,
    create_content_asset,
    delete_crm_contact,
    detect_redlines,
    get_active_snooze_map,
    get_crm_contact,
    get_guardrails,
    get_recent_touch_counts,
    get_silent_rules,
    is_non_customer_account,
    list_content_assets,
    list_crm_contacts,
    list_memories,
    record_touch_log,
    save_guardrails,
    save_silent_rules,
    score_nba_candidate,
    set_contact_snooze,
    split_into_human_bubbles,
    strip_forbidden_opening_phrases,
    update_memory_status,
    upsert_crm_contact,
)


def test_crm_pools_stages_and_milestones(tmp_path: Path) -> None:
    assert len(CUSTOMER_POOLS) == 7
    assert len(JOURNEY_STAGES) == 6

    c = upsert_crm_contact(
        "wxid_me",
        "wxid_zhang",
        display_name="张姐",
        pool="nurture",
        journey_stage="quoted",
        tags=["89平刚需", "怕甲醛"],
        milestone_text="10月底交房",
        milestone_date="2026-12-25",
        root=tmp_path,
    )
    assert c["pool"] == "nurture"
    assert c["journeyStage"] == "quoted"
    assert c["tags"] == ["89平刚需", "怕甲醛"]
    assert c["milestoneText"] == "10月底交房"
    assert get_crm_contact("wxid_me", "wxid_zhang", root=tmp_path)["displayName"] == "张姐"

    updated = batch_assign_pool(
        "wxid_me",
        [{"username": "wxid_mom", "displayName": "老妈"}],
        "acquaintance",
        root=tmp_path,
    )
    assert updated == 1
    assert len(list_crm_contacts("wxid_me", pool="acquaintance", root=tmp_path)) == 1


def test_silent_bucketing_redlines_and_bubbles(tmp_path: Path) -> None:
    now = 1800000000
    assert bucket_silent_days(now - 5 * 86400, now_ts=now)[1] == ""
    assert bucket_silent_days(now - 16 * 86400, now_ts=now)[1] == "15d"
    assert bucket_silent_days(now - 35 * 86400, now_ts=now)[1] == "30d"
    assert bucket_silent_days(now - 65 * 86400, now_ts=now)[1] == "60d"
    assert bucket_silent_days(now - 95 * 86400, now_ts=now)[1] == "90d"
    assert bucket_silent_days(now - 200 * 86400, now_ts=now)[1] == "180d"

    g = save_guardrails("wxid_me", price_floor_rule="底价8000", forbidden_promises="不承诺保底", root=tmp_path)
    assert g["priceFloorRule"] == "底价8000"
    assert len(get_guardrails("wxid_me", root=tmp_path)["handoffTriggers"]) >= 5

    hits = detect_redlines(
        [{"is_self": False, "text": "我想明天过去看看，顺便问下定金怎么付，能签合同吗？"}],
        g,
        knowledge_hit=False,
    )
    hit_ids = {h["id"] for h in hits}
    assert "meetup" in hit_ids
    assert "payment" in hit_ids
    assert "contract" in hit_ids
    assert "kb_miss" in hit_ids

    bubbles = split_into_human_bubbles("我看下您上次发的户型图。卫生间闭水和窗边渗水最容易漏。我整理了一份清单发您？")
    assert 2 <= len(bubbles) <= 3


def test_crm_and_playbook_routes_registered() -> None:
    from wechat_decrypt_tool.api import app

    paths = {getattr(route, "path", "") for route in app.routes}
    assert "/api/crm/workspace" in paths
    assert "/api/crm/today-nba" in paths
    assert "/api/crm/silent-radar" in paths
    assert "/api/crm/contacts/{username}" in paths
    assert "/api/crm/contacts/batch-delete" in paths
    assert "/api/crm/silent-rules" in paths
    assert "/api/ai/task-routes" in paths
    assert "/api/ai/local-models/catalog" in paths
    assert "/api/ai/local-models/pull" in paths
    assert "/api/chat/trash" in paths
    assert "/api/crm/contacts/{username}/snooze" in paths
    assert "/api/crm/contacts/{username}/ai-classify" in paths
    assert "/api/crm/contacts/{username}/icebreaker" in paths
    assert "/api/crm/memories" in paths
    assert "/api/crm/memories/{memory_id}" in paths
    assert "/api/crm/memories/{username}/extract" in paths
    assert "/api/crm/content-assets" in paths
    assert "/api/crm/touch-logs" in paths
    assert "/api/crm/weekly-review" in paths
    assert "/api/crm/guardrails" in paths
    assert "/api/knowledge/bases/{base_id}/extract-from-chats" in paths


def test_p0_hard_isolation_snooze_and_freq_cap(tmp_path: Path) -> None:
    now = 1800000000
    g = get_guardrails("wxid_me", root=tmp_path)
    msgs = [{"is_self": False, "text": "价格能再发我看看吗", "time": now - 3600, "anchor": "a1"}]

    # 勿扰池与熟人池必须硬隔离（0 推荐）
    for iso_pool in ("dnd", "acquaintance"):
        c = upsert_crm_contact("wxid_me", f"u_{iso_pool}", display_name="亲友", pool=iso_pool, root=tmp_path)
        assert (
            score_nba_candidate(
                username=c["username"],
                display_name="亲友",
                avatar="",
                crm_contact=c,
                recent_messages=msgs,
                confirmed_memories=[],
                promises=[],
                guardrails=g,
                snooze_info=None,
                touches_last_7d=0,
                now_ts=now,
            )
            is None
        )

    # 稍后提醒冷却期必须屏蔽推荐
    c_normal = upsert_crm_contact("wxid_me", "u_normal", display_name="客户A", pool="nurture", root=tmp_path)
    snz = set_contact_snooze("wxid_me", "u_normal", days=7, reason="下周再聊", now_ts=now, root=tmp_path)
    assert "u_normal" in get_active_snooze_map("wxid_me", now_ts=now + 60, root=tmp_path)
    assert (
        score_nba_candidate(
            username="u_normal",
            display_name="客户A",
            avatar="",
            crm_contact=c_normal,
            recent_messages=msgs,
            confirmed_memories=[],
            promises=[],
            guardrails=g,
            snooze_info=snz,
            touches_last_7d=0,
            now_ts=now + 60,
        )
        is None
    )

    # 频控安全阀：近 7 天已主动触达 >=2 次且最后是我方发，不再骚扰
    self_msgs = [{"is_self": True, "text": "张姐发您参考下", "time": now - 20 * 86400, "anchor": "a2"}]
    assert (
        score_nba_candidate(
            username="u_normal",
            display_name="客户A",
            avatar="",
            crm_contact=c_normal,
            recent_messages=self_msgs,
            confirmed_memories=[],
            promises=[],
            guardrails=g,
            snooze_info=None,
            touches_last_7d=2,
            now_ts=now,
        )
        is None
    )


def test_p0_five_memories_confirm_workflow_and_forbidden_intercept(tmp_path: Path) -> None:
    m1 = add_memory(
        "wxid_me",
        "wxid_zhang",
        category="time_anchor",
        content="年底交房",
        quote="我们12月底交房",
        target_date="2026-12-25",
        status="pending_confirm",
        root=tmp_path,
    )
    assert m1["status"] == "pending_confirm"
    assert m1["calcNote"]  # 动态算日子倒计时

    assert len(list_memories("wxid_me", username="wxid_zhang", status="confirmed", root=tmp_path)) == 0
    m1_ok = update_memory_status(m1["id"], status="confirmed", root=tmp_path)
    assert m1_ok is not None and m1_ok["status"] == "confirmed"
    assert len(list_memories("wxid_me", username="wxid_zhang", status="confirmed", root=tmp_path)) == 1

    # 代码级禁句硬拦截
    cleaned, intercepted = strip_forbidden_opening_phrases(
        ["在吗，最近考虑得怎么样了？", "最近有优惠活动，我把避坑清单发您"]
    )
    assert "在吗" in intercepted
    assert "考虑得怎么样" in intercepted
    assert all("在吗" not in b for b in cleaned)


def test_p0_handoff_pack_content_assets_and_honest_weekly_review(tmp_path: Path) -> None:
    g = get_guardrails("wxid_me", root=tmp_path)
    msgs = [{"is_self": False, "text": "你们上次说好的怎么还没弄好，我要投诉退款！", "time": 1800000000, "anchor": "a9"}]
    redlines = detect_redlines(msgs, g)
    pack = build_handoff_pack(
        username="wxid_vip",
        display_name="李总",
        recent_messages=msgs,
        redlines=redlines,
        confirmed_memories=[{"category": "taboo", "content": "不喜欢发长语音"}],
        active_promises=[{"status": "active", "content": "周五前发修改方案"}],
    )
    assert pack is not None
    assert pack["required"] is True
    assert "不喜欢发长语音" in pack["taboos"]
    assert "周五前发修改方案" in pack["unfulfilledPromises"]
    assert pack["suggestedHumanFirstLine"]

    # 内容资产低命中淘汰（>=5次使用且回复率 <10%）+ 周复盘诚实口径
    asset = create_content_asset("wxid_me", title="旧群发模板", body="发您一份资料", channel="1v1", root=tmp_path)
    for i in range(5):
        record_touch_log(
            "wxid_me",
            f"u_{i}",
            display_name=f"客户{i}",
            asset_id=asset["id"],
            outcome="sent",
            redline_hit=(i == 0),
            root=tmp_path,
        )
    record_touch_log("wxid_me", "u_rej", display_name="客户R", outcome="rejected", reject_reason="wrong_timing", root=tmp_path)

    assets = list_content_assets("wxid_me", root=tmp_path)
    assert assets[0]["usedCount"] == 5
    assert assets[0]["shouldRetire"] is True
    assert get_recent_touch_counts("wxid_me", root=tmp_path)["u_0"] == 1

    review = compute_weekly_review("wxid_me", days=7, root=tmp_path)
    assert review["metrics"]["sentCount"] == 5
    assert review["metrics"]["rejectedCount"] == 1
    assert review["metrics"]["redlineInterceptCount"] == 1
    assert "unknown" in review["metrics"]["deleteRate"]
    assert "unknown" in review["metrics"]["closedRevenue"]
    assert review["rejectBreakdown"].get("wrong_timing") == 1
    assert len(review["lowHitAssets"]) == 1


def test_p0_delete_contact_non_customer_filter_classify_prompt_and_silent_rules(tmp_path: Path) -> None:
    assert is_non_customer_account("filehelper", "文件传输助手") is True
    assert is_non_customer_account("gh_12345678", "招商银行信用卡") is True
    assert is_non_customer_account("wxid_realcustomer", "张总") is False

    upsert_crm_contact("wxid_me", "wxid_wrong", display_name="配错的人", pool="nurture", root=tmp_path)
    assert get_crm_contact("wxid_me", "wxid_wrong", root=tmp_path) is not None
    delete_crm_contact("wxid_me", "wxid_wrong", root=tmp_path)
    assert get_crm_contact("wxid_me", "wxid_wrong", root=tmp_path) is None

    g = save_guardrails(
        "wxid_me",
        price_floor_rule="底价8000",
        forbidden_promises="不承诺保底",
        classify_prompt="自定义分层规则：{today} {display_name}",
        root=tmp_path,
    )
    assert g["classifyPrompt"] == "自定义分层规则：{today} {display_name}"
    assert g["defaultClassifyPrompt"]

    cfg = get_silent_rules("wxid_me", root=tmp_path)
    assert cfg["masterEnabled"] is True
    assert len(cfg["rules"]) >= 9
    saved_cfg = save_silent_rules(
        "wxid_me",
        master_enabled=False,
        rules=[{"id": "2h", "label": "沉默 2 小时", "minutes": 120, "enabled": True, "strategy": "补资料"}],
        root=tmp_path,
    )
    assert saved_cfg["masterEnabled"] is False
    assert saved_cfg["rules"][0]["minutes"] == 120


def test_p0_opencode_session_header_and_chat_trash_lifecycle(tmp_path: Path) -> None:
    from wechat_decrypt_tool.ai.providers import _opencode_headers
    from wechat_decrypt_tool.trash_store import (
        get_cleared_before_ts,
        get_hidden_session_usernames,
        list_trash_items,
        purge_trash_item,
        restore_session,
        trash_session,
    )

    h = _opencode_headers({"id": "p1", "provider": "opencode_go", "base_url": "https://opencode.ai/zen/go/v1"})
    assert h.get("x-opencode-session") == "wda-session-p1"
    assert _opencode_headers({"id": "p2", "provider": "deepseek", "base_url": "https://api.deepseek.com/v1"}) == {}

    # 1. 软删除并勾选清空聊天信息
    t1 = trash_session("wxid_me", "12345@chatroom", display_name="已退群", is_group=True, clear_messages=True, now_ts=1700000100, root=tmp_path)
    assert t1["clearMessages"] is True
    assert "12345@chatroom" in get_hidden_session_usernames("wxid_me", root=tmp_path)
    assert len(list_trash_items("wxid_me", root=tmp_path)) == 1

    # 2. 仅恢复联系人、不恢复聊天记录 -> 保留水位线隐藏旧消息
    r1 = restore_session("wxid_me", "12345@chatroom", restore_messages=False, now_ts=1700000200, root=tmp_path)
    assert r1 is not None and r1["status"] == "restored_cleared"
    assert "12345@chatroom" not in get_hidden_session_usernames("wxid_me", root=tmp_path)
    assert get_cleared_before_ts("wxid_me", "12345@chatroom", root=tmp_path) == 1700000100

    # 3. 再次移入回收站并勾选「同时恢复聊天记录」-> 水位线清零，完整恢复
    trash_session("wxid_me", "12345@chatroom", clear_messages=True, now_ts=1700000300, root=tmp_path)
    r2 = restore_session("wxid_me", "12345@chatroom", restore_messages=True, now_ts=1700000400, root=tmp_path)
    assert r2 is not None and r2["status"] == "restored_full"
    assert get_cleared_before_ts("wxid_me", "12345@chatroom", root=tmp_path) == 0

    # 4. 移出回收站（保持隐藏）
    trash_session("wxid_me", "u_bye", display_name="测试人", clear_messages=False, now_ts=1700000500, root=tmp_path)
    assert purge_trash_item("wxid_me", "u_bye", root=tmp_path) is True
    assert len(list_trash_items("wxid_me", root=tmp_path)) == 0
    assert "u_bye" in get_hidden_session_usernames("wxid_me", root=tmp_path)


def test_p0_journey_sops_due_tasks_and_operation_calendar(tmp_path: Path) -> None:
    from datetime import datetime
    from wechat_decrypt_tool.api import app
    from wechat_decrypt_tool.crm_store import (
        complete_journey_step,
        compute_journey_due_tasks,
        compute_operation_calendar,
        get_journey_sops,
        list_completed_journey_steps,
        save_journey_sops,
    )

    paths = {getattr(r, "path", "") for r in app.routes}
    assert "/api/crm/journey-sops" in paths
    assert "/api/crm/journey-steps/complete" in paths
    assert "/api/crm/calendar" in paths

    # 1. 默认旅途 SOP 模板与自定义保存
    default_sops = get_journey_sops("wxid_me", root=tmp_path)
    assert "new_icebreak" in default_sops
    assert len(default_sops["new_icebreak"]) >= 2

    saved_sops = save_journey_sops(
        "wxid_me",
        {
            "new_icebreak": [
                {"id": "s0", "dayOffset": 0, "title": "首日问候", "content": "您好，发您一份资料"},
                {"id": "s3", "dayOffset": 3, "title": "3天后案例", "content": "分享一个同户型案例"},
            ]
        },
        root=tmp_path,
    )
    assert len(saved_sops["new_icebreak"]) == 2
    assert saved_sops["new_icebreak"][0]["title"] == "首日问候"

    # 2. 建档 2 个客户：一个培育池（应触发），一个勿扰池（必须硬隔离不触发）
    base_ts = int(datetime(2026, 12, 10, 10, 0, 0).timestamp())
    now_ts = int(datetime(2026, 12, 12, 10, 0, 0).timestamp())  # 进入阶段后第 2 天 -> s0(D+0) 到期，s3(D+3) 在 12-13 到期
    c1 = upsert_crm_contact(
        "wxid_me",
        "wxid_cust1",
        display_name="张姐",
        pool="nurture",
        journey_stage="new_icebreak",
        milestone_text="交房验房",
        milestone_date="2026-12-20",
        root=tmp_path,
    )
    assert c1["stageEnteredAt"] > 0

    upsert_crm_contact(
        "wxid_me",
        "wxid_dnd",
        display_name="勿扰老王",
        pool="dnd",
        journey_stage="new_icebreak",
        root=tmp_path,
    )

    # 调整 stage_entered_at 为 base_ts 以便确定性验证到期计算
    from wechat_decrypt_tool.crm_store import _connect
    with _connect(tmp_path) as conn:
        conn.execute(
            "UPDATE crm_contacts SET stage_entered_at = ? WHERE account = ? AND username IN (?, ?)",
            (base_ts, "wxid_me", "wxid_cust1", "wxid_dnd"),
        )
        conn.commit()

    due = compute_journey_due_tasks("wxid_me", now_ts=now_ts, root=tmp_path)
    assert len(due) == 1
    assert due[0]["username"] == "wxid_cust1"
    assert due[0]["stepId"] == "s0"

    # 3. 标记 s0 完成 -> s0 不再出现，已完列表包含 s0
    complete_journey_step("wxid_me", "wxid_cust1", "new_icebreak", "s0", now_ts=now_ts, root=tmp_path)
    done_keys = list_completed_journey_steps("wxid_me", root=tmp_path)
    assert ("wxid_cust1", "new_icebreak", "s0") in done_keys
    assert compute_journey_due_tasks("wxid_me", now_ts=now_ts, root=tmp_path) == []

    # 4. 运营日历应聚合 2026-12-13 的 s3 旅途步骤 + 2026-12-20 的关键日子 + 承诺
    cal = compute_operation_calendar(
        "wxid_me",
        year=2026,
        month=12,
        promises=[{"username": "wxid_cust1", "displayName": "张姐", "status": "active", "dueText": "2026-12-15", "content": "发报价单"}],
        root=tmp_path,
    )
    assert cal["year"] == 2026 and cal["month"] == 12
    ev_by_date = cal["eventsByDate"]
    assert any(e["type"] == "journey_sop" and e["stepId"] == "s3" for e in ev_by_date.get("2026-12-13", []))
    assert any(e["type"] == "milestone" and "交房验房" in e["title"] for e in ev_by_date.get("2026-12-20", []))
    assert any(e["type"] == "promise" and "发报价单" in e["title"] for e in ev_by_date.get("2026-12-15", []))

    # 5. 180天（6个月）运营日历应跨年聚合未来 6 个月事件
    cal180 = compute_operation_calendar(
        "wxid_me",
        year=2026,
        month=12,
        span_months=6,
        promises=[{"username": "wxid_cust1", "displayName": "张姐", "status": "active", "dueText": "2027-03-10", "content": "春季复购回访"}],
        root=tmp_path,
    )
    assert cal180["spanMonths"] == 6
    assert len(cal180["months"]) == 6
    assert any(e["type"] == "promise" and "春季复购回访" in e["title"] for e in cal180["eventsByDate"].get("2027-03-10", []))

