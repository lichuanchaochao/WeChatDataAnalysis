from __future__ import annotations

from pathlib import Path

from wechat_decrypt_tool.crm_store import (
    CUSTOMER_POOLS,
    JOURNEY_STAGES,
    batch_assign_pool,
    bucket_silent_days,
    detect_redlines,
    get_crm_contact,
    get_guardrails,
    list_crm_contacts,
    save_guardrails,
    split_into_human_bubbles,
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
    assert "/api/crm/silent-radar" in paths
    assert "/api/crm/contacts/{username}" in paths
    assert "/api/crm/contacts/{username}/ai-classify" in paths
    assert "/api/crm/contacts/{username}/icebreaker" in paths
    assert "/api/crm/guardrails" in paths
    assert "/api/knowledge/bases/{base_id}/extract-from-chats" in paths
