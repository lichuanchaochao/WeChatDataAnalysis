from __future__ import annotations

import asyncio
import importlib
import json
import os
import sqlite3
import sys
import types
from pathlib import Path
from unittest import mock

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _encode_mmkv_varint(val: int) -> bytes:
    out = bytearray()
    v = int(val)
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _encode_mmkv_string_entry(key: str, val_str: str) -> bytes:
    kb = key.encode("utf-8")
    vb = val_str.encode("utf-8")
    payload = _encode_mmkv_varint(len(vb)) + vb
    return _encode_mmkv_varint(len(kb)) + kb + _encode_mmkv_varint(len(payload)) + payload


def _encode_mmkv_raw_entry(key: str, raw_payload: bytes) -> bytes:
    kb = key.encode("utf-8")
    return _encode_mmkv_varint(len(kb)) + kb + _encode_mmkv_varint(len(raw_payload)) + raw_payload


def test_global_config_passive_flags_do_not_hijack_nickname_to_other_wxid(tmp_path: Path):
    """Regression for duplicate '设计四毛': mmkv_key_user_info_before_login_<other_wxid> must NEVER overwrite current_user."""
    from wechat_decrypt_tool import wechat_detection

    plaintext = (
        b"\x00\x00\x00\x00"
        + _encode_mmkv_string_entry("mmkv_key_user_name", "wxid_ppw2hogrraqw22")
        + _encode_mmkv_raw_entry("mmkv_key_user_info_before_login_wxid_qe5u8aabxju622", b"\x04\x08\x00\x10\x00")
        + _encode_mmkv_string_entry("mmkv_key_notify_device_name_wxid_20zddneas17222", "android")
        + _encode_mmkv_string_entry("mmkv_key_head_img_url", "https://wx.qlogo.cn/mmhead/simao/0")
        + _encode_mmkv_string_entry("mmkv_key_nick_name", "设计四毛")
    )

    with mock.patch.object(wechat_detection, "_read_global_config_plaintext", return_value=plaintext):
        profiles = wechat_detection.parse_all_account_profiles_from_global_config(str(tmp_path))

    assert profiles["wxid_ppw2hogrraqw22"]["nickname"] == "设计四毛"
    assert profiles["wxid_ppw2hogrraqw22"]["avatar"] == "https://wx.qlogo.cn/mmhead/simao/0"
    assert profiles.get("wxid_qe5u8aabxju622", {}) == {}
    assert profiles.get("wxid_20zddneas17222", {}) == {}


def test_cross_account_contact_db_resolves_all_undecrypted_nicknames_and_syncs_account_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Undecrypted accounts resolve real WeChat nicknames/aliases/avatars from already-decrypted contact.db."""
    monkeypatch.setenv("WECHAT_TOOL_DATA_DIR", str(tmp_path))
    import wechat_decrypt_tool.app_paths as app_paths
    import wechat_decrypt_tool.wechat_detection as wd

    importlib.reload(app_paths)
    importlib.reload(wd)

    db_root = tmp_path / "output" / "databases"
    acc_li = db_root / "wxid_p1hz4zqg7onh41"
    acc_simao = db_root / "wxid_ppw2hogrraqw22"
    acc_li.mkdir(parents=True)
    acc_simao.mkdir(parents=True)

    conn = sqlite3.connect(str(acc_li / "contact.db"))
    conn.execute(
        "CREATE TABLE contact (username TEXT, alias TEXT, remark TEXT, nick_name TEXT, big_head_url TEXT, small_head_url TEXT)"
    )
    conn.executemany(
        "INSERT INTO contact VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("wxid_p1hz4zqg7onh41", "a67273281", "", "Li", "https://wx.qlogo.cn/li/0", ""),
            ("wxid_ppw2hogrraqw22", "zx60853", "", "设计四毛", "https://wx.qlogo.cn/simao/0", ""),
            ("wxid_qe5u8aabxju622", "hy60812", "", "黑鹰", "https://wx.qlogo.cn/heiying/0", ""),
            ("wxid_20zddneas17222", "xgp3124", "直播号", "西卡驰-专业游戏直播调试", "https://wx.qlogo.cn/xikachi/0", ""),
            ("wxid_qs7xe2cnw0vj12", "", "", "南京一锅端", "", "https://wx.qlogo.cn/nanjing/132"),
        ],
    )
    conn.commit()
    conn.close()

    resolved = wd.resolve_all_account_profiles(
        [
            "wxid_p1hz4zqg7onh41_0847",
            "wxid_ppw2hogrraqw22_9669",
            "wxid_qe5u8aabxju622_a9bc",
            "wxid_20zddneas17222_980b",
            "wxid_qs7xe2cnw0vj12_419b",
        ]
    )

    assert resolved["wxid_p1hz4zqg7onh41_0847"]["nickname"] == "Li"
    assert resolved["wxid_p1hz4zqg7onh41_0847"]["profile_source"] == "self_db"
    assert resolved["wxid_qe5u8aabxju622_a9bc"]["nickname"] == "黑鹰"
    assert resolved["wxid_qe5u8aabxju622_a9bc"]["alias"] == "hy60812"
    assert resolved["wxid_20zddneas17222_980b"]["nickname"] == "西卡驰-专业游戏直播调试"
    assert resolved["wxid_20zddneas17222_980b"]["remark"] == "直播号"
    assert resolved["wxid_qs7xe2cnw0vj12_419b"]["nickname"] == "南京一锅端"

    # Decrypted directory account.json is automatically populated so /api/chat/accounts shows nickname immediately
    simao_json = json.loads((acc_simao / "account.json").read_text(encoding="utf-8"))
    assert simao_json["nickname"] == "设计四毛"
    assert simao_json["selfDisplayName"] == "设计四毛"


def test_v4_db_key_strictly_isolates_multi_wechat_pids():
    """When 4 WeChats run simultaneously, V4 scan ONLY scans matched target PID and blocks if target is unlogged-in."""
    from wechat_decrypt_tool import key_service

    dll_key = bytes.fromhex("22" * 32)
    called_pids: list[int] = []

    def fake_recover(pid, db_path, internal_key=None):
        called_pids.append(pid)
        raise RuntimeError("not ready")

    fake_key_v4 = types.SimpleNamespace(recover_key=fake_recover)
    fake_pymem = types.SimpleNamespace(
        Pymem=mock.Mock(return_value=types.SimpleNamespace(process_id=1001))
    )

    # 1) Matched PID 2002 fails -> must NOT spill over into other accounts' PIDs 1001, 3003, 4004!
    with mock.patch.object(
        key_service, "_resolve_v4_probe_db_file", return_value=Path("D:/wx/wxid_b/db_storage/session.db")
    ), mock.patch.object(
        key_service, "_load_internal_db_key_candidates", return_value=[dll_key]
    ), mock.patch.object(
        key_service, "_match_wechat_pids_for_db_storage", return_value=([2002], [1001, 2002, 3003, 4004])
    ), mock.patch.object(
        key_service, "_find_other_account_wechat_pids", return_value=[1001, 3003, 4004]
    ), mock.patch.object(
        key_service.importlib, "import_module", return_value=fake_key_v4
    ), mock.patch.dict(sys.modules, {"pymem": fake_pymem}, clear=False):
        with pytest.raises(RuntimeError):
            key_service._get_db_key_with_v4("D:/wx/wxid_b/db_storage")

    assert called_pids == [2002]

    # 2) Selected account is NOT logged in while 3 other accounts ARE logged in -> block immediately (0 PIDs scanned!)
    called_pids.clear()
    with mock.patch.object(
        key_service, "_resolve_v4_probe_db_file", return_value=Path("D:/wx/wxid_unlogged/db_storage/session.db")
    ), mock.patch.object(
        key_service, "_load_internal_db_key_candidates", return_value=[dll_key]
    ), mock.patch.object(
        key_service, "_match_wechat_pids_for_db_storage", return_value=([], [1001, 3003, 4004])
    ), mock.patch.object(
        key_service, "_find_other_account_wechat_pids", return_value=[1001, 3003, 4004]
    ), mock.patch.object(
        key_service.importlib, "import_module", return_value=fake_key_v4
    ), mock.patch.dict(sys.modules, {"pymem": fake_pymem}, clear=False):
        with pytest.raises(RuntimeError, match="未在电脑端登录"):
            key_service._get_db_key_with_v4("D:/wx/wxid_unlogged/db_storage")

    assert called_pids == []


def test_desktop_window_binding_prevents_cross_account_window_hijack(tmp_path: Path):
    """Desktop sender/scanner must bind to target account's PID and block if only other accounts are logged in."""
    from wechat_decrypt_tool import wechat_sender

    acc_dir = tmp_path / "output" / "databases" / "wxid_target"
    acc_dir.mkdir(parents=True)
    live_db_storage = tmp_path / "xwechat_files" / "wxid_target_9669" / "db_storage"
    live_db_storage.mkdir(parents=True)
    (acc_dir / "_source.json").write_text(
        json.dumps({"db_storage_path": str(live_db_storage)}),
        encoding="utf-8",
    )

    with mock.patch.object(wechat_sender, "IS_WINDOWS", True), mock.patch(
        "wechat_decrypt_tool.key_service._match_wechat_pids_for_db_storage",
        return_value=([42316], [10001, 20002, 42316]),
    ), mock.patch(
        "wechat_decrypt_tool.key_service._find_other_account_wechat_pids",
        return_value=[10001, 20002],
    ):
        pid, strict_bound, abort_reason = wechat_sender.resolve_account_wechat_pid(
            "wxid_target", account_dir=acc_dir, configured_pid=0
        )
    assert pid == 42316
    assert strict_bound is True
    assert abort_reason == ""

    # Target account closed while other 2 WeChats remain open -> strict block!
    with mock.patch.object(wechat_sender, "IS_WINDOWS", True), mock.patch(
        "wechat_decrypt_tool.key_service._match_wechat_pids_for_db_storage",
        return_value=([], [10001, 20002]),
    ), mock.patch(
        "wechat_decrypt_tool.key_service._find_other_account_wechat_pids",
        return_value=[10001, 20002],
    ):
        pid2, strict_bound2, abort_reason2 = wechat_sender.resolve_account_wechat_pid(
            "wxid_target", account_dir=acc_dir, configured_pid=0
        )
    assert pid2 == 0
    assert strict_bound2 is True
    assert "target_account_wechat_not_logged_in" in abort_reason2


def test_db_only_account_is_switchable_even_when_image_key_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Skipping optional Step 2 (Image Key) must still list the decrypted account in switchableAccounts."""
    monkeypatch.setenv("WECHAT_TOOL_DATA_DIR", str(tmp_path))
    import wechat_decrypt_tool.app_paths as app_paths
    import wechat_decrypt_tool.key_store as key_store
    import wechat_decrypt_tool.chat_accounts as chat_accounts
    import wechat_decrypt_tool.routers.chat as chat_router

    importlib.reload(app_paths)
    importlib.reload(key_store)
    importlib.reload(chat_accounts)

    acc_dir = tmp_path / "output" / "databases" / "wxid_ppw2hogrraqw22"
    acc_dir.mkdir(parents=True)
    for db_name in ("session.db", "contact.db"):
        c = sqlite3.connect(str(acc_dir / db_name))
        c.execute("CREATE TABLE t (id INT)")
        c.commit()
        c.close()
    (acc_dir / "account.json").write_text(
        json.dumps({"nickname": "设计四毛", "selfDisplayName": "设计四毛"}, ensure_ascii=False),
        encoding="utf-8",
    )
    key_store.upsert_account_keys_in_store("wxid_ppw2hogrraqw22", db_key="a" * 64)

    contexts = chat_accounts.list_chat_account_contexts()
    assert len(contexts) == 1
    ctx = contexts[0]
    assert ctx.keys_ready is False
    assert ctx.switchable is True

    with mock.patch.object(chat_router, "list_chat_account_contexts", return_value=contexts), mock.patch.object(
        chat_router.SNS_REALTIME_AUTOSYNC, "ensure_account"
    ):
        resp = asyncio.run(chat_router.list_chat_accounts())

    assert "wxid_ppw2hogrraqw22" in resp["switchableAccounts"]
    assert resp["keyReadyAccounts"] == []
    info = resp["accountInfos"][0]
    assert info["switchable"] is True
    assert info["selfDisplayName"] == "设计四毛"


def test_frontend_skip_switches_account_and_dialog_refreshes():
    decrypt_src = (ROOT / "frontend" / "pages" / "decrypt.vue").read_text(encoding="utf-8")
    sidebar_src = (ROOT / "frontend" / "components" / "SidebarRail.vue").read_text(encoding="utf-8")
    chat_src = (ROOT / "frontend" / "pages" / "chat" / "[[username]].vue").read_text(encoding="utf-8")

    skip_idx = decrypt_src.index("const skipToChat = async () =>")
    skip_block = decrypt_src[skip_idx:]
    assert "await chatAccounts.ensureLoaded({ force: true })" in skip_block
    assert "chatAccounts.setSelectedAccount(targetAcc)" in skip_block
    assert "skip-chat:switched-account" in skip_block

    dialog_idx = sidebar_src.index("const openAccountDialog = async () =>")
    dialog_block = sidebar_src[dialog_idx : dialog_idx + 260]
    assert "await chatAccounts.ensureLoaded({ force: true })" in dialog_block

    assert "keepalive-activate:account-sync" in chat_src
