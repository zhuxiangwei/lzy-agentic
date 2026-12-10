# lzy-agentic v4 总设计

> 日期：2026-12-10
> 仓库：https://github.com/zhuxiangwei/lzy-agentic.git
> 状态：**设计定稿，不开始实施**
> 权威文档：本文汇总并取代 `v3-design.md`、`web-ui-feasibility.md`、`browser-shell-research.md`、`infrastructure-module.md` 的决策；细节可回看这些文档。

---

## 1. 项目定位与总体架构

`lzy-agentic` 是一个运行在 WSL 中的任务工作台，负责把需求转成任务书、组织多模型协作、调用 opencode 执行，并提供任务列表、基础设施管理与敏感信息保险柜三个 Web 入口。

```
Windows 侧
  └─ Tauri 2 Shell（系统 WebView2；可打包 Linux/macOS）
       └─ http://127.0.0.1:<port>  ──► WSL 后端服务（Python）
                                        ├─ HTTP：任务/基础设施/保险柜 CRUD、文件选择器、URL 登记
                                        ├─ WebSocket（主通道）：实时事件 + 控制命令
                                        ├─ 状态机 + MD 产物 + SQLite 索引
                                        ├─ 模型适配层：qie-ai 底座切换、opencode 模型调用、Windows 部署按需启停
                                        └─ start.sh：环境自检 → 启动服务 → 等待就绪 → 拉起 Shell
```

### 1.1 平台与交付

- 后端仅支持 WSL/Linux；Windows 环境检测直接拒绝运行。
- 后端源码运行，**不做二进制打包**。
- 依赖采用**全局安装、不建虚拟环境**，并沿用当前 WSL 的用户级 site：新增 FastAPI、uvicorn 用 `pip install --user`。当前 `websockets` 在用户 site，`jinja2` 来自系统包；不再引入 `python-multipart`（无文件上传）。
- 前端是浏览器页面；Windows 首版额外打包一个 **Tauri 2 Shell**，用于自定义窗口生命周期。普通浏览器作为兜底。
- Tauri 2 用系统 WebView2 / WKWebView / WebKitGTK，可复用同一套前端代码打包 Windows / Linux / macOS。

### 1.2 已核实的运行环境

| 项 | 结果 |
|---|---|
| Windows 访问 WSL 服务 | `127.0.0.1:49374` → 401，`127.0.0.1:8090` → 200；NAT 模式下 localhost 转发已生效 |
| WSL | Python 3.14.4、pip 25.1.1；无 FastAPI/Flask/aiohttp，有 `jinja2`、`websockets`；Node 22 / npm 9 |
| 小模型 | WSL `127.0.0.1:8090/v1/models` → 200 |
| qie-ai | `qie_ai status` 正常；底座 `llamacpp` active，8080 就绪，conflicts 为空 |
| Windows WebView2 | 已安装，版本 `158.0.4370.61` |
| 资源 | WSL 配置 8 CPU / 20GB 内存；单任务串行足够 |

---

## 2. Web 前端：三个一级入口

### 2.1 任务

- 任务列表：标题、类型、状态、创建时间、更新时间。
- 「新任务」按钮：五步向导。
- 任务详情：时间线、MD 产物、审核报告、人工介入操作。

### 2.2 基础设施

11 个分类：开发环境、网络、工具软件、调试和日志、自动测试、浏览器、微软办公套件、图像处理、三维建模、游戏引擎、音视频。

功能：登记路径与参数、安装检测、升级维护、数据清理、操作日志。详见第 9 节。

### 2.3 保险柜

与任务、基础设施并列的第三个入口，用于存放用户名密码、密钥文件等敏感信息。**当前只预留入口，暂不做方案**；存储、加密、访问控制等细节后续细化。实现时必须避免把敏感信息写入仓库、任务 MD 或普通日志。

---

## 3. 任务向导

| 步骤 | 内容 | 产物 |
|---|---|---|
| 1 | 选择任务类型：需求分析 / 方案调研 / 系统运维 / 软件开发 / 项目测试 / 资料审核 | `meta.yaml` 中的 `task_type` |
| 2 | **必须**选择任务的项目文件夹作为工作目录；支持多选，第一个为主工作目录，其余为只读参考目录；未指定时阻止下一步 | `00-task-setup.md` 目录清单 |
| 3 | 填写任务设定：仅补充 opencode 全局设定，不覆盖 | `00-task-setup.md` 补充设定段 |
| 4 | 输入任务内容：文字 + 任意数量附件（图片、视频等） | `inputs/` 与 `inputs/manifest.md` |
| 5 | Ornith 直接调用两次：生成任务书、审核任务书；展示结果，用户可编辑，确认后执行 | `01-taskbook.md`、`01-taskbook-review.md` |

### 3.1 路径与附件

- 后端提供只读 File Explorer：`GET /api/fs/list?path=...`，前端做路径面包屑、目录树、搜索、多选。
- 路径白名单：`/home/zxw`、`/mnt/c/Users/zxw/Documents`、`/mnt/c/Users/zxw/Downloads`、`/tmp`，可配置；禁止 `..` 与符号链接逃逸。
- `task.cwd` 必须是用户选定的项目文件夹；后端存储目录永远不作为工作目录。
- **不做文件上传功能，不设大小上限**。附件只通过三种方式加入：内置文件管理器多选文件、多选目录、粘贴多个 URL。
- 本地文件/目录传 Linux 绝对路径，登记进 `inputs/manifest.md`；URL 以字符串登记，任务执行前按需下载到后端缓存并记录来源，下载失败转人工。
- 图片与视频交给 qwen 3 VL 做视觉解析；视频先抽关键帧，抽帧不可用时只记录路径并提示人工关注。

---

## 4. 任务目录与产物

后端内部存储目录：`~/.local/share/lzy-agentic/tasks/<task_id>/`。

```
~/.local/share/lzy-agentic/tasks/<task_id>/
├── meta.yaml
├── 00-task-setup.md
├── 01-taskbook.md
├── 01-taskbook-review.md
├── inputs/
│   ├── manifest.md
│   ├── vision-notes.md
│   └── <附件>
├── 10-plan-hy4flash.md
├── 11-plan-qwen4.md
├── 12-review-inkling.md
├── 13-plan-merged.md
├── 14-plan-confirm-hy4flash.md
├── 15-plan-confirm-qwen4.md
├── 20-execution-hy4flash.md
├── 21-review-qwen4.md
├── 22-execution-qwen4.md
├── 23-review-inkling.md
├── 30-final-review-27b.md
└── 90-report.md
```

规则：

- 每一步只读上一步 MD，写自己的 MD，不覆盖前序产物。
- 所有 MD 带 frontmatter：`task_id`、`step`、`model`、`created_at`、`verdict`。
- opencode 调用时 `cwd` 固定为 `task.cwd`；任务书等 MD 路径来自后端存储目录，两者不得混用。
- 用户确认后的任务书版本为准。

---

## 5. 模型与调度

| 角色 | 模型 | 调用标识 | qie-ai 底座 | 生命周期 |
|---|---|---|---|---|
| 任务书生成 + 审核 | Ornith | Windows 侧直接调用，两次 | 同部署按需启停 | 两次调用后立即停止 |
| 视觉解析 | qwen 3 VL | Windows 侧直接调用 | 同部署按需启停 | 调用后立即停止 |
| 详细方案 + 任务执行 | Hy4-Flash | `local-llm/hy4-flash-sq-128` | `strata hy4` | 串行切换 |
| 详细方案 + 首轮审核 + 修正执行 | Qwen4 35B A3B | `local-llm/Qwen4-35B-A3B-BF16` | `llamacpp` | 串行切换 |
| 方案评审 + 修正后执行审核 | Inkling 2 Mini | `local-llm/inkling-2-mini-sq-20` | `strata inkling` | 串行切换 |
| 最终审核 | Qwen3.8 27B | `local-llm/Qwen3.8-27B-UD-Q8_K_XL` | `llamacpp` | 串行切换 |

调度约束：

- 全局单任务队列，不并发。
- `qie_ai` 只切底座；具体模型用 opencode 配置中的 `providerID/modelID` 直接指定。
- 底座只用 `llamacpp` / `strata hy4` / `strata inkling`；ComfyUI 属短剧业务，暂不纳入。
- 每次模型调用前写 `step` 记录，调用后写产物路径与判定。
- Windows 部署的启停封装为统一接口，异常时也必须保证停止。
- 模型标识、底座映射、启停命令与超时全部放配置，不写死在流程代码里。

---

## 6. 结构化判定协议

所有评审输出以如下结构结尾：

```yaml
verdict: PASS | MINOR | MAJOR | REJECT
divergence: none | minor | major   # 仅在方案比较/评审时使用
blocking: true | false
reasons: |
  ...
required_changes: |
  ...
```

约定：

- `PASS`：无问题。
- `MINOR`：有建议但不阻塞，写入最终报告待办清单。
- `MAJOR` / `REJECT` / `blocking: true`：阻塞，按流程触发 35b 修正或人工介入，不做模型间仲裁。
- `divergence: major`：两份方案存在严重分歧。
- 解析失败、字段缺失、结论矛盾一律按阻塞处理。

---

## 7. 核心任务流程

### 步骤 A：任务书（Ornith 直接调用两次）

1. 生成任务书 → `01-taskbook.md`。
2. 审核任务书 → `01-taskbook-review.md`。
3. 均不经 opencode；Windows 部署按需启动，调用结束后立即停止。
4. 用户确认后才进入后续步骤；审核发现阻塞问题时提示用户修改或重新生成。

### 步骤 B：任务详细方案（全部六种任务类型）

1. hy4flash 出方案 → `10-plan-hy4flash.md`。
2. qwen4 35b a3b 出方案 → `11-plan-qwen4.md`。
3. inkling 2 mini 评审 → `12-review-inkling.md`。
4. 无严重分歧：融合两方案并吸收 inkling 建议 → `13-plan-merged.md`；交两个快模型决议 → `14-plan-confirm-hy4flash.md`、`15-plan-confirm-qwen4.md`。两者均通过则结束；任一不通过则人工介入。
5. 有严重分歧：直接人工介入。
6. 不再追加第二次 inkling 评审，也不安排 27b 仲裁。

### 步骤 C：任务执行与审核

1. hy4flash 在 `task.cwd` 执行任务书 → `20-execution-hy4flash.md`。
2. qwen4 35b a3b 审核 → `21-review-qwen4.md`。
   - 无问题：本步骤提前结束，进入步骤 D。
   - 有问题：出报告；由 35b 执行修正 → `22-execution-qwen4.md`。
3. inkling 2 mini 审核修正结果 → `23-review-inkling.md`。
   - 无问题：本步骤结束，进入步骤 D。
   - 有问题：写 `90-report.md`，人工介入，不再自动重试。

### 步骤 D：最终审核

1. qwen 3.8 27b 审核最终产物 → `30-final-review-27b.md`。
2. 无论结论如何，均进入人工介入。
3. 人工确认后任务 `done`；人工驳回则按用户选择处理。

### 7.1 状态机

`draft` → `taskbook_review` → `queued` → `plan_generation` → `plan_review` → `plan_confirm` → `execution_hy4flash` → `review_qwen4` →（`execution_qwen4` → `review_inkling`）→ `final_review_27b` → `human_review` → `done` / `aborted`。

人工介入可能发生在：方案决议不通过、执行审核不通过、最终审核完成后。每一步产物与状态落库，可从失败步骤续跑。

---

## 8. 后端服务与通信

### 8.1 技术选型

- 推荐：Python FastAPI + uvicorn；前端原生 HTML/JS，无构建步骤。
- 依赖用 `pip install --user fastapi uvicorn`，与当前用户级 site 一致；不建 venv，不装 `python-multipart`。
- 不采用 Node 作为主体后端，因为模型适配与 MD 流程在 Python 侧。

### 8.2 HTTP / WebSocket 分工

- HTTP：任务 CRUD、基础设施 CRUD、保险柜入口、文件选择器查询、URL 附件登记、静态页面；无文件上传端点。
- WebSocket：步骤开始/结束、当前模型、产物路径、判定结论、错误、人工介入请求、控制命令（确认任务书、续跑、终止、人工裁决回复）。
- 事件结构：`{type, task_id, step, model, level, message, artifact, verdict, ts}`。
- 后端后台单任务 worker；HTTP 请求不同步等待模型跑完。
- 任务状态每步落库，页面刷新后重连并回放当前状态。

### 8.3 安全与端口

- 只绑定 `127.0.0.1`，不监听 `0.0.0.0`。
- **token 必填**：start.sh 启动时生成或从配置读取，前端首次访问必须提供；所有 HTTP 与 WebSocket 请求都校验。
- 未来可通过 SSH 隧道 + nginx 反向代理发布公网，届时 TLS 由 nginx 终止，后端仍只监听本地并保留 token 校验。
- 端口固定（如 `8765`），避开 49374 / 8090 / 8094。
- 前端断开不等于任务终止；重开页面可恢复接管。

---

## 9. 启动、自检与 Shell

### 9.1 启动链路

`start.sh` 手动执行：

1. 环境自检：qie-ai、推理机、小模型、Ornith/VL 启停命令配置。
2. 不满足：打印中文提示并直接退出，不启动服务、不开前端。
3. 满足：前台启动后端，日志输出到当前终端。
4. 轮询端口确认就绪。
5. 拉起 Windows Tauri Shell（或普通浏览器兜底）访问 `http://127.0.0.1:<port>`。
6. Ctrl+C / 关闭终端停止后端；前端断开不丢状态。

### 9.2 自检项

| 检查项 | 方法 | 不通过处理 |
|---|---|---|
| qie-ai 底座 | `qie_ai status`：解析 `conflicts`、`ports.8080`、`units.*.active` | 有冲突或端口/单元异常 → 退出 |
| 推理机空闲 | opencode 会话列表无运行中会话；接口不可用时退回 qie-ai 状态判断 | 有任务在跑 → 退出 |
| 小模型 | 配置中的健康检查端点（当前 `8090/v1/models`） | 不可达 → 退出 |
| Ornith / qwen 3 VL | 只校验启停命令已配置 | 未配置 → 退出 |

### 9.3 Tauri 2 Shell

- Windows 用系统 WebView2（本机已装 `158.0.4370.61`）；macOS 用 WKWebView，Linux 用 WebKitGTK。
- **无边框皮肤窗口**：不要系统标题栏、不要托盘、不要默认最小化/最大化/关闭按钮；启动即最大化。可做科幻风格、异形窗口，具体按平台验证透明与自绘能力。
- Shell 只负责窗口生命周期，不放业务能力。
- 在页面合适位置放一个自定义关闭按钮：点击 / Alt+F4 → Rust 捕获 `CloseRequested` → `api.prevent_close()` → 前端弹自定义二次确认。
- 确认框选项：**仅退出界面（后端继续）** / **退出并停止后端（通过 WS 优雅停止）** / **取消**。
- 普通浏览器保留 `beforeunload` + 后端可恢复作为兜底。
- 备选壳：Wails 3；不采用 Electron / Neutralinojs / pywebview / Qt WebEngine 作为正式交付壳。

---

## 10. 基础设施管理模块

- 11 个分类：开发环境、网络、工具软件、调试和日志、自动测试、浏览器、微软办公套件、图像处理、三维建模、游戏引擎、音视频。
- 登记字段：`id`、`category`、`name`、`path_kind`、`path`、`args`、`env`、`version_cmd`、`check_cmd`、`upgrade_cmd`、`cleanup_rules`、`enabled`、`notes`。
- 功能：登记与编辑、安装检测（已安装/未检测到/检测失败）、升级维护、数据清理、操作日志。
- 安全：
  - 不提供任意命令输入框，只执行登记项里预定义的白名单命令。
  - 升级与清理必须先预览、二次确认。
  - 清理必须先扫描只读清单 → 警告 + 列路径 + 确认 → 备份 → 回收站 → 每批最多 10 项，失败即停。
  - 禁止对个人目录递归清理；只处理用户逐项确认的具体文件。
  - 所有动作写 `infra_action`，失败不静默重试。
- 与 `start.sh` 联动：qie-ai、小模型等登记为基础设施项，启动自检读取同一份配置。

端点：

- `GET/POST/PUT/DELETE /api/infra/tools`
- `POST /api/infra/tools/{id}/check`
- `POST /api/infra/tools/{id}/upgrade`
- `POST /api/infra/tools/{id}/cleanup/preview`
- `POST /api/infra/tools/{id}/cleanup/execute`
- `GET /api/infra/actions`

---

## 11. 数据模型

SQLite 默认 `~/.local/share/lzy-agentic/workbench.db`（可用 `XDG_DATA_HOME` 覆盖）。

| 表 | 关键字段 |
|---|---|
| `task` | id, title, type, cwd（必填）, ref_dirs, storage_dir（内部）, model_config, status, created_at, updated_at |
| `step` | id, task_id, name, model, status, input_paths, output_path, verdict, started_at, ended_at |
| `artifact` | id, task_id, step_id, path, kind, sha256 |
| `event` | id, task_id, level, message, ts |
| `report` | id, task_id, kind, path, created_at |
| `infra_tool` | id, category, name, path_kind, path, args, env, version_cmd, check_cmd, upgrade_cmd, cleanup_rules, enabled, notes |
| `infra_action` | id, tool_id, kind, detail, status, output, ts |

MD 文件是任务流程事实来源；数据库只做索引、状态与查询。

---

## 12. 配置项

| 配置键 | 说明 |
|---|---|
| `models.*` | opencode 模型标识 + qie-ai 底座映射 |
| `models.ornith` / `models.qwen3_vl` | Windows 部署标识与启停命令 |
| `windows_deployment.start/stop` | 按需启停命令 |
| `paths.tasks_root` | 后端内部存储根目录，不作为工作目录 |
| `paths.fs_whitelist` | File Explorer 路径白名单 |
| `server.port` | 后端端口，默认建议 8765 |
| `server.token` | **必填**，启动生成或配置读取；HTTP/WS 全部校验 |
| `deps.install_scope` | `user`，用户级全局安装，不建 venv |
| `attachments.url_fetch` | URL 附件的下载缓存目录与超时设置 |
| `prompts.*` | 各步骤提示词模板，含判定协议 |
| `infra.*` | 基础设施工具登记与安全规则 |

精确模型标识、启停命令与超时参数在实施前填入配置，不写死在代码里。

---

## 13. 边界

- 仅 WSL/Linux 后端；Windows 检测拒绝运行。
- 后端不打包；前端 Tauri Shell 单独打包，可出 Linux/macOS 版。
- 不做托盘通知，也不在系统托盘驻留；Tauri Shell 为无边框自绘窗口，仅保留自定义关闭按钮。
- 单任务串行，不并发。
- 不做模型间仲裁循环；不通过直接人工介入。
- 模型之间只通过 MD 文件传递上下文，不依赖隐式会话状态。
- 不引入 v2 的 observer / supervisor / 干预模块。
- 保险柜仅占位，细节待定。

---

## 14. 待定事项（不阻塞本文定稿）

1. 保险柜的存储、加密与访问控制方案。
2. SSH 隧道 + nginx 公网发布的具体部署细节。
3. Tauri 2 异形/透明窗口在三个平台上的表现，需实施时验证。
