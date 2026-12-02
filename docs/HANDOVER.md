# 项目交接说明 (HANDOVER)

- **当前进度**：双端解密、防撤回、文件与收藏全量加载(含进度条)、按来源筛选与一键隐藏、收藏搜索命中群聊/联系人、macOS 导出选目录改原生弹窗均已完成；前端静态产物已归档进仓库，开箱即用免编译。环境已跑通：**Python 3.11.18 + `uv sync --no-editable --python 3.11`**（`.venv` 316 MB / 108 包），后端 health 与 UI 均 200。
- **启动方式**（Windows PowerShell，主路径——脚本自动探测 native core 目录与前端产物）：
  ```powershell
  cd E:\开发项目\高仿微信
  uv sync --no-editable --python 3.11
  powershell -ExecutionPolicy Bypass -File tools\dev\run-backend.ps1
  ```
  `run-backend.ps1` 做三件事：把 `src` 放进 `PYTHONPATH`（改源码免重新 sync）、在 `%LOCALAPPDATA%\WeChatDataAnalysis\source-native-core\` 下按最后写入时间找含 `wechatdb_client.dll` 的版本目录并设好 `WCE_NATIVE_CORE_SOURCE_DIR`、按需设 `WECHAT_TOOL_UI_DIR`。可加 `-Reload` / `-Port 10393` / `-OpenBrowser`。跑起来后 `http://127.0.0.1:10392`，接口文档 `/docs`。
- **手工启动 / 首次准备**：无脚本时设 `$env:WCE_NATIVE_CORE_SOURCE_DIR="<含 wechatdb_client.dll 的 native-core 目录>"` 再 `uv run --no-sync main.py`；**只有它必设**（缺 DLL 直接抛 `NativeCoreComponentMissingError`，目录名带版本哈希如 `v2.4.0-<hash>`，随上游发版变化，别写死）。该目录仓库里没有，需先 `cd desktop; npm ci; npm run dev` 跑一次（联网拉 382 MB 安装包，校验 SHA-256 后解出），Ctrl+C 退出。UI 不必配：`api.py` 会探测源码树 / `.venv` 非 editable 安装 / 打包态（`sys._MEIPASS`、`sys.executable` 相邻），探测失败打 WARNING 并列出试过的路径而非静默 404；`WECHAT_TOOL_UI_DIR` 仍可强制指定且优先级最高。
- **已知坑**：① Python 必须 3.11——3.15 装不上 `onnxruntime`/`pilk`，3.12 也不行（`pilk` 只有 cp311 轮子）。② `uv sync` 必须 `--no-editable`：仓库路径含中文，editable 生成的 UTF-8 `.pth` 会被 3.11 的 `site.py` 按 GBK 解码，连 `python -c "print(1)"` 都退出 1。③ `--no-editable` 会把包**拷贝**进 `.venv\Lib\site-packages`，改 `src/` 后不重新 sync 就不生效——但**这只影响运行服务**（裸 `python main.py` / `python -c`），**不影响 pytest**：`tests/conftest.py:13` 已把 `src` 插到 `sys.path` 首位，跑测试用的始终是源码。已实测：不设 `PYTHONPATH` 跑 pytest 是 8 passed，而 `python -c "import wechat_decrypt_tool"` 指向 venv 拷贝（比 `src/` 旧、缺新函数）。所以：**跑服务**用 `$env:PYTHONPATH='src'` 或 `tools\dev\run-backend.ps1`。**打包不受影响**——`desktop/scripts/build-backend.cjs` 用 PyInstaller `--paths <repo>/src`，永远打 HEAD 的源码，不要去为打包做 `--reinstall-package`（它只更新那份给人手动 `python main.py` 的 venv 拷贝，且 `uv sync` 看到 `src/` 变化是 no-op，不改它）。另：**`README.md:226` 声称 `main.py` 会在导入前插入仓库 `src`，但 `main.py` 全文无此代码，README 是错的**。④ 前端测试在 Node 26 下假红（`localStorage` 未注入 → 20 项 `Cannot read properties of undefined (reading 'clear')`），加 `NODE_OPTIONS=--no-experimental-webstorage` 后 392 项全绿。⑤ 重新生成 UI 后须 `git add -f frontend/.output/public`：`frontend/.gitignore` 的 `.output` 会盖掉 `!.output/public`，新 chunk 被静默漏掉。⑥ macOS 子线程调 Tkinter 会 `NSInternalInconsistencyException` 闪退，已改 `osascript`，勿回退。
- **下一步 / 关键决策**：增强本地大图与视频深度匹配归档；调优语音批量转写队列。仍坚持 100% 纯本地只读，不接外部云端代理(wxcdn)，严禁发包防封号。
- **重要文件**：入口 `main.py`；路由注册与 UI 挂载 `src/wechat_decrypt_tool/api.py`；开发启动器 `tools/dev/run-backend.ps1`；本批改动在 `routers/{files,favorites,system}.py`、`pages/{files,favorites}.vue`、`components/RecordExportDialog.vue`；复用 FastAPI 路由函数需解包 `Query()`；流水见 `修改记录.md`。
