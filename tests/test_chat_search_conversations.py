from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from wechat_decrypt_tool.chat_search_extensions import (
    make_search_snippet,
    query_chat_search_conversations,
    search_voice_transcript_hits,
)
from wechat_decrypt_tool.chat_search_index import _init_index_db, get_chat_search_index_db_path
from wechat_decrypt_tool.voice_transcription import VoiceTranscriptionService


def _seed_test_index(account_dir: Path) -> None:
    index_path = get_chat_search_index_db_path(account_dir)
    index_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(index_path))
    try:
        _init_index_db(conn)
        rows = [
            (
                "明天 上午 会议 安排 确认",
                "wxid_alice",
                "text",
                1700000100,
                100,
                1,
                10001,
                1,
                "message_0",
                "Msg_alice",
                "wxid_alice",
                0,
                0,
                json.dumps({"id": "message_0:Msg_alice:1", "content": "明天上午会议安排确认"}, ensure_ascii=False),
            ),
            (
                "项目 会议 纪要.pdf",
                "wxid_alice",
                "file",
                1700000200,
                200,
                2,
                10002,
                49,
                "message_0",
                "Msg_alice",
                "wxid_me",
                0,
                0,
                json.dumps({"id": "message_0:Msg_alice:2", "content": "项目会议纪要.pdf"}, ensure_ascii=False),
            ),
            (
                "群里 讨论 明天 会议",
                "12345@chatroom",
                "text",
                1700000300,
                300,
                3,
                10003,
                1,
                "message_0",
                "Msg_room",
                "wxid_bob",
                0,
                0,
                json.dumps({"id": "message_0:Msg_room:3", "content": "群里讨论明天会议"}, ensure_ascii=False),
            ),
            (
                "",
                "wxid_voice_friend",
                "voice",
                1700000500,
                500,
                4,
                20001,
                34,
                "message_0",
                "Msg_voice",
                "wxid_voice_friend",
                0,
                0,
                json.dumps({"id": "message_0:Msg_voice:4", "content": ""}, ensure_ascii=False),
            ),
        ]
        for row in rows:
            cur = conn.execute(
                """
                INSERT INTO message_fts (
                    text, username, render_type, create_time, sort_seq, local_id,
                    server_id, local_type, db_stem, table_name, sender_username,
                    is_hidden, is_official, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                row,
            )
            conn.execute(
                """
                INSERT INTO message_meta (
                    rowid, text, username, render_type, create_time, sort_seq, local_id,
                    server_id, local_type, db_stem, table_name, sender_username,
                    is_hidden, is_official
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (cur.lastrowid, *row[:-1]),
            )
        conn.commit()
    finally:
        conn.close()


def test_cross_conversation_search_and_voice_transcript_merge(tmp_path: Path) -> None:
    account_dir = tmp_path / "wxid_search_demo"
    account_dir.mkdir(parents=True)
    _seed_test_index(account_dir)

    # Write a local voice transcript for server_id=20001 containing "会议"
    svc = VoiceTranscriptionService()
    svc._write_cache(
        account_dir=account_dir,
        server_id=20001,
        source_hash="hash_20001",
        result={"text": "语音里提到明天下午三点开会议", "language": "zh", "duration": 4.2},
    )

    # 1. Voice transcript search alone finds server_id=20001
    vhits = search_voice_transcript_hits(account_dir, ["会议"])
    assert len(vhits) == 1
    assert vhits[0]["username"] == "wxid_voice_friend"
    assert vhits[0]["renderType"] == "voice"
    assert "会议" in vhits[0]["snippet"]

    # 2. Cross-conversation aggregation merges FTS + voice hits, ordered by latestTime DESC
    res = query_chat_search_conversations(
        account_dir,
        q="会议",
        tokens=["会议"],
        fts_query='"会议"',
        limit=10,
        offset=0,
    )
    assert res["totalConversations"] == 3
    assert res["matchTotal"] == 4
    convs = res["conversations"]
    assert [c["username"] for c in convs] == ["wxid_voice_friend", "12345@chatroom", "wxid_alice"]
    assert convs[0]["matchCount"] == 1
    assert convs[0]["hit"]["renderType"] == "voice"
    assert convs[2]["matchCount"] == 2

    # 3. Group-only filter returns only chatroom
    res_group = query_chat_search_conversations(
        account_dir,
        q="会议",
        tokens=["会议"],
        fts_query='"会议"',
        session_type="group",
        limit=10,
        offset=0,
    )
    assert [c["username"] for c in res_group["conversations"]] == ["12345@chatroom"]

    # 4. File-only filter returns only wxid_alice's PDF file hit
    res_file = query_chat_search_conversations(
        account_dir,
        q="会议",
        tokens=["会议"],
        fts_query='"会议"',
        want_types={"file"},
        limit=10,
        offset=0,
    )
    assert len(res_file["conversations"]) == 1
    assert res_file["conversations"][0]["username"] == "wxid_alice"
    assert res_file["conversations"][0]["matchCount"] == 1

    # 5. Snippet helper
    assert "会议" in make_search_snippet("这是一段很长的前导文本，明天会议请准时参加，不要迟到。", ["会议"], max_len=20)


def test_search_conversations_route_registered() -> None:
    from wechat_decrypt_tool.api import app

    paths = {getattr(route, "path", "") for route in app.routes}
    assert "/api/chat/search/conversations" in paths
