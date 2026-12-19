from __future__ import annotations

import asyncio
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from wechat_decrypt_tool.api import app
from wechat_decrypt_tool.automation_store import (
    get_friend_auto_config,
    list_enabled_friend_auto_accounts,
    save_friend_auto_config,
    save_journey_auto_config,
)
from wechat_decrypt_tool.message_compose import (
    action_capabilities,
    clean_file_path,
    compose_message,
)
from wechat_decrypt_tool import wechat_directory as wd
from wechat_decrypt_tool import friend_request_service as fr


def test_phase4_routes_registered() -> None:
    paths = {getattr(r, "path", "") for r in app.routes}
    for expected in (
        "/api/automation/capabilities",
        "/api/automation/directory/groups",
        "/api/automation/directory/groups/{chatroom}/members",
        "/api/automation/directory/groups/{chatroom}/info",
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


def test_message_compose_cleans_quoted_file_paths() -> None:
    p1 = r"C:\tmp\a.JPG"
    p2 = r"C:\tmp\b.png"
    pv = r"C:\tmp\v.mp4"
    pd = r"C:\Program Files\报价 单.pdf"
    assert clean_file_path(f'  "{p1}"  ') == p1
    assert clean_file_path(f"  '{p1}'  ") == p1
    assert clean_file_path(" plain.png ") == "plain.png"

    r = compose_message("image", "", [f'  "{p1}"  ', f" '{p2}' ", p2])
    assert r["files"] == [p1, p2]

    r = compose_message("video", "", [f'"{pv}"'])
    assert r["files"] == [pv]

    r = compose_message("file", "看附件", [f'\n"{pd}"\t'])
    assert r["files"] == [pd]

    exe = r"C:\tmp\a.exe"
    txt = r"C:\tmp\a.txt"
    with pytest.raises(ValueError):
        compose_message("image", "", [f'"{exe}"'])
    with pytest.raises(ValueError):
        compose_message("video", "", [f"'{txt}'"])


def test_send_gateway_cleans_quoted_file_paths(tmp_path: Path, monkeypatch) -> None:
    from wechat_decrypt_tool import wechat_sender as ws

    file_path = tmp_path / "报价 单.pdf"
    file_path.write_bytes(b"pdf-demo")
    calls = {"n": 0}
    captured: dict = {}

    def fake_clipboard(**kwargs):
        calls["n"] += 1
        captured.update(kwargs)
        return {
            "adapter": "clipboard_only",
            "state": "clipboard_ready",
            "attempted": False,
            "verified": False,
        }

    monkeypatch.setattr(ws, "_adapter_clipboard_only", fake_clipboard)
    res = ws.send_via_gateway(
        account="wxid_quote",
        target_username="filehelper",
        search_key="文件传输助手",
        text="",
        files=[f'  "{file_path}"  ', f"  '{file_path}'  "],
        operation_id="op-quote-000000000000000000000001",
        adapter_override="clipboard_only",
        root=tmp_path,
    )
    assert res["ok"] is True
    assert calls["n"] == 1
    assert captured["files"] == [str(file_path)]

    missing_path = tmp_path / "missing 图.png"
    missing_res = ws.send_via_gateway(
        account="wxid_quote",
        target_username="filehelper",
        search_key="文件传输助手",
        text="",
        files=[f'  "{missing_path}"  '],
        operation_id="op-quote-000000000000000000000002",
        adapter_override="clipboard_only",
        root=tmp_path,
    )
    assert missing_res["ok"] is False
    assert missing_res["code"] == "file_not_found"
    assert str(missing_path) in str(missing_res["message"])
    assert '"' not in str(missing_res["message"])
    assert calls["n"] == 1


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
    monkeypatch.setattr(
        fr, "detect_secondary_verify_dialog", lambda win: {"found": False, "dialogText": ""}
    )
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


def test_wechat_directory_group_info_readonly(tmp_path: Path, monkeypatch) -> None:
    acc_dir = tmp_path / "wxid_me"
    acc_dir.mkdir(parents=True, exist_ok=True)
    db_path = acc_dir / "contact.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE contact (username TEXT PRIMARY KEY, remark TEXT, nick_name TEXT, alias TEXT);
        CREATE TABLE chat_room (id INTEGER PRIMARY KEY, username TEXT, owner TEXT, ext_buffer BLOB);
        CREATE TABLE chat_room_info_detail (
            room_id_ INTEGER,
            username_ TEXT,
            announcement_ TEXT,
            announcement_editor_ TEXT,
            announcement_publish_time_ INTEGER
        );
        CREATE TABLE chatroom_member (room_id INTEGER, member_id INTEGER);
        """
    )
    conn.executemany(
        "INSERT INTO contact VALUES (?, ?, ?, ?)",
        [
            ("12345@chatroom", "上海油群", "上海油群", ""),
            ("wxid_owner", "张姐", "张姐", ""),
            ("wxid_m1", "成员甲", "成员甲", ""),
            ("wxid_m2", "成员乙", "成员乙", ""),
        ],
    )
    conn.execute("INSERT INTO chat_room VALUES (7, '12345@chatroom', 'wxid_owner', X'00')")
    conn.execute(
        "INSERT INTO chat_room_info_detail VALUES "
        "(7, '12345@chatroom', '本周五停发', 'wxid_owner', 1700000000)"
    )
    conn.executemany("INSERT INTO chatroom_member VALUES (?, ?)", [(7, 1), (7, 2), (7, 3)])
    conn.commit()
    conn.close()
    monkeypatch.setattr(wd, "_account_dir", lambda acc: acc_dir)

    info = wd.get_group_info("wxid_me", "12345@chatroom")
    assert info["status"] == "success"
    assert info["found"] is True
    assert info["chatroom"] == "12345@chatroom"
    assert info["displayName"] == "上海油群"
    assert info["ownerUsername"] == "wxid_owner"
    assert info["ownerDisplayName"] == "张姐"
    assert info["announcement"] == "本周五停发"
    assert info["announcementEditor"] == "wxid_owner"
    assert info["announcementPublishTime"] == 1700000000
    assert info["memberCount"] == 3
    assert info["source"] == "contact_db"

    missing = wd.get_group_info("wxid_me", "99999@chatroom")
    assert missing["found"] is False
    assert missing["ownerUsername"] == "" and missing["memberCount"] == 0
    with pytest.raises(ValueError):
        wd.get_group_info("wxid_me", "")


def test_secondary_verify_dialog_detected_and_stops_clicks(monkeypatch) -> None:
    class FakeWin:
        pid = 1
        hwnd = 2

        def to_dict(self):
            return {"pid": 1, "hwnd": 2}

    monkeypatch.setattr(fr, "IS_WINDOWS", True)
    monkeypatch.setattr(fr, "get_governor_config", lambda acc, root=None: {})
    monkeypatch.setattr(fr, "pick_target_window", lambda hwnd=0, pid=0: FakeWin())
    monkeypatch.setattr(fr, "time", SimpleNamespace(sleep=lambda s: None, time=time.time))
    monkeypatch.setattr(fr, "_restore_foreground", lambda prev, target: None)

    # Detector identifies the native friend-verify confirmation dialog via OCR only
    monkeypatch.setattr(
        fr,
        "_capture_window_ocr",
        lambda win, restore_focus=True: (
            [
                {"text": "通过朋友验证", "x": 900, "y": 600, "w": 240, "h": 36},
                {"text": "确定", "x": 1000, "y": 700, "w": 90, "h": 34},
            ],
            (0, 0, 2400, 1400),
        ),
    )
    detected = fr.detect_secondary_verify_dialog(FakeWin())
    assert detected["found"] is True
    assert "通过朋友验证" in detected["dialogText"]

    # Scan must also refuse to surface candidates while the native dialog is open
    monkeypatch.setattr(
        fr,
        "_capture_window_ocr",
        lambda win, restore_focus=True: (
            [
                {"text": "新的朋友", "x": 900, "y": 60, "w": 160, "h": 36},
                {"text": "通过朋友验证", "x": 900, "y": 600, "w": 240, "h": 36},
                {"text": "确定", "x": 1000, "y": 700, "w": 90, "h": 34},
                {"text": "接受", "x": 1600, "y": 222, "w": 90, "h": 34},
            ],
            (0, 0, 2400, 1400),
        ),
    )
    scan_with_dialog = fr.scan_friend_requests("wxid_me")
    assert scan_with_dialog["ok"] is True
    assert scan_with_dialog["onFriendRequestsPage"] is False
    assert scan_with_dialog["candidates"] == []
    assert scan_with_dialog["secondaryDialogDetected"] is True
    assert "二次确认" in scan_with_dialog["hint"]

    monkeypatch.setattr(
        fr,
        "_capture_window_ocr",
        lambda win, restore_focus=True: (
            [
                {"text": "新的朋友", "x": 900, "y": 60, "w": 160, "h": 36},
                {"text": "接受", "x": 1600, "y": 222, "w": 90, "h": 34},
            ],
            (0, 0, 2400, 1400),
        ),
    )
    assert fr.detect_secondary_verify_dialog(FakeWin())["found"] is False

    # Accept loop stops clicking immediately after a secondary dialog is detected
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
        },
    )
    monkeypatch.setattr(
        fr,
        "detect_secondary_verify_dialog",
        lambda win: {"found": True, "dialogText": "通过朋友验证 | 确定"},
    )
    refresh_calls: list[str] = []
    monkeypatch.setattr(
        fr,
        "_refresh_contact_insights",
        lambda acc, root: (
            refresh_calls.append(acc)
            or {"refreshed": True, "isFirstBaseline": False, "enrolled": ["wxid_new"]}
        ),
    )
    res = fr.accept_friend_requests("wxid_me", max_count=3, confirm=True)
    assert clicks == [(110, 220)]
    assert res["acceptedCount"] == 1
    assert res["secondaryDialogDetected"] is True
    assert "通过朋友验证" in res["secondaryDialogText"]
    assert "二次确认" in res["hint"]
    assert res["accepted"][0]["secondaryDialogDetected"] is True
    assert res["enrolled"] == ["wxid_new"]
    assert refresh_calls == ["wxid_me"]


def test_secondary_dialog_detection_normalizes_spaced_ocr(monkeypatch) -> None:
    class FakeWin:
        pid = 1
        hwnd = 2

        def to_dict(self):
            return {"pid": 1, "hwnd": 2}

    monkeypatch.setattr(fr, "IS_WINDOWS", True)
    monkeypatch.setattr(fr, "get_governor_config", lambda acc, root=None: {})
    monkeypatch.setattr(fr, "pick_target_window", lambda hwnd=0, pid=0: FakeWin())
    current: dict[str, list[dict]] = {"lines": []}
    monkeypatch.setattr(
        fr,
        "_capture_window_ocr",
        lambda win, restore_focus=True: (current["lines"], (0, 0, 2400, 1400)),
    )

    cases = [
        [
            {"text": "通 过 朋 友 验 证", "x": 900, "y": 600, "w": 240, "h": 36},
            {"text": "确 定", "x": 1000, "y": 700, "w": 90, "h": 34},
        ],
        [
            {"text": "朋 友 验 证", "x": 900, "y": 600, "w": 200, "h": 36},
            {"text": "确 定", "x": 1000, "y": 700, "w": 90, "h": 34},
        ],
    ]
    for dialog_lines in cases:
        current["lines"] = dialog_lines
        detected = fr.detect_secondary_verify_dialog(FakeWin())
        assert detected["found"] is True
        assert detected["dialogText"]

        current["lines"] = [
            {"text": "新的朋友", "x": 900, "y": 60, "w": 160, "h": 36},
            {"text": "接受", "x": 1600, "y": 222, "w": 90, "h": 34},
            *dialog_lines,
        ]
        scan = fr.scan_friend_requests("wxid_me")
        assert scan["ok"] is True
        assert scan["onFriendRequestsPage"] is False
        assert scan["candidates"] == []
        assert scan["candidateCount"] == 0
        assert scan["secondaryDialogDetected"] is True
        assert scan["secondaryDialogText"]
        assert "二次确认" in scan["hint"]


def test_enroll_friend_changes_respects_gates_and_dedup(tmp_path: Path) -> None:
    from wechat_decrypt_tool import journey_scheduler as js
    from wechat_decrypt_tool.crm_store import get_crm_contact, upsert_crm_contact

    acc = "wxid_journey_hook"
    changes = [
        {
            "event": "added",
            "wxid": "wxid_new",
            "displayName": "新朋友",
            "after": {"type": "friend", "displayName": "新朋友"},
        },
        {
            "event": "added",
            "wxid": "wxid_new",
            "displayName": "新朋友",
            "after": {"type": "friend", "displayName": "新朋友"},
        },
        {
            "event": "added",
            "wxid": "12345@chatroom",
            "displayName": "测试群",
            "after": {"type": "group", "displayName": "测试群"},
        },
        {
            "event": "added",
            "wxid": "gh_official",
            "displayName": "公众号",
            "after": {"type": "official", "displayName": "公众号"},
        },
        {
            "event": "added",
            "wxid": "filehelper",
            "displayName": "文件传输助手",
            "after": {"type": "system", "displayName": "文件传输助手"},
        },
        {
            "event": "updated",
            "wxid": "wxid_old",
            "displayName": "旧好友",
            "after": {"type": "friend", "displayName": "旧好友"},
        },
    ]
    # Defaults are off: no CRM records are created
    assert js.enroll_friend_changes(acc, changes, root=tmp_path) == []
    assert get_crm_contact(acc, "wxid_new", root=tmp_path) is None

    # auto_enroll without the master journey switch still does not enroll
    save_journey_auto_config(
        acc, {"enabled": False, "auto_enroll_new_friends": True}, root=tmp_path
    )
    assert js.enroll_friend_changes(acc, changes, root=tmp_path) == []

    save_journey_auto_config(
        acc, {"enabled": True, "auto_enroll_new_friends": True}, root=tmp_path
    )
    enrolled = js.enroll_friend_changes(acc, changes, root=tmp_path)
    assert enrolled == ["wxid_new"]
    crm = get_crm_contact(acc, "wxid_new", root=tmp_path)
    assert crm and crm["pool"] == "nurture" and crm["journeyStage"] == "new_icebreak"
    # Idempotent and skips already-enrolled / existing CRM contacts
    assert js.enroll_friend_changes(acc, changes, root=tmp_path) == []
    upsert_crm_contact(
        acc, "wxid_existing", display_name="已建档", pool="following", root=tmp_path
    )
    assert (
        js.enroll_friend_changes(
            acc,
            [
                {
                    "event": "added",
                    "wxid": "wxid_existing",
                    "displayName": "已建档",
                    "after": {"type": "friend", "displayName": "已建档"},
                }
            ],
            root=tmp_path,
        )
        == []
    )


def test_friend_accept_refresh_enrolls_new_friend_into_journey(
    tmp_path: Path, monkeypatch
) -> None:
    from wechat_decrypt_tool import automation_store as ast
    from wechat_decrypt_tool.crm_store import get_crm_contact

    acc = "wxid_accept_hook"
    save_journey_auto_config(
        acc,
        {
            "enabled": True,
            "auto_enroll_new_friends": True,
            "stage_modes": {"new_icebreak": "draft"},
        },
        root=tmp_path,
    )
    monkeypatch.setattr(
        wd,
        "load_live_contacts",
        lambda a: (
            [{"username": "wxid_new_friend", "displayName": "新来的客户", "type": "friend"}],
            "test",
        ),
    )

    def fake_compute(account, rows, *, source="local", now_ts=None, root=None):
        assert account == acc and root == tmp_path and now_ts
        return {
            "isFirstBaseline": False,
            "changes": [
                {
                    "event": "added",
                    "wxid": "wxid_new_friend",
                    "displayName": "新来的客户",
                    "observedAt": now_ts,
                    "after": {"type": "friend", "displayName": "新来的客户"},
                },
                {
                    "event": "added",
                    "wxid": "wxid_stale_change",
                    "displayName": "历史记录",
                    "observedAt": now_ts - 30,
                    "after": {"type": "friend", "displayName": "历史记录"},
                },
            ],
        }

    monkeypatch.setattr(ast, "compute_contact_insights", fake_compute)
    info = fr._refresh_contact_insights(acc, tmp_path)
    assert info["refreshed"] is True
    assert info["enrolled"] == ["wxid_new_friend"]
    crm = get_crm_contact(acc, "wxid_new_friend", root=tmp_path)
    assert crm and crm["journeyStage"] == "new_icebreak" and crm["pool"] == "nurture"
    assert get_crm_contact(acc, "wxid_stale_change", root=tmp_path) is None


def test_manual_refresh_contact_insights_route_enrolls_new_friend(monkeypatch) -> None:
    from wechat_decrypt_tool import automation_store as ast
    from wechat_decrypt_tool import journey_scheduler as js
    from wechat_decrypt_tool.routers import automation as ar

    captured: dict = {}

    def fake_compute(account, rows, *, source="local", now_ts=None, root=None):
        assert account == "wxid_route_hook"
        return {
            "isFirstBaseline": False,
            "changes": [
                {
                    "event": "added",
                    "wxid": "wxid_route_new",
                    "displayName": "刷新新友",
                    "observedAt": now_ts,
                    "after": {"type": "friend", "displayName": "刷新新友"},
                }
            ],
            "summary": {"friends": 1},
        }

    def fake_enroll(account, changes, *, root=None):
        captured["account"] = account
        captured["changes"] = changes
        return ["wxid_route_new"]

    monkeypatch.setattr(ar, "compute_contact_insights", fake_compute)
    monkeypatch.setattr(
        ast,
        "get_journey_auto_config",
        lambda acc, root=None: {"enabled": True, "auto_enroll_new_friends": True},
    )
    monkeypatch.setattr(js, "enroll_friend_changes", fake_enroll)

    res = ar.api_refresh_contact_insights(
        ar.ContactInsightsRefreshRequest(
            account="wxid_route_hook",
            contacts=[{"username": "wxid_route_new", "displayName": "刷新新友"}],
        )
    )
    assert res["ok"] is True
    assert res["journeyEnrolled"] == ["wxid_route_new"]
    assert captured["account"] == "wxid_route_hook"
    assert captured["changes"][0]["wxid"] == "wxid_route_new"
