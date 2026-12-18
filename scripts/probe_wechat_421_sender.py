"""
Phase 0 Minimal Probe for PC WeChat 4.2.1.11 (Zero-UIA-Tree, Zero-Hook).

Verified pipeline:
  1. Enumerate Weixin.exe Qt main window (PID / HWND / DPI-aware rect, works even from tray & multi-monitor)
  2. Optional GetLastInputInfo idle check
  3. Restore & activate target HWND -> Ctrl+F -> clipboard paste target -> Enter
  4. Crop chat title bar region -> Windows built-in WinRT OCR (zh-Hans-CN) -> verify target name
  5. Send text (CF_UNICODETEXT) and/or image/file (CF_HDROP) via Ctrl+V -> Enter
  6. Poll local decrypted/realtime message DB (1-5s) to verify readback
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psutil
from PIL import Image, ImageGrab

# ---- Win32 DPI awareness (must run before GetWindowRect / ImageGrab) ----
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
try:
    # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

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

kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wt.HGLOBAL
kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
kernel32.GlobalUnlock.restype = wt.BOOL
user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
user32.SetClipboardData.restype = wt.HANDLE


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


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


def get_idle_seconds() -> float:
    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    tick = kernel32.GetTickCount()
    elapsed_ms = (tick - lii.dwTime) & 0xFFFFFFFF
    return elapsed_ms / 1000.0


def wait_for_idle(min_idle_seconds: float, max_wait_seconds: float = 30.0) -> bool:
    if min_idle_seconds <= 0:
        return True
    deadline = time.time() + max_wait_seconds
    while time.time() < deadline:
        if get_idle_seconds() >= min_idle_seconds:
            return True
        time.sleep(0.3)
    return False


def list_weixin_main_windows() -> list[WeixinWindow]:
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
        # Match Qt5/6 Weixin 4.x main window (even when hidden to tray) or legacy WeChatMainWndForPC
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
    # Prefer visible windows first, then larger area
    found.sort(key=lambda x: (not x.visible, -(x.width * x.height)))
    return found


def activate_window(hwnd: int) -> tuple[int, int, int, int]:
    """Show/restore and bring HWND to foreground reliably (even if minimized/in tray)."""
    if not user32.IsWindowVisible(hwnd):
        user32.ShowWindow(hwnd, SW_SHOW)
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    else:
        user32.ShowWindow(hwnd, SW_SHOW)

    fg = user32.GetForegroundWindow()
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

    time.sleep(0.35)
    rect = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


INPUT_KEYBOARD = 1
MAPVK_VK_TO_VSC = 0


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


def _send_vk(vk: int, key_up: bool = False) -> None:
    scan = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)
    flags = KEYEVENTF_KEYUP if key_up else 0
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def _key_down(vk: int) -> None:
    _send_vk(vk, key_up=False)


def _key_up(vk: int) -> None:
    _send_vk(vk, key_up=True)


def click_screen_point(x: int, y: int) -> None:
    """Click a physical screen coordinate (DPI-aware) and restore original cursor position."""
    orig = wt.POINT()
    user32.GetCursorPos(ctypes.byref(orig))
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    # MOUSEEVENTF_LEFTDOWN=0x0002, MOUSEEVENTF_LEFTUP=0x0004
    user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.04)
    user32.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.08)
    user32.SetCursorPos(orig.x, orig.y)


def send_hotkey(*vks: int, hold: float = 0.04) -> None:
    for vk in vks:
        _key_down(vk)
        time.sleep(hold)
    for vk in reversed(vks):
        _key_up(vk)
        time.sleep(hold)


def set_clipboard_text(text: str) -> None:
    data = (text + "\x00").encode("utf-16-le")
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
    """Put file paths into Windows clipboard as CF_HDROP (no file dialog needed!)."""
    abs_paths = [str(Path(p).resolve()) for p in paths]
    files_blob = ("\x00".join(abs_paths) + "\x00\x00").encode("utf-16-le")
    # DROPFILES struct: pFiles(I)=20, pt.x(i)=0, pt.y(i)=0, fNC(I)=0, fWide(I)=1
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


def run_winrt_ocr_lines(image_path: Path, lang: str = "zh-Hans-CN") -> list[dict[str, Any]]:
    """Run Windows built-in WinRT OCR and return each line with its pixel bounding box."""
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
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"WinRT OCR failed: {proc.stderr.strip()}")
    raw = (proc.stdout or "").strip()
    if not raw:
        return []
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, list) else [parsed]


def run_winrt_ocr(image_path: Path, lang: str = "zh-Hans-CN") -> str:
    lines = run_winrt_ocr_lines(image_path, lang=lang)
    return "\n".join(str(x.get("text") or "") for x in lines).strip()


def locate_and_click_search_result(
    rect: tuple[int, int, int, int],
    target: str,
    expect_title: str,
) -> dict[str, Any]:
    """
    WeChat 4.2.1.11 puts '搜索网络结果' at the top of the Ctrl+F dropdown.
    Use WinRT OCR bounding boxes to skip network search rows and click the exact local
    联系人 / 最常使用 / 群聊 / 功能 result row!
    """
    left, top, width, height = rect
    x1 = left + int(width * 0.06)
    y1 = top + int(height * 0.08)
    x2 = left + int(width * 0.34)
    y2 = top + int(height * 0.68)
    img = ImageGrab.grab(bbox=(x1, y1, x2, y2), all_screens=True)
    tmp_path = Path(tempfile.gettempdir()) / "probe_wechat_dropdown.png"
    img.save(tmp_path)

    lines = run_winrt_ocr_lines(tmp_path)
    lines.sort(key=lambda item: int(item.get("y") or 0))

    section = "unknown"
    valid_sections = {"联系人", "最常使用", "群聊", "功能"}
    stop_sections = {"聊天记录", "公众号", "视频号", "小程序"}
    needles = [normalize_ocr(expect_title), normalize_ocr(target)]
    needles = [n for n in needles if n]

    picked = None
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
        # Inside a valid local section (or when no network header exists)
        if any(n in norm for n in needles):
            picked = ln
            break

    if not picked:
        return {"clicked": False, "lines": [l.get("text") for l in lines]}

    click_x = x1 + int(picked["x"]) + max(20, int(picked["w"]) // 2)
    click_y = y1 + int(picked["y"]) + max(8, int(picked["h"]) // 2)
    click_screen_point(click_x, click_y)
    return {"clicked": True, "picked": picked, "clickPoint": [click_x, click_y]}


def capture_title_strip(
    rect: tuple[int, int, int, int],
    *,
    x_start_ratio: float = 0.30,
    x_end_ratio: float = 0.68,
    y_start_ratio: float = 0.02,
    y_end_ratio: float = 0.10,
    save_path: Path | None = None,
) -> Path:
    left, top, width, height = rect
    x1 = left + int(width * x_start_ratio)
    y1 = top + int(height * y_start_ratio)
    x2 = left + int(width * x_end_ratio)
    y2 = top + int(height * y_end_ratio)
    img = ImageGrab.grab(bbox=(x1, y1, x2, y2), all_screens=True)
    # Upscale 2x for crisp WinRT OCR on small UI fonts
    img = img.resize((img.width * 2, img.height * 2), Image.Resampling.BICUBIC)
    out = save_path or Path(tempfile.gettempdir()) / "probe_wechat_title_crop.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


def normalize_ocr(s: str) -> str:
    return "".join((s or "").split()).lower()


def poll_local_readback(
    repo_root: Path,
    account: str,
    target_username: str,
    needle_text: str,
    since_ts: int,
    timeout_sec: float = 6.0,
) -> dict[str, Any]:
    """Check live encrypted WeChat DB via WCDB_REALTIME (open-source SQLCipher+WAL) within timeout_sec."""
    db_root = repo_root / "output" / "databases"
    acc_dir = db_root / account if account else None
    if not acc_dir or not acc_dir.exists():
        candidates = sorted([p for p in db_root.iterdir() if p.is_dir()]) if db_root.exists() else []
        acc_dir = candidates[0] if candidates else None
    if not acc_dir:
        return {"verified": False, "reason": "no_local_account_dir"}

    try:
        from wechat_decrypt_tool import wcdb_realtime as wr
    except Exception as exc:
        return {"verified": False, "reason": f"wcdb_realtime_import_error:{exc}"}

    def _decode_content(raw: Any) -> str:
        if isinstance(raw, (bytes, bytearray)):
            if bytes(raw[:4]) == b"\x28\xb5\x2f\xfd":
                try:
                    import zstandard as zstd
                    return zstd.ZstdDecompressor().decompress(bytes(raw)).decode("utf-8", errors="ignore")
                except Exception:
                    return ""
            return bytes(raw).decode("utf-8", errors="ignore")
        return str(raw or "")

    deadline = time.time() + timeout_sec
    last_err = ""
    while time.time() < deadline:
        try:
            conn = wr.WCDB_REALTIME.ensure_connected(acc_dir)
            rows = wr.get_messages(conn.handle, target_username, limit=6, offset=0)
            for r in rows:
                ctime = int(r.get("create_time") or 0)
                if ctime < since_ts - 15:
                    continue
                txt = _decode_content(r.get("message_content"))
                if not txt and r.get("compress_content"):
                    txt = _decode_content(r.get("compress_content"))
                if needle_text and needle_text in txt:
                    return {
                        "verified": True,
                        "source": "wcdb_realtime",
                        "account": acc_dir.name,
                        "username": target_username,
                        "localId": r.get("local_id"),
                        "serverId": r.get("server_id"),
                        "createTime": ctime,
                        "localType": r.get("local_type"),
                    }
        except Exception as exc:
            last_err = str(exc)
        time.sleep(0.8)
    return {
        "verified": False,
        "reason": last_err or "not_found_in_realtime_db_within_timeout",
        "account": acc_dir.name,
        "username": target_username,
    }


def create_tiny_test_png(path: Path) -> Path:
    img = Image.new("RGB", (240, 80), color=(7, 193, 96))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, format="PNG")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="WeChat 4.2.1.11 Zero-UIA-Tree Probe")
    parser.add_argument("--list", action="store_true", help="List detected Weixin main windows")
    parser.add_argument("--pid", type=int, default=0, help="Target Weixin PID")
    parser.add_argument("--hwnd", type=int, default=0, help="Target Weixin HWND")
    parser.add_argument("--target", type=str, default="文件传输助手", help="Search target (unique alias/remark)")
    parser.add_argument("--expect-title", type=str, default="", help="Expected substring in title bar OCR")
    parser.add_argument("--text", type=str, default="", help="Text message to send")
    parser.add_argument("--send-test-image", action="store_true", help="Also send a tiny test PNG via CF_HDROP")
    parser.add_argument("--dry-run", action="store_true", help="Only search + OCR verify, do not send")
    parser.add_argument("--idle-seconds", type=float, default=0.0, help="Wait for user keyboard/mouse idle seconds")
    parser.add_argument("--crop-out", type=str, default="", help="Path to save cropped title bar PNG")
    parser.add_argument("--target-username", type=str, default="filehelper", help="WeChat username for live DB readback")
    parser.add_argument("--account", type=str, default="", help="Account folder name for local DB readback")
    args = parser.parse_args()

    wins = list_weixin_main_windows()
    if args.list:
        print(json.dumps({"windows": [w.to_dict() for w in wins]}, ensure_ascii=False, indent=2))
        return 0

    if not wins:
        print(json.dumps({"ok": False, "error": "no_weixin_main_window_found"}, ensure_ascii=False))
        return 2

    target_win = wins[0]
    if args.hwnd:
        matches = [w for w in wins if w.hwnd == args.hwnd]
        if not matches:
            print(json.dumps({"ok": False, "error": f"hwnd_not_found:{args.hwnd}"}, ensure_ascii=False))
            return 2
        target_win = matches[0]
    elif args.pid:
        matches = [w for w in wins if w.pid == args.pid]
        if not matches:
            print(json.dumps({"ok": False, "error": f"pid_not_found:{args.pid}"}, ensure_ascii=False))
            return 2
        target_win = matches[0]

    if args.idle_seconds > 0:
        if not wait_for_idle(args.idle_seconds):
            print(json.dumps({"ok": False, "error": "user_active_timeout"}, ensure_ascii=False))
            return 3

    # 1. Activate window & verify foreground
    rect = activate_window(target_win.hwnd)
    fg_after = int(user32.GetForegroundWindow() or 0)

    # 2. Ctrl+F -> paste target -> wait for dropdown -> OCR-click exact local result row (skip 搜一搜!)
    send_hotkey(VK_CONTROL, VK_F)
    time.sleep(0.35)
    set_clipboard_text(args.target)
    send_hotkey(VK_CONTROL, VK_A)
    time.sleep(0.08)
    send_hotkey(VK_CONTROL, VK_V)
    time.sleep(0.95)
    expect = args.expect_title or args.target
    pick_info = locate_and_click_search_result(rect, args.target, expect)
    if not pick_info.get("clicked"):
        send_hotkey(VK_ESCAPE)
        print(json.dumps({"ok": False, "error": "search_result_not_found_in_dropdown", "pickInfo": pick_info}, ensure_ascii=False, indent=2))
        return 4
    time.sleep(0.65)

    # 3. Capture title strip + WinRT OCR verification
    crop_path = Path(args.crop_out) if args.crop_out else Path(tempfile.gettempdir()) / "probe_wechat_title_crop.png"
    capture_title_strip(rect, save_path=crop_path)
    ocr_text = run_winrt_ocr(crop_path)
    matched = normalize_ocr(expect) in normalize_ocr(ocr_text)

    result: dict[str, Any] = {
        "ok": matched,
        "window": target_win.to_dict(),
        "foregroundHwnd": fg_after,
        "foregroundMatched": fg_after == target_win.hwnd,
        "activeRect": list(rect),
        "target": args.target,
        "expectTitle": expect,
        "pickInfo": pick_info,
        "ocrRaw": ocr_text,
        "ocrMatched": matched,
        "cropPath": str(crop_path),
        "dryRun": args.dry_run,
    }

    if not matched:
        result["error"] = "target_title_mismatch_aborted"
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 4

    if args.dry_run:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    sent_ts = int(time.time())
    # 4. Click chat input box explicitly (bottom-right area) so focus is guaranteed in editor!
    left, top, width, height = rect
    input_x = left + int(width * 0.62)
    input_y = top + int(height * 0.86)
    click_screen_point(input_x, input_y)
    time.sleep(0.2)

    msg_text = args.text or f"[探针测试] 4.2.1.11 免UIA+OCR校验闭环 {time.strftime('%H:%M:%S')}"
    set_clipboard_text(msg_text)
    time.sleep(0.15)
    send_hotkey(VK_CONTROL, VK_V)
    time.sleep(0.25)
    send_hotkey(VK_RETURN)
    result["sentText"] = msg_text

    # 5. Optional CF_HDROP image send
    if args.send_test_image:
        time.sleep(0.55)
        img_path = create_tiny_test_png(Path(tempfile.gettempdir()) / "probe_wechat_421_test.png")
        set_clipboard_files([str(img_path)])
        time.sleep(0.2)
        send_hotkey(VK_CONTROL, VK_V)
        time.sleep(0.45)
        send_hotkey(VK_RETURN)
        result["sentImage"] = str(img_path)

    # 6. Live WCDB_REALTIME readback check
    repo_root = Path(__file__).resolve().parent.parent
    result["readback"] = poll_local_readback(
        repo_root, args.account, args.target_username, msg_text, sent_ts, timeout_sec=6.0
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
