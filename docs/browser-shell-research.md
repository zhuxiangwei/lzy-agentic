# 自定义浏览器壳选型调研

> 状态：已纳入 `docs/v4-design.md`，本文保留选型依据
> 日期：2026-12-10
> 背景：用户同意引入 Windows 侧前端二进制，但要求浏览器内核可跨 Windows / Linux / macOS 打包；重点解决误关闭与二次确认。
> 结论：**推荐 Tauri 2**；备选 Wails 3；不推荐 Electron / Neutralinojs / pywebview 作为正式交付壳。
> 注：§5 的「WebSocket 通知后端停止」与 `window-close-request` 为早期设计，已被 v4 §9.3 / gui-shell.md 推翻——定稿为注入脚本 `POST /api/shutdown`，事件名 `shell://close-requested`。

---

## 1. 本机已验证的环境事实

| 项 | 结果 |
|---|---|
| Windows WebView2 运行时 | 已安装，版本 `158.0.4370.61`；`C:\Program Files (x86)\Microsoft\EdgeWebView\Application` 存在 |
| Windows 浏览器访问 WSL 服务 | 已验证：`127.0.0.1:49374` → 401 |
| 项目约束 | 后端在 WSL，前端页面源头是 `http://127.0.0.1:<port>`；需要 WebSocket；不需要复杂原生文件对话框（后端 File Explorer 已覆盖） |

WebView2 已存在意味着 Tauri / Wails / pywebview 这类“系统 WebView”方案在 Windows 上不需要随应用携带约 15MB 运行时，也不必像 Electron 那样打包整个 Chromium。

---

## 2. 选型标准

1. 跨平台：Windows 先行，Linux / macOS 可复用同一套前端代码。
2. 体积与内存：本机内存有限，壳越轻越好。
3. 关闭控制：能拦截关闭事件、弹自定义二次确认；支持无边框自绘窗口与自定义关闭按钮。
4. 本地通信：支持 `fetch` 与 WebSocket 访问 `127.0.0.1`。
5. 交付形态：本地小工具，不需要上架商店或复杂签名。
6. 维护成本：团队以 Python/JS 为主，Rust/Go 有学习成本但可接受；不希望维护重型 C++ 构建链。

---

## 3. 候选方案对比

| 方案 | 技术栈 | 典型体积 | 常驻内存 | 关闭控制 | 跨平台 | 评价 |
|---|---|---|---|---|---|---|
| **Tauri 2** | Rust + 系统 WebView（Windows: WebView2 / macOS: WKWebView / Linux: WebKitGTK） | 5–10MB | 50–100MB | 一等公民：`WindowEvent::CloseRequested` + `api.prevent_close()` | Win/macOS/Linux | **推荐**。轻、安全边界清晰、关闭拦截成熟 |
| Wails 3 | Go + 系统 WebView | 10–20MB | 100–250MB | 支持关闭事件与托盘 | Win/macOS/Linux | 备选。Go 比 Rust 温和，生态比 Tauri 小 |
| Electron | JS + 内置 Chromium + Node | 150–250MB | 300–500MB+ | 可做，需自行处理 `close` 事件 | Win/macOS/Linux | 过重，渲染一致性最好但不值得 |
| pywebview | Python + 系统 WebView | 小 | 中等 | 有 `closing` 事件，但控制力弱 | Win/macOS/Linux | 适合原型；正式交付仍需目标机装 Python |
| Neutralinojs | C++ + 系统 WebView | 2–5MB | 40–80MB | 可做 | Win/macOS/Linux | 最轻但生态弱，遇到问题难查 |
| Qt WebEngine / CEF | Qt / Chromium 嵌入 | 80–200MB+ | 200MB+ | 强 | Win/macOS/Linux | 重量级，适合复杂桌面软件，不适合本项目 |

---

## 4. 推荐方案：Tauri 2

### 为什么选它

- Windows 侧使用系统 WebView2，本机已安装 `158.0.4370.61`，壳本身可控制在约 5–10MB。
- `WindowEvent::CloseRequested` 能真正取消关闭，再由前端弹自定义确认框；比网页 `beforeunload` 的通用提示强得多。
- 无边框、自绘标题栏、透明/异形窗口、自定义关闭按钮等能力可落地，满足科幻皮肤需求；具体透明效果按平台验证。
- macOS 用 WKWebView、Linux 用 WebKitGTK，同一套前端代码可复用；后续出 Linux/macOS 包不需要换技术栈。
- Rust 后端提供了清晰的安全边界：前端只通过明确命令调用原生能力，适合本地 token、窗口控制等功能。

### 代价

- 需要 Rust 工具链；Windows 打包建议用 NSIS，Linux 需处理 WebKitGTK 依赖，macOS 需签名/公证才能真正分发。
- 系统 WebView 在三个平台渲染行为不完全一致，需要做基本回归测试。
- WebView2 运行时需在目标机存在；可用 Tauri 的 `webviewInstallMode` 配置 bootstrapper 兜底。

---

## 5. Shell 行为设计

1. 启动链路保持不变：`start.sh` 做环境自检 → 启动 WSL 后端 → 等待端口就绪 → 启动 Windows Shell 并加载 `http://127.0.0.1:<port>`。
2. 窗口形态：**无系统标题栏、无托盘、无默认最小化/最大化/关闭按钮；启动即最大化**。样式做成科幻皮肤或异形窗口，关闭按钮放在页面内合适位置。
3. Shell 加载到页面后，所有业务交互仍走前端；Shell 只负责窗口生命周期。
4. 用户点击自定义关闭按钮或 Alt+F4：
   - 触发 `CloseRequested`；
   - Rust 侧 `api.prevent_close()` 取消关闭；
   - 向前端发关闭请求事件（**【已推翻】**定稿事件名 `shell://close-requested`，见 v4 §9.3）；
   - 前端弹自定义确认框，提供三种选择：
     - **仅退出界面**：后端继续运行，前端断开不中断任务；
     - **退出并停止后端**：通过 WebSocket 通知后端优雅停止。**【已推翻】**定稿为注入脚本 `POST /api/shutdown`（v4 §9.3 / gui-shell.md）；
     - **取消**。
5. 任务状态在后端落库；即使 Shell 意外退出，重新打开后也能恢复视图。

---

## 6. 风险与缓解

| 风险 | 缓解 |
|---|---|
| Rust 学习成本 | Shell 代码量很小，主要是窗口事件与托盘；可先做最小版 |
| WebView2 运行时缺失 | 安装时配置 bootstrapper；本机已确认存在，开发期无障碍 |
| Linux WebKitGTK 兼容性 | 后续出 Linux 包时单独回归；不影响 Windows 首版 |
| macOS 签名/公证 | 仅分发时才需要；自用开发版不需要 |
| Shell 与后端生命周期不一致 | 明确约定：Shell 退出不必然停止后端；是否停止由确认框选项决定 |

---

## 7. 结论

**采用 Tauri 2 作为自定义浏览器壳。** 首版只做无边框皮肤窗口、启动最大化、自定义关闭按钮与二次确认，不做托盘，不塞业务能力；业务全部留在 Web 前端与 WSL 后端。Wails 3 作为 Rust 不可行时的备选。Electron 体积和内存代价过高，不采用。
