"""Regression tests for the local-existence flags on `/api/files/list`.

Context
-------
`routers/files.py` used to rebuild a file name from `message_meta.text`, which
is *not* a filename: `chat_search_index._build_worker` tokenizes the search
body into one-space-per-character and joins `content` + `title` with a
newline. Feeding that through `_clean_fts_filename` produced a doubled name
(`2024年度报告.pdf2024年度报告.pdf`), so every disk lookup missed and
`is_local_exists` was always false.

The fix reads the real title out of `message_fts.payload_json` (step 1) and
resolves disk paths for the requested page only (step 2). These tests pin both.

Fixtures are synthetic; no real WeChat data is touched. The account is
registered by pointing `WECHAT_TOOL_OUTPUT_DIR` at a temp dir, so the repo's
own `output/` is never written to.
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from wechat_decrypt_tool.chat_helpers import _to_char_token_text
from wechat_decrypt_tool.routers.files import list_unified_files

ACCOUNT = "wxid_testfixture"

# Two distinct md5s so the fixture cannot pass by coincidence.
VIDEO_MD5 = "0123456789abcdef0123456789abcdef"
IMAGE_MD5 = "fedcba9876543210fedcba9876543210"

DOC_RELATIVE = Path("msg/file/2024-01/2024年度报告.pdf")
VIDEO_RELATIVE = Path(f"msg/video/2024-01/{VIDEO_MD5}.mp4")
IMAGE_RELATIVE = Path(f"msg/attach/deadbeef/Img/{IMAGE_MD5}.dat")


def _make_sqlite(path: Path, statements: list[tuple[str, tuple]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        for sql, params in statements:
            conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _build_index_db(path: Path, rows: list[dict]) -> None:
    """Create a `chat_search_index.db` with the real `message_fts` schema."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS message_fts USING fts5(
                text,
                username UNINDEXED,
                render_type UNINDEXED,
                create_time UNINDEXED,
                sort_seq UNINDEXED,
                local_id UNINDEXED,
                server_id UNINDEXED,
                local_type UNINDEXED,
                db_stem UNINDEXED,
                table_name UNINDEXED,
                sender_username UNINDEXED,
                is_hidden UNINDEXED,
                is_official UNINDEXED,
                payload_json UNINDEXED,
                tokenize='unicode61'
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS message_meta (
                rowid INTEGER PRIMARY KEY,
                text TEXT NOT NULL,
                username TEXT NOT NULL,
                render_type TEXT NOT NULL,
                create_time INTEGER NOT NULL DEFAULT 0,
                sort_seq INTEGER NOT NULL DEFAULT 0,
                local_id INTEGER NOT NULL DEFAULT 0,
                server_id INTEGER NOT NULL DEFAULT 0,
                local_type INTEGER NOT NULL DEFAULT 0,
                db_stem TEXT NOT NULL,
                table_name TEXT NOT NULL,
                sender_username TEXT NOT NULL,
                is_hidden INTEGER NOT NULL DEFAULT 0,
                is_official INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        for row in rows:
            tokenized = _to_char_token_text(row["content"] + "\n" + row["title"])
            payload = json.dumps(
                {
                    "title": row["title"],
                    "content": row["content"],
                    "renderType": row["render_type"],
                },
                ensure_ascii=False,
            )
            params = (
                row["rowid"],
                tokenized,
                ACCOUNT,
                row["render_type"],
                row["create_time"],
                0,
                row["local_id"],
                row["server_id"],
                row["local_type"],
                "message_0",
                "Msg_test",
                ACCOUNT,
                0,
                0,
                payload,
            )
            conn.execute(
                "INSERT INTO message_fts("
                "rowid, text, username, render_type, create_time, sort_seq, local_id, server_id, "
                "local_type, db_stem, table_name, sender_username, is_hidden, is_official, payload_json"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                params,
            )
            # The real builder writes message_meta in the same pass. Mirror it
            # so the fixture is faithful and the legacy reader has a table to
            # hit -- otherwise the old code fails for the wrong reason.
            conn.execute(
                "INSERT OR REPLACE INTO message_meta("
                "rowid, text, username, render_type, create_time, sort_seq, local_id, server_id, "
                "local_type, db_stem, table_name, sender_username, is_hidden, is_official"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                params[:14],
            )
        conn.commit()
    finally:
        conn.close()


class FilesLocalReadyTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

        # Redirect every runtime path into the temp dir.
        self._prev_output = os.environ.get("WECHAT_TOOL_OUTPUT_DIR")
        os.environ["WECHAT_TOOL_OUTPUT_DIR"] = str(self.root / "output")
        self.addCleanup(self._restore_env)

        self.account_dir = self.root / "output" / "databases" / ACCOUNT
        self.wxid_dir = self.root / "xwechat_files" / ACCOUNT

        self._make_account()
        self._make_media()
        self._make_index()

    def _restore_env(self) -> None:
        if self._prev_output is None:
            os.environ.pop("WECHAT_TOOL_OUTPUT_DIR", None)
        else:
            os.environ["WECHAT_TOOL_OUTPUT_DIR"] = self._prev_output

    def _make_account(self) -> None:
        self.account_dir.mkdir(parents=True, exist_ok=True)
        # session.db / contact.db make this a recognised decrypted account.
        _make_sqlite(self.account_dir / "session.db", [("CREATE TABLE t (x INTEGER)", [])])
        _make_sqlite(
            self.account_dir / "contact.db",
            [
                ("CREATE TABLE contact (username TEXT, nick_name TEXT, remark TEXT)", []),
                ("INSERT INTO contact VALUES (?, ?, ?)", (ACCOUNT, "测试账号", "")),
            ],
        )
        # Direct-mode source marker (no `import_mode`, so it is not treated as
        # an imported snapshot and `wxid_dir` is honoured).
        (self.account_dir / "_source.json").write_text(
            json.dumps({"wxid_dir": str(self.wxid_dir)}), encoding="utf-8"
        )

    def _make_media(self) -> None:
        for relative, payload in (
            (DOC_RELATIVE, b"%PDF-1.4 fake report body"),
            (VIDEO_RELATIVE, b"\x00\x00\x00\x18ftypmp42fakevideo"),
            (IMAGE_RELATIVE, b"fake image bytes"),
        ):
            target = self.wxid_dir / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)

    def _make_index(self) -> None:
        _build_index_db(
            self.account_dir / "chat_search_index.db",
            [
                {
                    "rowid": 1,
                    "render_type": "file",
                    "content": "[文件] 2024年度报告.pdf",
                    "title": "2024年度报告.pdf",
                    "create_time": 1705312800,
                    "local_id": 101,
                    "server_id": 9001,
                    "local_type": 49,
                },
                {
                    "rowid": 2,
                    "render_type": "video",
                    "content": "[视频]",
                    "title": "",
                    "create_time": 1705399200,
                    "local_id": 102,
                    "server_id": 9002,
                    "local_type": 43,
                },
                {
                    "rowid": 3,
                    "render_type": "voice",
                    "content": "[语音 3秒]",
                    "title": "",
                    "create_time": 1705485600,
                    "local_id": 103,
                    "server_id": 9003,
                    "local_type": 34,
                },
            ],
        )

    def _list(self, **kwargs) -> dict:
        params = {
            "account": ACCOUNT,
            "source": "all",
            "category": "all",
            "keyword": "",
            "source_id": None,
            "exclude_sources": None,
            "offset": 0,
            "limit": 50,
        }
        params.update(kwargs)
        return asyncio.run(list_unified_files(**params))

    # -- step 1: the real filename reaches the response -------------------
    def test_file_message_title_is_not_doubled(self) -> None:
        result = self._list()
        docs = [it for it in result["items"] if it["category"] == "doc"]
        self.assertEqual(len(docs), 1, result["items"])
        self.assertEqual(docs[0]["filename"], "2024年度报告.pdf")

    def test_file_message_is_local_ready(self) -> None:
        result = self._list()
        docs = [it for it in result["items"] if it["category"] == "doc"]
        self.assertEqual(len(docs), 1)
        doc = docs[0]
        self.assertTrue(doc["is_local_exists"], "doc should resolve on disk")
        self.assertGreater(doc["size_bytes"], 0, "size must be read from disk")
        self.assertTrue(Path(doc["local_path"]).is_file())
        self.assertEqual(Path(doc["local_path"]), self.wxid_dir / DOC_RELATIVE)

    def test_summary_counts_the_doc_but_not_yet_video(self) -> None:
        summary = self._list()["summary"]
        self.assertEqual(summary["doc_count"], 1)
        self.assertEqual(summary["video_count"], 1)
        # Only the doc is resolvable today; video/voice need steps B/C/D/E.
        self.assertEqual(summary["local_ready_count"], 1)

    # -- known gaps, pinned so a later fix must update these --------------
    def test_video_is_still_not_local_ready_until_step_bcd(self) -> None:
        """Steps B/C/D (msg/video index + md5 via hardlink) are not done yet.

        The video file really exists at `msg/video/<md5>.mp4`; the endpoint
        cannot find it because `files.py` only walks `msg/file` and the index
        row carries no md5. Flip this to assertTrue once B/C/D land.
        """
        result = self._list(category="video")
        videos = [it for it in result["items"] if it["category"] == "video"]
        self.assertEqual(len(videos), 1)
        video = videos[0]
        self.assertTrue((self.wxid_dir / VIDEO_RELATIVE).is_file(), "fixture sanity")
        self.assertFalse(video["is_local_exists"])

    def test_voice_is_still_not_local_ready_until_step_e(self) -> None:
        """Voice is a BLOB in media_*.db, not a file; step E is pending."""
        result = self._list(category="voice")
        voices = [it for it in result["items"] if it["category"] == "voice"]
        self.assertEqual(len(voices), 1)
        self.assertFalse(voices[0]["is_local_exists"])

    # -- pre-v4 index without `payload_json` must still list rows ----------
    def test_legacy_index_without_payload_json_is_listed_but_unresolved(self) -> None:
        """A real pre-v4 `message_fts` lacks `payload_json`, `server_id`, ...

        This guards the *worse* regression, not the original bug: selecting a
        column the index does not have raised `no such column`, the outer
        `except` logged and swallowed it, and the entire file list came back
        empty. Emptying the page is strictly worse than the doubled filename
        it replaced, so the contract here is:

          * the request still succeeds and the rows are still listed;
          * those rows are NOT resolvable, because without `title` the legacy
            FTS body rebuilds a doubled name -- which is the documented reason
            to rebuild the index, not a crash.

        The schema below is the *actual* earliest one: five columns only. An
        earlier version of this fixture kept `server_id`/`sender_username`,
        which hid the fact that those columns are missing too -- probing only
        `payload_json` still raised on them and still emptied the list.

        Scoped deliberately to a legacy index only, so it cannot overlap with
        `test_file_message_is_local_ready`, which covers the healthy path.
        """
        legacy = self.account_dir / "legacy_index.db"
        conn = sqlite3.connect(str(legacy))
        try:
            conn.execute(
                """
                CREATE VIRTUAL TABLE message_fts USING fts5(
                    text, username UNINDEXED, render_type UNINDEXED,
                    create_time UNINDEXED, local_id UNINDEXED,
                    tokenize='unicode61'
                )
                """
            )
            conn.execute(
                "INSERT INTO message_fts("
                "text, username, render_type, create_time, local_id"
                ") VALUES (?, ?, ?, ?, ?)",
                (
                    _to_char_token_text("[文件] 2024年度报告.pdf\n2024年度报告.pdf"),
                    ACCOUNT,
                    "file",
                    1705312800,
                    201,
                ),
            )
            conn.commit()
        finally:
            conn.close()

        # Sanity: this index really lacks every column the healthy path needs.
        probe = sqlite3.connect(str(legacy))
        try:
            columns = {str(row[1] or "").lower() for row in probe.execute("PRAGMA table_info(message_fts)")}
        finally:
            probe.close()
        for missing in ("payload_json", "server_id", "sender_username"):
            self.assertNotIn(missing, columns, f"fixture must be a real pre-v4 schema ({missing})")

        # Swap it in for the duration of one call.
        main_index = self.account_dir / "chat_search_index.db"
        backup = self.account_dir / "chat_search_index.db.bak"
        main_index.rename(backup)
        legacy.rename(main_index)
        try:
            result = self._list()
        finally:
            main_index.rename(legacy)
            backup.rename(main_index)

        self.assertEqual(result["status"], "success")
        self.assertEqual(len(result["items"]), 1, "legacy index must not empty the list")
        row = result["items"][0]
        self.assertEqual(row["category"], "doc")
        # Without `title` the name is unusable, so nothing may claim to be local.
        self.assertFalse(row["is_local_exists"], "legacy rows must not claim to be on disk")
        self.assertEqual(row["size_bytes"], -1)
        self.assertEqual(row["local_path"], "")

    # -- step 2: pagination must not change the answer --------------------
    def test_pagination_resolves_its_own_page(self) -> None:
        first = self._list(offset=0, limit=1)
        self.assertEqual(len(first["items"]), 1)
        # Page size 1 still resolves the single row it returns.
        row = first["items"][0]
        if row["category"] == "doc":
            self.assertTrue(row["is_local_exists"])
        second = self._list(offset=1, limit=1)
        self.assertEqual(len(second["items"]), 1)
        self.assertNotEqual(first["items"][0]["id"], second["items"][0]["id"])

    def test_total_and_summary_are_page_independent(self) -> None:
        paged = self._list(offset=0, limit=1)
        everything = self._list(offset=0, limit=100)
        self.assertEqual(paged["total"], everything["total"])
        self.assertEqual(paged["summary"], everything["summary"])


if __name__ == "__main__":
    unittest.main()
