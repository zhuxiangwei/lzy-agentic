# LZY Agentic 桌面壳（gui/）

Windows 桌面壳，Tauri 2 + 系统 WebView2，无边框自绘皮肤、启动最大化、无托盘、单实例。加载 WSL 后端提供的 Web 页面（`../web/`）。

壳子**只负责窗口生命周期**：拦截系统关闭（关闭按钮 / Alt+F4）→ 弹二次确认（仅退出界面 / 退出并停止后端 / 取消）；「停止后端」由注入脚本请求后端 `/api/shutdown`，壳子不直接操作后端进程。

## 前置条件

- **Rust 工具链**：`rustup` + 稳定版 Rust（MSVC 目标 `x86_64-pc-windows-msvc`）。Cargo 在 `%USERPROFILE%\.cargo\bin`，**未加入 PATH**——命令行需先 `export PATH="$HOME/.cargo/bin:$PATH"`。
- **WebView2 Runtime**：系统已装。
- **Node/npm**：用于 Tauri CLI（`@tauri-apps/cli`）。
- **图标重生成**：`npm run icons` 依赖 Pillow；package.json 调用的是 `python3`，Windows 无该别名时手动执行 `python scripts/gen_icons.py`。
- **后端已启动**：`start.sh` 就绪后才有页面可加载。

## 目录结构

```
gui/
├── package.json                  # Tauri CLI
├── README.md
├── scripts/gen_icons.py          # 图标生成（依赖 Pillow）
└── src-tauri/
    ├── Cargo.toml
    ├── build.rs                  # 声明自定义命令（生成 ACL 权限）
    ├── tauri.conf.json           # 无边框 / 隐藏创建 / 加载地址 / 打包目标
    ├── capabilities/default.json # 窗口 / 事件 / 自定义命令权限 + 远程 URL 白名单
    ├── icons/                    # 打包图标（脚本生成）
    └── src/
        ├── main.rs               # 入口（release 隐藏控制台）
        ├── lib.rs                # 窗口逻辑：导航 / 拦截关闭 / 显示 / 单实例
        └── bridge.js             # 注入脚本：退出三选一、窗口按钮、拖拽区、标题锁定
```

## 构建与运行

```bash
cd gui
npm install                 # 拉 @tauri-apps/cli
npm run icons               # 如需重生成图标（需 Pillow）
npm run dev                 # 开发模式
npm run build               # 打包 msi + nsis
```

## 与后端的对接契约

- **加载地址**：`LZY_SHELL_URL` 优先；否则从工作目录 / exe 目录向上查找 `backend/data/token`，拼成 `http://127.0.0.1:<port>/?token=<token>`；仍找不到则回退 `http://127.0.0.1:8765/`。
- **启动显示**：窗口以 `visible:false` 创建，前端首帧绘制完成后 invoke `show_window`（先最大化再显示），避免闪白窗。
- **关闭事件**：Rust 拦截 `CloseRequested` → `app.emit("shell://close-requested")` → 注入脚本点击页面 `[data-action="close-request"]` 弹出三选一；页面未就绪时直接放行关闭。
- **仅退出界面**：invoke `close_ui` → `destroy()` 强制关窗（不触发 CloseRequested，避免死循环），后端与任务继续运行。
- **退出并停止后端**：注入脚本 `POST /api/shutdown`（同源、URL 已带 token），后端返回响应后自行 SIGTERM 优雅退出，脚本随后 `close_ui` 关窗。
- **窗口控制 / 拖拽**：`win-minimize` / `win-maximize` 走 `getCurrentWindow()`；`data-tauri-drag-region` 只加在顶栏左右两栏与品牌区。
- **单实例**：`tauri-plugin-single-instance`，二次启动唤醒已有窗口并退出新进程。

> `withGlobalTauri: true` 使前端可直接用 `window.__TAURI__` 的 `invoke` / `listen`，无需前端构建。页面是远程地址，capabilities 通过 `remote.urls` 放行 `http://127.0.0.1:*` / `http://localhost:*`。
