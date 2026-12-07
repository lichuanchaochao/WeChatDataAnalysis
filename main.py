#!/usr/bin/env python3
"""
微信解密工具主启动脚本

使用方法:
    uv run main.py

默认在10392端口启动API服务
"""

import multiprocessing
import os
import sys
from pathlib import Path

# Keep standalone/frozen launches safe when scanner code uses multiprocessing.
if __name__ == "__main__":
    multiprocessing.freeze_support()

# Prefer the checkout's `src/` over any copy bundled into `.venv` by
# `uv sync --no-editable`. Without this, editing `src/` has no effect until the
# package is reinstalled, which is a confusing trap during development.
_REPO_SRC = Path(__file__).resolve().parent / "src"
if _REPO_SRC.is_dir() and not getattr(sys, "frozen", False):
    _src_str = os.fspath(_REPO_SRC)
    if _src_str not in sys.path:
        sys.path.insert(0, _src_str)

import uvicorn

from wechat_decrypt_tool.desktop_parent_watchdog import (
    start_desktop_parent_watchdog_from_env,
)
from wechat_decrypt_tool.native_core_client import configure_native_core_entrypoint_optional
from wechat_decrypt_tool.network_access import get_lan_access_host
from wechat_decrypt_tool.runtime_settings import (
    read_effective_backend_host,
    read_effective_backend_port,
)


def main():
    """启动微信解密工具API服务"""
    start_desktop_parent_watchdog_from_env()
    configure_native_core_entrypoint_optional()
    host, host_source = read_effective_backend_host(default="127.0.0.1")
    port, port_source = read_effective_backend_port(default=10392)
    access_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    lan_access_host = get_lan_access_host(default="127.0.0.1") if host in {"0.0.0.0", "::"} else access_host

    print("=" * 60)
    print("微信解密工具 API 服务")
    print("=" * 60)
    print("正在启动服务...")
    try:
        import wechat_decrypt_tool as _pkg

        print(f"代码来源: {Path(_pkg.__file__).resolve()}")
    except Exception:
        pass
    if port_source == "env":
        print("端口来源: 环境变量 WECHAT_TOOL_PORT")
    elif port_source == "settings":
        print("端口来源: 配置文件 output/runtime_settings.json（由网页/桌面设置写入）")
    else:
        print("端口来源: 默认值")
    if host_source == "env":
        print("监听地址来源: 环境变量 WECHAT_TOOL_HOST")
    elif host_source == "settings":
        print("监听地址来源: 配置文件 output/runtime_settings.json（由网页/桌面设置写入）")
    else:
        print("监听地址来源: 默认值")
    print(f"监听地址: {host}")
    print(f"API文档: http://{access_host}:{port}/docs")
    print(f"健康检查: http://{access_host}:{port}/api/health")
    if lan_access_host != access_host:
        print(f"局域网 MCP: http://{lan_access_host}:{port}/mcp")
    print("按 Ctrl+C 停止服务")
    print("=" * 60)
    
    repo_root = Path(__file__).resolve().parent
    enable_reload = os.environ.get("WECHAT_TOOL_RELOAD", "0") == "1"

    if os.environ.get("WECHAT_TOOL_NO_BROWSER", "0") != "1":
        import threading
        import time
        import urllib.request
        import webbrowser

        def _open_browser():
            health_url = f"http://{access_host}:{port}/api/health"
            ui_url = f"http://{access_host}:{port}/"
            for _ in range(60):
                time.sleep(0.25)
                try:
                    with urllib.request.urlopen(health_url, timeout=1) as resp:
                        if resp.status == 200:
                            webbrowser.open(ui_url)
                            break
                except Exception:
                    pass

        threading.Thread(target=_open_browser, name="browser-launcher", daemon=True).start()

    # 启动API服务
    uvicorn.run(
        "wechat_decrypt_tool.api:app",
        host=host,
        port=port,
        reload=enable_reload,
        reload_dirs=[str(repo_root / "src")] if enable_reload else None,
        reload_excludes=[
            "output/*",
            "output/**",
            "frontend/*",
            "frontend/**",
            ".venv/*",
            ".venv/**",
        ] if enable_reload else None,
        log_level="info"
    )

if __name__ == "__main__":
    main()
