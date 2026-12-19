from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from wechat_decrypt_tool.api import app
from wechat_decrypt_tool.automation_store import (
    get_friend_auto_config,
    list_enabled_friend_auto_accounts,
    save_friend_auto_config,
)
from wechat_decrypt_tool.message_compose import action_capabilities, compose_message
from wechat_decrypt_tool import wechat_directory as wd
from wechat_decrypt_tool import friend_request_service as fr


def test_phase4_routes_registered() -> None:
    paths = {getattr(r, "path", "") for r in app.routes}
    for expected in (
        "/api/automation/capabilities",
        "/api/automation/directory/groups",
        "/api/automation/directory/groups/{chatroom}/members",
        "/api/automation/directory/contacts",
        "/api/automation/friend-requests/settings",
        "/api/automation/friend-requests/scan",
        "/api/automation/friend-requests/accept",
        "/api/automation/friend-requests/process-now",
    ):
        assert expected in paths


def test_message_compose_all_types_and_validation() -> None:
    r = compose_message("text", "你好")
    assert r["text"] == "你好" and r["messageType"] == "text"

    r = compose_message("emoji", "😂👍")
    assert r["text"] == "😂👍" and r["files"] == []

    r = compose_message("link", "资料 https://example.com/a")
    assert "https://example.com/a" in r["text"]
    with pytest.raises(ValueError):
        compose_message("link", "没有链接")

    r = compose_message("image", "", [r"C:\tmp\a.jpg", r"C:\tmp\b.png"])
    assert len(r["files"]) == 2
    with pytest.raises(ValueError):
        compose_message("image", "", [r"C:\tmp\a.exe"])

    r = compose_message("video", "", [r"C:\tmp\v.mp4"])
    assert r["files"][0].endswith("v.mp4")
    with pytest.raises(ValueError):
        compose_message("video", "", [r"C:\tmp\a.txt"])

    r = compose_message("file", "看文件", [r"C:\tmp\a.pdf"])
    assert r["text"] == "看文件" and len(r["files"]) == 1

    r = compose_message("multi", "图文说明", [r"C:\tmp\a.jpg", r"C:\tmp\b.pdf"])
    assert len(r["files"]) == 2 and r["text"] == "图文说明"

    r = compose_message("mention", "下午好", mention_names=["张三", "@李四"])
    assert r["text"] == "@张三 @李四 下午好"
    with pytest.raises(ValueError):
        compose_message("mention", "hi", mention_names=[])

    r = compose_message("quote", "好的稍后发您", quoted_text="请问报价是多少", quoted_sender="张姐")
    assert r["text"].startswith("【引用 张姐：请问报价是多少】")
    assert r["text"].endswith("好的稍后发您")
    with pytest.raises(ValueError):
        compose_message("quote", "好的", quoted_text="")
    with pytest.raises(ValueError):
        compose_message("unknown", "hi")

    caps = action_capabilities()
    ids = {c["id"] for c in caps}
    assert {"msg_image", "msg_video", "msg_emoji", "msg_quote", "friend_request_accept", "group_directory"} <= ids
    assert any(c["status"] == "not_supported_zero_hook" for c in caps)


def test_wechat_directory_groups_members_and_lookup(tmp_path: Path, monkeypatch) -> None:
    fake_contacts = [
        {
            "username": "12345@chatroom",
            "displayName": "上海油群",
            "remark": "",
            "nickname": "上海油群",
            "alias": "",
            "type": "group",
        },
        {
            "username": "wxid_a",
            "displayName": "张姐",
            "remark": "张姐装修",
            "nickname": "张姐",
            "alias": "13800138000",
            "type": "friend",
        },
        {
            "username": "wxid_b",
            "displayName": "李总",
            "remark": "李总",
            "nickname": "李总",
            "alias": "wxid_liz",
            "type": "friend",
        },
        {
            "username": "filehelper",
            "displayName": "文件传输助手",
            "remark": "",
            "nickname": "文件传输助手",
            "alias": "",
            "type": "system",
        },
    ]
    monkeypatch.setattr(wd, "load_live_contacts", lambda acc: (fake_contacts, "test"))

    groups = wd.list_groups("wxid_me", query="上海")
    assert groups["total"] == 1
    assert groups["items"][0]["username"] == "12345@chatroom"

    found_phone = wd.search_contacts("wxid_me", "13800138000")
    assert [x["username"] for x in found_phone["items"]] == ["wxid_a"]
    found_wxid = wd.search_contacts("wxid_me", "wxid_liz")
    assert [x["username"] for x in found_wxid["items"]] == ["wxid_b"]
    found_remark = wd.search_contacts("wxid_me", "装修")
    assert [x["username"] for x in found_remark["items"]] == ["wxid_a"]
    # 文件传输助手保留为安全试发目标，可被检索
    assert [x["username"] for x in wd.search_contacts("wxid_me", "filehelper")["items"]] == ["filehelper"]

    # group members via fake WCDB realtime
    monkeypatch.setattr(wd, "_account_dir", lambda acc: tmp_path)
    from wechat_decrypt_tool import wcdb_realtime as wr

    class FakeConn:
        handle = 1
        lock = None

    monkeypatch.setattr(wr.WCDB_REALTIME, "ensure_connected", lambda d: FakeConn())
    monkeypatch.setattr(
        wr,
        "get_group_members",
        lambda h, chat: [
            {"username": "wxid_a", "nickname": "张姐"},
            {"username": "wxid_b", "displayName": "李总"},
            {"username": "wxid_a", "nickname": "张姐"},
        ],
    )
    monkeypatch.setattr(wr, "get_group_nicknames", lambda h, chat: {"wxid_a": "张姐装修"})
    mem = wd.list_group_members("wxid_me", "12345@chatroom")
    assert mem["total"] == 2
    by_u = {m["username"]: m for m in mem["members"]}
    assert by_u["wxid_a"]["displayName"] == "张姐装修"
    assert by_u["wxid_b"]["displayName"] == "李总"


def test_friend_request_candidates_scan_and_dry_run(monkeypatch) -> None:
    rect = (0, 0, 2400, 1400)
    lines = [
        {"text": "新的朋友", "x": 900, "y": 60, "w": 160, "h": 36},
        {"text": "张三 请求添加你为朋友", "x": 420, "y": 220, "w": 420, "h": 32},
        {"text": "接受", "x": 1600, "y": 222, "w": 90, "h": 34},
        {"text": "李四 请求添加你为朋友", "x": 420, "y": 320, "w": 420, "h": 32},
        {"text": "通过验证", "x": 1580, "y": 322, "w": 130, "h": 34},
        {"text": "王五", "x": 420, "y": 420, "w": 120, "h": 32},
        {"text": "已添加", "x": 1600, "y": 422, "w": 90, "h": 34},
    ]
    on_page, cands = fr._build_candidates(lines, rect)
    assert on_page is True
    assert len(cands) == 2
    assert cands[0]["buttonText"] == "接受"
    assert "张三" in cands[0]["contextText"]
    assert cands[0]["point"] == [1645, 239]
    assert cands[1]["buttonText"] == "通过验证"
    assert "李四" in cands[1]["contextText"]

    class FakeWin:
        pid = 1
        hwnd = 2

        def to_dict(self):
            return {"pid": 1, "hwnd": 2}

    monkeypatch.setattr(fr, "IS_WINDOWS", True)
    monkeypatch.setattr(fr, "get_governor_config", lambda acc, root=None: {})
    monkeypatch.setattr(fr, "pick_target_window", lambda hwnd=0, pid=0: FakeWin())
    monkeypatch.setattr(fr, "_capture_window_ocr", lambda win, restore_focus=True: (lines, rect))
    res = fr.scan_friend_requests("wxid_me", restore_focus=True)
    assert res["ok"] is True
    assert res["onFriendRequestsPage"] is True
    assert res["candidateCount"] == 2
    assert res["dryRun"] is True

    # Not on page
    monkeypatch.setattr(
        fr,
        "_capture_window_ocr",
        lambda win, restore_focus=True: ([{"text": "微信聊天", "x": 10, "y": 10, "w": 50, "h": 20}], rect),
    )
    res2 = fr.scan_friend_requests("wxid_me")
    assert res2["onFriendRequestsPage"] is False
    assert "新的朋友" in res2["hint"]


def test_friend_request_accept_clicks_with_dedup_and_confirm_gate(monkeypatch) -> None:
    class FakeWin:
        pid = 1
        hwnd = 2

        def to_dict(self):
            return {"pid": 1, "hwnd": 2}

    monkeypatch.setattr(fr, "IS_WINDOWS", True)
    monkeypatch.setattr(fr, "get_governor_config", lambda acc, root=None: {})
    monkeypatch.setattr(fr, "pick_target_window", lambda hwnd=0, pid=0: FakeWin())
    monkeypatch.setattr(fr, "_refresh_contact_insights", lambda acc, root: None)
    monkeypatch.setattr(fr, "time", SimpleNamespace(sleep=lambda s: None, time=time.time))

    # dry-run never clicks
    clicks: list[tuple[int, int]] = []
    monkeypatch.setattr(fr, "click_screen_point", lambda x, y: clicks.append((x, y)))
    monkeypatch.setattr(
        fr,
        "scan_friend_requests",
        lambda acc, root=None, restore_focus=True, _lock_held=False: {
            "ok": True,
            "onFriendRequestsPage": True,
            "candidates": [
                {"buttonText": "接受", "contextText": "张三", "point": [110, 220]},
                {"buttonText": "通过验证", "contextText": "李四", "point": [110, 320]},
            ],
            "candidateCount": 2,
            "dryRun": True,
        },
    )
    dry = fr.accept_friend_requests("wxid_me", max_count=2, confirm=False)
    assert dry["dryRun"] is True and dry["acceptedCount"] == 0 and clicks == []

    # confirm: first scan two candidates, second scan one, third scan none
    scans = [
        {
            "ok": True,
            "onFriendRequestsPage": True,
            "candidates": [
                {"buttonText": "接受", "contextText": "张三", "point": [110, 220]},
                {"buttonText": "通过验证", "contextText": "李四", "point": [110, 320]},
            ],
        },
        {
            "ok": True,
            "onFriendRequestsPage": True,
            "candidates": [
                {"buttonText": "通过验证", "contextText": "李四", "point": [110, 320]},
            ],
        },
        {"ok": True, "onFriendRequestsPage": True, "candidates": []},
    ]

    calls = {"n": 0}

    def fake_scan(acc, root=None, restore_focus=True, _lock_held=False):
        idx = min(calls["n"], len(scans) - 1)
        calls["n"] += 1
        return scans[idx]

    monkeypatch.setattr(fr, "scan_friend_requests", fake_scan)
    res = fr.accept_friend_requests("wxid_me", max_count=3, confirm=True)
    assert res["acceptedCount"] == 2
    assert clicks == [(110, 220), (110, 320)]
    assert [a["contextText"] for a in res["accepted"]] == ["张三", "李四"]


def test_friend_auto_config_and_background_loop(tmp_path: Path, monkeypatch) -> None:
    acc = "wxid_friend_auto"
    default = get_friend_auto_config(acc, root=tmp_path)
    assert default["enabled"] is False
    assert list_enabled_friend_auto_accounts(root=tmp_path) == []

    saved = save_friend_auto_config(
        acc, {"enabled": True, "interval_seconds": 10, "max_per_round": 2, "idle_seconds": 0}, root=tmp_path
    )
    assert saved["enabled"] is True and saved["max_per_round"] == 2
    assert list_enabled_friend_auto_accounts(root=tmp_path) == [acc]

    monkeypatch.setattr(fr._AUTO_LOCK.__class__, "__enter__", lambda self: self) if False else None
    fr._LAST_AUTO_SCAN.clear()
    monkeypatch.setattr(
        fr,
        "scan_friend_requests",
        lambda acc, root=None, restore_focus=True, _lock_held=False: {
            "ok": True,
            "onFriendRequestsPage": True,
            "candidates": [{"buttonText": "接受", "contextText": "张三", "point": [1, 2]}],
            "candidateCount": 1,
        },
    )
    accepted_calls: list[dict] = []
    monkeypatch.setattr(
        fr,
        "accept_friend_requests",
        lambda acc, max_count=3, confirm=False, root=None: (
            accepted_calls.append({"acc": acc, "max_count": max_count, "confirm": confirm})
            or {"ok": True, "accepted": [{"contextText": "张三"}], "acceptedCount": 1}
        ),
    )
    results = fr.process_friend_auto_accounts(now_ts=1000.0, root=tmp_path)
    assert len(results) == 1 and results[0]["acceptedCount"] == 1
    assert accepted_calls == [{"acc": acc, "max_count": 2, "confirm": True}]

    # interval throttle: second call within 10s is skipped silently
    accepted_calls.clear()
    results2 = fr.process_friend_auto_accounts(now_ts=1005.0, root=tmp_path)
    assert results2 == [] and accepted_calls == []

    # idle gate blocks when user is active
    fr._LAST_AUTO_SCAN.clear()
    save_friend_auto_config(acc, {"idle_seconds": 10}, root=tmp_path)
    import wechat_decrypt_tool.wechat_sender as ws

    monkeypatch.setattr(ws, "get_idle_seconds", lambda: 1.0)
    results3 = fr.process_friend_auto_accounts(now_ts=2000.0, root=tmp_path)
    assert results3 and results3[0]["skipped"] is True
    assert results3[0]["reason"] == "user_active_idle_gate"

    # send_in_progress skip from scanner is surfaced as a skipped round
    fr._LAST_AUTO_SCAN.clear()
    save_friend_auto_config(acc, {"idle_seconds": 0, "interval_seconds": 10}, root=tmp_path)
    monkeypatch.setattr(
        fr,
        "scan_friend_requests",
        lambda acc, root=None, restore_focus=True, _lock_held=False: {
            "ok": True,
            "skipped": True,
            "reason": "send_in_progress",
            "onFriendRequestsPage": False,
            "candidates": [],
            "candidateCount": 0,
        },
    )
    results4 = fr.process_friend_auto_accounts(now_ts=3000.0, root=tmp_path)
    assert results4 and results4[0]["skipped"] is True
    assert results4[0]["reason"] == "send_in_progress"


def test_dispatch_compose_route_validation() -> None:
    # Verify the send route composes message_type and validates bad payloads via HTTPException.
    from fastapi import HTTPException

    from wechat_decrypt_tool.routers import automation as ar
    import wechat_decrypt_tool.wechat_sender as ws

    captured = {}

    def fake_send(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "status": "success", "item": {"state": "accepted"}, "message": "ok"}

    orig = ws.send_via_gateway
    ws.send_via_gateway = fake_send
    try:
        res = asyncio.run(
            ar.api_automation_send(
                ar.AutomationSendRequest(
                    account="",
                    target_username="filehelper",
                    search_key="文件传输助手",
                    expect_title="文件传输助手",
                    message_type="mention",
                    mention_names=["张三"],
                    text="下午好",
                    manual=True,
                )
            )
        )
        assert res["ok"] is True
        assert captured["text"] == "@张三 下午好"
        assert res["messageType"] == "mention"

        with pytest.raises(HTTPException) as ei:
            asyncio.run(
                ar.api_automation_send(
                    ar.AutomationSendRequest(
                        account="",
                        target_username="filehelper",
                        message_type="link",
                        text="not-a-url",
                    )
                )
            )
        assert ei.value.status_code == 400
    finally:
        ws.send_via_gateway = orig


def test_friend_request_page_guard_button_region_and_nonblocking_lock(monkeypatch) -> None:
    rect = (0, 0, 2400, 1400)

    # 1. Ordinary chat messages / dialogs with 接受 / 同意 / 通过 but no top header must be rejected
    lines_no_header = [
        {"text": "小明：我同意", "x": 1600, "y": 220, "w": 80, "h": 32},
        {"text": "接受", "x": 1650, "y": 320, "w": 80, "h": 32},
        {"text": "通过", "x": 1650, "y": 420, "w": 80, "h": 32},
    ]
    on_page, cands = fr._build_candidates(lines_no_header, rect)
    assert on_page is False and cands == []

    # 2. Header 新的朋友 exists but not in the top guard zone -> reject everything
    lines_header_bottom = [
        {"text": "新的朋友", "x": 900, "y": 1000, "w": 160, "h": 36},
        {"text": "张三 请求添加你为朋友", "x": 420, "y": 220, "w": 420, "h": 32},
        {"text": "接受", "x": 1600, "y": 222, "w": 90, "h": 34},
    ]
    on_page, cands = fr._build_candidates(lines_header_bottom, rect)
    assert on_page is False and cands == []

    # 3. Top header present: only exact 接受/通过验证/前往验证 in right-side region count
    lines_guard = [
        {"text": "新的朋友", "x": 900, "y": 60, "w": 160, "h": 36},
        {"text": "张三 请求添加你为朋友", "x": 420, "y": 220, "w": 420, "h": 32},
        {"text": "接受", "x": 1600, "y": 222, "w": 90, "h": 34},  # valid right side
        {"text": "同意", "x": 1700, "y": 300, "w": 90, "h": 34},  # generic word -> ignored
        {"text": "通过", "x": 1700, "y": 380, "w": 90, "h": 34},  # generic word -> ignored
        {"text": "接受", "x": 300, "y": 460, "w": 90, "h": 34},  # left side -> ignored
        {"text": "李四 请求添加你为朋友", "x": 420, "y": 540, "w": 420, "h": 32},
        {"text": "前往验证", "x": 1600, "y": 542, "w": 130, "h": 34},  # valid keyword
    ]
    on_page, cands = fr._build_candidates(lines_guard, rect)
    assert on_page is True
    assert [c["buttonText"] for c in cands] == ["接受", "前往验证"]
    assert cands[0]["point"] == [1645, 239]

    # 4. Non-blocking send lock: while a send holds _DESKTOP_SEND_LOCK, scan skips without capturing
    class FakeWin:
        pid = 1
        hwnd = 2

        def to_dict(self):
            return {"pid": 1, "hwnd": 2}

    monkeypatch.setattr(fr, "IS_WINDOWS", True)
    monkeypatch.setattr(fr, "get_governor_config", lambda acc, root=None: {})
    monkeypatch.setattr(fr, "pick_target_window", lambda hwnd=0, pid=0: FakeWin())
    capture_calls = {"n": 0}

    def fake_capture(win, restore_focus=True):
        capture_calls["n"] += 1
        return lines_guard, rect

    monkeypatch.setattr(fr, "_capture_window_ocr", fake_capture)
    acquired = fr._DESKTOP_SEND_LOCK.acquire(blocking=False)
    assert acquired is True
    try:
        skipped = fr.scan_friend_requests("wxid_me")
    finally:
        fr._DESKTOP_SEND_LOCK.release()
    assert skipped["ok"] is True
    assert skipped["skipped"] is True
    assert skipped["reason"] == "send_in_progress"
    assert skipped["candidates"] == []
    assert capture_calls["n"] == 0

    # Without contention the scan proceeds and returns guarded candidates
    res = fr.scan_friend_requests("wxid_me")
    assert res["ok"] is True and res.get("skipped") is None
    assert res["onFriendRequestsPage"] is True
    assert [c["buttonText"] for c in res["candidates"]] == ["接受", "前往验证"]
    assert capture_calls["n"] == 1
