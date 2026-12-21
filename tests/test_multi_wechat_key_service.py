from __future__ import annotations

import sys
import types
from pathlib import Path
from unittest import mock

import pytest

from wechat_decrypt_tool import key_service


class _FakeWxKey:
    def __init__(self, key_hex: str):
        self.key_hex = key_hex
        self.init_pids: list[int] = []
        self.cleanups = 0

    def initialize_hook(self, pid: int) -> bool:
        self.init_pids.append(pid)
        return True

    def poll_key_data(self):
        return {"key": self.key_hex}

    def get_status_message(self):
        return (None, 0)

    def cleanup_hook(self):
        self.cleanups += 1


def test_v4_prioritizes_matched_pid_and_iterates_all_multi_wechat_pids():
    dll_key = bytes.fromhex("11" * 32)
    called_pids: list[int] = []

    def fake_recover(pid, db_path, internal_key=None):
        called_pids.append(pid)
        if pid == 2002:
            return "A" * 64
        raise RuntimeError("key not in this process")

    fake_key_v4 = types.SimpleNamespace(recover_key=fake_recover)
    fake_pymem = types.SimpleNamespace(
        Pymem=mock.Mock(return_value=types.SimpleNamespace(process_id=1001))
    )

    # Case 1: handle match finds PID 2002 directly -> scanned first, 1001 not even needed
    with mock.patch.object(
        key_service, "_resolve_v4_probe_db_file", return_value=Path("D:/wx/wxid_b/db_storage/session.db")
    ), mock.patch.object(
        key_service, "_load_internal_db_key_candidates", return_value=[dll_key]
    ), mock.patch.object(
        key_service, "_match_wechat_pids_for_db_storage", return_value=([2002], [1001, 2002])
    ), mock.patch.object(
        key_service.importlib, "import_module", return_value=fake_key_v4
    ), mock.patch.dict(sys.modules, {"pymem": fake_pymem}, clear=False):
        res = key_service._get_db_key_with_v4("D:/wx/wxid_b/db_storage")

    assert res["db_key"] == "bb" * 32
    assert res["matched_pid"] == 2002
    assert called_pids == [2002]

    # Case 2: handle match unavailable (e.g., AccessDenied) -> tries pymem PID 1001 then falls through to 2002
    called_pids.clear()
    with mock.patch.object(
        key_service, "_resolve_v4_probe_db_file", return_value=Path("D:/wx/wxid_b/db_storage/session.db")
    ), mock.patch.object(
        key_service, "_load_internal_db_key_candidates", return_value=[dll_key]
    ), mock.patch.object(
        key_service, "_match_wechat_pids_for_db_storage", return_value=([], [1001, 2002])
    ), mock.patch.object(
        key_service.importlib, "import_module", return_value=fake_key_v4
    ), mock.patch.dict(sys.modules, {"pymem": fake_pymem}, clear=False):
        res2 = key_service._get_db_key_with_v4("D:/wx/wxid_b/db_storage")

    assert res2["db_key"] == "bb" * 32
    assert res2["matched_pid"] == 2002
    assert called_pids == [1001, 2002]


def test_hook_selective_exit_only_kills_target_and_excludes_others(tmp_path: Path):
    exe_path = tmp_path / "Weixin.exe"
    exe_path.write_bytes(b"")
    fake_wx_key = _FakeWxKey("c" * 64)
    fetcher = key_service.WeChatKeyFetcher()

    with mock.patch.object(key_service, "wx_key", fake_wx_key), mock.patch.object(
        key_service, "_read_wechat_version_from_exe", return_value="4.2.1.11"
    ), mock.patch.object(
        key_service, "_match_wechat_pids_for_db_storage", return_value=([2002], [1001, 2002])
    ), mock.patch.object(
        fetcher, "kill_wechat"
    ) as kill_mock, mock.patch.object(
        fetcher, "launch_wechat", return_value=3003
    ) as launch_mock:
        res = fetcher.fetch_db_key(
            wechat_install_path=str(exe_path),
            db_storage_path="D:/wx/wxid_b/db_storage",
            hook_kill_scope="target",
        )

    assert res["db_key"] == "c" * 64
    kill_mock.assert_called_once_with(target_pids=[2002])
    launch_mock.assert_called_once_with(str(exe_path), exclude_pids={1001})
    assert fake_wx_key.init_pids == [3003]


def test_hook_selective_exit_kills_nothing_when_target_not_logged_in(tmp_path: Path):
    exe_path = tmp_path / "Weixin.exe"
    exe_path.write_bytes(b"")
    fake_wx_key = _FakeWxKey("d" * 64)
    fetcher = key_service.WeChatKeyFetcher()

    with mock.patch.object(key_service, "wx_key", fake_wx_key), mock.patch.object(
        key_service, "_read_wechat_version_from_exe", return_value="4.2.1.11"
    ), mock.patch.object(
        key_service, "_match_wechat_pids_for_db_storage", return_value=([], [1001, 1002])
    ), mock.patch.object(
        fetcher, "kill_wechat"
    ) as kill_mock, mock.patch.object(
        fetcher, "launch_wechat", return_value=3003
    ) as launch_mock:
        res = fetcher.fetch_db_key(
            wechat_install_path=str(exe_path),
            db_storage_path="D:/wx/wxid_c/db_storage",
            hook_kill_scope="target",
        )

    assert res["db_key"] == "d" * 64
    kill_mock.assert_not_called()
    launch_mock.assert_called_once_with(str(exe_path), exclude_pids={1001, 1002})
    assert fake_wx_key.init_pids == [3003]


def test_kill_wechat_selective_only_terminates_target_and_children():
    class _FakeProc:
        def __init__(self, pid: int, ppid: int, name: str):
            self.info = {"pid": pid, "ppid": ppid, "name": name}
            self.terminated = False

        def terminate(self):
            self.terminated = True

    p_other_main = _FakeProc(1001, 500, "Weixin.exe")
    p_other_child = _FakeProc(1002, 1001, "Weixin.exe")
    p_target_main = _FakeProc(2002, 500, "Weixin.exe")
    p_target_child = _FakeProc(2003, 2002, "Weixin.exe")

    fetcher = key_service.WeChatKeyFetcher()
    with mock.patch.object(
        key_service.psutil,
        "process_iter",
        return_value=[p_other_main, p_other_child, p_target_main, p_target_child],
    ), mock.patch.object(key_service.time, "sleep"):
        fetcher.kill_wechat(target_pids=[2002])

    assert p_other_main.terminated is False
    assert p_other_child.terminated is False
    assert p_target_main.terminated is True
    assert p_target_child.terminated is True


def test_hook_all_scope_explicitly_kills_all(tmp_path: Path):
    exe_path = tmp_path / "Weixin.exe"
    exe_path.write_bytes(b"")
    fake_wx_key = _FakeWxKey("e" * 64)
    fetcher = key_service.WeChatKeyFetcher()

    with mock.patch.object(key_service, "wx_key", fake_wx_key), mock.patch.object(
        key_service, "_read_wechat_version_from_exe", return_value="4.2.1.11"
    ), mock.patch.object(
        key_service, "_match_wechat_pids_for_db_storage", return_value=([2002], [1001, 2002])
    ), mock.patch.object(
        fetcher, "kill_wechat"
    ) as kill_mock, mock.patch.object(
        fetcher, "launch_wechat", return_value=3003
    ) as launch_mock:
        res = fetcher.fetch_db_key(
            wechat_install_path=str(exe_path),
            db_storage_path="D:/wx/wxid_b/db_storage",
            hook_kill_scope="all",
        )

    assert res["db_key"] == "e" * 64
    kill_mock.assert_called_once_with()
    launch_mock.assert_called_once_with(str(exe_path))


def test_hook_single_running_other_account_is_not_killed(tmp_path: Path):
    """Single logged-in main account (PID 1001) must NOT be killed when decrypting unlogged-in small account B."""
    exe_path = tmp_path / "Weixin.exe"
    exe_path.write_bytes(b"")
    fake_wx_key = _FakeWxKey("f" * 64)
    fetcher = key_service.WeChatKeyFetcher()

    with mock.patch.object(key_service, "wx_key", fake_wx_key), mock.patch.object(
        key_service, "_read_wechat_version_from_exe", return_value="4.2.1.11"
    ), mock.patch.object(
        key_service, "_match_wechat_pids_for_db_storage", return_value=([], [1001])
    ), mock.patch.object(
        key_service, "_find_other_account_wechat_pids", return_value=[1001]
    ), mock.patch.object(
        fetcher, "kill_wechat"
    ) as kill_mock, mock.patch.object(
        fetcher, "launch_wechat", return_value=3003
    ) as launch_mock:
        res = fetcher.fetch_db_key(
            wechat_install_path=str(exe_path),
            db_storage_path="D:/wx/wxid_small/db_storage",
            hook_kill_scope="target",
        )

    assert res["db_key"] == "f" * 64
    kill_mock.assert_not_called()
    launch_mock.assert_called_once_with(str(exe_path), exclude_pids={1001})
    assert fake_wx_key.init_pids == [3003]


def test_launch_wechat_mutex_error_guides_open_after_retry(tmp_path: Path):
    exe_path = tmp_path / "Weixin.exe"
    exe_path.write_bytes(b"")
    fetcher = key_service.WeChatKeyFetcher()

    with mock.patch.object(
        key_service.subprocess, "Popen", return_value=types.SimpleNamespace(pid=9999)
    ), mock.patch.object(
        key_service, "_list_wechat_main_processes", return_value=[{"pid": 1001, "cmdline": "Weixin.exe"}]
    ), mock.patch.object(key_service.time, "sleep"):
        with pytest.raises(RuntimeError) as exc_info:
            fetcher.launch_wechat(str(exe_path), exclude_pids={1001}, wait_new_pid_seconds=0.01)

    msg = str(exc_info.value)
    assert "20 秒内" in msg
    assert "请勿提前打开" in msg
