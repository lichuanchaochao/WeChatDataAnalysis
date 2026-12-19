from __future__ import annotations

import time
from pathlib import Path

import pytest

from wechat_decrypt_tool.ai.service import AIService
from wechat_decrypt_tool.ai.storage import AIStore
from wechat_decrypt_tool.automation_audience import resolve_audience
from wechat_decrypt_tool.automation_store import (
    add_auto_reply_takeover,
    get_job,
    list_runs,
    save_governor_config,
)
from wechat_decrypt_tool.broadcast_service import (
    confirm_broadcast,
    create_broadcast_job,
    execute_run,
    preview_broadcast,
)
from wechat_decrypt_tool.crm_store import (
    set_contact_snooze,
    upsert_crm_contact,
)
from wechat_decrypt_tool.routers import ai as ai_router


def test_ai_task_route_accepts_broadcast_variant(tmp_path: Path, monkeypatch) -> None:
    service = AIService(AIStore(tmp_path))
    monkeypatch.setattr(ai_router, "get_ai_service", lambda: service)

    saved = ai_router.save_task_routes(
        {
            "broadcast_variant": "__local__",
            "crm_classify": "__cloud__",
            "not_a_real_task": "__local__",
        }
    )
    assert saved["status"] == "success"
    saved_routes = saved["task_routes"]
    assert saved_routes["broadcast_variant"] == "__local__"
    assert saved_routes["crm_classify"] == "__cloud__"
    assert "not_a_real_task" not in saved_routes
    loaded = ai_router.get_task_routes()
    loaded_routes = loaded["task_routes"]
    assert loaded_routes["broadcast_variant"] == "__local__"
    assert loaded_routes["crm_classify"] == "__cloud__"
    assert "not_a_real_task" not in loaded_routes


def test_resolve_audience_explicit_groups_opt_in_and_only_group_scope(tmp_path: Path) -> None:
    acc = "wxid_phase4c_groups"
    upsert_crm_contact(acc, "crm_friend", display_name="老客户", pool="nurture", root=tmp_path)
    upsert_crm_contact(
        acc, "crm_grp@chatroom", display_name="CRM群", pool="nurture", root=tmp_path
    )
    add_auto_reply_takeover(acc, "take_grp@chatroom", reason="redline", root=tmp_path)
    set_contact_snooze(acc, "snooze_grp@chatroom", days=2, root=tmp_path)

    # CRM group contacts remain excluded unless include_groups is true
    default_aud = resolve_audience(acc, {}, root=tmp_path, now_ts=2000.0)
    assert [x["username"] for x in default_aud["eligible"]] == ["crm_friend"]

    # Explicit groups opt into group targets, and without contact filters act as groups-only scope
    aud = resolve_audience(
        acc,
        {
            "include_groups": False,
            "groups": [
                {"username": "ok_grp@chatroom", "displayName": "运营群"},
                {"username": "ok_grp@chatroom", "displayName": "重复群"},
                {"username": "take_grp@chatroom", "displayName": "人工接管群"},
                {"username": "snooze_grp@chatroom", "displayName": "静默冷却群"},
            ],
        },
        root=tmp_path,
        now_ts=2000.0,
    )
    assert [(x["username"], x["displayName"], x["type"]) for x in aud["eligible"]] == [
        ("ok_grp@chatroom", "运营群", "group")
    ]
    skipped = {s["username"]: s["skipReason"] for s in aud["skipped"]}
    assert skipped["take_grp@chatroom"] == "human_takeover"
    assert skipped["snooze_grp@chatroom"] == "snoozed"
    assert "crm_friend" not in skipped

    # Combining a contact filter + explicit groups returns the filtered CRM contacts union groups
    aud_union = resolve_audience(
        acc,
        {
            "pools": ["nurture"],
            "include_groups": True,
            "groups": [{"username": "ok_grp@chatroom", "displayName": "运营群"}],
        },
        root=tmp_path,
        now_ts=2000.0,
    )
    assert {x["username"] for x in aud_union["eligible"]} == {
        "crm_friend",
        "crm_grp@chatroom",
        "ok_grp@chatroom",
    }


def test_broadcast_group_target_preview_confirm_execute_and_quoted_files(tmp_path: Path) -> None:
    acc = "wxid_phase4c_broadcast"
    save_governor_config(
        acc,
        {
            "interval_min_seconds": 1.0,
            "interval_max_seconds": 1.0,
            "rest_every_n": 0,
            "quiet_hours_enabled": False,
            "failure_pause_threshold": 3,
        },
        root=tmp_path,
    )
    file_path = tmp_path / "报价 单.pdf"
    file_path.write_bytes(b"pdf-demo")
    payload = {
        "title": "群聊定向群发",
        "filters": {"groups": [{"username": "ops_grp@chatroom", "displayName": "运营群"}]},
        "text": "{displayName}您好，这是本周资料。",
        "files": [f'  "{file_path}"  ', f" '{file_path}' "],
        "ai_variant_enabled": False,
        "schedule_mode": "immediate",
    }

    prev = preview_broadcast(acc, payload, root=tmp_path, now_ts=2000.0)
    assert prev["eligibleCount"] == 1
    assert prev["skippedCount"] == 0
    assert prev["targetTypeCounts"] == {"friend": 0, "group": 1}
    assert prev["variantStats"] == {"ai": 0, "template": 1, "manual": 0, "total": 1}
    assert prev["preview"][0]["type"] == "group"
    assert prev["preview"][0]["renderedText"] == "运营群您好，这是本周资料。"

    prev_ai = preview_broadcast(
        acc,
        {**payload, "ai_variant_enabled": True},
        root=tmp_path,
        now_ts=2000.0,
        variant_fn=lambda text, target: text + "（微调）",
    )
    assert prev_ai["variantStats"]["ai"] == 1 and prev_ai["variantStats"]["template"] == 0

    created = create_broadcast_job(acc, payload, root=tmp_path, now_ts=2000.0)
    job = created["job"]
    assert job["config"]["files"] == [str(file_path)]
    assert job["config"]["filters"]["groups"] == [
        {"username": "ops_grp@chatroom", "displayName": "运营群"}
    ]

    confirmed = confirm_broadcast(job["id"], root=tmp_path, now_ts=2000.0)
    assert confirmed["scheduledCount"] == 1
    run = list_runs(job["id"], root=tmp_path)[0]
    assert run["status"] == "scheduled"
    assert run["target"]["type"] == "group"

    calls: list[dict] = []

    def fake_send(**kwargs):
        calls.append(kwargs)
        return {
            "ok": True,
            "status": "success",
            "item": {"state": "accepted"},
            "message": "accepted",
        }

    res = execute_run(run["id"], root=tmp_path, now_ts=confirmed["job"]["nextRunAt"], send_fn=fake_send)
    assert res["sent"] is True
    assert len(calls) == 1
    call = calls[0]
    assert call["target_username"] == "ops_grp@chatroom"
    assert call["search_key"] == "运营群"
    assert call["expect_title"] == "运营群"
    assert call["text"] == "运营群您好，这是本周资料。"
    assert call["files"] == [str(file_path)]
    assert call["manual"] is False
    assert call["bypass_quiet"] is False
    assert call["wait_idle"] is True
    assert get_job(job["id"], root=tmp_path)["status"] == "completed"
