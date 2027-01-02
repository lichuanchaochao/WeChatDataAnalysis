from __future__ import annotations

import logging
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .automation_store import (
    get_friend_auto_config,
    get_governor_config,
    list_enabled_friend_auto_accounts,
)
from .wechat_sender import (
    IS_WINDOWS,
    _DESKTOP_SEND_LOCK,
    _grab_bbox,
    activate_window,
    click_screen_point,
    normalize_ocr,
    pick_target_window,
    run_winrt_ocr_lines,
    user32,
)

logger = logging.getLogger(__name__)

ACCEPT_BUTTON_TEXTS = {
    "接受",
    "通过验证",
    "前往验证",
}
NEGATIVE_BUTTON_CONTAINS = ("已接受", "已通过", "已添加", "已拒绝", "忽略", "删除", "撤回")
PAGE_HINTS = ("新的朋友", "请求添加你为朋友", "等待验证", "通过验证")
SECONDARY_DIALOG_HINTS = (
    "通过朋友验证",
    "发送朋友验证",
    "添加朋友验证",
)
SECONDARY_DIALOG_WAIT_SECONDS = 0.7
TOP_GUARD_RATIO = 0.25
BUTTON_RIGHT_RATIO = 0.65
_BTN_CLEAN_RE = re.compile(r"[^0-9a-z\u4e00-\u9fff]")

_LAST_AUTO_SCAN: dict[tuple[str, str], float] = {}
_AUTO_LOCK = threading.Lock()


def _restore_foreground(prev_hwnd: int, target_hwnd: int) -> None:
    try:
        if prev_hwnd and prev_hwnd != target_hwnd and user32.IsWindow(prev_hwnd):
            user32.SetForegroundWindow(prev_hwnd)
    except Exception:
        pass


def _capture_window_ocr(
    win: Any, *, restore_focus: bool = True
) -> tuple[list[dict[str, Any]], tuple[int, int, int, int]]:
    """Capture the bound WeChat window and OCR all lines.

    Returns OCR lines with coordinates relative to the window origin (unscaled),
    plus the window rect (left, top, width, height).
    """
    prev_fg = int(user32.GetForegroundWindow() or 0) if IS_WINDOWS else 0
    rect = activate_window(win.hwnd)
    left, top, width, height = rect
    time.sleep(0.22)
    scale = 1.0 if max(width, height) <= 2400 else 0.5
    tmp_path = Path(tempfile.gettempdir()) / f"wda_friendreq_{uuid.uuid4().hex[:8]}.png"
    try:
        _grab_bbox(left, top, left + width, top + height, tmp_path, scale=scale)
        raw_lines = run_winrt_ocr_lines(tmp_path)
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        if restore_focus:
            _restore_foreground(prev_fg, int(win.hwnd))
    lines: list[dict[str, Any]] = []
    for ln in raw_lines or []:
        if not isinstance(ln, dict):
            continue
        txt = str(ln.get("text") or "").strip()
        if not txt:
            continue
        try:
            x = int(round(float(ln.get("x") or 0) / scale))
            y = int(round(float(ln.get("y") or 0) / scale))
            w = int(round(float(ln.get("w") or 0) / scale))
            h = int(round(float(ln.get("h") or 0) / scale))
        except (TypeError, ValueError):
            x = y = w = h = 0
        lines.append({"text": txt, "x": x, "y": y, "w": w, "h": h})
    return lines, rect


def _build_candidates(
    lines: list[dict[str, Any]], rect: tuple[int, int, int, int]
) -> tuple[bool, list[dict[str, Any]]]:
    left, top, width, height = rect
    norm_lines: list[tuple[dict[str, Any], str]] = []
    for ln in lines:
        t = normalize_ocr(str(ln.get("text") or ""))
        if t:
            norm_lines.append((ln, t))

    # Hard page guard: the window's TOP area must show the 新的朋友 header.
    # Never infer the target page from button-like text alone; chat messages or
    # dialogs containing generic words must not trigger clicks.
    top_limit = max(120, int(height * TOP_GUARD_RATIO))
    has_header = any(
        "新的朋友" in t and 0 <= int(ln.get("y") or 0) <= top_limit
        for ln, t in norm_lines
    )
    if not has_header:
        return False, []

    right_limit = width * BUTTON_RIGHT_RATIO
    candidates: list[dict[str, Any]] = []
    for ln, t in norm_lines:
        if any(neg in t for neg in NEGATIVE_BUTTON_CONTAINS):
            continue
        cleaned = _BTN_CLEAN_RE.sub("", t)
        if cleaned not in ACCEPT_BUTTON_TEXTS:
            continue
        bx = int(ln.get("x") or 0)
        by = int(ln.get("y") or 0)
        bw = int(ln.get("w") or 0)
        bh = int(ln.get("h") or 0)
        # Only right-side action area buttons are valid accept buttons.
        if bx <= right_limit:
            continue
        context: list[str] = []
        for oln, ot in norm_lines:
            if oln is ln:
                continue
            if not ot or _BTN_CLEAN_RE.sub("", ot) in ACCEPT_BUTTON_TEXTS:
                continue
            oy = int(oln.get("y") or 0)
            ox = int(oln.get("x") or 0)
            if abs(oy - by) <= max(30, bh + 10) and ox < bx - 4:
                if ot not in context:
                    context.append(ot)
            elif 0 < (by - oy) <= max(90, bh * 4) and abs(ox - bx) <= max(260, bw * 2):
                if ot not in context and "新的朋友" not in ot:
                    context.append(ot)
        if any(
            abs(int(c["_by"]) - by) <= 20 and abs(int(c["_bx"]) - bx) <= 140
            for c in candidates
        ):
            continue
        point = [left + bx + max(8, bw // 2), top + by + max(8, bh // 2)]
        candidates.append(
            {
                "buttonText": str(ln.get("text") or "").strip(),
                "contextText": " | ".join(context)[:200],
                "point": point,
                "_bx": bx,
                "_by": by,
            }
        )
    for c in candidates:
        c.pop("_bx", None)
        c.pop("_by", None)
    return True, candidates


def _secondary_dialog_hits(texts: list[str]) -> list[str]:
    hits: list[str] = []
    clean = [normalize_ocr(str(t or "")) for t in texts]
    clean = [t for t in clean if t]
    for txt in clean:
        if any(hint in txt for hint in SECONDARY_DIALOG_HINTS):
            if txt not in hits:
                hits.append(txt)
    if not hits:
        joined = "".join(clean)
        if "确定" in joined and any(k in joined for k in ("朋友验证", "验证申请")):
            hits.append("friend_verify_confirm_dialog")
    return hits


def _resolve_friend_request_window(acc: str, cfg: dict[str, Any]) -> tuple[Any, str]:
    from .wechat_sender import resolve_account_wechat_pid

    bound_hwnd = int(cfg.get("bound_hwnd") or 0)
    configured_pid = int(cfg.get("bound_pid") or 0)
    bound_pid, strict_bound, abort_reason = resolve_account_wechat_pid(
        acc,
        configured_pid=configured_pid,
    )
    if abort_reason:
        return None, abort_reason
    win = (
        pick_target_window(bound_hwnd, bound_pid, strict_bound=True)
        if strict_bound
        else pick_target_window(bound_hwnd, bound_pid)
    )
    if not win:
        return None, "no_weixin_main_window_found"
    return win, ""


def _scan_friend_requests_impl(
    acc: str, *, root: Path | None, restore_focus: bool
) -> dict[str, Any]:
    cfg = get_governor_config(acc, root=root)
    win, win_err = _resolve_friend_request_window(acc, cfg)
    if not win:
        return {
            "ok": False,
            "reason": win_err or "no_weixin_main_window_found",
            "candidates": [],
            "candidateCount": 0,
        }
    try:
        lines, rect = _capture_window_ocr(win, restore_focus=restore_focus)
    except Exception as exc:
        return {
            "ok": False,
            "reason": f"ocr_error:{exc}",
            "window": win.to_dict(),
            "candidates": [],
            "candidateCount": 0,
        }
    dialog_hits = _secondary_dialog_hits(
        [str(ln.get("text") or "") for ln in (lines or []) if isinstance(ln, dict)]
    )
    if dialog_hits:
        # Never scan/click candidates while the native confirmation dialog is open.
        return {
            "ok": True,
            "account": acc,
            "window": win.to_dict(),
            "onFriendRequestsPage": False,
            "candidates": [],
            "candidateCount": 0,
            "ocrLineCount": len(lines),
            "dryRun": True,
            "secondaryDialogDetected": True,
            "secondaryDialogText": " | ".join(dialog_hits[:4])[:200],
            "hint": "检测到微信原生「通过朋友验证」二次确认弹窗，请先人工确认后再扫描/通过好友请求。",
        }
    on_page, candidates = _build_candidates(lines, rect)
    return {
        "ok": True,
        "account": acc,
        "window": win.to_dict(),
        "onFriendRequestsPage": bool(on_page),
        "candidates": candidates,
        "candidateCount": len(candidates),
        "ocrLineCount": len(lines),
        "dryRun": True,
        "hint": ""
        if on_page
        else "请先在微信打开「通讯录 → 新的朋友」页面，再扫描或通过好友请求。",
    }


def scan_friend_requests(
    account: str,
    *,
    root: Path | None = None,
    restore_focus: bool = True,
    _lock_held: bool = False,
) -> dict[str, Any]:
    """Read-only OCR scan of the bound WeChat window for pending friend request accept buttons.

    This never clicks. For reliable results, keep WeChat on 通讯录 → 新的朋友.
    Uses a non-blocking try-lock against _DESKTOP_SEND_LOCK so background scans
    never steal focus while a real message send is in progress.
    """
    acc = str(account or "").strip()
    if not IS_WINDOWS:
        return {"ok": False, "reason": "windows_required", "candidates": [], "candidateCount": 0}
    acquired = False
    if not _lock_held:
        acquired = _DESKTOP_SEND_LOCK.acquire(blocking=False)
        if not acquired:
            return {
                "ok": True,
                "skipped": True,
                "reason": "send_in_progress",
                "account": acc,
                "onFriendRequestsPage": False,
                "candidates": [],
                "candidateCount": 0,
                "dryRun": True,
                "hint": "当前正在发送消息，已跳过本轮好友请求扫描。",
            }
    try:
        return _scan_friend_requests_impl(acc, root=root, restore_focus=restore_focus)
    finally:
        if acquired:
            try:
                _DESKTOP_SEND_LOCK.release()
            except Exception:
                pass


def detect_secondary_verify_dialog(win: Any) -> dict[str, Any]:
    """Read-only OCR check for WeChat's native secondary friend-verify dialog.

    Zero-hook policy: detect and report only. Never automatically clicks the
    native confirmation dialog; the caller stops clicking and lets a human confirm.
    """
    try:
        lines, _rect = _capture_window_ocr(win, restore_focus=False)
    except Exception as exc:
        return {"found": False, "dialogText": "", "error": f"ocr_error:{exc}"}
    hits = _secondary_dialog_hits(
        [str(ln.get("text") or "") for ln in (lines or []) if isinstance(ln, dict)]
    )
    return {"found": bool(hits), "dialogText": " | ".join(hits[:4])[:200]}


def _refresh_contact_insights(account: str, root: Path | None) -> dict[str, Any]:
    try:
        from .automation_store import compute_contact_insights, get_journey_auto_config
        from .wechat_directory import load_live_contacts

        rows, source = load_live_contacts(account)
        if rows:
            observed_at = int(time.time())
            data = compute_contact_insights(
                account, rows, source=source, now_ts=observed_at, root=root
            )
            enrolled: list[str] = []
            if not data.get("isFirstBaseline"):
                jcfg = get_journey_auto_config(account, root=root)
                if jcfg.get("enabled") and jcfg.get("auto_enroll_new_friends"):
                    fresh_added = [
                        ch
                        for ch in (data.get("changes") or [])
                        if isinstance(ch, dict)
                        and ch.get("event") == "added"
                        and int(ch.get("observedAt") or 0) == observed_at
                    ]
                    if fresh_added:
                        from .journey_scheduler import enroll_friend_changes

                        enrolled = enroll_friend_changes(account, fresh_added, root=root)
            return {
                "refreshed": True,
                "isFirstBaseline": bool(data.get("isFirstBaseline")),
                "enrolled": enrolled,
            }
    except Exception:
        logger.exception("[friend_request] refresh contact insights failed for %s", account)
    return {"refreshed": False, "isFirstBaseline": False, "enrolled": []}


def accept_friend_requests(
    account: str,
    *,
    max_count: int = 3,
    confirm: bool = False,
    root: Path | None = None,
) -> dict[str, Any]:
    """Accept pending friend requests detected by OCR.

    Default is dry-run (confirm=False) returning detected candidates only.
    With confirm=True, clicks the OCR-verified 接受/通过验证 buttons one by one,
    re-scanning after each click and never clicking the same point twice.
    """
    acc = str(account or "").strip()
    limit = max(1, min(10, int(max_count or 3)))
    if not confirm:
        scan = scan_friend_requests(acc, root=root, restore_focus=True)
        return {**scan, "dryRun": True, "accepted": [], "acceptedCount": 0}

    if not IS_WINDOWS:
        return {"ok": False, "reason": "windows_required", "accepted": [], "acceptedCount": 0}
    cfg = get_governor_config(acc, root=root)
    win, win_err = _resolve_friend_request_window(acc, cfg)
    if not win:
        return {
            "ok": False,
            "reason": win_err or "no_weixin_main_window_found",
            "accepted": [],
            "acceptedCount": 0,
        }

    prev_fg = int(user32.GetForegroundWindow() or 0)
    accepted: list[dict[str, Any]] = []
    seen_points: set[tuple[int, int]] = set()
    last_scan: dict[str, Any] = {}
    secondary_dialog: dict[str, Any] = {}
    with _DESKTOP_SEND_LOCK:
        for _ in range(limit):
            scan = scan_friend_requests(
                acc, root=root, restore_focus=False, _lock_held=True
            )
            last_scan = scan
            if not scan.get("ok") or not scan.get("onFriendRequestsPage"):
                break
            pick = None
            for cand in scan.get("candidates") or []:
                p = tuple(int(v) for v in cand.get("point") or [])
                if len(p) == 2 and p not in seen_points:
                    pick = cand
                    break
            if not pick:
                break
            pt = tuple(int(v) for v in pick["point"])
            seen_points.add(pt)
            click_screen_point(pt[0], pt[1])
            entry = {
                "contextText": pick.get("contextText") or "",
                "buttonText": pick.get("buttonText") or "",
                "point": [pt[0], pt[1]],
            }
            time.sleep(SECONDARY_DIALOG_WAIT_SECONDS)
            dialog = detect_secondary_verify_dialog(win)
            if dialog.get("found"):
                # Native secondary confirmation appears: stop clicking and let a
                # human confirm it explicitly (never auto-click unverified dialogs).
                entry["secondaryDialogDetected"] = True
                entry["secondaryDialogText"] = str(dialog.get("dialogText") or "")
                accepted.append(entry)
                secondary_dialog = dialog
                break
            accepted.append(entry)
            time.sleep(max(0.0, 1.1 - SECONDARY_DIALOG_WAIT_SECONDS))
    _restore_foreground(prev_fg, int(win.hwnd))
    enrolled: list[str] = []
    if accepted:
        refresh_info = _refresh_contact_insights(acc, root)
        if isinstance(refresh_info, dict):
            enrolled = [str(x) for x in (refresh_info.get("enrolled") or []) if x]
    secondary_detected = bool(secondary_dialog.get("found"))
    if secondary_detected:
        hint = (
            "检测到微信原生「通过朋友验证」二次确认弹窗，已停止自动点击防止误触。"
            "请人工在当前微信窗口确认后再继续。"
        )
    else:
        hint = last_scan.get("hint") or ("" if accepted else "未发现可点击的「接受/通过验证」按钮")
    return {
        "ok": True,
        "dryRun": False,
        "onFriendRequestsPage": bool(last_scan.get("onFriendRequestsPage")),
        "accepted": accepted,
        "acceptedCount": len(accepted),
        "secondaryDialogDetected": secondary_detected,
        "secondaryDialogText": str(secondary_dialog.get("dialogText") or ""),
        "enrolled": enrolled,
        "hint": hint,
    }


def process_friend_auto_accounts(
    *, now_ts: float | None = None, root: Path | None = None
) -> list[dict[str, Any]]:
    """Background page-guard loop for auto-accepting friend requests (disabled by default).

    Only runs when the user enabled auto-accept for an account, the configured
    interval elapsed, and the computer has been idle for cfg.idle_seconds.
    """
    now = float(now_ts if now_ts is not None else time.time())
    results: list[dict[str, Any]] = []
    for acc in list_enabled_friend_auto_accounts(root=root):
        cfg = get_friend_auto_config(acc, root=root)
        if not cfg.get("enabled"):
            continue
        key = (str(root or ""), acc)
        with _AUTO_LOCK:
            last = _LAST_AUTO_SCAN.get(key, 0.0)
            if now - last < float(cfg.get("interval_seconds") or 30.0):
                continue
            _LAST_AUTO_SCAN[key] = now
        idle_req = float(cfg.get("idle_seconds") or 0.0)
        if idle_req > 0:
            try:
                from .wechat_sender import get_idle_seconds

                if get_idle_seconds() < idle_req:
                    results.append(
                        {"account": acc, "skipped": True, "reason": "user_active_idle_gate"}
                    )
                    continue
            except Exception:
                pass
        try:
            scan = scan_friend_requests(acc, root=root, restore_focus=True)
        except Exception as exc:
            results.append({"account": acc, "ok": False, "reason": f"scan_error:{exc}"})
            continue
        if scan.get("skipped"):
            results.append(
                {
                    "account": acc,
                    "skipped": True,
                    "reason": str(scan.get("reason") or "skipped"),
                }
            )
            continue
        if not scan.get("ok"):
            results.append({"account": acc, **{k: scan.get(k) for k in ("ok", "reason")}})
            continue
        if not scan.get("onFriendRequestsPage") or not scan.get("candidates"):
            results.append(
                {
                    "account": acc,
                    "ok": True,
                    "skipped": True,
                    "reason": "no_pending_on_page",
                    "candidateCount": scan.get("candidateCount") or 0,
                }
            )
            continue
        try:
            res = accept_friend_requests(
                acc, max_count=int(cfg.get("max_per_round") or 3), confirm=True, root=root
            )
            results.append({"account": acc, **res})
        except Exception as exc:
            results.append({"account": acc, "ok": False, "reason": f"accept_error:{exc}"})
    return results
