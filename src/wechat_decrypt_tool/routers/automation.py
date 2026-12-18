from __future__ import annotations

import asyncio
import sqlite3
import time
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ..automation_governor import compute_args_digest, get_recent_conversation_last_ts
from ..automation_store import (
    _sanitize_config,
    compute_contact_insights,
    get_account_state,
    get_contact_insights,
    get_governor_config,
    list_outbox,
    recover_interrupted_state,
    reset_account_circuit,
    save_governor_config,
)
from ..chat_helpers import _resolve_account_dir
from .ai import local_only

router = APIRouter(prefix="/api/automation", dependencies=[Depends(local_only)])
contacts_router = APIRouter(prefix="/api/contacts", dependencies=[Depends(local_only)])

_RECOVERED_ACCOUNTS: set[str] = set()


def _safe_account_dir(account: Optional[str]) -> Path | None:
    try:
        return _resolve_account_dir(account)
    except Exception:
        return None


def _ensure_recovered(account: str) -> None:
    acc = str(account or "").strip() or "__default__"
    if acc in _RECOVERED_ACCOUNTS:
        return
    try:
        recover_interrupted_state(account or None)
    except Exception:
        pass
    _RECOVERED_ACCOUNTS.add(acc)


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class GovernorConfigRequest(BaseModel):
    account: Optional[str] = None
    adapter_mode: Optional[str] = None
    bound_pid: Optional[int] = None
    bound_hwnd: Optional[int] = None
    title_region: Optional[dict[str, float]] = None
    idle_yield_enabled: Optional[bool] = None
    idle_seconds: Optional[float] = None
    interval_min_seconds: Optional[float] = None
    interval_max_seconds: Optional[float] = None
    rest_every_n: Optional[int] = None
    rest_min_seconds: Optional[float] = None
    rest_max_seconds: Optional[float] = None
    per_chat_hourly: Optional[int] = None
    per_chat_daily: Optional[int] = None
    per_account_daily: Optional[int] = None
    quiet_hours_enabled: Optional[bool] = None
    quiet_start: Optional[str] = None
    quiet_end: Optional[str] = None
    failure_pause_threshold: Optional[int] = None
    active_conversation_skip_enabled: Optional[bool] = None
    active_conversation_skip_minutes: Optional[int] = None
    ai_micro_variant_enabled: Optional[bool] = None
    readback_timeout_seconds: Optional[float] = None
    wecom_api_base_url: Optional[str] = None
    wecom_api_token: Optional[str] = None
    wecom_corp_id: Optional[str] = None


class AutomationSendRequest(BaseModel):
    account: Optional[str] = None
    target_username: str = ""
    search_key: str = ""
    expect_title: str = ""
    text: str = ""
    files: list[str] = []
    operation_id: str = ""
    adapter: str = ""
    manual: bool = True
    bypass_quiet: bool = False
    wait_idle: Optional[bool] = None


class CircuitResetRequest(BaseModel):
    account: Optional[str] = None


class OcrCalibrateRequest(BaseModel):
    account: Optional[str] = None
    pid: int = 0
    hwnd: int = 0


class ContactInsightsRefreshRequest(BaseModel):
    account: Optional[str] = None
    contacts: Optional[list[dict[str, Any]]] = None


# ---------------------------------------------------------------------------
# Governor settings / windows / OCR calibration
# ---------------------------------------------------------------------------


@router.get("/settings", summary="获取账号级防风控总控配置、熔断状态与已检测微信窗口")
def api_get_automation_settings(account: Optional[str] = None):
    _ensure_recovered(account or "")
    acc = str(account or "").strip()
    cfg = get_governor_config(acc)
    state = get_account_state(acc)
    windows: list[dict[str, Any]] = []
    try:
        from ..wechat_sender import list_weixin_main_windows

        windows = [w.to_dict() for w in list_weixin_main_windows()]
    except Exception:
        windows = []
    return {
        "status": "success",
        "account": acc,
        "config": cfg,
        "state": state,
        "windows": windows,
    }


@router.put("/settings", summary="保存账号级防风控总控配置")
def api_save_automation_settings(req: GovernorConfigRequest):
    acc = str(req.account or "").strip()
    patch = req.model_dump(exclude_none=True)
    patch.pop("account", None)
    saved = save_governor_config(acc, patch)
    return {
        "status": "success",
        "account": acc,
        "config": saved,
        "state": get_account_state(acc),
    }


@router.post("/circuit/reset", summary="人工检查后重置账号连续失败熔断")
def api_reset_circuit(req: CircuitResetRequest):
    acc = str(req.account or "").strip()
    state = reset_account_circuit(acc)
    return {"status": "success", "account": acc, "state": state}


@router.get("/windows", summary="枚举当前 Weixin.exe 主窗口（支持多开绑定）")
def api_list_weixin_windows():
    from ..wechat_sender import list_weixin_main_windows

    wins = [w.to_dict() for w in list_weixin_main_windows()]
    return {"status": "success", "windows": wins, "count": len(wins)}


@router.post("/ocr-calibrate", summary="截取绑定微信窗口顶部标题栏并返回 WinRT OCR 识别结果，用于校准区域")
def api_ocr_calibrate(req: OcrCalibrateRequest):
    from ..wechat_sender import (
        activate_window,
        capture_title_strip,
        pick_target_window,
        run_winrt_ocr_lines,
    )

    acc = str(req.account or "").strip()
    cfg = get_governor_config(acc)
    win = pick_target_window(int(req.hwnd or cfg.get("bound_hwnd") or 0), int(req.pid or cfg.get("bound_pid") or 0))
    if not win:
        return {"status": "error", "ok": False, "message": "未找到正在运行的电脑端微信主窗口"}
    try:
        rect = activate_window(win.hwnd)
        crop = capture_title_strip(rect, cfg.get("title_region"))
        lines = run_winrt_ocr_lines(crop)
        text = "\n".join(str(x.get("text") or "") for x in lines).strip()
        try:
            crop.unlink(missing_ok=True)
        except Exception:
            pass
        return {
            "status": "success",
            "ok": True,
            "window": win.to_dict(),
            "titleRegion": cfg.get("title_region"),
            "ocrRaw": text,
            "lines": lines,
        }
    except Exception as exc:
        raise HTTPException(500, f"OCR 校准失败：{exc}") from exc


# ---------------------------------------------------------------------------
# Unified send gateway & outbox
# ---------------------------------------------------------------------------


@router.post("/send", summary="统一动作网关：按当前执行器发送文字/文件（幂等账本 + 防风控护栏）")
async def api_automation_send(req: AutomationSendRequest):
    from ..wechat_sender import send_via_gateway

    acc = str(req.account or "").strip()
    _ensure_recovered(acc)
    account_dir = _safe_account_dir(req.account)
    result = await asyncio.to_thread(
        send_via_gateway,
        account=acc,
        account_dir=account_dir,
        target_username=req.target_username,
        search_key=req.search_key,
        expect_title=req.expect_title,
        text=req.text,
        files=req.files,
        operation_id=req.operation_id,
        adapter_override=req.adapter,
        manual=req.manual,
        bypass_quiet=req.bypass_quiet,
        wait_idle=req.wait_idle,
    )
    if result.get("status") == "conflict":
        raise HTTPException(409, result.get("message") or "operation_conflict")
    return {"status": "success", **result}


@router.get("/outbox", summary="查询统一动作账本（Outbox）与回执状态")
def api_get_outbox(
    account: Optional[str] = None,
    limit: int = Query(80, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    data = list_outbox(account=account, limit=limit, offset=offset)
    return {"status": "success", "account": account or "", **data}


# ---------------------------------------------------------------------------
# Contact insights (snapshot diff)
# ---------------------------------------------------------------------------


def _load_live_contacts(account_dir: Path | None) -> tuple[list[dict[str, Any]], str]:
    if account_dir and Path(account_dir).exists():
        try:
            from .. import wcdb_realtime as wr

            conn = wr.WCDB_REALTIME.ensure_connected(Path(account_dir))
            rows = wr.get_contacts_compact(conn.handle)
            if isinstance(rows, list) and rows:
                return rows, "live_wcdb"
        except Exception:
            pass
        db_path = Path(account_dir) / "contact.db"
        if db_path.exists():
            try:
                conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=3.0)
                conn.row_factory = sqlite3.Row
                cur = conn.cursor()
                cols = {r[1] for r in cur.execute("PRAGMA table_info(contact)").fetchall()}
                if cols:
                    sel_parts = []
                    for cand in ("username", "remark", "nick_name", "alias", "local_type"):
                        sel_parts.append(f"{cand} AS {cand}" if cand in cols else f"'' AS {cand}")
                    rows = [
                        dict(r)
                        for r in cur.execute(f"SELECT {', '.join(sel_parts)} FROM contact").fetchall()
                    ]
                    conn.close()
                    return rows, "local_contact_db"
                conn.close()
            except Exception:
                pass
    return [], "local_empty"


@contacts_router.get("/insights", summary="读取联系人变化记录（新增 / 移除 / 改备注）")
def api_get_contact_insights(
    account: Optional[str] = None,
    limit: int = Query(80, ge=1, le=300),
    offset: int = Query(0, ge=0),
):
    acc = str(account or "").strip()
    data = get_contact_insights(acc, limit=limit, offset=offset)
    return {"status": "success", **data}


@contacts_router.post("/insights/refresh", summary="刷新联系人快照并与上次基线做差分")
def api_refresh_contact_insights(req: ContactInsightsRefreshRequest):
    acc = str(req.account or "").strip()
    if isinstance(req.contacts, list) and req.contacts:
        rows = req.contacts
        source = "provided"
    else:
        account_dir = _safe_account_dir(req.account)
        rows, source = _load_live_contacts(account_dir)
    if not rows:
        return {
            "status": "success",
            "account": acc,
            "ok": False,
            "message": "未读取到联系人列表（请先解密或确认微信已登录），已保留上次基线未覆盖",
            **get_contact_insights(acc),
        }
    data = compute_contact_insights(acc, rows, source=source)
    return {"status": "success", "ok": True, **data}
