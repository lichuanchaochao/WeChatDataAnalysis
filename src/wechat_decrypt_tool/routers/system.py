from __future__ import annotations

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import cdn_image_service
from ..img_helper import IMG_HELPER
from ..platform_support import is_windows, runtime_capabilities
from .wechat_detection import check_wechat_status

router = APIRouter()

# `img_helper` injects a DLL into the running WeChat process (`LoadLibrary` +
# `InitImgHelper(pid)`). `开发维护手册.md:203-205` forbids exactly that, the
# feature has no remaining UI entry point, and it is the most detectable thing
# this project can do to WeChat. Kept behind an explicit, opt-in unlock so a
# stray API call cannot enable it; nothing enables it by default.
_IMG_HELPER_UNLOCK_ENV = "WECHAT_TOOL_ALLOW_IMG_HELPER_HOOK"
_IMG_HELPER_LOCKED_REASON = (
    "大图下载 Hook 会向微信进程注入 DLL，属于本项目明确禁止的注入/Hook 行为，默认锁定。"
    f"确需调试请设置环境变量 {_IMG_HELPER_UNLOCK_ENV}=1 后重启后端。"
)


def _img_helper_unlocked() -> bool:
    return str(os.environ.get(_IMG_HELPER_UNLOCK_ENV, "") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


@router.get("/api/system/platform", summary="获取当前平台与功能能力")
async def get_platform_capabilities():
    return runtime_capabilities()


def _open_folder_dialog(title: str, initial_dir: str) -> str:
    import sys
    import os
    import subprocess

    if sys.platform == "darwin":
        try:
            default_part = ""
            if initial_dir and os.path.isdir(initial_dir):
                default_part = f' default location POSIX file "{initial_dir}"'
            script = f'POSIX path of (choose folder with prompt "{title}"{default_part})'
            res = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if res.returncode == 0:
                p = res.stdout.strip()
                if p and os.path.isdir(p):
                    return p
            return ""
        except Exception:
            return ""

    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes('-topmost', True)

        folder_path = filedialog.askdirectory(
            parent=root,
            title=title,
            initialdir=initial_dir
        )

        root.destroy()
        return folder_path or ""
    except Exception:
        return ""


@router.get("/api/system/pick_directory", summary="唤起本地原生目录选择器")
async def pick_directory(title: str = "请选择目录", initial_dir: str = ""):
    loop = asyncio.get_running_loop()
    with ThreadPoolExecutor() as pool:
        # 在子线程中执行 GUI 操作
        folder_path = await loop.run_in_executor(pool, _open_folder_dialog, title, initial_dir)

    return {"path": folder_path}


@router.get("/api/system/img_helper/status", summary="获取大图下载辅助插件状态")
async def get_img_helper_status():
    return {
        "supported": is_windows() and _img_helper_unlocked(),
        "enabled": (IMG_HELPER.is_enabled if is_windows() else False) and _img_helper_unlocked(),
        "unlocked": _img_helper_unlocked(),
        "disabledReason": None if _img_helper_unlocked() else _IMG_HELPER_LOCKED_REASON,
    }


class ImgHelperToggleRequest(BaseModel):
    enabled: bool


@router.post("/api/system/img_helper/toggle", summary="开启/关闭大图下载辅助插件")
async def toggle_img_helper(req: ImgHelperToggleRequest):
    if not req.enabled:
        IMG_HELPER.disable()
        return {"status": "success", "supported": is_windows(), "enabled": False}

    # Enabling injects a DLL into the running WeChat process. That is exactly
    # what `开发维护手册.md:203-205` forbids (不注入进程 / 不 Hook 内存), the
    # feature is no longer referenced by the UI, and it is the most likely
    # thing to be flagged by WeChat's own risk control. Keep the endpoint so
    # existing installations do not get a 404, but require an explicit opt-in
    # env var instead of a single API call.
    if not _img_helper_unlocked():
        raise HTTPException(status_code=403, detail=_IMG_HELPER_LOCKED_REASON)

    if not is_windows():
        raise HTTPException(status_code=400, detail="自动下载大图 Hook 仅支持 Windows。")

    # Attempt to enable
    status_res = await check_wechat_status()
    wx_status = status_res.get("wx_status", {})
    if not wx_status.get("is_running") or not wx_status.get("pid"):
        raise HTTPException(status_code=400, detail="未检测到微信正在运行，请先打开微信再尝试！")

    pid = wx_status["pid"]
    ok, err = IMG_HELPER.enable(pid)
    if not ok:
        raise HTTPException(status_code=500, detail=f"开启失败: {err}")

    return {"status": "success", "supported": True, "enabled": True}


@router.get("/api/system/cdn_image/status", summary="获取自动获取原图(CDN)开关状态")
async def get_cdn_image_status(account: str | None = None):
    account = str(account or "").strip()
    return {
        "enabled": cdn_image_service.is_cdn_download_enabled(),
        "tokenDuration": cdn_image_service.get_token_duration(),
        "plan": cdn_image_service.get_plan_snapshot(account) if account else None,
    }


class CdnImageToggleRequest(BaseModel):
    enabled: bool
    tokenDuration: str | None = None


@router.post("/api/system/cdn_image/toggle", summary="开启/关闭自动获取原图(CDN)")
async def toggle_cdn_image(req: CdnImageToggleRequest):
    # 先校验 tokenDuration 再落盘 enabled，避免 400 时设置只写了一半。
    token_duration: str | None = None
    if req.tokenDuration is not None:
        token_duration = str(req.tokenDuration or "").strip().lower()
        if token_duration not in cdn_image_service.TOKEN_DURATIONS:
            raise HTTPException(
                status_code=400,
                detail=f"tokenDuration 必须是 {', '.join(cdn_image_service.TOKEN_DURATIONS)} 之一",
            )
    cdn_image_service.set_cdn_download_enabled(bool(req.enabled))
    if token_duration is not None:
        cdn_image_service.set_token_duration(token_duration)
    return {
        "status": "success",
        "enabled": cdn_image_service.is_cdn_download_enabled(),
        "tokenDuration": cdn_image_service.get_token_duration(),
    }
