@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================================
echo   WeChatDataAnalysis - Windows Launcher
echo   100%% local offline, auto-open UI
echo ============================================================
echo.

REM 1. Prefer installed desktop build
set "APP_EXE=%LOCALAPPDATA%\Programs\WeChatDataAnalysis-HD\WeChatDataAnalysis-HD.exe"
set "ALT_EXE=desktop\dist\win-unpacked\WeChatDataAnalysis-HD.exe"

if exist "%APP_EXE%" goto run_installed
if exist "%ALT_EXE%" goto run_unpacked

REM 2. Source checkout
goto run_source

:run_installed
echo Found installed desktop build, opening...
start "" "%APP_EXE%"
exit /b 0

:run_unpacked
echo Found local packaged build, opening...
start "" "%ALT_EXE%"
exit /b 0

:run_source
echo Starting local backend and UI...

REM The backend is launched DETACHED (via WMI) so that closing this window
REM does not kill the service. This was the cause of "Failed to fetch"
REM everywhere: the window closed, Windows took the child python with it.
powershell -NoProfile -ExecutionPolicy Bypass -File "tools\dev\start-backend.ps1" -Detached -OpenBrowser

if errorlevel 1 (
    echo.
    echo [EXITED] Backend failed to start. See output\logs\ for details.
    pause >nul
    exit /b 1
)

echo.
echo Backend is running in the background. This window can be closed.
echo   stop:   tools\dev\start-backend.ps1 -Stop
echo   status: tools\dev\start-backend.ps1 -Status
echo.
timeout /t 6 >nul
