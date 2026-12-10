# Web UI 架构可行性调研

> 日期：2026-12-10
> 状态：已纳入 `docs/v4-design.md`，本文保留调研依据
> 目标：WSL 运行主体服务，Windows 浏览器访问 Web 系统操作任务，不再在 WSL 做 Tkinter 界面

---

## 结论

**可行，且比 WSLg 桌面 UI 更合适。** 核心流程以最新版 `docs/v3-design.md` 为准；Web 化只替换 UI 层：从 Tkinter 换成浏览器前端 + 后端 HTTP/WebSocket 服务，状态机、MD 产物和模型调度规则不用因 UI 改变。

---

## 已验证的环境事实

| 项 | 结果 |
|---|---|
| Windows 访问 WSL 服务 | 成功。Windows `curl http://127.0.0.1:49374/api/info` 返回 401；`http://127.0.0.1:8090/v1/models` 返回 200 |
| WSL 网络模式 | 当前 NAT 模式即可，`localhost` 端口转发已自动生效，无需镜像网络或 portproxy |
| systemd | `/etc/wsl.conf` 中 `systemd=true`，用户级 systemd 状态为 `running` |
| Python | 3.14.4；`pip 25.1.1` 可用 |
| Python Web 库 | 无 FastAPI / Flask / aiohttp；有 `jinja2`、`websockets` |
| `cgi` 模块 | Python 3.14 已移除，不能依赖它解析 multipart 上传 |
| Node | Node 22 / npm 9 可用，但不建议把主体逻辑迁到 Node |
| 资源 | WSL 配置 8 CPU / 20GB 内存，足够跑单任务串行流水线 |

---

## 目标架构

```
Windows 浏览器
    │  http://127.0.0.1:<port>
    ▼
WSL 后端服务（Python）
    ├─ 静态前端 HTML/JS
    ├─ HTTP：任务 CRUD / 文件选择器 / URL 登记
    ├─ WebSocket（主通道）：实时事件 + 控制命令
    ├─ File Explorer：基于 Linux 路径的只读目录/文件浏览
    ├─ 状态机 + MD 产物 + git 痕迹数据库
    └─ 模型适配层
         ├─ qie-ai：只切换底座（llamacpp / strata hy4 / strata inkling；ComfyUI 短剧业务暂不纳入）
         ├─ opencode：内外网双 provider（lan-llm / wan-llm）+ providerID/modelID 指定模型
         └─ Windows 部署：Ornith（按需启停）
```

模型分工已核实：`qie_ai` 只负责粗粒度切换推理底座；四个具体模型在 opencode 中有内外两套平行 provider——`lan-llm`（内网）/ `wan-llm`（外网），模型名后半段相同，provider 前缀由全局设定「opencode 调用网络」决定，详见权威文档 `docs/v4-design.md` §5、§2.1。两个 Qwen 模型走 `llamacpp` 底座，Hy4 与 Inkling 分别走 `strata hy4` / `strata inkling`。调用时直接指定模型标识，不在业务代码里重复造模型名。

---

## 相比 WSLg UI 的优势

1. **浏览器原生体验**：图片、视频、MD 报告可以直接在页面预览，比 Tkinter 好得多。
2. **不依赖 WSLg**：少一层图形兼容，窗口管理、中文输入、剪贴板都由浏览器和 Windows 处理。
3. **进度可视化更自然**：长链路多模型流程用 WebSocket/SSE 推送日志和步骤状态，前端无需轮询重绘。
4. **按需启动**：命令启动后端、自动打开浏览器，不做系统常驻；启动前做环境自检，避免模型忙时误入。
5. **核心流程按最新版落地**：MD 中间产物、任务书双重生成/审核、详细方案、执行审核、27b 最终审核和人工介入都可直接映射到 Web 界面。

---

## 需要重点解决的差异点

### 1. 路径与文件选择（采纳后端 File Explorer）

浏览器 `<input type="file" webkitdirectory>` 只能上传文件内容，拿不到 Linux 绝对路径作为 opencode 的 `cwd`。用户提出由后端提供文件/目录选择器，**这个方案采纳**。

设计要点：

- 后端提供只读端点 `GET /api/fs/list?path=...`，返回目录项、类型、大小、修改时间。
- 路径白名单：默认允许 `/home/zxw`、`/mnt/c/Users/zxw/Documents`、`/mnt/c/Users/zxw/Downloads`、`/tmp`，可配置；禁止 `..` 与符号链接逃逸。
- 前端做一个选择器弹窗：路径面包屑、目录树、搜索、多选目录、多选文件。
- 向导第 2 步：**必须**选择任务的项目文件夹作为工作目录，取第一个选中目录；其余作为只读参考目录。未选择时阻止进入下一步并提示，不允许留空。
- 严格区分：`task.cwd` = 用户选定的项目文件夹（opencode 工作目录）；后端存储目录 = 内部会话/产物/报告目录，永远不作为工作目录，避免混乱。
- 全部用 Linux 绝对路径传递，不复制项目目录；MD 产物放后端存储目录，opencode 只拿任务书路径、在 `task.cwd` 内工作。
- 向导第 4 步：附件优先传路径；只有不在白名单内或用户主动选择“上传副本”时才走 HTTP 上传。

### 2. 附件通道（无文件上传）

- **取消文件上传功能，不设大小上限**；Python 3.14 移除 `cgi` 也不再构成约束。
- 附件只通过三种方式加入：内置文件管理器多选文件、多选目录、粘贴多个 URL。
- 本地文件/目录传 Linux 绝对路径并写入 `inputs/manifest.md`；URL 以字符串登记，任务执行前按需下载到后端缓存并记录来源，失败转人工。
- 依赖只需 `fastapi + uvicorn`，用户级全局安装（`pip install --user`），不装 `python-multipart`。

### 3. 实时通信（以 WebSocket 为主）

- 后端使用后台单任务 worker，HTTP 请求不同步等待模型跑完。
- **主通道用 WebSocket**：步骤开始/结束、当前模型、产物路径、判定结论、错误、人工介入请求都通过 WS 推送。
- 控制命令也走 WS：确认任务书、续跑、终止、人工裁决回复。
- HTTP 只承担 CRUD、静态页面、文件选择器查询和上传这类请求-响应式操作。
- 事件统一结构：`{type, task_id, step, model, level, message, artifact, verdict, ts}`，前端据此增量更新任务列表和时间线。
- 任务状态每步落库，页面刷新后重新建立 WS 连接并回放当前状态。

### 4. 安全与端口

- 服务只绑定 `127.0.0.1`，不监听 `0.0.0.0`，避免局域网暴露。
- **token 必填**：启动时生成或从配置读取，浏览器首次访问必须输入；HTTP 和 WebSocket 全部校验。
- 未来用 SSH 隧道 + nginx 反向代理发布公网，TLS 由 nginx 终止，后端仍只监听本地并保留 token 校验。
- 端口固定（如 `8765`），避免与 opencode 49374、llama 8090、Ornith 8094 冲突。

### 5. 服务生命周期（改为命令启动，不做系统常驻）

提供 `start.sh`，由用户在 WSL 终端手动执行：

1. **环境自检**：qie-ai 底座就绪、所选全局网络（内网/外网）端点可达、推理机空闲（两路叠加）、小模型、Ornith 启停命令；不满足则打印中文提示并直接退出，不启动服务、不开浏览器。
2. **启动后端**：后台持久化启动服务（不随终端关闭），日志写文件。
3. **等待就绪**：轮询本地端口，确认服务可访问。
4. **打开前端**：从 WSL 调起 Windows 上的 Tauri Shell（或普通浏览器兜底）访问 `http://127.0.0.1:<port>?token=<token>`。
5. **停止**：关闭终端不影响后端；停止须显式操作（Shell 的"退出并停止后端"或命令行）；前端断开不丢失任务状态，重启后可恢复。

自检项目：

| 检查项 | 方法 | 不通过处理 |
|---|---|---|
| qie-ai 底座就绪 | `qie_ai status`：解析 `conflicts`、`ports.8080`、`units.*.active`，只判断底座就绪、不判断忙闲 | 有冲突或端口/单元异常 → 提示退出 |
| 全局网络设定可达 | 按 `opencode.network` 探活所选 provider 端点（内网 `192.168.3.123:8080` / 外网 `dashenzhiyan.com:443`），外网注意隧道假活 | 所选网络不可达 → 提示换网络或退出 |
| 推理机空闲 | 两路叠加（opencode 运行中会话经 SDK + 推理机物理状态经 SSH 读 faex1 的 `gpu_busy_percent` 连续采样），不用 `qie_ai status`；详见 `v4-design.md` §9.2.1 | 任一判忙或判定失败 → 提示退出 |
| 小模型 | 配置中的健康检查端点（如 `http://127.0.0.1:8090/v1/models`，当前实测 200） | 不可达 → 提示退出 |
| Windows 侧 Ornith | 只校验启停命令已配置，不要求当前运行（按需启停） | 未配置 → 提示退出 |

### 6. 浏览器误关闭的应对

- **网页层**：用 `beforeunload` 在关闭/刷新时弹二次确认。注意浏览器只显示通用文案，不能自定义提示语；任务管理器结束进程、系统关机等场景拦不住。
- **后端层**：任务状态与 MD 产物每步落库，WebSocket 断开只视为“前端离线”，不终止任务；重新打开页面后自动回放状态并继续接收事件。这是防误关的核心。
- **自定义浏览器壳（采纳）**：用户已同意引入 Windows 侧前端二进制；内核选型调研见 `docs/browser-shell-research.md`，结论采用 **Tauri 2**（Windows 用系统 WebView2，本机已装 158.0.4370.61）。窗口改为无边框皮肤风格、启动最大化、不要托盘和默认窗口按钮；页面内放自定义关闭按钮，点击后二次确认。后续能打包 Linux/macOS 版。

---

## 技术选型建议

| 方案 | 组成 | 评价 |
|---|---|---|
| 推荐 | Python FastAPI + uvicorn，前端原生 HTML/JS，无构建步骤 | WebSocket、静态文件成熟；`pip install --user fastapi uvicorn`，无上传需求故不装 multipart |
| 零第三方依赖 | `http.server` + 已安装的 `websockets`，WebSocket 分块上传 | 不装包，但上传与路由要自己写，维护成本高 |
| 不推荐 | Node.js 后端 | Node 可用，但 v3 的模型适配/MD 流程已在 Python 侧，迁移不划算 |

---

## 对 v3 设计的影响

| 模块 | 影响 |
|---|---|
| 五步向导 | UI 层重写为 Web 表单，字段和产物不变 |
| 任务列表 | 从 Tkinter 列表改为 Web 列表，新增实时状态列 |
| MD 中间产物 | 不变 |
| 模型调度与核心流程 | 以最新版 `docs/v3-design.md` 为准，UI 改变不影响流程 |
| 人工介入 | 改为页面展示报告 + 按钮操作 |
| 二进制打包 | 后端不需要；前端 Tauri Shell 单独打包，见 `docs/browser-shell-research.md` |
| 基础设施管理 | 新增一级入口，详见 `docs/infrastructure-module.md` |
| 保险柜 | 新增一级入口，仅占位，存放敏感信息，细节待定 |

---

## 基础设施管理入口

Web 前端一级导航目前规划为三个：**任务 / 基础设施 / 保险柜**。

基础设施模块分类包括：开发环境、网络、工具软件、调试和日志、自动测试、浏览器、微软办公套件、图像处理、三维建模、游戏引擎、音视频。

功能限于：登记工具执行路径与参数、检测是否安装、升级维护、数据清理，全部动作需受控执行并记录日志。该模块可同时为 `start.sh` 的启动自检提供工具登记数据源。完整设计见 `docs/infrastructure-module.md`。

保险柜模块用于存放敏感信息，当前只预留入口，功能与存储方案待后续细化。

---

## 待确认

1. SSH 隧道 + nginx 公网发布的具体部署细节。
2. Tauri 2 异形/透明窗口在 Windows / Linux / macOS 上的表现，实施时验证。

---

## 总体判断

切换成本主要在 UI 层，核心流程沿用 v3 设计。Windows 浏览器访问 WSL 本地服务已实测通过；后端改为命令启动 + 启动前自检，不做系统常驻。**建议采用 Web UI 方案**，不要再投入 WSLg/Tkinter 界面。
