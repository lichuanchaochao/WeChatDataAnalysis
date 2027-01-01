from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wechat_decrypt_tool import api as api_mod
from wechat_decrypt_tool import group_member_history as gmh
from wechat_decrypt_tool.routers import chat as chat_router


def _create_contact_db(
    path: Path,
    groups: dict[str, list[tuple[str, str, str]]],
    strangers: list[tuple[str, str, str]] | None = None,
) -> None:
    path.unlink(missing_ok=True)
    conn = sqlite3.connect(str(path))
    conn.executescript(
        """
        CREATE TABLE chat_room (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL);
        CREATE TABLE name2id (rowid INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL);
        CREATE TABLE chatroom_member (room_id INTEGER NOT NULL, member_id INTEGER NOT NULL);
        CREATE TABLE contact (username TEXT PRIMARY KEY, remark TEXT DEFAULT '', nick_name TEXT DEFAULT '', alias TEXT DEFAULT '', small_head_url TEXT DEFAULT '', big_head_url TEXT DEFAULT '');
        CREATE TABLE stranger (username TEXT PRIMARY KEY, remark TEXT DEFAULT '', nick_name TEXT DEFAULT '', alias TEXT DEFAULT '', small_head_url TEXT DEFAULT '', big_head_url TEXT DEFAULT '');
        """
    )
    name_ids: dict[str, int] = {}

    def _nid(u: str) -> int:
        if u not in name_ids:
            cur = conn.execute("INSERT INTO name2id (username) VALUES (?)", (u,))
            name_ids[u] = int(cur.lastrowid)
        return name_ids[u]

    for room, members in groups.items():
        cur = conn.execute("INSERT INTO chat_room (username) VALUES (?)", (room,))
        rid = int(cur.lastrowid)
        conn.execute(
            "INSERT OR REPLACE INTO contact (username, remark, nick_name) VALUES (?, ?, ?)",
            (room, "", "测试股票群"),
        )
        for uname, remark, nick in members:
            mid = _nid(uname)
            conn.execute("INSERT INTO chatroom_member (room_id, member_id) VALUES (?, ?)", (rid, mid))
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


def _create_message_db(
    path: Path,
    chatroom: str,
    rows: list[tuple[str, int, int, str]],
) -> None:
    """rows: (sender_username, local_type, create_time, message_content)"""
    md5_hex = hashlib.md5(chatroom.encode("utf-8")).hexdigest()
    table = f"Msg_{md5_hex}"
    conn = sqlite3.connect(str(path))
    conn.executescript(
        f"""
        CREATE TABLE Name2Id (rowid INTEGER PRIMARY KEY AUTOINCREMENT, user_name TEXT NOT NULL);
        CREATE TABLE "{table}" (
            local_id INTEGER PRIMARY KEY AUTOINCREMENT,
            server_id INTEGER DEFAULT 0,
            local_type INTEGER NOT NULL,
            sort_seq INTEGER NOT NULL,
            real_sender_id INTEGER NOT NULL,
            create_time INTEGER NOT NULL,
            message_content TEXT DEFAULT '',
            compress_content BLOB
        );
        """
    )
    ids: dict[str, int] = {}
    for idx, (sender, ltype, ts, content) in enumerate(rows, start=1):
        if sender not in ids:
            cur = conn.execute("INSERT INTO Name2Id (user_name) VALUES (?)", (sender,))
            ids[sender] = int(cur.lastrowid)
        conn.execute(
            f'INSERT INTO "{table}" (server_id, local_type, sort_seq, real_sender_id, create_time, message_content) '
            "VALUES (?, ?, ?, ?, ?, ?)",
            (idx * 10, ltype, ts * 1000 + idx, ids[sender], ts, content),
        )
    conn.commit()
    conn.close()


def test_browse_removed_group_member_all_messages_without_keyword(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account_dir = tmp_path / "wxid_self_test"
    account_dir.mkdir(parents=True)
    store_root = tmp_path / "ai_store"
    room = "888999@chatroom"

    _create_contact_db(
        account_dir / "contact.db",
        groups={room: [("wxid_active", "", "在群老王")]},
        strangers=[("wxid_removed", "", "已退群小李")],
    )
    _create_message_db(
        account_dir / "message_0.db",
        room,
        [
            ("wxid_removed", 1, 1_700_000_100, "wxid_removed:\n大家好，我先说第一句"),
            ("wxid_active", 1, 1_700_000_200, "wxid_active:\n收到"),
            ("wxid_removed", 3, 1_700_000_300, "wxid_removed:\n<msg><img md5='aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' /></msg>"),
            ("wxid_removed", 43, 1_700_000_400, "wxid_removed:\n<msg><videomsg /></msg>"),
            ("wxid_removed", 1, 1_700_000_500, "wxid_removed:\n最后一条文字，拜拜"),
        ],
    )

    monkeypatch.setattr(chat_router, "_resolve_account_dir", lambda _acc=None: account_dir)
    monkeypatch.setattr(gmh, "get_output_databases_dir", lambda: store_root)

    # Record silent removed member as well
    gmh.sync_group_members_snapshot(
        account_dir.name,
        room,
        [
            {"username": "wxid_active", "nick_name": "在群老王"},
            {"username": "wxid_silent_removed", "nick_name": "潜水被踢"},
        ],
        now_ts=1_700_000_600,
        root=store_root,
    )
    gmh.sync_group_members_snapshot(
        account_dir.name,
        room,
        [{"username": "wxid_active", "nick_name": "在群老王"}],
        now_ts=1_700_000_700,
        root=store_root,
    )

    client = TestClient(api_mod.app)

    # 1) Empty q AND empty sender -> still 400
    r_bad = client.get("/api/chat/search", params={"account": account_dir.name, "username": room, "source": "decrypted"})
    assert r_bad.status_code == 400

    # 2) Empty q + removed sender -> returns ALL 4 messages (2 text + 1 image + 1 video) in reverse chrono order
    r_all = client.get(
        "/api/chat/search",
        params={"account": account_dir.name, "username": room, "sender": "wxid_removed", "source": "decrypted"},
    )
    assert r_all.status_code == 200
    data = r_all.json()
    assert data["status"] == "success"
    assert data["browseMode"] == "sender"
    assert data["total"] == 4
    assert data["hasMore"] is False
    hits = data["hits"]
    assert len(hits) == 4
    assert [h["renderType"] for h in hits] == ["text", "video", "image", "text"]
    assert hits[0]["content"] == "最后一条文字，拜拜"
    assert hits[0]["senderDisplayName"] == "已退群小李"
    assert hits[2]["imageUrl"].startswith("http://testserver/api/chat/media/image?")
    assert hits[1]["thumbUrl"].startswith("http://testserver/api/chat/media/image?")

    # 3) Filter by render_types=image + pagination
    r_img = client.get(
        "/api/chat/search",
        params={
            "account": account_dir.name,
            "username": room,
            "sender": "wxid_removed",
            "render_types": "image",
            "source": "decrypted",
        },
    )
    assert r_img.status_code == 200
    img_data = r_img.json()
    assert img_data["total"] == 1
    assert img_data["hits"][0]["renderType"] == "image"

    # 4) Time window filter
    r_time = client.get(
        "/api/chat/search",
        params={
            "account": account_dir.name,
            "username": room,
            "sender": "wxid_removed",
            "start_time": 1_700_000_250,
            "end_time": 1_700_000_450,
            "source": "decrypted",
        },
    )
    assert r_time.status_code == 200
    assert r_time.json()["total"] == 2

    # 5) Group senders endpoint works without FTS index and tags active vs removed
    r_senders = client.get(
        "/api/chat/search-index/senders",
        params={"account": account_dir.name, "username": room, "source": "decrypted"},
    )
    assert r_senders.status_code == 200
    sdata = r_senders.json()
    assert sdata["status"] == "success"
    by_u = {s["username"]: s for s in sdata["senders"]}
    assert by_u["wxid_active"]["memberStatus"] == "active"
    assert by_u["wxid_active"]["count"] == 1
    assert by_u["wxid_removed"]["memberStatus"] == "removed"
    assert by_u["wxid_removed"]["count"] == 4
    assert by_u["wxid_removed"]["displayName"] == "已退群小李"
    assert by_u["wxid_silent_removed"]["memberStatus"] == "removed"
    assert by_u["wxid_silent_removed"]["count"] == 0


def test_browse_sender_extracts_image_and_video_md5_from_xml_and_packed_info(tmp_path: Path, monkeypatch) -> None:
    room = "88888@chatroom"
    account_dir = tmp_path / "wxid_md5"
    account_dir.mkdir(parents=True)
    _create_contact_db(
        account_dir / "contact.db",
        {room: [("wxid_pic", "发图成员", "发图")]},
    )

    md5_hex = hashlib.md5(room.encode("utf-8")).hexdigest()
    table = f"Msg_{md5_hex}"
    conn = sqlite3.connect(str(account_dir / "message_0.db"))
    try:
        conn.executescript(
            f"""
            CREATE TABLE Name2Id (rowid INTEGER PRIMARY KEY AUTOINCREMENT, user_name TEXT NOT NULL);
            CREATE TABLE "{table}" (
                local_id INTEGER PRIMARY KEY AUTOINCREMENT,
                server_id INTEGER DEFAULT 0,
                local_type INTEGER NOT NULL,
                sort_seq INTEGER NOT NULL,
                real_sender_id INTEGER NOT NULL,
                create_time INTEGER NOT NULL,
                message_content TEXT DEFAULT '',
                compress_content BLOB,
                packed_info_data BLOB
            );
            """
        )
        cur = conn.execute("INSERT INTO Name2Id (user_name) VALUES (?)", ("wxid_pic",))
        sid = int(cur.lastrowid)
        # Image with md5 in XML
        conn.execute(
            f'INSERT INTO "{table}" (server_id, local_type, sort_seq, real_sender_id, create_time, message_content, packed_info_data) VALUES (?, ?, ?, ?, ?, ?, ?)',
            (1001, 3, 1001, sid, 1_700_001_000, '<msg><img md5="a1b2c3d4e5f60718293a4b5c6d7e8f90" /></msg>', None),
        )
        # Image with md5 only in packed_info_data
        conn.execute(
            f'INSERT INTO "{table}" (server_id, local_type, sort_seq, real_sender_id, create_time, message_content, packed_info_data) VALUES (?, ?, ?, ?, ?, ?, ?)',
            (1002, 3, 1002, sid, 1_700_002_000, '<msg><img length="123" /></msg>', b"\x0a\x2011223344556677889900aabbccddeeff"),
        )
        # Video with cdnthumbmd5 in XML
        conn.execute(
            f'INSERT INTO "{table}" (server_id, local_type, sort_seq, real_sender_id, create_time, message_content, packed_info_data) VALUES (?, ?, ?, ?, ?, ?, ?)',
            (1003, 43, 1003, sid, 1_700_003_000, '<msg><videomsg cdnthumbmd5="ffeeddccbbaa00998877665544332211" /></msg>', None),
        )
        conn.commit()
    finally:
        conn.close()

    monkeypatch.setattr(chat_router, "_resolve_account_dir", lambda _acc=None: account_dir)
    monkeypatch.setattr(chat_router, "account_prefers_decrypted_snapshot", lambda _dir: True)
    monkeypatch.setattr(gmh, "get_output_databases_dir", lambda: tmp_path)

    client = TestClient(api_mod.app)
    resp = client.get(
        "/api/chat/search",
        params={"account": account_dir.name, "username": room, "sender": "wxid_pic", "source": "decrypted"},
    )
    assert resp.status_code == 200
    hits = resp.json()["hits"]
    assert len(hits) == 3
    # Reverse chronological: video (1003), packed image (1002), xml image (1001)
    assert "md5=ffeeddccbbaa00998877665544332211" in hits[0]["thumbUrl"]
    assert "md5=11223344556677889900aabbccddeeff" in hits[1]["imageUrl"]
    assert "md5=a1b2c3d4e5f60718293a4b5c6d7e8f90" in hits[2]["imageUrl"]
