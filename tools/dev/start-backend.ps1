# 启动后端（独立运行，关闭窗口不会杀掉服务）
# 用法:
#   .\tools\dev\start-backend.ps1              前台运行，Ctrl+C 停止
#   .\tools\dev\start-backend.ps1 -Detached    后台运行，关窗口不影响
#   .\tools\dev\start-backend.ps1 -Stop        停止后台服务
#   .\tools\dev\start-backend.ps1 -Status      查看状态

param(
    [switch]$Detached,
    [switch]$Stop,
    [switch]$Status,
    [int]$Port = 10392,
    [switch]$OpenBrowser
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $repoRoot

$pidFile = Join-Path $repoRoot 'output\backend.pid'
$outLog = Join-Path $repoRoot 'output\logs\backend.out.log'
$errLog = Join-Path $repoRoot 'output\logs\backend.err.log'

function Get-BackendProcess {
    if (-not (Test-Path $pidFile)) { return $null }
    $raw = (Get-Content $pidFile -Raw -ErrorAction SilentlyContinue)
    if (-not $raw) { return $null }
    $procId = 0
    if (-not [int]::TryParse($raw.Trim(), [ref]$procId)) { return $null }
    $p = Get-Process -Id $procId -ErrorAction SilentlyContinue
    if ($p) { return $p }
    return $null
}

function Test-Port([int]$p) {
    try {
        $c = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction Stop
        return [bool]$c
    } catch { return $false }
}

if ($Stop) {
    $p = Get-BackendProcess
    if ($p) {
        Write-Host "[stop] killing backend pid=$($p.Id)" -ForegroundColor Yellow
        Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 800
    }
    # 兜底：杀掉本仓库的 main.py
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like "*$repoRoot*main.py*" } |
        ForEach-Object {
            Write-Host "[stop] killing stray python pid=$($_.ProcessId)" -ForegroundColor Yellow
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        }
    Remove-Item $pidFile -ErrorAction SilentlyContinue
    Write-Host "[stop] done" -ForegroundColor Green
    return
}

if ($Status) {
    $p = Get-BackendProcess
    $listening = Test-Port $Port
    Write-Host ("[status] process : {0}" -f $(if ($p) { "running pid=$($p.Id)" } else { 'not running' }))
    Write-Host ("[status] port {0} : {1}" -f $Port, $(if ($listening) { 'LISTENING' } else { 'free' }))
    if ($listening) {
        try {
            $h = Invoke-RestMethod "http://127.0.0.1:$Port/api/health" -TimeoutSec 5
            Write-Host ("[status] health  : {0}" -f ($h | ConvertTo-Json -Compress))
        } catch {
            Write-Host "[status] health  : request failed" -ForegroundColor Yellow
        }
    }
    return
}

# 已在运行就不重复启动
if (Test-Port $Port) {
    Write-Host "[dev] port $Port already listening - backend looks up. Use -Stop first to restart." -ForegroundColor Yellow
    return
}

# ---- 环境准备：与 run-backend.ps1 同源 ----
$existingPP = $env:PYTHONPATH
if ($null -eq $existingPP) { $existingPP = '' }
$env:PYTHONPATH = (Join-Path $repoRoot 'src') + ';' + $existingPP

# native core 自动探测（目录名带版本哈希，按 mtime 取最新）
if (-not $env:WCE_NATIVE_CORE_SOURCE_DIR) {
    $cacheRoot = Join-Path $env:LOCALAPPDATA 'WeChatDataAnalysis\source-native-core'
    if (Test-Path $cacheRoot) {
        $found = Get-ChildItem $cacheRoot -Directory -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending |
            ForEach-Object {
                $cand = Join-Path $_.FullName 'native-core'
                if (Test-Path (Join-Path $cand 'wechatdb_client.dll')) { $cand }
            } | Select-Object -First 1
        if ($found) {
            $env:WCE_NATIVE_CORE_SOURCE_DIR = $found
            Write-Host "[dev] native core: $found"
        }
    }
}
if (-not $env:WCE_NATIVE_CORE_SOURCE_DIR) {
    Write-Host "[dev] WARNING: native core not found. Run once: cd desktop; npm ci; npm run dev" -ForegroundColor Yellow
}

# 前端产物
$uiDir = Join-Path $repoRoot 'frontend\.output\public'
if (Test-Path (Join-Path $uiDir 'index.html')) {
    Write-Host "[dev] UI: $uiDir"
} else {
    Write-Host "[dev] WARNING: frontend/.output/public missing. Run: cd frontend; npm run generate" -ForegroundColor Yellow
}

$pythonExe = Join-Path $repoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path $pythonExe)) {
    Write-Host "[dev] ERROR: .venv not found. Run: uv sync --no-editable --python 3.11" -ForegroundColor Red
    exit 1
}
if ($Port -ne 10392) { $env:WECHAT_TOOL_PORT = "$Port" }

New-Item -ItemType Directory -Force -Path (Split-Path $outLog) | Out-Null

if ($Detached) {
    # 关键：必须创建"没有父进程"的独立进程，否则父 PowerShell 一退出
    # （关窗口 / 命令行结束），Windows 会连带终止子进程树 —— 这正是用户
    # 那 71 秒后服务消失、所有接口 Failed to fetch 的原因。
    #
    # Start-Process 仍会建立父子关系，实测杀父后子进程一起死。改用 WMI
    # Win32_Process.Create：WMI 服务（WmiPrvSE.exe）代为创建，父进程是 WMI
    # 宿主而非当前 shell，因此不受当前控制台生命周期影响。
    #
    # 同时不用 -RedirectStandardOutput/Error：那会架管道，父进程一退管道
    # 即断，uvicorn 写日志报错后进程会死。main.py 自己会写
    # output/logs/<date>/*_wechat_tool.log，足够排查。

    $cmdLine = '"{0}" main.py' -f $pythonExe
    Write-Host "[dev] launching via WMI: $cmdLine"

    $created = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine      = $cmdLine
        CurrentDirectory = $repoRoot
    }
    if ($created.ReturnValue -ne 0) {
        Write-Host "[dev] WMI Create failed, ReturnValue=$($created.ReturnValue)" -ForegroundColor Red
        exit 1
    }
    $backendPid = [int]$created.ProcessId
    $backendPid | Set-Content $pidFile -Encoding ascii
    Write-Host "[dev] backend started detached pid=$backendPid (parent = WMI host)" -ForegroundColor Green

    # 等健康检查。冷启动要加载 AI 组件 + native-core 校验，实测 6-30 秒，
    # 给足 60 秒；期间进程若已退出则立即失败并提示看日志。
    $ok = $false
    for ($i = 0; $i -lt 120; $i++) {
        Start-Sleep -Milliseconds 500
        $alive = Get-Process -Id $backendPid -ErrorAction SilentlyContinue
        if (-not $alive) {
            Write-Host "[dev] backend exited early (pid $backendPid gone)" -ForegroundColor Red
            break
        }
        try {
            $null = Invoke-RestMethod "http://127.0.0.1:$Port/api/health" -TimeoutSec 2
            $ok = $true; break
        } catch {}
    }
    if ($ok) {
        Write-Host "[dev] health OK -> http://127.0.0.1:$Port" -ForegroundColor Green
        Write-Host "[dev] 关闭本窗口不影响服务；停止用: .\tools\dev\start-backend.ps1 -Stop"
        if ($OpenBrowser) { Start-Process "http://127.0.0.1:$Port" }
    } else {
        Write-Host "[dev] backend did not become healthy. Recent app log:" -ForegroundColor Red
        $todayLog = Get-ChildItem (Join-Path $repoRoot 'output\logs') -Recurse -Filter '*_wechat_tool.log' -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($todayLog) { Get-Content $todayLog.FullName -Tail 20 -Encoding UTF8 }
        exit 1
    }
} else {
    Write-Host "[dev] starting backend in foreground (Ctrl+C to stop)..."
    & $pythonExe 'main.py'
}
