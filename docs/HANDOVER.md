# 项目交接说明 (HANDOVER)

- **当前进度**：双端解密、防撤回、文件与收藏全量加载(含进度条)、按来源筛选与一键隐藏、收藏搜索命中群聊/联系人、macOS 导出选目录改原生弹窗均已完成；前端静态产物已归档进仓库，开箱即用免编译。环境已跑通：**Python 3.11.18 + `uv sync --no-editable --python 3.11`**（`.venv` 316 MB / 108 包），后端 health 与 UI 均 200。
- **启动方式**（最简单：双击仓库根目录的 `双击一键启动软件(Windows专享).cmd`）。命令行等价于：
  ```powershell
  cd E:\开发项目\高仿微信
  uv sync --no-editable --python 3.11
  .\.venv\Scripts\python.exe main.py
  ```
  三者都不需要手工设任何环境变量：`main.py` 会自己把仓库 `src/` 插到 `sys.path` 最前（启动日志会打印「代码来源」，应指向 `src\wechat_decrypt_tool\__init__.py`），`native_core_client.py` 会自动在 `%LOCALAPPDATA%\WeChatDataAnalysis\source-native-core\` 下按 mtime 找含 `wechatdb_client.dll` 的版本目录，`api.py` 会自动找到 `frontend\.output\public`。想热重载可用 `tools\dev\run-backend.ps1 -Reload`（同一条链路的 PowerShell 封装）。跑起来后 `http://127.0.0.1:10392`，接口文档 `/docs`。
- **首次准备（仅一次）**：native core 不在仓库里，需 `cd desktop; npm ci; npm run dev` 跑一次（联网拉 382 MB 安装包，校验 SHA-256 后解出到上面那个缓存目录），Ctrl+C 退出。之后 `python main.py` 就能自动找到它。若确实要指定别处，设 `$env:WCE_NATIVE_CORE_SOURCE_DIR="<含 wechatdb_client.dll 的目录>"`（优先级最高）。同理 `WECHAT_TOOL_UI_DIR` 可强制指定前端产物目录。
- **已知坑**：① Python 必须 3.11——3.15 装不上 `onnxruntime`/`pilk`，3.12 也不行（`pilk` 只有 cp311 轮子）。② `uv sync` 必须 `--no-editable`：仓库路径含中文，editable 生成的 UTF-8 `.pth` 会被 3.11 的 `site.py` 按 GBK 解码，连 `python -c "print(1)"` 都退出 1。③ `--no-editable` 会把包**拷贝**进 `.venv\Lib\site-packages`。这点以前会让改 `src/` 不生效，**现已修复**：`main.py` 导入前把 `src/` 插到 `sys.path` 首位，所以直接 `python main.py` 跑的就是源码（启动日志的「代码来源」可验证）。pytest 也一直走源码（`tests/conftest.py:13`）。仅当你要**验证 `.venv` 里那份拷贝**时才需要 `uv sync --reinstall-package wechat-decrypt-tool`。**打包不受影响**——`desktop/scripts/build-backend.cjs` 用 PyInstaller `--paths <repo>/src`，永远打 HEAD 的源码，不要为打包做 reinstall。④ 前端测试在 Node 26 下假红（`localStorage` 未注入 → 20 项 `Cannot read properties of undefined (reading 'clear')`），加 `NODE_OPTIONS=--no-experimental-webstorage` 后 392 项全绿。⑤ 重新生成 UI 后须 `git add -f frontend/.output/public`：`frontend/.gitignore` 的 `.output` 会盖掉 `!.output/public`，新 chunk 被静默漏掉。⑥ macOS 子线程调 Tkinter 会 `NSInternalInconsistencyException` 闪退，已改 `osascript`，勿回退。
- **下一步 / 关键决策**：增强本地大图与视频深度匹配归档；调优语音批量转写队列。仍坚持 100% 纯本地只读，不接外部云端代理(wxcdn)，严禁发包防封号。
- **重要文件**：入口 `main.py`；路由注册与 UI 挂载 `src/wechat_decrypt_tool/api.py`；开发启动器 `tools/dev/run-backend.ps1`；本批改动在 `routers/{files,favorites,system}.py`、`pages/{files,favorites}.vue`、`components/RecordExportDialog.vue`；复用 FastAPI 路由函数需解包 `Query()`；流水见 `修改记录.md`。
