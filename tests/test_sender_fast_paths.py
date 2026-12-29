from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from wechat_decrypt_tool import wechat_sender as ws


def _fake_user32(active_hwnd_box: dict[str, int]):
    class _U32:
        @staticmethod
        def GetForegroundWindow() -> int:
            return active_hwnd_box["hwnd"]

    return _U32()


def _install_common_mocks(monkeypatch: pytest.MonkeyPatch, active_hwnd_box: dict[str, int]):
    events: list[tuple[str, Any]] = []
    monkeypatch.setattr(ws, "IS_WINDOWS", True)
    monkeypatch.setattr(ws, "user32", _fake_user32(active_hwnd_box))
    monkeypatch.setattr(ws, "_human_sleep", lambda _lo, _hi: None)
    monkeypatch.setattr(ws, "_enforce_manual_burst_floor", lambda acc: events.append(("burst_floor", acc)))
    monkeypatch.setattr(ws, "set_clipboard_text", lambda txt: events.append(("clip_text", txt)))
    monkeypatch.setattr(ws, "send_hotkey", lambda *vks, **kw: events.append(("hotkey", vks)))
    monkeypatch.setattr(ws, "click_screen_point", lambda x, y: events.append(("click", (x, y))))
    monkeypatch.setattr(ws, "get_latest_local_id", lambda *_a, **_kw: 100)
    monkeypatch.setattr(
        ws,
        "poll_local_readback",
        lambda *_a, **_kw: {"verified": True, "verifiedBy": "text", "localId": 101},
    )

    def _activate(hwnd: int):
        active_hwnd_box["hwnd"] = hwnd
        events.append(("activate", hwnd))
        return (100, 100, 800, 600)

    monkeypatch.setattr(ws, "activate_window", _activate)
    return events


def test_standalone_window_fast_path_skips_ctrl_f_and_verifies_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    box = {"hwnd": 0}
    events = _install_common_mocks(monkeypatch, box)

    standalone = ws.WeixinWindow(pid=99, hwnd=5555, visible=True, class_name="Qt51514QWindowIcon", title="文件传输助手", left=100, top=100, width=800, height=600)
    monkeypatch.setattr(ws, "list_weixin_standalone_chat_windows", lambda bound_pid=0: [standalone])
    monkeypatch.setattr(ws, "_check_title_strip_match", lambda rect, expect, region=None, **kw: (True, "文件传输助手", ["文件传输助手"]))

    def _forbid_search(*_a, **_kw):
        raise AssertionError("Ctrl+F dropdown search must NOT run on standalone window fast path")

    monkeypatch.setattr(ws, "locate_and_click_search_result", _forbid_search)

    res = ws._adapter_win_direct_ocr(
        account="acc1",
        target_username="filehelper",
        search_key="文件传输助手",
        expect_title="文件传输助手",
        text="hello fast standalone",
        wait_idle=False,
    )
    assert res["state"] == "accepted"
    assert res["route"] == "standalone_window_fast_path"
    assert res["pickInfo"]["skippedSearch"] is True
    assert ("hotkey", (ws.VK_CONTROL, ws.VK_F)) not in events
    assert ("hotkey", (ws.VK_CONTROL, ws.VK_V)) in events
    assert ("hotkey", (ws.VK_RETURN,)) in events
    assert ("burst_floor", "acc1") in events


def test_pick_standalone_chat_window_rejects_ambiguous_duplicates(monkeypatch: pytest.MonkeyPatch) -> None:
    w1 = ws.WeixinWindow(pid=1, hwnd=101, visible=True, class_name="QWindowIcon", title="张三", left=0, top=0, width=500, height=500)
    w2 = ws.WeixinWindow(pid=1, hwnd=102, visible=True, class_name="QWindowIcon", title="张三 (3)", left=10, top=10, width=500, height=500)
    monkeypatch.setattr(ws, "list_weixin_standalone_chat_windows", lambda bound_pid=0: [w1, w2])
    assert ws.pick_standalone_chat_window("张三") is None


def test_same_chat_fast_path_skips_search_in_main_window(monkeypatch: pytest.MonkeyPatch) -> None:
    box = {"hwnd": 0}
    events = _install_common_mocks(monkeypatch, box)

    main_win = ws.WeixinWindow(pid=99, hwnd=2222, visible=True, class_name="Qt51514QWindowIcon", title="微信", left=100, top=100, width=1000, height=700)
    monkeypatch.setattr(ws, "list_weixin_standalone_chat_windows", lambda bound_pid=0: [])
    monkeypatch.setattr(ws, "pick_target_window", lambda *_a, **_kw: main_win)
    monkeypatch.setattr(ws, "_check_title_strip_match", lambda rect, expect, region=None, **kw: (True, "客户A", ["客户A"]))

    def _forbid_search(*_a, **_kw):
        raise AssertionError("Dropdown search must NOT run when main window is already on target chat")

    monkeypatch.setattr(ws, "locate_and_click_search_result", _forbid_search)

    res = ws._adapter_win_direct_ocr(
        account="acc1",
        target_username="wxid_a",
        search_key="客户A",
        expect_title="客户A",
        text="第二句连发",
        wait_idle=False,
    )
    assert res["state"] == "accepted"
    assert res["route"] == "same_chat_fast_path"
    assert ("hotkey", (ws.VK_CONTROL, ws.VK_F)) not in events
    assert ("hotkey", (ws.VK_CONTROL, ws.VK_V)) in events


def test_cross_chat_adaptive_search_succeeds_and_aborts_immediately_on_ambiguous(monkeypatch: pytest.MonkeyPatch) -> None:
    box = {"hwnd": 0}
    _install_common_mocks(monkeypatch, box)

    main_win = ws.WeixinWindow(pid=99, hwnd=2222, visible=True, class_name="Qt51514QWindowIcon", title="微信", left=100, top=100, width=1000, height=700)
    monkeypatch.setattr(ws, "list_weixin_standalone_chat_windows", lambda bound_pid=0: [])
    monkeypatch.setattr(ws, "pick_target_window", lambda *_a, **_kw: main_win)

    # First OCR check (pre-check) is on "客户A"; after click, OCR returns "客户B"
    title_calls = {"n": 0}

    def _title_check(_rect, expect, _region=None, **_kw):
        title_calls["n"] += 1
        if title_calls["n"] == 1:
            return (False, "客户A", ["客户A"])
        return (True, expect, [expect])

    monkeypatch.setattr(ws, "_check_title_strip_match", _title_check)

    # Dropdown appears on 2nd probe (adaptive polling)
    drop_calls = {"n": 0}

    def _dropdown(_rect, _target, _expect, **_kw):
        drop_calls["n"] += 1
        if drop_calls["n"] == 1:
            return {"clicked": False, "lines": []}
        return {"clicked": True, "picked": {"text": "客户B"}}

    monkeypatch.setattr(ws, "locate_and_click_search_result", _dropdown)

    res = ws._adapter_win_direct_ocr(
        account="acc1",
        target_username="wxid_b",
        search_key="客户B",
        expect_title="客户B",
        text="你好客户B",
        wait_idle=False,
    )
    assert res["state"] == "accepted"
    assert res["route"] == "main_search_adaptive"
    assert drop_calls["n"] == 2

    # Now verify ambiguous dropdown aborts immediately on probe #1
    amb_calls = {"n": 0}
    title_calls["n"] = 0

    def _amb_dropdown(_rect, _target, _expect, **_kw):
        amb_calls["n"] += 1
        return {"clicked": False, "ambiguous": True, "reason": "target_ambiguous", "candidates": ["张三", "张三群"]}

    monkeypatch.setattr(ws, "locate_and_click_search_result", _amb_dropdown)
    res_amb = ws._adapter_win_direct_ocr(
        account="acc1",
        target_username="wxid_z",
        search_key="张三",
        expect_title="张三",
        text="hi",
        wait_idle=False,
    )
    assert res_amb["state"] == "target_mismatch"
    assert res_amb["reason"] == "target_ambiguous"
    assert amb_calls["n"] == 1


def test_run_winrt_ocr_lines_falls_back_to_oneshot_on_worker_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    dummy = tmp_path / "sample.png"
    dummy.write_bytes(b"png")

    monkeypatch.setattr(ws, "IS_WINDOWS", True)

    def _boom(*_a, **_kw):
        raise RuntimeError("worker crashed")

    monkeypatch.setattr(ws._OCR_WORKER, "recognize", _boom)
    monkeypatch.setattr(ws, "_run_winrt_ocr_lines_oneshot", lambda p, lang="zh-Hans-CN": [{"text": "fallback_ok", "x": 1, "y": 2, "w": 10, "h": 10}])

    out = ws.run_winrt_ocr_lines(dummy)
    assert out == [{"text": "fallback_ok", "x": 1, "y": 2, "w": 10, "h": 10}]


def test_4k_maximized_dpi_aware_title_and_dropdown_bboxes(monkeypatch: pytest.MonkeyPatch) -> None:
    # 4K maximized window at 200% DPI (192 DPI)
    monkeypatch.setattr(ws, "get_window_dpi_scale", lambda _hwnd=0: 2.0)
    rect_4k = (-13, -13, 3866, 2090)

    tx1, ty1, tx2, ty2 = ws._compute_title_strip_bbox(rect_4k, None, hwnd=123)
    # Must capture chat title at ~960px, y=116..147px (above first session row at y=223px)
    assert 500 <= tx1 <= 620
    assert tx2 >= 1800
    assert 0 <= ty1 <= 35
    assert 165 <= ty2 <= 195

    dx1, dy1, dx2, dy2 = ws._compute_dropdown_bbox(rect_4k, hwnd=123)
    # Dropdown must start right after ~60*2=120px nav rail and span the full ~480*2=960px sidebar
    assert 90 <= dx1 <= 130
    assert 900 <= dx2 <= 970
    assert 130 <= dy1 <= 165
    assert dy2 >= 1350

    # Custom user-calibrated title_region is still honored verbatim
    custom = {"x_start_ratio": 0.22, "x_end_ratio": 0.60, "y_start_ratio": 0.01, "y_end_ratio": 0.08}
    cx1, cy1, cx2, cy2 = ws._compute_title_strip_bbox(rect_4k, custom, hwnd=123)
    assert cx1 == -13 + int(3866 * 0.22)
    assert cx2 == -13 + int(3866 * 0.60)


def test_self_app_ui_fingerprint_blocks_title_and_dropdown(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    dummy = tmp_path / "dummy.png"
    dummy.write_bytes(b"png")

    def _fake_cap(_rect, _region=None, **_kw):
        meta = _kw.get("capture_meta")
        if isinstance(meta, dict):
            meta["source"] = "desktop_grab"
        return dummy

    monkeypatch.setattr(ws, "capture_title_strip", _fake_cap)
    monkeypatch.setattr(
        ws,
        "run_winrt_ocr_lines",
        lambda _p, lang="zh-Hans-CN": [
            {"text": "全 局", "x": 10, "y": 10, "w": 40, "h": 20},
            {"text": "李 拾 郎", "x": 120, "y": 10, "w": 80, "h": 20},
        ],
    )
    matched, raw, _lines = ws._check_title_strip_match((0, 0, 1000, 800), "李拾郎")
    assert matched is False
    assert "李 拾 郎" in raw

    # Dropdown must also refuse clicking when self-app tokens appear
    monkeypatch.setattr(ws, "_grab_window_bbox_printwindow", lambda *_a, **_kw: None)
    monkeypatch.setattr(ws, "_grab_bbox", lambda *_a, **_kw: dummy)
    clicked_pts: list[tuple[int, int]] = []
    monkeypatch.setattr(ws, "click_screen_point", lambda x, y: clicked_pts.append((x, y)))
    drop = ws.locate_and_click_search_result((0, 0, 1000, 800), "李拾郎", "李拾郎", drop_path=dummy)
    assert drop["clicked"] is False
    assert drop["selfUiDetected"] is True
    assert clicked_pts == []


def test_same_chat_fast_path_requires_print_window_source(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    dummy = tmp_path / "dummy.png"
    dummy.write_bytes(b"png")

    def _fake_cap_desktop(_rect, _region=None, **_kw):
        meta = _kw.get("capture_meta")
        if isinstance(meta, dict):
            meta["source"] = "desktop_grab"
        return dummy

    monkeypatch.setattr(ws, "capture_title_strip", _fake_cap_desktop)
    monkeypatch.setattr(
        ws,
        "run_winrt_ocr_lines",
        lambda _p, lang="zh-Hans-CN": [{"text": "李 拾 郎", "x": 120, "y": 10, "w": 80, "h": 20}],
    )
    # Must refuse require_print_window=True when capture fell back to desktop_grab
    matched, _, _ = ws._check_title_strip_match((0, 0, 1000, 800), "李拾郎", require_print_window=True)
    assert matched is False


def test_final_pre_send_title_guard_aborts_before_paste_if_chat_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    box = {"hwnd": 0}
    events = _install_common_mocks(monkeypatch, box)
    main_win = ws.WeixinWindow(pid=99, hwnd=2222, visible=True, class_name="Qt51514QWindowIcon", title="微信", left=100, top=100, width=1000, height=700)
    monkeypatch.setattr(ws, "list_weixin_standalone_chat_windows", lambda bound_pid=0: [])
    monkeypatch.setattr(ws, "pick_target_window", lambda *_a, **_kw: main_win)

    calls = {"n": 0}

    def _title_check(_rect, expect, _region=None, **_kw):
        calls["n"] += 1
        # Call 1 (same_chat_fast_path pre-check) passes; Call 2 (final pre-send gate right before paste) sees wrong chat!
        if calls["n"] == 1:
            return (True, expect, [expect])
        return (False, "文件传输助手", ["文件传输助手"])

    monkeypatch.setattr(ws, "_check_title_strip_match", _title_check)

    res = ws._adapter_win_direct_ocr(
        account="acc1",
        target_username="wxid_li",
        search_key="李拾郎",
        expect_title="李拾郎",
        text="绝对不能误发给别人",
        wait_idle=False,
    )
    assert res["state"] == "target_mismatch"
    assert res["reason"] == "title_mismatch_aborted"
    assert res["ocrRaw"] == "文件传输助手"
    # Verify Ctrl+V and Enter were NEVER sent!
    assert ("hotkey", (ws.VK_CONTROL, ws.VK_V)) not in events
    assert ("hotkey", (ws.VK_RETURN,)) not in events


def test_dropdown_aborts_if_foreground_lost_to_other_process(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    dummy = tmp_path / "dummy.png"
    dummy.write_bytes(b"png")
    monkeypatch.setattr(ws, "_is_foreground_same_process", lambda _hwnd: False)
    clicked: list[tuple[int, int]] = []
    monkeypatch.setattr(ws, "click_screen_point", lambda x, y: clicked.append((x, y)))
    res = ws.locate_and_click_search_result((0, 0, 1000, 800), "李拾郎", "李拾郎", drop_path=dummy, hwnd=2222)
    assert res["clicked"] is False
    assert res["reason"] == "foreground_lost_during_search"
    assert clicked == []


def test_cross_chat_auto_recovers_by_clicking_chat_tab_when_search_initially_missed(monkeypatch: pytest.MonkeyPatch) -> None:
    box = {"hwnd": 0}
    events = _install_common_mocks(monkeypatch, box)
    main_win = ws.WeixinWindow(pid=99, hwnd=2222, visible=True, class_name="Qt51514QWindowIcon", title="微信", left=0, top=0, width=3840, height=2160)
    monkeypatch.setattr(ws, "list_weixin_standalone_chat_windows", lambda bound_pid=0: [])
    monkeypatch.setattr(ws, "pick_target_window", lambda *_a, **_kw: main_win)
    monkeypatch.setattr(ws, "get_window_dpi_scale", lambda _hwnd=0: 2.0)

    # First pre-check (same_chat_fast_path) fails (e.g. WeChat was on Video Channels),
    # then after Chat tab click + dropdown click, title check succeeds!
    title_calls = {"n": 0}

    def _title_check(_rect, expect, _region=None, **_kw):
        title_calls["n"] += 1
        if title_calls["n"] == 1:
            return (False, "直播\n关注\n推荐", ["直播", "关注", "推荐"])
        return (True, expect, [expect])

    monkeypatch.setattr(ws, "_check_title_strip_match", _title_check)

    probe_calls = {"n": 0}

    def _fake_locate(_rect, _target, _expect, **_kw):
        probe_calls["n"] += 1
        if probe_calls["n"] <= 2:
            return {"clicked": False, "lines": ["发现", "朋友圈"]}
        return {"clicked": True, "picked": {"text": "文件传输助手"}}

    monkeypatch.setattr(ws, "locate_and_click_search_result", _fake_locate)

    res = ws._adapter_win_direct_ocr(
        account="acc1",
        target_username="filehelper",
        search_key="文件传输助手",
        expect_title="文件传输助手",
        text="归位测试",
        wait_idle=False,
    )
    assert res["state"] == "accepted"
    # Verify the left-rail Chat tab icon (rect.left=100 + 34*2=168, rect.top=100 + 118*2=336) was clicked
    clicks = [pt for kind, pt in events if kind == "click"]
    assert (168, 336) in clicks
