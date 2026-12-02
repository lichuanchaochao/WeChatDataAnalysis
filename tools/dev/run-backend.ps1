# 后端开发启动器（Windows）
#
# 目的：改 `src/wechat_decrypt_tool/` 后**不需要** uv sync 就能生效。
#
# 背景：本仓库路径含中文（开发项目/高仿微信），Python 3.11 的 site.py 用系统
# GBK 代码页读取 UTF-8 的 editable `.pth`，会 `UnicodeDecodeError` 让解释器
# 起不来。所以 README 推荐 `uv sync --no-editable`，代价是包被**拷贝**进
# `.venv\Lib\site-packages`，改源码不生效（要 `--reinstall-package`）。
#
# 本脚本把 `src` 放到 PYTHONPATH 最前面（PYTHONPATH 优先于 site-packages），
# 因此运行时直接加载仓库源码，同时**不触发** .pth 解析，中文路径也不会崩。
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File tools\dev\run-backend.ps1
#   powershell -ExecutionPolicy Bypass -File tools\dev\run-backend.ps1 -Reload
#   powershell -ExecutionPolicy Bypass -File tools\dev\run-backend.ps1 -Port 10393 -OpenBrowser

[CmdletBinding()]
param(
    [int]$Port = 0,
    [switch]$Reload,
    [switch]$OpenBrowser,
    [string]$NativeCoreDir = ""
)

$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $repoRoot

if (-not (Test-Path (Join-Path $repoRoot ".venv\Scripts\python.exe"))) {
    Write-Host "[dev] 未找到 .venv，先执行：" -ForegroundColor Yellow
    Write-Host "      uv sync --no-editable --python 3.11" -ForegroundColor Yellow
    exit 1
}

# 1) 让 import 走仓库源码，而不是 .venv 里的拷贝。
$env:PYTHONPATH = (Join-Path $repoRoot "src")

# 2) native core（wechatdb_client.dll / broker / manifest）。
#    仓库里没有这三个文件，它们由 desktop 的 ensureSourceNativeCore() 首次下载
#    安装包后解出。这里自动定位缓存目录，找不到就给出明确指引。
if (-not $NativeCoreDir) {
    $cacheRoot = Join-Path $env:LOCALAPPDATA "WeChatDataAnalysis\source-native-core"
    if (Test-Path $cacheRoot) {
        $candidate = Get-ChildItem $cacheRoot -Directory -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending |
            ForEach-Object { Join-Path $_.FullName "native-core" } |
            Where-Object { Test-Path (Join-Path $_ "wechatdb_client.dll") } |
            Select-Object -First 1
        if ($candidate) { $NativeCoreDir = $candidate }
    }
}
if ($NativeCoreDir -and (Test-Path (Join-Path $NativeCoreDir "wechatdb_client.dll"))) {
    $env:WCE_NATIVE_CORE_SOURCE_DIR = $NativeCoreDir
    Write-Host "[dev] native core: $NativeCoreDir" -ForegroundColor DarkGray
} else {
    Write-Host "[dev] 未找到 wechatdb native core。" -ForegroundColor Yellow
    Write-Host "      首次准备（一次性，需联网，约 382 MB）：" -ForegroundColor Yellow
    Write-Host "        cd desktop; npm ci; cd .." -ForegroundColor Yellow
    Write-Host "        cd desktop; npm run dev; cd ..    # 启动一次后 Ctrl+C" -ForegroundColor Yellow
    Write-Host "      或显式指定：-NativeCoreDir <含 wechatdb_client.dll 的目录>" -ForegroundColor Yellow
    exit 1
}

# 3) 常规开发开关。
$env:PYTHONUNBUFFERED = "1"
$env:PYTHONIOENCODING = "utf-8"
if ($Port -gt 0) { $env:WECHAT_TOOL_PORT = "$Port" }
if ($Reload) { $env:WECHAT_TOOL_RELOAD = "1" }
if (-not $OpenBrowser) { $env:WECHAT_TOOL_NO_BROWSER = "1" } else { Remove-Item Env:WECHAT_TOOL_NO_BROWSER -ErrorAction SilentlyContinue }

# 4) 前端静态产物：自动探测，找不到只提示，不阻塞。
if (-not $env:WECHAT_TOOL_UI_DIR) {
    $uiDir = Join-Path $repoRoot "frontend\.output\public"
    if (Test-Path (Join-Path $uiDir "index.html")) {
        $env:WECHAT_TOOL_UI_DIR = $uiDir
        Write-Host "[dev] UI: $uiDir" -ForegroundColor DarkGray
    } else {
        Write-Host "[dev] 未找到 frontend\.output\public，后端 / 将返回 404。" -ForegroundColor Yellow
        Write-Host "      生成：cd frontend; npm run generate" -ForegroundColor Yellow
    }
}

Write-Host "[dev] source: $env:PYTHONPATH" -ForegroundColor DarkGray
Write-Host "[dev] 启动后端 ..." -ForegroundColor Green

& (Join-Path $repoRoot ".venv\Scripts\python.exe") (Join-Path $repoRoot "main.py")
exit $LASTEXITCODE
