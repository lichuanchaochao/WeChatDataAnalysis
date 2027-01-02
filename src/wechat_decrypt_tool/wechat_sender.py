from __future__ import annotations

import atexit
import ctypes
import ctypes.wintypes as wt
import json
import logging
import os
import queue
import random
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib import error as urlerror
from urllib import request as urlrequest

from .automation_governor import check_governor, compute_args_digest, record_send_outcome
from .automation_store import (
    DEFAULT_GOVERNOR_CONFIG,
    DEFAULT_TITLE_REGION,
    OutboxConflictError,
    create_or_get_outbox,
    get_governor_config,
    get_outbox_item,
    update_outbox_state,
)
from .message_compose import clean_file_paths

IS_WINDOWS = sys.platform == "win32"
logger = logging.getLogger(__name__)

# Global desktop send mutex: guarantees strict serial execution of clipboard / keyboard /
# mouse actions on this machine so concurrent AI replies or manual clicks can never interleave
# and send A's message to B.
_DESKTOP_SEND_LOCK = threading.Lock()
_LAST_PHYSICAL_DISPATCH_TS: dict[str, float] = {}
_MIN_PHYSICAL_DISPATCH_GAP_SEC = 0.35


def _human_sleep(lo: float, hi: float) -> None:
    """Bounded natural micro-jitter sleep to avoid robotic zero-delay burst inputs."""
    lo_f = max(0.0, float(lo))
    hi_f = max(lo_f, float(hi))
    time.sleep(random.uniform(lo_f, hi_f) if hi_f > lo_f else lo_f)


def _enforce_manual_burst_floor(account: str) -> None:
    """Prevent machine-gun double-clicks/scripts from firing faster than natural human pace."""
    key = str(account or "_default").strip() or "_default"
    now = time.monotonic()
    last = _LAST_PHYSICAL_DISPATCH_TS.get(key, 0.0)
    if last > 0:
        gap = now - last
        if gap < _MIN_PHYSICAL_DISPATCH_GAP_SEC:
            time.sleep(_MIN_PHYSICAL_DISPATCH_GAP_SEC - gap + random.uniform(0.03, 0.09))
    _LAST_PHYSICAL_DISPATCH_TS[key] = time.monotonic()

CF_UNICODETEXT = 13
CF_HDROP = 15
GMEM_MOVEABLE = 0x0002
GMEM_ZEROINIT = 0x0040
SW_RESTORE = 9
SW_SHOW = 5
VK_CONTROL = 0x11
VK_RETURN = 0x0D
VK_ESCAPE = 0x1B
VK_F = 0x46
VK_V = 0x56
VK_A = 0x41
KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1
MAPVK_VK_TO_VSC = 0


if IS_WINDOWS:
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    gdi32 = ctypes.windll.gdi32
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
    kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wt.HGLOBAL
    kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
    kernel32.GlobalUnlock.restype = wt.BOOL
    user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
    user32.SetClipboardData.restype = wt.HANDLE
else:
    user32 = None  # type: ignore[assignment]
    kernel32 = None  # type: ignore[assignment]
    gdi32 = None  # type: ignore[assignment]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD),
        ("biWidth", wt.LONG),
        ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD),
        ("biBitCount", wt.WORD),
        ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG),
        ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


# Fingerprints unique to our own WeChatDataAnalysis-HD UI (NEVER present in real WeChat PC header/dropdown).
# If OCR ever reads any of these tokens, it means the desktop screenshot caught our own lookalike UI
# (e.g. during DWM window-switch animation) -> MUST HARD-ABORT so we never mis-send to the wrong chat!
_SELF_APP_UI_TOKENS = (
    "全局",
    "帮我回",
    "画像",
    "待我回复",
    "置顶聊天",
    "私域营销",
    "防撤回",
    "免uia直发",
    "高仿微信",
)


def _contains_self_app_ui_fingerprint(lines: list[str]) -> str:
    """Return the matched self-app UI token if any OCR line clearly came from our own app UI."""
    joined = normalize_ocr(" ".join(lines or []))
    if not joined:
        return ""
    for tok in _SELF_APP_UI_TOKENS:
        if tok in joined:
            return tok
    return ""


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("_pad", ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUT_UNION)]


@dataclass
class WeixinWindow:
    pid: int
    hwnd: int
    visible: bool
    class_name: str
    title: str
    left: int
    top: int
    width: int
    height: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "pid": self.pid,
            "hwnd": self.hwnd,
            "visible": self.visible,
            "className": self.class_name,
            "title": self.title,
            "rect": [self.left, self.top, self.width, self.height],
        }


# ---------------------------------------------------------------------------
# Win32 helpers
# ---------------------------------------------------------------------------


def get_idle_seconds() -> float:
    if not IS_WINDOWS:
        return 0.0
    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    tick = kernel32.GetTickCount()
    return ((tick - lii.dwTime) & 0xFFFFFFFF) / 1000.0


def wait_for_idle(min_idle_seconds: float, max_wait_seconds: float = 15.0) -> bool:
    if min_idle_seconds <= 0:
        return True
    deadline = time.time() + max_wait_seconds
    while time.time() < deadline:
        if get_idle_seconds() >= min_idle_seconds:
            return True
        time.sleep(0.25)
    return False


def list_weixin_main_windows() -> list[WeixinWindow]:
    if not IS_WINDOWS:
        return []
    try:
        import psutil
    except Exception:
        return []
    pids = {
        p.pid
        for p in psutil.process_iter(["pid", "name"])
        if (p.info.get("name") or "").lower() in {"weixin.exe", "wechat.exe"}
    }
    found: list[WeixinWindow] = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def _cb(hwnd: int, _lparam: int) -> bool:
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in pids:
            return True
        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, 256)
        txt_buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, txt_buf, 256)
        cls = cls_buf.value
        txt = txt_buf.value
        rect = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        is_main = (
            ("QWindowIcon" in cls and txt in {"微信", "Weixin", "WeChat"} and w >= 500 and h >= 400)
            or cls == "WeChatMainWndForPC"
        )
        if is_main:
            found.append(
                WeixinWindow(
                    pid=pid.value,
                    hwnd=int(hwnd),
                    visible=bool(user32.IsWindowVisible(hwnd)),
                    class_name=cls,
                    title=txt,
                    left=rect.left,
                    top=rect.top,
                    width=w,
                    height=h,
                )
            )
        return True

    user32.EnumWindows(_cb, 0)
    found.sort(key=lambda x: (not x.visible, -(x.width * x.height)))
    return found


def resolve_account_wechat_pid(
    account: str = "",
    account_dir: Path | None = None,
    configured_pid: int = 0,
) -> tuple[int, bool, str]:
    """Resolve the exact WeChat main process PID owning `account` when multiple WeChats run on the PC.

    Returns `(effective_pid, strict_bound, abort_reason)`.
    - When `strict_bound` is True and `abort_reason` is non-empty, the target account is NOT logged in
      while other WeChat accounts ARE logged in — callers must abort rather than touching another account's window.
    - When `strict_bound` is False (e.g. synthetic unit-test account with no real on-disk db_storage),
      callers preserve default single-window behavior.
    """
    cfg_pid = int(configured_pid or 0)
    if cfg_pid > 0:
        return cfg_pid, True, ""
    if not IS_WINDOWS:
        return 0, False, ""

    acc = str(account or "").strip()
    source_db_storage = ""
    try:
        if account_dir is not None:
            src_file = Path(account_dir) / "_source.json"
            if src_file.is_file():
                meta = json.loads(src_file.read_text(encoding="utf-8"))
                if isinstance(meta, dict):
                    source_db_storage = str(meta.get("db_storage_path") or meta.get("wxid_dir") or "").strip()
        if not source_db_storage and acc:
            from .key_store import get_account_keys_from_store

            stored = get_account_keys_from_store(acc)
            if isinstance(stored, dict):
                source_db_storage = str(
                    stored.get("db_key_source_db_storage_path")
                    or stored.get("db_key_source_wxid_dir")
                    or stored.get("image_key_source_wxid_dir")
                    or ""
                ).strip()
        if not source_db_storage and acc:
            from .chat_accounts import resolve_chat_account_context

            ctx = resolve_chat_account_context(acc)
            source_db_storage = str(ctx.db_storage_path or ctx.wxid_dir or "").strip()
    except Exception:
        source_db_storage = ""

    if not source_db_storage:
        return 0, False, ""
    try:
        src_path = Path(source_db_storage).expanduser()
        if not src_path.exists():
            return 0, False, ""
    except Exception:
        return 0, False, ""

    try:
        from .key_service import _find_other_account_wechat_pids, _match_wechat_pids_for_db_storage

        matched_pids, all_main_pids = _match_wechat_pids_for_db_storage(source_db_storage)
        other_pids = [
            int(p)
            for p in _find_other_account_wechat_pids(source_db_storage)
            if int(p) in set(all_main_pids) and int(p) not in set(matched_pids)
        ]
        if matched_pids:
            logger.info(
                "[account-audit] desktop_window_pid_bound: account=%s pid=%s all_matched=%s other_pids=%s",
                acc or (account_dir.name if account_dir else ""),
                matched_pids[0],
                matched_pids,
                other_pids,
            )
            return int(matched_pids[0]), True, ""
        if other_pids:
            logger.warning(
                "[account-audit] desktop_window_cross_account_blocked: account=%s not logged in while other_pids=%s are running",
                acc or (account_dir.name if account_dir else ""),
                other_pids,
            )
            return 0, True, f"target_account_wechat_not_logged_in:{acc or 'target'}"
    except Exception as exc:
        logger.debug("[wechat_sender] resolve_account_wechat_pid skipped: %s", exc)

    return 0, False, ""


def pick_target_window(
    bound_hwnd: int = 0,
    bound_pid: int = 0,
    *,
    strict_bound: bool = False,
) -> WeixinWindow | None:
    wins = list_weixin_main_windows()
    if not wins:
        return None
    if bound_hwnd:
        for w in wins:
            if w.hwnd == bound_hwnd:
                return w
        if strict_bound and not bound_pid:
            return None
    if bound_pid:
        for w in wins:
            if w.pid == bound_pid:
                return w
        if strict_bound:
            return None
    return wins[0]


def list_weixin_standalone_chat_windows(bound_pid: int = 0) -> list[WeixinWindow]:
    """List visible standalone chat windows detached from WeChat PC (e.g. double-clicked chat window).

    Standalone chat windows carry the target contact/group name directly in their OS window title,
    enabling zero-search HWND activation while still preserving title-bar OCR verification.
    """
    if not IS_WINDOWS:
        return []
    try:
        import psutil
    except Exception:
        return []
    pids = {
        p.pid
        for p in psutil.process_iter(["pid", "name"])
        if (p.info.get("name") or "").lower() in {"weixin.exe", "wechat.exe"}
    }
    if bound_pid:
        pids = {int(bound_pid)} & pids
    if not pids:
        return []

    found: list[WeixinWindow] = []
    main_titles = {"微信", "Weixin", "WeChat", ""}

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def _cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in pids:
            return True
        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, 256)
        txt_buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, txt_buf, 256)
        cls = cls_buf.value
        txt = txt_buf.value.strip()
        if txt in main_titles:
            return True
        is_chat_cls = ("QWindowIcon" in cls) or (cls == "ChatWnd")
        if not is_chat_cls:
            return True
        rect = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if w >= 320 and h >= 260:
            found.append(
                WeixinWindow(
                    pid=pid.value,
                    hwnd=int(hwnd),
                    visible=True,
                    class_name=cls,
                    title=txt,
                    left=rect.left,
                    top=rect.top,
                    width=w,
                    height=h,
                )
            )
        return True

    user32.EnumWindows(_cb, 0)
    return found


def pick_standalone_chat_window(expect_title: str, bound_pid: int = 0) -> WeixinWindow | None:
    """Return the UNIQUE standalone chat window whose normalized title matches expect_title."""
    expect_norm = normalize_title_exact(expect_title)
    if not expect_norm:
        return None
    matches = [
        w
        for w in list_weixin_standalone_chat_windows(bound_pid=bound_pid)
        if normalize_title_exact(w.title) == expect_norm
    ]
    # Strict anti-wrong-person guard: if more than one window matches, refuse standalone fast path
    if len(matches) == 1:
        return matches[0]
    return None


def activate_window(hwnd: int) -> tuple[int, int, int, int]:
    if not IS_WINDOWS:
        raise RuntimeError("Win32 window activation requires Windows")
    if not user32.IsWindowVisible(hwnd):
        user32.ShowWindow(hwnd, SW_SHOW)
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    else:
        user32.ShowWindow(hwnd, SW_SHOW)

    fg = user32.GetForegroundWindow()
    switched_from_other = int(fg or 0) != int(hwnd)
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    tgt_tid = user32.GetWindowThreadProcessId(hwnd, None)
    attached_fg = False
    attached_tgt = False
    try:
        if fg_tid and fg_tid != cur_tid:
            attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        if tgt_tid and tgt_tid != cur_tid:
            attached_tgt = bool(user32.AttachThreadInput(cur_tid, tgt_tid, True))
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetFocus(hwnd)
    finally:
        if attached_tgt:
            user32.AttachThreadInput(cur_tid, tgt_tid, False)
        if attached_fg:
            user32.AttachThreadInput(cur_tid, fg_tid, False)

    time.sleep(0.10)
    # Windows foreground lock can reject SetForegroundWindow from background backend processes.
    # Fallback 1: Alt key tap unlocks foreground lock for this process.
    if int(user32.GetForegroundWindow() or 0) != hwnd:
        try:
            user32.keybd_event(0x12, 0, 0, 0)  # VK_MENU (Alt)
            time.sleep(0.03)
            user32.keybd_event(0x12, 0, KEYEVENTF_KEYUP, 0)
            time.sleep(0.04)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        except Exception:
            pass
        time.sleep(0.12)
    # Fallback 2: SwitchToThisWindow
    if int(user32.GetForegroundWindow() or 0) != hwnd:
        try:
            user32.SwitchToThisWindow(hwnd, True)
        except Exception:
            pass
        time.sleep(0.12)
    rect = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    # Fallback 3: real mouse click on the window title bar area always activates a window
    if int(user32.GetForegroundWindow() or 0) != hwnd:
        try:
            cx = rect.left + max(40, (rect.right - rect.left) // 2)
            cy = rect.top + 22
            click_screen_point(cx, cy)
            time.sleep(0.18)
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
        except Exception:
            pass
    # When switching from another app (e.g. our own maximized Electron UI) to a maximized 4K WeChat
    # window, Windows 11 DWM needs ~200-280ms to finish compositing WeChat on top of the old window.
    if switched_from_other:
        _human_sleep(0.24, 0.30)
    else:
        _human_sleep(0.06, 0.10)
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def _send_vk(vk: int, key_up: bool = False) -> None:
    if not IS_WINDOWS:
        return
    scan = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)
    flags = KEYEVENTF_KEYUP if key_up else 0
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def send_hotkey(*vks: int, hold: float = 0.035) -> None:
    for vk in vks:
        _send_vk(vk, False)
        _human_sleep(hold * 0.85, hold * 1.25)
    for vk in reversed(vks):
        _send_vk(vk, True)
        _human_sleep(hold * 0.85, hold * 1.25)


def click_screen_point(x: int, y: int) -> None:
    if not IS_WINDOWS:
        return
    orig = wt.POINT()
    user32.GetCursorPos(ctypes.byref(orig))
    user32.SetCursorPos(int(x), int(y))
    _human_sleep(0.035, 0.06)
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    _human_sleep(0.025, 0.05)
    user32.mouse_event(0x0004, 0, 0, 0, 0)
    _human_sleep(0.045, 0.08)
    user32.SetCursorPos(orig.x, orig.y)


def set_clipboard_text(text: str) -> None:
    if not IS_WINDOWS:
        raise RuntimeError("Windows clipboard requires Windows")
    data = (str(text) + "\x00").encode("utf-16-le")
    for _ in range(5):
        if user32.OpenClipboard(0):
            break
        time.sleep(0.05)
    else:
        raise RuntimeError("Failed to open Windows clipboard")
    try:
        user32.EmptyClipboard()
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, len(data))
        if not hmem:
            raise RuntimeError("GlobalAlloc failed")
        ptr = kernel32.GlobalLock(hmem)
        ctypes.memmove(ptr, data, len(data))
        kernel32.GlobalUnlock(hmem)
        if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
            raise RuntimeError("SetClipboardData(CF_UNICODETEXT) failed")
    finally:
        user32.CloseClipboard()


def set_clipboard_files(paths: list[str]) -> None:
    if not IS_WINDOWS:
        raise RuntimeError("Windows clipboard requires Windows")
    paths = clean_file_paths(paths)
    abs_paths = [str(Path(p).resolve()) for p in paths]
    if not abs_paths:
        raise ValueError("paths is empty")
    files_blob = ("\x00".join(abs_paths) + "\x00\x00").encode("utf-16-le")
    header = struct.pack("<IiiII", 20, 0, 0, 0, 1)
    payload = header + files_blob
    for _ in range(5):
        if user32.OpenClipboard(0):
            break
        time.sleep(0.05)
    else:
        raise RuntimeError("Failed to open Windows clipboard for CF_HDROP")
    try:
        user32.EmptyClipboard()
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, len(payload))
        if not hmem:
            raise RuntimeError("GlobalAlloc failed for CF_HDROP")
        ptr = kernel32.GlobalLock(hmem)
        ctypes.memmove(ptr, payload, len(payload))
        kernel32.GlobalUnlock(hmem)
        if not user32.SetClipboardData(CF_HDROP, hmem):
            raise RuntimeError("SetClipboardData(CF_HDROP) failed")
    finally:
        user32.CloseClipboard()


# ---------------------------------------------------------------------------
# WinRT OCR & Title Verification
# ---------------------------------------------------------------------------


def normalize_ocr(s: str) -> str:
    return "".join((s or "").split()).lower()


def normalize_title_exact(s: str) -> str:
    """Normalize an OCR title line for exact matching:
    - strip all whitespace & lowercase
    - strip leading punctuation/noise symbols (not CJK/alnum)
    - strip trailing group member count suffix like (12) or （12）
    """
    t = normalize_ocr(s)
    t = re.sub(r"^[^0-9a-z\u4e00-\u9fff]+", "", t)
    t = re.sub(r"[（(]\d+[）)]$", "", t)
    return t


class _PersistentWinRtOcrWorker:
    """Long-lived hidden PowerShell WinRT OCR worker.

    Avoids cold-starting powershell.exe + loading WinRT assemblies on every single OCR call
    (cutting per-call OCR latency from ~900-1200ms down to ~30-70ms).
    Automatically restarts on crash/timeout and cleans up on process exit.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._lang: str = ""
        self._out_queue: queue.Queue[str | None] = queue.Queue()
        self._reader_thread: threading.Thread | None = None

    def _build_worker_script(self, lang: str) -> str:
        safe_lang = str(lang or "zh-Hans-CN").replace("'", "''")
        return f"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime] | Out-Null

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}})[0]

function Await-WinRT($op, $resultType) {{
    $t = $asTaskGeneric.MakeGenericMethod($resultType).Invoke($null, @($op))
    $t.Wait(-1) | Out-Null
    return $t.Result
}}

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('{safe_lang}'))
if (-not $engine) {{ $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }}

[Console]::Out.WriteLine('{{"ready":true}}')
[Console]::Out.Flush()

while ($true) {{
    $imgPath = [Console]::In.ReadLine()
    if ($null -eq $imgPath) {{ break }}
    $imgPath = $imgPath.Trim()
    if (-not $imgPath) {{ continue }}
    if ($imgPath -eq '__QUIT__') {{ break }}
    try {{
        $file = Await-WinRT ([Windows.Storage.StorageFile]::GetFileFromPathAsync($imgPath)) ([Windows.Storage.StorageFile])
        $stream = Await-WinRT ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        try {{
            $decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
            $bitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
            $res = Await-WinRT ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        }} finally {{
            if ($stream) {{ $stream.Dispose() }}
        }}
        $out = @()
        foreach ($line in $res.Lines) {{
            $minX = 999999; $minY = 999999; $maxX = 0; $maxY = 0
            foreach ($w in $line.Words) {{
                $r = $w.BoundingRect
                if ($r.X -lt $minX) {{ $minX = $r.X }}
                if ($r.Y -lt $minY) {{ $minY = $r.Y }}
                if (($r.X + $r.Width) -gt $maxX) {{ $maxX = $r.X + $r.Width }}
                if (($r.Y + $r.Height) -gt $maxY) {{ $maxY = $r.Y + $r.Height }}
            }}
            $out += [PSCustomObject]@{{
                text = $line.Text
                x = [math]::Round($minX)
                y = [math]::Round($minY)
                w = [math]::Round($maxX - $minX)
                h = [math]::Round($maxY - $minY)
            }}
        }}
        $resp = [PSCustomObject]@{{ ok = $true; lines = $out }}
        [Console]::Out.WriteLine((ConvertTo-Json -InputObject $resp -Depth 4 -Compress))
        [Console]::Out.Flush()
    }} catch {{
        $errResp = [PSCustomObject]@{{ ok = $false; error = $_.Exception.Message }}
        [Console]::Out.WriteLine((ConvertTo-Json -InputObject $errResp -Depth 2 -Compress))
        [Console]::Out.Flush()
    }}
}}
"""

    def _stop_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._lang = ""
        if proc is not None:
            try:
                if proc.poll() is None and proc.stdin is not None:
                    proc.stdin.write("__QUIT__\n")
                    proc.stdin.flush()
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        while not self._out_queue.empty():
            try:
                self._out_queue.get_nowait()
            except queue.Empty:
                break

    def _start_locked(self, lang: str) -> bool:
        self._stop_locked()
        if not IS_WINDOWS:
            return False
        script = self._build_worker_script(lang)
        cmd = ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-Command", script]
        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.DEVNULL,
            "text": True,
            "encoding": "utf-8",
            "bufsize": 1,
            "creationflags": 0x08000000,  # CREATE_NO_WINDOW
        }
        try:
            proc = subprocess.Popen(cmd, **popen_kwargs)
        except Exception:
            return False

        out_q: queue.Queue[str | None] = queue.Queue()

        def _pump() -> None:
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    out_q.put(line)
            except Exception:
                pass
            finally:
                out_q.put(None)

        t = threading.Thread(target=_pump, name="wda-winrt-ocr-reader", daemon=True)
        t.start()

        # Wait for ready banner (up to 8s on cold start)
        try:
            ready_line = out_q.get(timeout=8.0)
        except queue.Empty:
            self._proc = proc
            self._stop_locked()
            return False
        if not ready_line or '"ready":true' not in ready_line:
            self._proc = proc
            self._stop_locked()
            return False

        self._proc = proc
        self._lang = lang
        self._out_queue = out_q
        self._reader_thread = t
        return True

    def recognize(self, image_path: Path, lang: str = "zh-Hans-CN", timeout: float = 5.0) -> list[dict[str, Any]]:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None or self._lang != lang:
                if not self._start_locked(lang):
                    raise RuntimeError("Persistent WinRT OCR worker failed to start")
            assert self._proc is not None and self._proc.stdin is not None
            try:
                self._proc.stdin.write(str(image_path.resolve()) + "\n")
                self._proc.stdin.flush()
                raw = self._out_queue.get(timeout=timeout)
            except Exception as exc:
                self._stop_locked()
                raise RuntimeError(f"Persistent WinRT OCR worker error: {exc}") from exc
            if raw is None:
                self._stop_locked()
                raise RuntimeError("Persistent WinRT OCR worker exited unexpectedly")
            parsed = json.loads(raw.strip())
            if not parsed.get("ok"):
                raise RuntimeError(f"WinRT OCR error: {parsed.get('error') or 'unknown'}")
            lines = parsed.get("lines")
            if lines is None:
                return []
            return lines if isinstance(lines, list) else [lines]

    def shutdown(self) -> None:
        with self._lock:
            self._stop_locked()


_OCR_WORKER = _PersistentWinRtOcrWorker()
atexit.register(_OCR_WORKER.shutdown)


def _run_winrt_ocr_lines_oneshot(image_path: Path, lang: str = "zh-Hans-CN") -> list[dict[str, Any]]:
    img_escaped = str(image_path.resolve()).replace("'", "''")
    ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime] | Out-Null

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}})[0]

function Await-WinRT($op, $resultType) {{
    $t = $asTaskGeneric.MakeGenericMethod($resultType).Invoke($null, @($op))
    $t.Wait(-1) | Out-Null
    return $t.Result
}}

$file = Await-WinRT ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{img_escaped}')) ([Windows.Storage.StorageFile])
$stream = Await-WinRT ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('{lang}'))
if (-not $engine) {{ $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }}
$res = Await-WinRT ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$out = @()
foreach ($line in $res.Lines) {{
    $minX = 999999; $minY = 999999; $maxX = 0; $maxY = 0
    foreach ($w in $line.Words) {{
        $r = $w.BoundingRect
        if ($r.X -lt $minX) {{ $minX = $r.X }}
        if ($r.Y -lt $minY) {{ $minY = $r.Y }}
        if (($r.X + $r.Width) -gt $maxX) {{ $maxX = $r.X + $r.Width }}
        if (($r.Y + $r.Height) -gt $maxY) {{ $maxY = $r.Y + $r.Height }}
    }}
    $out += [PSCustomObject]@{{
        text = $line.Text
        x = [math]::Round($minX)
        y = [math]::Round($minY)
        w = [math]::Round($maxX - $minX)
        h = [math]::Round($maxY - $minY)
    }}
}}
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
ConvertTo-Json -InputObject $out -Compress
"""
    cmd = ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-Command", ps_script]
    run_kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "timeout": 20,
    }
    if IS_WINDOWS:
        # Critical: prevent PowerShell subprocess from opening/flashing a console window
        # and stealing foreground focus from Weixin.exe during automated sends!
        run_kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(cmd, **run_kwargs)
    if proc.returncode != 0:
        raise RuntimeError(f"WinRT OCR failed: {proc.stderr.strip()}")
    raw = (proc.stdout or "").strip()
    if not raw:
        return []
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, list) else [parsed]


def run_winrt_ocr_lines(image_path: Path, lang: str = "zh-Hans-CN") -> list[dict[str, Any]]:
    if IS_WINDOWS:
        try:
            return _OCR_WORKER.recognize(image_path, lang=lang)
        except Exception:
            # Graceful fallback to one-shot invocation if worker fails
            pass
    return _run_winrt_ocr_lines_oneshot(image_path, lang=lang)


def _grab_bbox(x1: int, y1: int, x2: int, y2: int, save_path: Path, scale: float = 1.0):
    from PIL import Image, ImageGrab

    img = ImageGrab.grab(bbox=(x1, y1, x2, y2), all_screens=True)
    if scale and abs(scale - 1.0) > 0.01:
        img = img.resize(
            (max(1, int(img.width * scale)), max(1, int(img.height * scale))),
            Image.Resampling.BICUBIC,
        )
    save_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(save_path)
    return save_path


def _grab_window_bbox_printwindow(
    hwnd: int,
    win_rect: tuple[int, int, int, int],
    crop_bbox: tuple[int, int, int, int],
    save_path: Path,
    scale: float = 1.0,
) -> Path | None:
    """Capture pixels strictly from the target window HWND via PrintWindow(PW_RENDERFULLCONTENT).

    Guarantees that overlapping windows or our own lookalike Electron UI can NEVER leak into
    the captured OCR crop even during DWM window-switching lag. Returns None on failure so
    callers can cleanly decide whether to fall back or abort.
    """
    if not IS_WINDOWS or not hwnd or user32 is None or gdi32 is None:
        return None
    left, top, w, h = win_rect
    if w <= 0 or h <= 0:
        return None
    from PIL import Image

    hdc_win = 0
    hdc_mem = 0
    hbmp = 0
    old_obj = 0
    try:
        hdc_win = user32.GetWindowDC(int(hwnd))
        if not hdc_win:
            return None
        hdc_mem = gdi32.CreateCompatibleDC(hdc_win)
        if not hdc_mem:
            return None
        hbmp = gdi32.CreateCompatibleBitmap(hdc_win, int(w), int(h))
        if not hbmp:
            return None
        old_obj = gdi32.SelectObject(hdc_mem, hbmp)
        # PW_RENDERFULLCONTENT = 2 (renders DWM-composited Qt/DirectComposition window directly)
        ok = user32.PrintWindow(int(hwnd), hdc_mem, 2)
        if not ok:
            return None

        bmi = _BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.biWidth = int(w)
        bmi.biHeight = -int(h)
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0  # BI_RGB
        buf = ctypes.create_string_buffer(int(w) * int(h) * 4)
        got = gdi32.GetDIBits(hdc_mem, hbmp, 0, int(h), buf, ctypes.byref(bmi), 0)
        if not got:
            return None

        img = Image.frombuffer("RGBA", (int(w), int(h)), buf, "raw", "BGRA", 0, 1).convert("RGB")
        rx1 = max(0, min(int(w) - 1, int(crop_bbox[0]) - int(left)))
        ry1 = max(0, min(int(h) - 1, int(crop_bbox[1]) - int(top)))
        rx2 = max(rx1 + 1, min(int(w), int(crop_bbox[2]) - int(left)))
        ry2 = max(ry1 + 1, min(int(h), int(crop_bbox[3]) - int(top)))
        crop = img.crop((rx1, ry1, rx2, ry2))
        extrema = crop.getextrema()
        # Reject completely black/unrendered surfaces
        if all(hi == 0 for (_lo, hi) in extrema):
            return None
        if scale and abs(scale - 1.0) > 0.01:
            crop = crop.resize(
                (max(1, int(crop.width * scale)), max(1, int(crop.height * scale))),
                Image.Resampling.BICUBIC,
            )
        save_path.parent.mkdir(parents=True, exist_ok=True)
        crop.save(save_path)
        return save_path
    except Exception:
        return None
    finally:
        if hdc_mem and old_obj:
            try:
                gdi32.SelectObject(hdc_mem, old_obj)
            except Exception:
                pass
        if hbmp:
            try:
                gdi32.DeleteObject(hbmp)
            except Exception:
                pass
        if hdc_mem:
            try:
                gdi32.DeleteDC(hdc_mem)
            except Exception:
                pass
        if hdc_win:
            try:
                user32.ReleaseDC(int(hwnd), hdc_win)
            except Exception:
                pass


def get_window_dpi_scale(hwnd: int = 0) -> float:
    """Return Windows DPI scaling factor for hwnd (e.g. 1.0 at 96 DPI, 2.0 at 192 DPI / 4K)."""
    if not IS_WINDOWS or user32 is None:
        return 1.0
    dpi = 0
    try:
        if hwnd and hasattr(user32, "GetDpiForWindow"):
            dpi = int(user32.GetDpiForWindow(int(hwnd)) or 0)
    except Exception:
        dpi = 0
    if dpi <= 0:
        try:
            if hasattr(user32, "GetDpiForSystem"):
                dpi = int(user32.GetDpiForSystem() or 0)
        except Exception:
            dpi = 0
    if dpi <= 0:
        return 1.0
    return max(1.0, min(4.0, dpi / 96.0))


def _is_default_title_region(title_region: dict[str, float] | None) -> bool:
    if not isinstance(title_region, dict) or not title_region:
        return True
    for k, default_v in DEFAULT_TITLE_REGION.items():
        try:
            v = float(title_region.get(k, default_v))
        except (TypeError, ValueError):
            return False
        if abs(v - float(default_v)) > 1e-4:
            return False
    return True


def _compute_title_strip_bbox(
    rect: tuple[int, int, int, int],
    title_region: dict[str, float] | None = None,
    *,
    hwnd: int = 0,
    standalone: bool = False,
) -> tuple[int, int, int, int]:
    left, top, width, height = rect
    scale = get_window_dpi_scale(hwnd)
    if standalone:
        x1 = left + int(width * _STANDALONE_TITLE_REGION["x_start_ratio"])
        x2 = left + int(width * _STANDALONE_TITLE_REGION["x_end_ratio"])
        y1 = top + min(int(height * 0.01), int(6 * scale))
        y2 = top + min(int(height * _STANDALONE_TITLE_REGION["y_end_ratio"]), int(72 * scale))
        return x1, y1, max(x1 + 40, x2), max(y1 + 20, y2)

    if _is_default_title_region(title_region):
        # WeChat PC 4.x left nav rail + session list stay near fixed DIP width (typically
        # 305–460 DIP) even on 4K/ultrawide maximized windows (width=3866 at 200% DPI), and
        # the header title sits around y=55–80 DIP (above the first session row at ~110 DIP).
        x1 = left + min(int(width * 0.24), int(305 * scale))
        x2 = left + min(int(width * 0.72), max(int(width * 0.55), int(1050 * scale)))
        y1 = top + min(int(height * 0.015), int(16 * scale))
        y2 = top + min(int(height * 0.11), int(96 * scale))
        return x1, y1, max(x1 + 40, x2), max(y1 + 20, y2)

    region = dict(DEFAULT_TITLE_REGION)
    if isinstance(title_region, dict):
        for k in region:
            try:
                region[k] = max(0.0, min(1.0, float(title_region.get(k, region[k]))))
            except (TypeError, ValueError):
                pass
    x1 = left + int(width * region["x_start_ratio"])
    y1 = top + int(height * region["y_start_ratio"])
    x2 = left + int(width * region["x_end_ratio"])
    y2 = top + int(height * region["y_end_ratio"])
    return x1, y1, max(x1 + 40, x2), max(y1 + 20, y2)


def _compute_dropdown_bbox(
    rect: tuple[int, int, int, int],
    *,
    hwnd: int = 0,
) -> tuple[int, int, int, int]:
    left, top, width, height = rect
    scale = get_window_dpi_scale(hwnd)
    x1 = left + min(int(width * 0.06), int(60 * scale))
    x2 = left + min(int(width * 0.38), int(480 * scale))
    # Start cleanly below the search input box (~58-74 DIP) so typed search text
    # itself is never mistaken for a clickable dropdown result row.
    y1 = top + min(int(height * 0.085), int(84 * scale))
    y2 = top + min(int(height * 0.74), int(720 * scale))
    return x1, y1, max(x1 + 80, x2), max(y1 + 100, y2)


def _is_foreground_same_process(hwnd: int) -> bool:
    """Return True iff the current Windows foreground window belongs to hwnd's process."""
    if not IS_WINDOWS or not hwnd or user32 is None:
        return True
    fg = int(user32.GetForegroundWindow() or 0)
    if not fg:
        return False
    if fg == int(hwnd):
        return True
    pid_fg = wt.DWORD()
    pid_tgt = wt.DWORD()
    user32.GetWindowThreadProcessId(fg, ctypes.byref(pid_fg))
    user32.GetWindowThreadProcessId(int(hwnd), ctypes.byref(pid_tgt))
    return bool(pid_fg.value and pid_fg.value == pid_tgt.value)


def capture_title_strip(
    rect: tuple[int, int, int, int],
    title_region: dict[str, float] | None = None,
    save_path: Path | None = None,
    *,
    hwnd: int = 0,
    standalone: bool = False,
    capture_meta: dict[str, Any] | None = None,
) -> Path:
    bbox = _compute_title_strip_bbox(rect, title_region, hwnd=hwnd, standalone=standalone)
    dpi_scale = get_window_dpi_scale(hwnd)
    crop_scale = 1.0 if dpi_scale >= 1.5 else 2.0
    out = save_path or Path(tempfile.gettempdir()) / f"wda_title_{uuid.uuid4().hex[:8]}.png"
    if hwnd:
        pw_out = _grab_window_bbox_printwindow(hwnd, rect, bbox, out, scale=crop_scale)
        if pw_out is not None:
            if isinstance(capture_meta, dict):
                capture_meta["source"] = "print_window"
            return pw_out
    if isinstance(capture_meta, dict):
        capture_meta["source"] = "desktop_grab"
    return _grab_bbox(bbox[0], bbox[1], bbox[2], bbox[3], out, scale=crop_scale)


def locate_and_click_search_result(
    rect: tuple[int, int, int, int],
    target: str,
    expect_title: str,
    *,
    drop_path: Path | None = None,
    hwnd: int = 0,
) -> dict[str, Any]:
    if hwnd and not _is_foreground_same_process(hwnd):
        return {
            "clicked": False,
            "reason": "foreground_lost_during_search",
            "lines": [],
        }
    x1, y1, x2, y2 = _compute_dropdown_bbox(rect, hwnd=hwnd)
    tmp_path = drop_path or (Path(tempfile.gettempdir()) / f"wda_dropdown_{uuid.uuid4().hex[:8]}.png")
    try:
        # Use desktop grab for the search dropdown so both embedded search lists AND
        # separate Qt popup dropdowns are captured accurately (guarded by foreground-PID
        # verification above + self-app UI fingerprint rejection below, followed by
        # PrintWindow-isolated title verification after clicking).
        _grab_bbox(x1, y1, x2, y2, tmp_path, scale=1.0)
        lines = run_winrt_ocr_lines(tmp_path)
    finally:
        # Never leave customer-name screenshots behind in %TEMP%
        if drop_path is None:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
    lines.sort(key=lambda item: int(item.get("y") or 0))
    raw_texts = [str(l.get("text") or "") for l in lines]
    self_tok = _contains_self_app_ui_fingerprint(raw_texts)
    if self_tok:
        return {
            "clicked": False,
            "selfUiDetected": True,
            "reason": f"self_app_ui_detected:{self_tok}",
            "lines": raw_texts,
        }

    section = "unknown"
    valid_sections = {"联系人", "最常使用", "群聊", "功能"}
    stop_sections = {"聊天记录", "公众号", "视频号", "小程序"}
    raw_needles = [normalize_ocr(expect_title), normalize_ocr(target)]
    needles = [n for n in raw_needles if n]
    exact_needle_set = {normalize_title_exact(x) for x in (expect_title, target) if normalize_title_exact(x)}

    # Collect EVERY candidate row in valid local sections (not just the first hit!)
    candidates: list[dict[str, Any]] = []
    for ln in lines:
        norm = normalize_ocr(str(ln.get("text") or ""))
        if not norm:
            continue
        if "搜索网络" in norm or "网络结果" in norm:
            section = "network"
            continue
        if any(norm == s or norm.startswith(s) for s in valid_sections):
            section = norm
            continue
        if any(norm == s or norm.startswith(s) for s in stop_sections):
            section = "stop"
            continue
        if section in {"network", "stop"}:
            continue
        if not any(n in norm for n in needles):
            continue
        ln_title = normalize_title_exact(str(ln.get("text") or ""))
        is_exact = ln_title in exact_needle_set or norm in raw_needles
        # Deduplicate lines belonging to the same visual row (same y band)
        y_val = int(ln.get("y") or 0)
        merged = False
        for prev in candidates:
            if abs(int(prev["y"]) - y_val) <= 14:
                prev["exact"] = bool(prev.get("exact") or is_exact)
                if norm not in prev.get("variants", []):
                    prev.setdefault("variants", []).append(norm)
                merged = True
                break
        if not merged:
            candidates.append({**ln, "exact": is_exact, "variants": [norm]})

    exact_candidates = [c for c in candidates if c.get("exact")]
    if exact_candidates:
        # If two distinct rows both exactly match the target name, it's ambiguous -> abort
        if len(exact_candidates) > 1:
            return {
                "clicked": False,
                "ambiguous": True,
                "reason": "target_ambiguous",
                "candidates": [c.get("text") for c in exact_candidates],
                "lines": [l.get("text") for l in lines],
            }
        picked = exact_candidates[0]
    elif len(candidates) == 1:
        picked = candidates[0]
    elif len(candidates) > 1:
        return {
            "clicked": False,
            "ambiguous": True,
            "reason": "target_ambiguous",
            "candidates": [c.get("text") for c in candidates],
            "lines": [l.get("text") for l in lines],
        }
    else:
        return {"clicked": False, "lines": [l.get("text") for l in lines]}

    click_x = x1 + int(picked["x"]) + max(20, int(picked["w"]) // 2)
    click_y = y1 + int(picked["y"]) + max(8, int(picked["h"]) // 2)
    click_screen_point(click_x, click_y)
    return {"clicked": True, "picked": picked, "clickPoint": [click_x, click_y]}


# ---------------------------------------------------------------------------
# Local WCDB_REALTIME readback
# ---------------------------------------------------------------------------


def _decode_live_content(raw: Any) -> str:
    if isinstance(raw, (bytes, bytearray)):
        b = bytes(raw)
        if b[:4] == b"\x28\xb5\x2f\xfd":
            try:
                import zstandard as zstd

                return zstd.ZstdDecompressor().decompress(b).decode("utf-8", errors="ignore")
            except Exception:
                return ""
        return b.decode("utf-8", errors="ignore")
    return str(raw or "")


def get_latest_local_id(account_dir: Path | None, target_username: str) -> int:
    """Return max local_id for target_username before sending (0 if unavailable)."""
    if not account_dir or not target_username or not Path(account_dir).exists():
        return 0
    try:
        from . import wcdb_realtime as wr

        conn = wr.WCDB_REALTIME.ensure_connected(Path(account_dir))
        rows = wr.get_messages(conn.handle, target_username, limit=5, offset=0)
        best = 0
        for r in rows or []:
            try:
                lid = int(r.get("local_id") or 0)
                if lid > best:
                    best = lid
            except (TypeError, ValueError):
                continue
        return best
    except Exception:
        return 0


def _is_self_sent_row(row: dict[str, Any], self_ids: set[str]) -> bool:
    """Determine whether a live message row was sent by the current logged-in account."""
    sender = str(row.get("sender_username") or "").strip()
    if sender and self_ids:
        return sender in self_ids
    # Fallback when sender_username is absent: in WeChat 4.x PC DB real_sender_id==2 is self
    try:
        rsid = row.get("real_sender_id")
        if rsid is not None:
            return int(rsid) == 2
    except (TypeError, ValueError):
        pass
    return False


def poll_local_readback(
    account_dir: Path | None,
    target_username: str,
    needle_text: str,
    since_ts: int,
    *,
    prev_max_local_id: int = 0,
    has_files: bool = False,
    timeout_sec: float = 6.0,
) -> dict[str, Any]:
    if not account_dir or not Path(account_dir).exists():
        return {"verified": False, "reason": "account_dir_not_found"}
    try:
        from . import wcdb_realtime as wr
    except Exception as exc:
        return {"verified": False, "reason": f"wcdb_realtime_import_error:{exc}"}

    deadline = time.time() + max(0.5, timeout_sec)
    last_err = ""
    poll_idx = 0
    while time.time() < deadline:
        try:
            conn = wr.WCDB_REALTIME.ensure_connected(Path(account_dir))
            self_ids = {
                x.strip()
                for x in (
                    str(getattr(conn, "native_wxid", "") or ""),
                    str(getattr(conn, "account", "") or ""),
                    Path(account_dir).name,
                )
                if x and x.strip()
            }
            rows = wr.get_messages(conn.handle, target_username, limit=8, offset=0)
            for r in rows or []:
                try:
                    lid = int(r.get("local_id") or 0)
                except (TypeError, ValueError):
                    lid = 0
                # Strictly exclude any message that existed before we hit Enter
                if prev_max_local_id and lid <= prev_max_local_id:
                    continue
                if not _is_self_sent_row(r, self_ids):
                    continue
                ctime = int(r.get("create_time") or 0)
                if ctime < since_ts - 15:
                    continue
                txt = _decode_live_content(r.get("message_content"))
                if not txt and r.get("compress_content"):
                    txt = _decode_live_content(r.get("compress_content"))
                if needle_text and needle_text in txt:
                    return {
                        "verified": True,
                        "verifiedBy": "text",
                        "source": "wcdb_realtime",
                        "username": target_username,
                        "localId": r.get("local_id"),
                        "serverId": r.get("server_id"),
                        "createTime": ctime,
                        "localType": r.get("local_type"),
                    }
                if has_files and not needle_text and ctime >= since_ts - 5:
                    return {
                        "verified": True,
                        "verifiedBy": "new_message",
                        "source": "wcdb_realtime",
                        "username": target_username,
                        "localId": r.get("local_id"),
                        "serverId": r.get("server_id"),
                        "createTime": ctime,
                        "localType": r.get("local_type"),
                    }
        except Exception as exc:
            last_err = str(exc)
        poll_idx += 1
        # Progressive readback polling: fast verification on first checks, gentle thereafter
        if poll_idx <= 4:
            time.sleep(0.18)
        elif poll_idx <= 8:
            time.sleep(0.35)
        else:
            time.sleep(0.6)
    return {
        "verified": False,
        "reason": last_err or "not_found_in_realtime_db_within_timeout",
        "username": target_username,
    }


# ---------------------------------------------------------------------------
# Adapters
# ---------------------------------------------------------------------------


def _adapter_clipboard_only(
    *,
    text: str = "",
    files: list[str] | None = None,
    **_: Any,
) -> dict[str, Any]:
    files = clean_file_paths(files)
    if text and not files:
        set_clipboard_text(text)
    elif files:
        set_clipboard_files(files)
    else:
        return {"adapter": "clipboard_only", "state": "not_attempted", "reason": "empty_content"}
    return {
        "adapter": "clipboard_only",
        "state": "clipboard_ready",
        "attempted": False,
        "verified": False,
        "message": "内容已复制到系统剪贴板（仅复制模式，未触碰微信窗口）",
    }


_STANDALONE_TITLE_REGION = {
    "x_start_ratio": 0.03,
    "y_start_ratio": 0.00,
    "x_end_ratio": 0.85,
    "y_end_ratio": 0.14,
}


def _check_title_strip_match(
    rect: tuple[int, int, int, int],
    expect: str,
    title_region: dict[str, float] | None = None,
    *,
    hwnd: int = 0,
    standalone: bool = False,
    require_print_window: bool = False,
) -> tuple[bool, str, list[str]]:
    """Run one title-strip OCR pass and strictly check normalized exact title match.

    Hard-rejects any OCR result containing our own app's UI fingerprints (e.g. '全局', '帮我回')
    so a desktop screenshot during DWM transition can NEVER masquerade as WeChat's title bar.
    """
    expect_norm = normalize_title_exact(expect)
    if not expect_norm:
        return False, "", []
    cap_meta: dict[str, Any] = {}
    crop_path = capture_title_strip(
        rect, title_region, hwnd=hwnd, standalone=standalone, capture_meta=cap_meta
    )
    try:
        lines = run_winrt_ocr_lines(crop_path)
        ocr_lines = [str(x.get("text") or "") for x in lines]
        ocr_text = "\n".join(ocr_lines).strip()
    finally:
        try:
            crop_path.unlink(missing_ok=True)
        except Exception:
            pass
    if require_print_window and cap_meta.get("source") != "print_window":
        return False, ocr_text, ocr_lines
    if _contains_self_app_ui_fingerprint(ocr_lines):
        return False, ocr_text, ocr_lines
    matched = any(normalize_title_exact(line) == expect_norm for line in ocr_lines) or (
        normalize_title_exact(ocr_text) == expect_norm
    )
    return matched, ocr_text, ocr_lines


def _adapter_win_direct_ocr(
    *,
    account: str = "",
    account_dir: Path | None = None,
    target_username: str = "",
    search_key: str = "",
    expect_title: str = "",
    text: str = "",
    files: list[str] | None = None,
    cfg: dict[str, Any] | None = None,
    wait_idle: bool = True,
    **_: Any,
) -> dict[str, Any]:
    started_mono = time.monotonic()
    if not IS_WINDOWS:
        return {"adapter": "win_direct_ocr", "state": "not_attempted", "reason": "windows_required"}
    files = [str(Path(f).resolve()) for f in clean_file_paths(files)]
    if not text and not files:
        return {"adapter": "win_direct_ocr", "state": "not_attempted", "reason": "empty_content"}
    for f in files:
        if not Path(f).is_file():
            return {
                "adapter": "win_direct_ocr",
                "state": "not_attempted",
                "reason": f"file_not_found:{f}",
            }

    merged = dict(DEFAULT_GOVERNOR_CONFIG)
    if isinstance(cfg, dict):
        merged.update(cfg)

    if wait_idle and merged.get("idle_yield_enabled", True):
        idle_sec = float(merged.get("idle_seconds") or 0.0)
        if idle_sec > 0 and not wait_for_idle(idle_sec, max_wait_seconds=max(5.0, idle_sec + 5.0)):
            return {
                "adapter": "win_direct_ocr",
                "state": "not_attempted",
                "attempted": False,
                "verified": False,
                "reason": "user_active_idle_timeout",
            }

    search_str = str(search_key or "").strip() or str(expect_title or "").strip()
    if not search_str:
        return {
            "adapter": "win_direct_ocr",
            "state": "not_attempted",
            "attempted": False,
            "verified": False,
            "reason": "missing_search_key",
        }
    expect = str(expect_title or "").strip() or search_str

    bound_hwnd = int(merged.get("bound_hwnd") or 0)
    configured_pid = int(merged.get("bound_pid") or 0)
    bound_pid, strict_pid_bound, pid_abort_reason = resolve_account_wechat_pid(
        account,
        account_dir=account_dir,
        configured_pid=configured_pid,
    )
    if pid_abort_reason:
        return {
            "adapter": "win_direct_ocr",
            "state": "not_attempted",
            "attempted": False,
            "verified": False,
            "reason": pid_abort_reason,
        }

    # Route 1: Standalone chat window fast path (zero Ctrl+F search, HWND direct + OCR double-check)
    win: WeixinWindow | None = None
    rect: tuple[int, int, int, int] | None = None
    route = "main_search_adaptive"
    pick_info: dict[str, Any] = {}
    ocr_text = ""
    ocr_lines: list[str] = []
    title_matched = False

    standalone_win = pick_standalone_chat_window(expect, bound_pid=bound_pid)
    if standalone_win is not None:
        s_rect = activate_window(standalone_win.hwnd)
        if int(user32.GetForegroundWindow() or 0) == standalone_win.hwnd:
            s_matched, s_ocr_text, s_ocr_lines = _check_title_strip_match(
                s_rect, expect, _STANDALONE_TITLE_REGION, hwnd=standalone_win.hwnd, standalone=True
            )
            if s_matched:
                win = standalone_win
                rect = s_rect
                route = "standalone_window_fast_path"
                title_matched = True
                ocr_text = s_ocr_text
                ocr_lines = s_ocr_lines
                pick_info = {"skippedSearch": True, "reason": "standalone_chat_window_matched"}

    if win is None:
        win = (
            pick_target_window(bound_hwnd, bound_pid, strict_bound=True)
            if strict_pid_bound
            else pick_target_window(bound_hwnd, bound_pid)
        )
        if not win:
            return {
                "adapter": "win_direct_ocr",
                "state": "not_attempted",
                "attempted": False,
                "verified": False,
                "reason": "no_weixin_main_window_found",
            }
        rect = activate_window(win.hwnd)
        fg = int(user32.GetForegroundWindow() or 0)
        if fg != win.hwnd:
            return {
                "adapter": "win_direct_ocr",
                "state": "not_attempted",
                "attempted": False,
                "verified": False,
                "reason": "activate_window_failed",
                "window": win.to_dict(),
            }

        # Route 2: Same-conversation fast path — ONLY allowed when verified directly from
        # WeChat's own HWND via PrintWindow (mathematically impossible to read our own app UI!)
        pre_matched, pre_ocr_text, pre_ocr_lines = _check_title_strip_match(
            rect, expect, merged.get("title_region"), hwnd=win.hwnd, require_print_window=True
        )
        if pre_matched:
            route = "same_chat_fast_path"
            title_matched = True
            ocr_text = pre_ocr_text
            ocr_lines = pre_ocr_lines
            pick_info = {"skippedSearch": True, "reason": "active_conversation_already_matched"}
        else:
            # Route 3: Cross-conversation adaptive Ctrl+F search + OCR click + adaptive title verify
            route = "main_search_adaptive"
            send_hotkey(VK_CONTROL, VK_F)
            _human_sleep(0.16, 0.24)
            set_clipboard_text(search_str)
            send_hotkey(VK_CONTROL, VK_A)
            _human_sleep(0.05, 0.09)
            send_hotkey(VK_CONTROL, VK_V)
            _human_sleep(0.22, 0.30)

            switched_to_chat_tab = False
            for probe_i in range(6):
                pick_info = locate_and_click_search_result(rect, search_str, expect, hwnd=win.hwnd)
                if pick_info.get("clicked"):
                    break
                # Strict anti-wrong-person guard: abort immediately on ambiguous rows or self-app UI
                if pick_info.get("ambiguous") or pick_info.get("selfUiDetected"):
                    break
                # Recovery for non-Chat tabs (e.g. Discover / Channels / Contacts where Ctrl+F may
                # be swallowed by the embedded subpage): click WeChat's left nav Chat icon once
                # and re-issue Ctrl+F + paste, still strictly verified by PrintWindow title checks.
                if probe_i == 1 and not switched_to_chat_tab:
                    switched_to_chat_tab = True
                    dpi_scale = get_window_dpi_scale(win.hwnd)
                    chat_tab_x = rect[0] + int(34 * dpi_scale)
                    chat_tab_y = rect[1] + int(118 * dpi_scale)
                    send_hotkey(VK_ESCAPE)
                    _human_sleep(0.06, 0.10)
                    click_screen_point(chat_tab_x, chat_tab_y)
                    _human_sleep(0.18, 0.26)
                    send_hotkey(VK_CONTROL, VK_F)
                    _human_sleep(0.14, 0.22)
                    set_clipboard_text(search_str)
                    send_hotkey(VK_CONTROL, VK_A)
                    _human_sleep(0.05, 0.09)
                    send_hotkey(VK_CONTROL, VK_V)
                    _human_sleep(0.22, 0.30)
                    continue
                if probe_i < 5:
                    _human_sleep(0.12, 0.16)

            if not pick_info.get("clicked"):
                send_hotkey(VK_ESCAPE)
                abort_reason = str(pick_info.get("reason") or "search_result_not_found_in_dropdown")
                return {
                    "adapter": "win_direct_ocr",
                    "state": "target_mismatch",
                    "attempted": False,
                    "verified": False,
                    "reason": abort_reason,
                    "route": route,
                    "pickInfo": pick_info,
                    "window": win.to_dict(),
                    "timingMs": int((time.monotonic() - started_mono) * 1000),
                }

            _human_sleep(0.16, 0.24)
            # Adaptive title strip OCR verification (hard guard against sending to wrong person)
            for attempt in range(6):
                title_matched, ocr_text, ocr_lines = _check_title_strip_match(
                    rect, expect, merged.get("title_region"), hwnd=win.hwnd
                )
                if title_matched:
                    break
                if attempt < 5:
                    _human_sleep(0.10, 0.15)

            if not title_matched:
                send_hotkey(VK_ESCAPE)
                return {
                    "adapter": "win_direct_ocr",
                    "state": "target_mismatch",
                    "attempted": False,
                    "verified": False,
                    "reason": "title_mismatch_aborted",
                    "route": route,
                    "pickInfo": pick_info,
                    "ocrRaw": ocr_text,
                    "ocrLines": ocr_lines,
                    "expectTitle": expect,
                    "window": win.to_dict(),
                    "timingMs": int((time.monotonic() - started_mono) * 1000),
                }

    assert rect is not None
    # Re-verify foreground before clicking input (belt-and-suspenders against focus loss)
    if int(user32.GetForegroundWindow() or 0) != win.hwnd:
        activate_window(win.hwnd)
        _human_sleep(0.08, 0.14)

    # Focus chat input explicitly with natural ±6px micro-jitter (different X ratio for standalone vs main window)
    left, top, width, height = rect
    x_ratio = 0.50 if route == "standalone_window_fast_path" else 0.62
    input_x = left + int(width * x_ratio) + random.randint(-6, 6)
    input_y = top + int(height * 0.86) + random.randint(-5, 5)
    click_screen_point(input_x, input_y)
    _human_sleep(0.08, 0.14)
    if int(user32.GetForegroundWindow() or 0) != win.hwnd:
        activate_window(win.hwnd)
        _human_sleep(0.08, 0.12)
        click_screen_point(input_x, input_y)
        _human_sleep(0.08, 0.12)

    # FINAL last-millisecond safety gate (~10ms): confirm WeChat's actual window buffer STILL
    # shows expect_title right before Ctrl+V + Enter so we NEVER send into the wrong chat!
    final_ok, final_ocr, final_lines = _check_title_strip_match(
        rect,
        expect,
        _STANDALONE_TITLE_REGION if route == "standalone_window_fast_path" else merged.get("title_region"),
        hwnd=win.hwnd,
        standalone=(route == "standalone_window_fast_path"),
    )
    if not final_ok:
        return {
            "adapter": "win_direct_ocr",
            "state": "target_mismatch",
            "attempted": False,
            "verified": False,
            "reason": "title_mismatch_aborted",
            "route": route,
            "pickInfo": pick_info,
            "ocrRaw": final_ocr,
            "ocrLines": final_lines,
            "expectTitle": expect,
            "window": win.to_dict(),
            "timingMs": int((time.monotonic() - started_mono) * 1000),
        }

    # Anti-machine-gun floor: never fire two physical dispatches faster than human pace
    _enforce_manual_burst_floor(account)

    # Record the latest local_id BEFORE sending so readback only accepts genuinely new self-sent rows
    prev_max_local_id = get_latest_local_id(account_dir, target_username)
    sent_ts = int(time.time())
    send_results: list[dict[str, Any]] = []
    if text:
        set_clipboard_text(text)
        _human_sleep(0.07, 0.12)
        send_hotkey(VK_CONTROL, VK_V)
        _human_sleep(0.14, 0.24)
        send_hotkey(VK_RETURN)
        send_results.append({"kind": "text", "sent": True})
        if files:
            _human_sleep(0.25, 0.40)

    for idx_f, fpath in enumerate(files):
        set_clipboard_files([fpath])
        _human_sleep(0.12, 0.20)
        send_hotkey(VK_CONTROL, VK_V)
        _human_sleep(0.32, 0.46)
        send_hotkey(VK_RETURN)
        send_results.append({"kind": "file", "path": fpath, "sent": True})
        if idx_f < len(files) - 1:
            _human_sleep(0.35, 0.55)

    readback_timeout = float(merged.get("readback_timeout_seconds") or 6.0)
    readback = poll_local_readback(
        account_dir,
        target_username,
        text,
        sent_ts,
        prev_max_local_id=prev_max_local_id,
        has_files=bool(files),
        timeout_sec=readback_timeout,
    )
    verified = bool(readback.get("verified"))
    return {
        "adapter": "win_direct_ocr",
        "state": "accepted" if verified else "outcome_unknown",
        "attempted": True,
        "verified": verified,
        "reason": "" if verified else str(readback.get("reason") or "readback_timeout"),
        "route": route,
        "timingMs": int((time.monotonic() - started_mono) * 1000),
        "window": win.to_dict(),
        "pickInfo": pick_info,
        "ocrMatched": True,
        "ocrRaw": ocr_text,
        "sent": send_results,
        "readback": readback,
        "sentAt": sent_ts,
    }


def _adapter_wecom_api(
    *,
    operation_id: str = "",
    target_username: str = "",
    text: str = "",
    files: list[str] | None = None,
    cfg: dict[str, Any] | None = None,
    **_: Any,
) -> dict[str, Any]:
    merged = dict(DEFAULT_GOVERNOR_CONFIG)
    if isinstance(cfg, dict):
        merged.update(cfg)
    base_url = str(merged.get("wecom_api_base_url") or "").strip().rstrip("/")
    token = str(merged.get("wecom_api_token") or "").strip()
    if not base_url:
        return {
            "adapter": "wecom_api",
            "state": "not_attempted",
            "attempted": False,
            "verified": False,
            "reason": "wecom_api_not_configured",
        }
    payload = json.dumps(
        {
            "operationId": operation_id,
            "target": target_username,
            "text": text,
            "files": files or [],
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urlrequest.Request(
        f"{base_url}/send",
        data=payload,
        headers={
            "Content-Type": "application/json",
            **({"Authorization": f"Bearer {token}"} if token else {}),
        },
        method="POST",
    )
    try:
        with urlrequest.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
            status = int(getattr(resp, "status", 200) or 200)
            accepted = 200 <= status < 300
            return {
                "adapter": "wecom_api",
                "state": "accepted" if accepted else "failed",
                "attempted": True,
                "verified": accepted,
                "httpStatus": status,
                "response": body[:500],
            }
    except urlerror.HTTPError as exc:
        return {
            "adapter": "wecom_api",
            "state": "failed" if exc.code < 500 else "outcome_unknown",
            "attempted": True,
            "verified": False,
            "httpStatus": int(exc.code),
            "reason": f"http_error:{exc.code}",
        }
    except Exception as exc:
        return {
            "adapter": "wecom_api",
            "state": "outcome_unknown",
            "attempted": True,
            "verified": False,
            "reason": f"network_error:{exc}",
        }


# ---------------------------------------------------------------------------
# Unified gateway
# ---------------------------------------------------------------------------


def _file_signature(files: list[str] | None) -> list[dict[str, Any]]:
    out = []
    for f in files or []:
        p = Path(str(f))
        try:
            st = p.stat()
            out.append({"name": p.name, "size": int(st.st_size), "mtime": int(st.st_mtime)})
        except Exception:
            out.append({"name": p.name, "missing": True})
    return out


def send_via_gateway(
    *,
    account: str = "",
    account_dir: Path | None = None,
    target_username: str = "",
    search_key: str = "",
    expect_title: str = "",
    text: str = "",
    files: list[str] | None = None,
    operation_id: str = "",
    adapter_override: str = "",
    manual: bool = True,
    bypass_quiet: bool = False,
    wait_idle: bool | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Single entry point for all real-send actions (manual click, automation, AI reply)."""
    acc = str(account or "").strip()
    files = clean_file_paths(files)
    cfg = get_governor_config(acc, root=root)
    adapter = str(adapter_override or "").strip() or str(cfg.get("adapter_mode") or "win_direct_ocr")
    if adapter not in {"clipboard_only", "win_direct_ocr", "wecom_api"}:
        adapter = "win_direct_ocr"

    op_id = str(operation_id or "").strip() or uuid.uuid4().hex
    args_for_digest = {
        "adapter": adapter,
        "target_username": target_username,
        "search_key": search_key,
        "expect_title": expect_title,
        "text": str(text or ""),
        "files": _file_signature(files),
    }
    digest = compute_args_digest(args_for_digest)

    # Idempotent replay check BEFORE content/target validation:
    # same operationId + same params always returns original receipt without re-sending.
    if operation_id:
        existing = get_outbox_item(op_id, root=root)
        if existing is not None:
            if existing["account"] != acc or existing["argsDigest"] != digest:
                return {
                    "ok": False,
                    "status": "conflict",
                    "code": "operation_conflict",
                    "message": "同一操作编号被用于不同账号或不同参数，已拒绝重放",
                    "allowed": False,
                }
            if existing["state"] in {"dispatched", "accepted", "outcome_unknown", "clipboard_ready"}:
                return {
                    "ok": existing["state"] in {"accepted", "clipboard_ready"},
                    "status": "replayed",
                    "code": "idempotent_replay",
                    "message": "同一操作编号已执行过，直接返回原回执（不会重复发送）",
                    "allowed": True,
                    "replayed": True,
                    "item": existing,
                    "adapterResult": existing.get("adapterResult") or {},
                }

    if not target_username and not search_key:
        return {
            "ok": False,
            "status": "invalid",
            "code": "missing_target",
            "message": "缺少发送目标（target_username / search_key）",
            "allowed": False,
        }
    if not (str(text or "").strip() or files):
        return {
            "ok": False,
            "status": "invalid",
            "code": "empty_content",
            "message": "发送内容不能为空",
            "allowed": False,
        }
    for f in files:
        if not Path(f).is_file():
            return {
                "ok": False,
                "status": "invalid",
                "code": "file_not_found",
                "message": f"附件不存在：{f}",
                "allowed": False,
            }

    msg_types = (["text"] if str(text or "").strip() else []) + (["file"] if files else [])

    try:
        item, created, replayed = create_or_get_outbox(
            operation_id=op_id,
            account=acc,
            adapter=adapter,
            target_username=target_username,
            search_key=search_key,
            target_title=expect_title,
            message_types=msg_types,
            content_preview=str(text or "") or (f"[附件] {Path(files[0]).name}" if files else ""),
            args_digest=digest,
            root=root,
        )
    except OutboxConflictError as exc:
        return {
            "ok": False,
            "status": "conflict",
            "code": "operation_conflict",
            "message": str(exc),
            "allowed": False,
        }

    # Idempotent replay: never re-send an already dispatched / accepted / unknown operation
    if replayed and item["state"] in {"dispatched", "accepted", "outcome_unknown", "clipboard_ready"}:
        return {
            "ok": item["state"] in {"accepted", "clipboard_ready"},
            "status": "replayed",
            "code": "idempotent_replay",
            "message": "同一操作编号已执行过，直接返回原回执（不会重复发送）",
            "allowed": True,
            "replayed": True,
            "item": item,
            "adapterResult": item.get("adapterResult") or {},
        }

    # Serialize ALL desktop clipboard/keyboard/mouse operations (and governor check + state
    # update) under a single module-level mutex so concurrent AI replies / manual clicks /
    # journey tasks can never interleave and send A's message to B.
    lock_ctx = _DESKTOP_SEND_LOCK if adapter in {"clipboard_only", "win_direct_ocr"} else nullcontext()
    with lock_ctx:
        # Governor guards (clipboard_only never touches WeChat so it bypasses governor)
        if adapter != "clipboard_only":
            gov = check_governor(
                acc,
                target_username,
                cfg,
                manual=manual,
                bypass_quiet=bypass_quiet,
                account_dir=account_dir,
                exclude_operation_id=op_id,
                root=root,
            )
            if not gov.get("allowed"):
                updated = update_outbox_state(
                    op_id,
                    "skipped",
                    adapter_result={"adapter": adapter, "state": "skipped", "reason": gov.get("reason"), "code": gov.get("code")},
                    error=str(gov.get("reason") or gov.get("code") or "governor_blocked"),
                    root=root,
                )
                return {
                    "ok": False,
                    "status": "skipped",
                    "code": gov.get("code") or "governor_blocked",
                    "message": gov.get("reason") or "被防风控总控台拦截",
                    "allowed": False,
                    "waitSeconds": float(gov.get("waitSeconds") or 0.0),
                    "intervalRange": gov.get("intervalRange"),
                    "governor": gov,
                    "item": updated,
                }

        # Mark dispatched right before invoking adapter (so crash mid-flight -> outcome_unknown on recovery)
        if adapter != "clipboard_only":
            update_outbox_state(op_id, "dispatched", root=root)

        final_wait_idle = (not manual) if wait_idle is None else bool(wait_idle)
        try:
            if adapter == "clipboard_only":
                res = _adapter_clipboard_only(text=text, files=files)
            elif adapter == "win_direct_ocr":
                res = _adapter_win_direct_ocr(
                    account=acc,
                    account_dir=account_dir,
                    target_username=target_username,
                    search_key=search_key,
                    expect_title=expect_title,
                    text=text,
                    files=files,
                    cfg=cfg,
                    wait_idle=final_wait_idle,
                )
            else:
                res = _adapter_wecom_api(
                    operation_id=op_id,
                    target_username=target_username,
                    text=text,
                    files=files,
                    cfg=cfg,
                )
        except Exception as exc:
            res = {
                "adapter": adapter,
                "state": "outcome_unknown" if adapter != "clipboard_only" else "failed",
                "attempted": adapter != "clipboard_only",
                "verified": False,
                "reason": f"adapter_exception:{exc}",
            }

        state = str(res.get("state") or "failed")
        readback_id = 0
        if isinstance(res.get("readback"), dict):
            try:
                readback_id = int(res["readback"].get("localId") or 0)
            except (TypeError, ValueError):
                readback_id = 0
        updated = update_outbox_state(
            op_id,
            state,
            adapter_result=res,
            readback_msg_id=readback_id,
            error=str(res.get("reason") or ""),
            root=root,
        )

        if adapter != "clipboard_only":
            # Only genuine accepted sends reset consecutive failures; outcome_unknown counts
            # as an anomaly toward the circuit breaker.
            succeeded = state == "accepted" and bool(res.get("attempted", True))
            record_send_outcome(
                acc,
                state_name=state,
                succeeded=succeeded,
                reason=str(res.get("reason") or ""),
                cfg=cfg,
                root=root,
            )

    ok = state in {"accepted", "clipboard_ready"}
    msg_map = {
        "accepted": "微信已受理，并通过本地实时库回读确认",
        "clipboard_ready": "已复制到系统剪贴板，请切到微信粘贴发送",
        "outcome_unknown": "已触发发送但暂未回读到落库记录，标记为结果未知（绝不自动重发，请人工核对）",
        "target_mismatch": f"防发错人校验未通过已中止：{res.get('reason') or '标题不匹配'}",
        "not_attempted": f"未执行发送：{res.get('reason') or '前置检查未通过'}",
        "failed": f"发送失败：{res.get('reason') or ''}",
    }
    return {
        "ok": ok,
        "status": "success" if ok else state,
        "code": "ok" if ok else str(res.get("reason") or state),
        "message": msg_map.get(state, f"发送状态：{state}"),
        "allowed": True,
        "replayed": False,
        "created": created,
        "item": updated,
        "adapterResult": res,
    }
