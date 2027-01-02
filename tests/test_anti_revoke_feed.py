from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
from typing import Any, Dict, List

import pytest
import zstandard as zstd

from wechat_decrypt_tool import anti_revoke_feed as arf


def _tbl_name(username: str) -> str:
    return f"Msg_{hashlib.md5(username.encode('utf-8')).hexdigest()}"


def _create_sample_message_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("CREATE TABLE Name2Id (user_name TEXT)")
        # rowid 1 = self, 2 = alice, 3 = bob, 4 = group
        conn.execute("INSERT INTO Name2Id (rowid, user_name) VALUES (1, 'wxid_self')")
        conn.execute("INSERT INTO Name2Id (rowid, user_name) VALUES (2, 'wxid_alice')")
        conn.execute("INSERT INTO Name2Id (rowid, user_name) VALUES (3, 'wxid_bob')")
        conn.execute("INSERT INTO Name2Id (rowid, user_name) VALUES (4, '12345@chatroom')")

        for uname in ("wxid_alice", "12345@chatroom"):
            t = _tbl_name(uname)
            conn.execute(
                f"""
                CREATE TABLE "{t}" (
                    local_id INTEGER PRIMARY KEY,
                    server_id INTEGER,
                    local_type INTEGER,
                    sort_seq INTEGER,
                    real_sender_id INTEGER,
                    create_time INTEGER,
                    message_content BLOB,
                    compress_content BLOB,
                    packed_info_data BLOB
                )
                """
            )

        # 1v1 chat with Alice:
        t_alice = _tbl_name("wxid_alice")
        # Intercepted text message (shared server_id=1001)
        conn.execute(
            f'INSERT INTO "{t_alice}" VALUES (10, 1001, 1, 1700000100000, 2, 1700000100, ?, NULL, NULL)',
            ("刚刚发错了价格，其实是 880 元",),
        )
        conn.execute(
            f'INSERT INTO "{t_alice}" VALUES (11, 1001, 10000, 1700000100001, 1, 1700000101, ?, NULL, NULL)',
            ("对方尝试撤回此消息",),
        )
        # Historical un-intercepted notice
        conn.execute(
            f'INSERT INTO "{t_alice}" VALUES (5, 900, 10000, 1699000000000, 2, 1699000000, ?, NULL, NULL)',
            ('"Alice" 撤回了一条消息',),
        )

        # Group chat 12345@chatroom:
        t_grp = _tbl_name("12345@chatroom")
        # Intercepted text message by Bob with wxid prefix (server_id=2001)
        conn.execute(
            f'INSERT INTO "{t_grp}" VALUES (20, 2001, 1, 1700000500000, 3, 1700000500, ?, NULL, NULL)',
            ("wxid_bob:\n这批货底价 520 别外传",),
        )
        conn.execute(
            f'INSERT INTO "{t_grp}" VALUES (21, 2001, 10000, 1700000500001, 1, 1700000501, ?, NULL, NULL)',
            ("对方尝试撤回此消息",),
        )
        # Intercepted zstd-compressed image by Alice (server_id=0 -> fallback to sort_seq - 1!)
        img_xml = b'<msg><img md5="aabbccdd11223344556677889900aabb" length="12345" /></msg>'
        img_zstd = zstd.ZstdCompressor().compress(img_xml)
        conn.execute(
            f'INSERT INTO "{t_grp}" VALUES (30, 0, 3, 1700000900000, 2, 1700000900, ?, NULL, NULL)',
            (img_zstd,),
        )
        conn.execute(
            f'INSERT INTO "{t_grp}" VALUES (31, 0, 10000, 1700000900001, 1, 1700000901, ?, NULL, NULL)',
            ("对方尝试撤回此消息",),
        )
        conn.commit()
    finally:
        conn.close()


def _sqlite_query(db_path: Path, sql: str) -> List[Dict[str, Any]]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql).fetchall()]
    finally:
        conn.close()


def test_scan_pairs_intercepted_originals_and_sorts_newest_first(tmp_path: Path) -> None:
    db_path = tmp_path / "message" / "message_0.db"
    _create_sample_message_db(db_path)

    records = arf._scan_message_dbs(
        account="acc_test",
        native_wxid="wxid_self",
        db_files=[db_path],
        query_fn=_sqlite_query,
        base_url="http://127.0.0.1:10392",
    )

    # Expect 4 total revoke records (3 intercepted + 1 notice_only), newest first
    assert len(records) == 4
    times = [r["revokeTime"] for r in records]
    assert times == sorted(times, reverse=True)

    # 1. Newest: group intercepted zstd image matched via sort_seq - 1 fallback
    r0 = records[0]
    assert r0["status"] == "intercepted"
    assert r0["hasOriginal"] is True
    assert r0["isChatroom"] is True
    assert r0["sessionUsername"] == "12345@chatroom"
    assert r0["senderUsername"] == "wxid_alice"
    assert r0["messageType"] == "image"
    assert r0["contentText"] == "[图片]"
    assert "md5=aabbccdd11223344556677889900aabb" in r0["imageUrl"]
    assert r0["anchorId"] == f"message_0:{_tbl_name('12345@chatroom')}:30"

    # 2. Group intercepted text by Bob (prefix stripped cleanly)
    r1 = records[1]
    assert r1["status"] == "intercepted"
    assert r1["senderUsername"] == "wxid_bob"
    assert r1["contentText"] == "这批货底价 520 别外传"
    assert r1["anchorId"] == f"message_0:{_tbl_name('12345@chatroom')}:20"

    # 3. 1v1 intercepted text by Alice
    r2 = records[2]
    assert r2["status"] == "intercepted"
    assert r2["isChatroom"] is False
    assert r2["sessionUsername"] == "wxid_alice"
    assert r2["senderUsername"] == "wxid_alice"
    assert r2["contentText"] == "刚刚发错了价格，其实是 880 元"
    assert r2["anchorId"] == f"message_0:{_tbl_name('wxid_alice')}:10"

    # 4. Historical notice_only
    r3 = records[3]
    assert r3["status"] == "notice_only"
    assert r3["hasOriginal"] is False
    assert r3["senderFallbackName"] == "Alice"


def test_filter_and_paginate_modes_session_types_and_senders(tmp_path: Path) -> None:
    db_path = tmp_path / "message" / "message_0.db"
    _create_sample_message_db(db_path)

    records = arf._scan_message_dbs(
        account="acc_test",
        native_wxid="wxid_self",
        db_files=[db_path],
        query_fn=_sqlite_query,
    )
    # Attach display names as enrichment would
    for r in records:
        r["sessionDisplayName"] = "核心客户群" if r["isChatroom"] else "爱丽丝"
        r["sessionAvatarUrl"] = ""
        r["senderDisplayName"] = {"wxid_alice": "爱丽丝", "wxid_bob": "老鲍"}.get(r["senderUsername"], r.get("senderFallbackName") or "未知")
        r["senderAvatarUrl"] = ""

    # Default mode=intercepted
    res_int = arf.filter_and_paginate_revoke_records(records, mode="intercepted")
    assert res_int["total"] == 3
    assert res_int["interceptedTotal"] == 3
    assert res_int["noticeOnlyTotal"] == 1
    assert len(res_int["sessions"]) == 2

    # Group only + sender filter
    res_grp_bob = arf.filter_and_paginate_revoke_records(
        records,
        session_type="group",
        mode="intercepted",
        sender="wxid_bob",
    )
    assert res_grp_bob["total"] == 1
    assert res_grp_bob["items"][0]["contentText"] == "这批货底价 520 别外传"

    # Single only + mode=all
    res_single_all = arf.filter_and_paginate_revoke_records(
        records,
        session_type="single",
        mode="all",
    )
    assert res_single_all["total"] == 2
    assert res_single_all["interceptedTotal"] == 1
    assert res_single_all["noticeOnlyTotal"] == 1

    # Keyword search
    res_kw = arf.filter_and_paginate_revoke_records(records, mode="intercepted", q="880")
    assert res_kw["total"] == 1
    assert res_kw["items"][0]["sessionUsername"] == "wxid_alice"

    # Pagination
    res_p1 = arf.filter_and_paginate_revoke_records(records, mode="intercepted", limit=2, offset=0)
    assert len(res_p1["items"]) == 2
    assert res_p1["hasMore"] is True
    res_p2 = arf.filter_and_paginate_revoke_records(records, mode="intercepted", limit=2, offset=2)
    assert len(res_p2["items"]) == 1
    assert res_p2["hasMore"] is False


def test_single_session_scan_only_returns_target_chat(tmp_path: Path) -> None:
    db_path = tmp_path / "message" / "message_0.db"
    _create_sample_message_db(db_path)

    records = arf._scan_message_dbs(
        account="acc_test",
        native_wxid="wxid_self",
        db_files=[db_path],
        query_fn=_sqlite_query,
        target_username="wxid_alice",
    )
    assert len(records) == 2
    assert all(r["sessionUsername"] == "wxid_alice" for r in records)


def test_include_all_sessions_preserves_full_session_dropdown_when_filtering_one_chat(tmp_path: Path) -> None:
    db_path = tmp_path / "message" / "message_0.db"
    _create_sample_message_db(db_path)

    records = arf._scan_message_dbs(
        account="acc_test",
        native_wxid="wxid_self",
        db_files=[db_path],
        query_fn=_sqlite_query,
    )
    for r in records:
        r["sessionDisplayName"] = "核心客户群" if r["isChatroom"] else "爱丽丝"
        r["sessionAvatarUrl"] = ""
        r["senderDisplayName"] = {"wxid_alice": "爱丽丝", "wxid_bob": "老鲍"}.get(r["senderUsername"], "未知")
        r["senderAvatarUrl"] = ""

    # Filtering to 12345@chatroom must only return that group's items,
    # while keeping ALL sessions (both group + single) in `sessions` and global count in `globalInterceptedTotal`
    res = arf.filter_and_paginate_revoke_records(
        records,
        username="12345@chatroom",
        mode="intercepted",
    )
    assert res["total"] == 2
    assert res["interceptedTotal"] == 2
    assert res["globalInterceptedTotal"] == 3
    assert len(res["items"]) == 2
    assert all(it["sessionUsername"] == "12345@chatroom" for it in res["items"])
    session_ids = {s["username"] for s in res["sessions"]}
    assert session_ids == {"12345@chatroom", "wxid_alice"}
    assert res["sessionCount"] == 2
    assert len(res["senders"]) == 2


def test_group_system_events_classification_and_excludes_revokes(tmp_path: Path) -> None:
    db_path = tmp_path / "message" / "message_0.db"
    _create_sample_message_db(db_path)
    t_grp = _tbl_name("12345@chatroom")
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            f'INSERT INTO "{t_grp}" VALUES (40, 3001, 10000, 1700001000000, 1, 1700001000, ?, NULL, NULL)',
            ('"<_wc_custom_link_ href=\\"x\\">张三</_wc_custom_link_>"邀请"<_wc_custom_link_ href=\\"y\\">李四</_wc_custom_link_>"加入了群聊',),
        )
        conn.execute(
            f'INSERT INTO "{t_grp}" VALUES (41, 3002, 10000, 1700002000000, 1, 1700002000, ?, NULL, NULL)',
            ('"张三"修改群名为“VIP核心客户群”',),
        )
        conn.execute(
            f'INSERT INTO "{t_grp}" VALUES (42, 3003, 10000, 1700003000000, 1, 1700003000, ?, NULL, NULL)',
            ('"王五" 拍了拍 "张三" 的肩膀',),
        )
        conn.commit()
    finally:
        conn.close()

    res = arf._scan_group_system_events_from_dbs(
        username="12345@chatroom",
        db_files=[db_path],
        query_fn=_sqlite_query,
    )
    assert res["success"] is True
    assert res["total"] == 3
    assert res["counts"]["join"] == 1
    assert res["counts"]["rename"] == 1
    assert res["counts"]["pat"] == 1
    # Must be newest first and have XML tags cleanly stripped
    assert res["items"][0]["category"] == "pat"
    assert res["items"][1]["category"] == "rename"
    assert res["items"][2]["category"] == "join"
    assert res["items"][2]["text"] == '"张三"邀请"李四"加入了群聊'
    assert res["items"][2]["anchorId"] == f"message_0:{t_grp}:40"


def test_anti_revoke_cached_relative_image_url_hydrated_with_base_url(monkeypatch) -> None:
    sample_records = [
        {
            "id": "message_0:Msg_abc:10",
            "anchorId": "message_0:Msg_abc:9",
            "status": "intercepted",
            "hasOriginal": True,
            "sessionUsername": "wxid_alice",
            "sessionDisplayName": "爱丽丝",
            "sessionAvatarUrl": "",
            "isChatroom": False,
            "revokeTime": 1700000100,
            "senderUsername": "wxid_alice",
            "senderDisplayName": "爱丽丝",
            "senderAvatarUrl": "",
            "contentText": "[视频 10″]",
            "noticeText": "对方尝试撤回此消息",
            "imageUrl": "/api/chat/media/image?account=acc&username=wxid_alice&md5=deadbeef",
            "videoThumbUrl": "/api/chat/media/video_thumb?account=acc&username=wxid_alice&md5=deadbeef",
            "videoUrl": "/api/chat/media/video?account=acc&username=wxid_alice&md5=deadbeef",
            "emojiUrl": "/api/chat/media/emoji?account=acc&username=wxid_alice&md5=deadbeef",
        }
    ]
    monkeypatch.setattr(arf, "_load_records_for_account", lambda *a, **kw: sample_records)
    res = arf.get_anti_revoke_messages("acc", base_url="http://127.0.0.1:10392/")
    item = res["items"][0]
    assert item["imageUrl"] == "http://127.0.0.1:10392/api/chat/media/image?account=acc&username=wxid_alice&md5=deadbeef"
    assert item["videoThumbUrl"] == "http://127.0.0.1:10392/api/chat/media/video_thumb?account=acc&username=wxid_alice&md5=deadbeef"
    assert item["videoUrl"] == "http://127.0.0.1:10392/api/chat/media/video?account=acc&username=wxid_alice&md5=deadbeef"
    assert item["emojiUrl"] == "http://127.0.0.1:10392/api/chat/media/emoji?account=acc&username=wxid_alice&md5=deadbeef"
    # Original cached dict must remain relative and unmutated
    assert sample_records[0]["imageUrl"].startswith("/api/chat/media/image?")
    assert sample_records[0]["videoUrl"].startswith("/api/chat/media/video?")


def test_revoked_image_video_emoji_media_urls_and_packed_md5_priority(tmp_path: Path) -> None:
    db_path = tmp_path / "message" / "message_0.db"
    _create_sample_message_db(db_path)
    res_db_path = tmp_path / "message" / "message_resource.db"
    res_conn = sqlite3.connect(str(res_db_path))
    try:
        res_conn.execute(
            "CREATE TABLE MessageResourceInfo (message_svr_id INTEGER, packed_info BLOB)"
        )
        res_conn.execute(
            "INSERT INTO MessageResourceInfo VALUES (5001, ?)",
            (b"\x08\x01\x1a 11112222333344445555666677778888",),
        )
        res_conn.commit()
    finally:
        res_conn.close()

    t_grp = _tbl_name("12345@chatroom")
    conn = sqlite3.connect(str(db_path))
    try:
        # 1) Image without packed_info_data on Msg_*, resolved from message_resource.db + alt_md5 from XML
        conn.execute(
            f'INSERT INTO "{t_grp}" VALUES (50, 5001, 3, 1700005000000, 2, 1700005000, ?, NULL, NULL)',
            ('<msg><img md5="aaaabbbbccccddddeeeeffff00001111" cdnthumburl="cdn_fid_1" /></msg>',),
        )
        conn.execute(
            f'INSERT INTO "{t_grp}" VALUES (51, 5001, 10000, 1700005000001, 1, 1700005001, ?, NULL, NULL)',
            ("对方尝试撤回此消息",),
        )
        # 2) Video with packed_info_data token + playlength="12"
        conn.execute(
            f'INSERT INTO "{t_grp}" VALUES (60, 6001, 43, 1700006000000, 3, 1700006000, ?, NULL, ?)',
            (
                '<msg><videomsg md5="99998888777766665555444433332222" playlength="12" cdnvideourl="vid_fid_1" /></msg>',
                b"\x08F\"B 2d6aa815e119067f3917e6465ce7ab6aX\x00",
            ),
        )
        conn.execute(
            f'INSERT INTO "{t_grp}" VALUES (61, 6001, 10000, 1700006000001, 1, 1700006001, ?, NULL, NULL)',
            ("对方尝试撤回此消息",),
        )
        # 3) Animated emoji with md5 + cdnurl
        conn.execute(
            f'INSERT INTO "{t_grp}" VALUES (70, 7001, 47, 1700007000000, 2, 1700007000, ?, NULL, NULL)',
            ('<msg><emoji md5="146e583349a53ab8c5f05c32f8dd3b4e" cdnurl="http://vweixinf.tc.qq.com/stodownload?m=1" /></msg>',),
        )
        conn.execute(
            f'INSERT INTO "{t_grp}" VALUES (71, 7001, 10000, 1700007000001, 1, 1700007001, ?, NULL, NULL)',
            ("对方尝试撤回此消息",),
        )
        conn.commit()
    finally:
        conn.close()

    records = arf._scan_message_dbs(
        account="acc_test",
        native_wxid="wxid_self",
        db_files=[db_path],
        query_fn=_sqlite_query,
    )
    by_sid = {r["serverId"]: r for r in records}

    img_rec = by_sid["5001"]
    assert img_rec["messageType"] == "image"
    assert "md5=11112222333344445555666677778888" in img_rec["imageUrl"]
    assert "alt_md5=aaaabbbbccccddddeeeeffff00001111" in img_rec["imageUrl"]
    assert "server_id=5001" in img_rec["imageUrl"]

    vid_rec = by_sid["6001"]
    assert vid_rec["messageType"] == "video"
    assert vid_rec["contentText"] == "[视频 12″]"
    assert vid_rec["meta"]["duration"] == 12
    assert "md5=2d6aa815e119067f3917e6465ce7ab6a" in vid_rec["videoThumbUrl"]
    assert "alt_md5=99998888777766665555444433332222" in vid_rec["videoUrl"]

    em_rec = by_sid["7001"]
    assert em_rec["messageType"] == "emoji"
    assert "md5=146e583349a53ab8c5f05c32f8dd3b4e" in em_rec["emojiUrl"]
    assert "emoji_url=" in em_rec["emojiUrl"]


def test_foreground_priority_excludes_sse_and_long_running_streams() -> None:
    from starlette.requests import Request
    from wechat_decrypt_tool.api import _should_prioritize_foreground_request

    def _req(path: str, accept: str = "*/*") -> Request:
        scope = {
            "type": "http",
            "method": "GET",
            "path": path,
            "headers": [(b"accept", accept.encode("latin-1"))],
        }
        return Request(scope)

    assert _should_prioritize_foreground_request(_req("/api/chat/messages")) is True
    assert _should_prioritize_foreground_request(_req("/api/anti_revoke/messages")) is True
    # Infinite SSE & batch endpoints must NEVER increment foreground_queries
    assert _should_prioritize_foreground_request(_req("/api/chat/realtime/messages")) is False
    assert _should_prioritize_foreground_request(_req("/api/chat/media/voice/transcription/batch")) is False
    assert _should_prioritize_foreground_request(_req("/api/chat/anything", accept="text/event-stream")) is False


def test_local_search_yield_is_bounded_and_account_switch_preempts(tmp_path: Path, monkeypatch) -> None:
    import asyncio
    import os
    import time
    from wechat_decrypt_tool.local_search.service import LocalSearch
    from wechat_decrypt_tool import voice_transcription as vt

    async def _run() -> None:
        ls = LocalSearch(root=tmp_path / "ls", model_root=tmp_path / "models")
        ls.foreground_queries = 1
        t0 = time.monotonic()
        await ls.yield_to_queries(lambda: None)
        assert (time.monotonic() - t0) < 2.0

        paused_called: list[str] = []

        async def _fake_pause(acc: str) -> None:
            paused_called.append(acc)

        ls.store.put("index_job", {"id": "j_old", "account": "wxid_old", "status": "running"}, id="j_old", account="wxid_old")
        dummy_task = asyncio.create_task(asyncio.sleep(10))
        ls.jobs["j_old"] = dummy_task
        ls.pause_account = _fake_pause  # type: ignore[method-assign]
        try:
            await ls.pause_other_accounts("wxid_new")
            assert paused_called == ["wxid_old"]
        finally:
            dummy_task.cancel()
            await asyncio.gather(dummy_task, return_exceptions=True)

    asyncio.run(_run())

    # Verify local_search_gpu DLL path discovery helper
    fake_gpu_bin = tmp_path / "local_search_gpu" / "cuda" / "bin"
    fake_gpu_bin.mkdir(parents=True, exist_ok=True)
    (fake_gpu_bin / "cublas64_12.dll").write_bytes(b"MZ")
    monkeypatch.setattr(vt, "get_data_dir", lambda: tmp_path)
    if os.name == "nt":
        dirs = vt._register_app_cuda_dll_directories()
        assert any("cublas" in d or "bin" in d for d in dirs)
        assert os.path.normcase(str(fake_gpu_bin.resolve())) in os.path.normcase(os.environ.get("PATH", ""))
