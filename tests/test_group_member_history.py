from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wechat_decrypt_tool import group_member_history as gmh


def _create_decrypted_contact_db(path: Path, groups: dict[str, list[tuple[str, str, str]]], strangers: list[tuple[str, str, str]] | None = None) -> None:
    path.unlink(missing_ok=True)
    conn = sqlite3.connect(str(path))
    conn.executescript(
        """
        CREATE TABLE chat_room (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL);
        CREATE TABLE name2id (rowid INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL);
        CREATE TABLE chatroom_member (room_id INTEGER NOT NULL, member_id INTEGER NOT NULL);
        CREATE TABLE contact (username TEXT PRIMARY KEY, remark TEXT DEFAULT '', nick_name TEXT DEFAULT '');
        CREATE TABLE stranger (username TEXT PRIMARY KEY, remark TEXT DEFAULT '', nick_name TEXT DEFAULT '');
        """
    )
    name_ids: dict[str, int] = {}

    def _get_name_id(u: str) -> int:
        if u not in name_ids:
            cur = conn.execute("INSERT INTO name2id (username) VALUES (?)", (u,))
            name_ids[u] = int(cur.lastrowid)
        return name_ids[u]

    for room, members in groups.items():
        cur = conn.execute("INSERT INTO chat_room (username) VALUES (?)", (room,))
        room_id = int(cur.lastrowid)
        for uname, remark, nick in members:
            mid = _get_name_id(uname)
            conn.execute("INSERT INTO chatroom_member (room_id, member_id) VALUES (?, ?)", (room_id, mid))
            conn.execute(
                "INSERT OR REPLACE INTO contact (username, remark, nick_name) VALUES (?, ?, ?)",
                (uname, remark, nick),
            )

    for uname, remark, nick in strangers or []:
        conn.execute(
            "INSERT OR REPLACE INTO stranger (username, remark, nick_name) VALUES (?, ?, ?)",
            (uname, remark, nick),
        )
    conn.commit()
    conn.close()


def _create_decrypted_message_db(path: Path, chatroom: str, messages: list[tuple[str, int]]) -> None:
    md5_hex = hashlib.md5(chatroom.encode("utf-8")).hexdigest()
    table = f"Msg_{md5_hex}"
    conn = sqlite3.connect(str(path))
    conn.executescript(
        f"""
        CREATE TABLE Name2Id (rowid INTEGER PRIMARY KEY AUTOINCREMENT, user_name TEXT NOT NULL);
        CREATE TABLE "{table}" (
            local_id INTEGER PRIMARY KEY AUTOINCREMENT,
            real_sender_id INTEGER NOT NULL,
            create_time INTEGER NOT NULL
        );
        """
    )
    ids: dict[str, int] = {}
    for sender, ts in messages:
        if sender not in ids:
            cur = conn.execute("INSERT INTO Name2Id (user_name) VALUES (?)", (sender,))
            ids[sender] = int(cur.lastrowid)
        conn.execute(
            f'INSERT INTO "{table}" (real_sender_id, create_time) VALUES (?, ?)',
            (ids[sender], ts),
        )
    conn.commit()
    conn.close()


def test_snapshot_diff_detects_removed_and_rejoined_members(tmp_path: Path) -> None:
    room = "123456@chatroom"
    roster_30 = [
        {"username": f"wxid_u{i:02d}", "remark": f"备注{i:02d}" if i % 2 == 0 else "", "nick_name": f"成员{i:02d}"}
        for i in range(1, 31)
    ]

    r1 = gmh.sync_group_members_snapshot("acc_a", room, roster_30, now_ts=1_700_000_000, root=tmp_path)
    assert r1["activeCount"] == 30
    assert r1["removedCount"] == 0
    assert r1["newlyRemoved"] == []

    # 5 members removed (u26..u30)
    roster_25 = roster_30[:25]
    r2 = gmh.sync_group_members_snapshot("acc_a", room, roster_25, now_ts=1_700_003_600, root=tmp_path)
    assert r2["activeCount"] == 25
    assert r2["removedCount"] == 5
    assert set(r2["newlyRemoved"]) == {f"wxid_u{i:02d}" for i in range(26, 31)}

    listed = gmh.list_removed_group_members("acc_a", room, root=tmp_path)
    assert listed["removedCount"] == 5
    by_user = {m["username"]: m for m in listed["members"]}
    assert by_user["wxid_u26"]["displayName"] == "备注26"
    assert by_user["wxid_u27"]["displayName"] == "成员27"
    assert by_user["wxid_u26"]["detectSource"] == "snapshot_diff"
    assert by_user["wxid_u26"]["removedAt"] == 1_700_003_600

    # wxid_u26 rejoins the group
    roster_26 = roster_25 + [roster_30[25]]
    r3 = gmh.sync_group_members_snapshot("acc_a", room, roster_26, now_ts=1_700_007_200, root=tmp_path)
    assert r3["activeCount"] == 26
    assert r3["removedCount"] == 4
    assert r3["newlyRejoined"] == ["wxid_u26"]

    listed2 = gmh.list_removed_group_members("acc_a", room, root=tmp_path)
    assert listed2["removedCount"] == 4
    assert "wxid_u26" not in {m["username"] for m in listed2["members"]}


def test_backfill_recovers_historical_speakers_and_old_contact_members(tmp_path: Path) -> None:
    account_dir = tmp_path / "wxid_test_acc"
    account_dir.mkdir(parents=True)
    db_root = tmp_path / "store"
    room = "999888@chatroom"

    # Old decrypted contact.db had wxid_active1, wxid_silent_left (never spoke)
    _create_decrypted_contact_db(
        account_dir / "contact.db",
        groups={
            room: [
                ("wxid_active1", "", "在群老张"),
                ("wxid_silent_left", "", "潜水已退群"),
            ]
        },
        strangers=[
            ("wxid_past_speaker", "", "曾经发言过的老李"),
        ],
    )
    # Message history has wxid_active1, wxid_past_speaker (3 msgs), plus system/chatroom noise
    _create_decrypted_message_db(
        account_dir / "message_0.db",
        room,
        [
            ("wxid_active1", 1_700_000_100),
            ("wxid_past_speaker", 1_700_000_200),
            ("wxid_past_speaker", 1_700_000_500),
            ("wxid_past_speaker", 1_700_000_900),
            (room, 1_700_001_000),
            ("filehelper", 1_700_001_100),
            ("gh_official_bot", 1_700_001_200),
        ],
    )

    # Current realtime roster only has wxid_active1
    gmh.sync_group_members_snapshot(
        account_dir.name,
        room,
        [{"username": "wxid_active1", "nick_name": "在群老张"}],
        now_ts=1_700_010_000,
        root=db_root,
    )
    bf = gmh.backfill_removed_members_from_sources(
        account_dir,
        room,
        {"wxid_active1"},
        source_active="realtime",
        rt_conn=None,
        now_ts=1_700_010_000,
        root=db_root,
    )
    assert bf["ran"] is True
    assert bf["added"] == 2

    listed = gmh.list_removed_group_members(account_dir.name, room, root=db_root)
    assert listed["historyBackfilled"] is True
    assert listed["removedCount"] == 2
    by_user = {m["username"]: m for m in listed["members"]}
    assert set(by_user.keys()) == {"wxid_silent_left", "wxid_past_speaker"}
    assert by_user["wxid_silent_left"]["detectSource"] == "decrypted_contact_diff"
    assert by_user["wxid_silent_left"]["displayName"] == "潜水已退群"
    assert by_user["wxid_past_speaker"]["detectSource"] == "message_history"
    assert by_user["wxid_past_speaker"]["displayName"] == "曾经发言过的老李"
    assert by_user["wxid_past_speaker"]["messageCount"] == 3
    assert by_user["wxid_past_speaker"]["lastMessageAt"] == 1_700_000_900

    # Second call without force=True is skipped because history_backfilled=1
    bf2 = gmh.backfill_removed_members_from_sources(
        account_dir,
        room,
        {"wxid_active1"},
        source_active="realtime",
        rt_conn=None,
        root=db_root,
    )
    assert bf2["ran"] is False


def test_ignore_and_restore_removed_member(tmp_path: Path) -> None:
    room = "555@chatroom"
    gmh.sync_group_members_snapshot(
        "acc1",
        room,
        [{"username": "u1", "nick_name": "甲"}, {"username": "u2", "nick_name": "乙"}],
        now_ts=100,
        root=tmp_path,
    )
    gmh.sync_group_members_snapshot(
        "acc1",
        room,
        [{"username": "u1", "nick_name": "甲"}],
        now_ts=200,
        root=tmp_path,
    )
    assert gmh.list_removed_group_members("acc1", room, root=tmp_path)["removedCount"] == 1

    # Active member cannot be hidden
    with pytest.raises(ValueError):
        gmh.set_removed_member_ignored("acc1", room, "u1", ignored=True, root=tmp_path)

    # Hide removed member u2
    gmh.set_removed_member_ignored("acc1", room, "u2", ignored=True, now_ts=300, root=tmp_path)
    hidden_view = gmh.list_removed_group_members("acc1", room, include_ignored=False, root=tmp_path)
    assert hidden_view["removedCount"] == 0
    assert hidden_view["ignoredCount"] == 1
    assert hidden_view["members"] == []

    all_view = gmh.list_removed_group_members("acc1", room, include_ignored=True, root=tmp_path)
    assert len(all_view["members"]) == 1
    assert all_view["members"][0]["status"] == "ignored"

    # Restore u2
    gmh.set_removed_member_ignored("acc1", room, "u2", ignored=False, now_ts=400, root=tmp_path)
    restored = gmh.list_removed_group_members("acc1", room, root=tmp_path)
    assert restored["removedCount"] == 1
    assert restored["ignoredCount"] == 0


def test_sync_all_groups_baseline_tracks_multiple_rooms(tmp_path: Path) -> None:
    account_dir = tmp_path / "acc_multi"
    account_dir.mkdir(parents=True)
    db_root = tmp_path / "store"
    _create_decrypted_contact_db(
        account_dir / "contact.db",
        groups={
            "g1@chatroom": [("u1", "", "一"), ("u2", "", "二")],
            "g2@chatroom": [("u3", "", "三"), ("u4", "", "四")],
        },
    )
    res1 = gmh.sync_all_groups_baseline(account_dir, source_active="decrypted", now_ts=1000, root=db_root)
    assert res1["groupsSynced"] == 2
    assert res1["newlyRemovedTotal"] == 0

    # Remove u2 from g1 and u4 from g2 in contact.db
    _create_decrypted_contact_db(
        account_dir / "contact.db",
        groups={
            "g1@chatroom": [("u1", "", "一")],
            "g2@chatroom": [("u3", "", "三")],
        },
    )
    res2 = gmh.sync_all_groups_baseline(account_dir, source_active="decrypted", now_ts=2000, root=db_root)
    assert res2["groupsSynced"] == 2
    assert res2["newlyRemovedTotal"] == 2
    assert gmh.list_removed_group_members("acc_multi", "g1@chatroom", root=db_root)["removedCount"] == 1
    assert gmh.list_removed_group_members("acc_multi", "g2@chatroom", root=db_root)["removedCount"] == 1


def test_group_members_api_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from wechat_decrypt_tool import api as api_mod
    from wechat_decrypt_tool.routers import chat_contacts

    account_dir = tmp_path / "wxid_api_acc"
    account_dir.mkdir(parents=True)
    store_root = tmp_path / "ai_store"
    room = "777666@chatroom"

    _create_decrypted_contact_db(
        account_dir / "contact.db",
        groups={room: [("u_a", "", "阿甲"), ("u_b", "", "阿乙")]},
        strangers=[("u_old", "", "老退群")],
    )
    _create_decrypted_message_db(
        account_dir / "message_0.db",
        room,
        [("u_old", 1_700_000_321), ("u_a", 1_700_000_400)],
    )

    monkeypatch.setattr(chat_contacts, "_resolve_account_dir", lambda _acc=None: account_dir)
    monkeypatch.setattr(chat_contacts, "maybe_schedule_all_groups_baseline", lambda *_a, **_kw: None)
    monkeypatch.setattr(gmh, "get_output_databases_dir", lambda: store_root)

    client = TestClient(api_mod.app)
    resp = client.get(
        "/api/chat/contacts/group_members",
        params={"account": account_dir.name, "username": room, "source": "decrypted"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["totalActiveCount"] == 2
    assert len(data["members"]) == 2
    assert data["removedCount"] == 1
    assert data["removedMembers"][0]["username"] == "u_old"
    assert data["removedMembers"][0]["displayName"] == "老退群"
    assert data["removedMembers"][0]["avatar"].startswith("http://testserver/api/chat/avatar?")

    # Hide u_old via API
    r_hide = client.post(
        "/api/chat/contacts/group_members/removed_state",
        json={"account": account_dir.name, "username": room, "member_username": "u_old", "ignored": True},
    )
    assert r_hide.status_code == 200
    assert r_hide.json()["status"] == "success"
    assert r_hide.json()["memberStatus"] == "ignored"

    # Rescan returns removedCount=0, ignoredCount=1
    r_scan = client.post(
        "/api/chat/contacts/group_members/rescan",
        json={"account": account_dir.name, "username": room, "source": "decrypted", "include_ignored": False},
    )
    assert r_scan.status_code == 200
    scan_data = r_scan.json()
    assert scan_data["removedCount"] == 0
    assert scan_data["ignoredCount"] == 1
