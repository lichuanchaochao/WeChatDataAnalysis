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
echo Starting local backend and UI...
goto pick_python

:run_installed
echo Found installed desktop build, opening...
start "" "%APP_EXE%"
exit /b 0

:run_unpacked
echo Found local packaged build, opening...
start "" "%ALT_EXE%"
exit /b 0

:pick_python
set "PYTHON_CMD="
if exist ".venv\Scripts\python.exe" set "PYTHON_CMD=.venv\Scripts\python.exe"
if not defined PYTHON_CMD (
    where uv >nul 2>nul
    if not errorlevel 1 set "PYTHON_CMD=uv run python"
)
if not defined PYTHON_CMD (
    where python >nul 2>nul
    if not errorlevel 1 set "PYTHON_CMD=python"
)
if not defined PYTHON_CMD (
    echo [ERROR] Python or uv not found. Install Python 3.11 first.
    pause
    exit /b 1
)

REM 3. Prefer the checkout src/ over the copy uv puts in .venv
if exist "src\wechat_decrypt_tool" set "PYTHONPATH=%~dp0src;%PYTHONPATH%"

REM 4. Hint about native core only; main.py discovers it itself
if not defined WCE_NATIVE_CORE_SOURCE_DIR if not exist "%LOCALAPPDATA%\WeChatDataAnalysis\source-native-core" (
    echo [HINT] native core not found. Run once:
    echo        cd desktop
    echo        npm ci
    echo        npm run dev
)

%PYTHON_CMD% main.py

if errorlevel 1 (
    echo.
    echo [EXITED] See the errors above. Press any key to close.
    pause >nul
)
