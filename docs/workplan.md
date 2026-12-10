# lzy-agentic 工作台方案

> 版本：v2 · 2026-12-02
> 基线：opencode v2.4.3 + WSL Ubuntu-26.04
> 状态：v4 总设计已定稿，权威文档为 `docs/v4-design.md`；本文件保留历史记录，不开始实施

---

## 变更记录（2026-12-10）

- **原 v2「规划 → 执行 → 监督」流程不再继续开发**，本文以下内容仅作历史参考，新方案确定后整体替换。
- **工作台主体迁往 WSL**：已确认 WSL2 + WSLg 可用（Python 3.14.4 / Tkinter 8.6），opencode 与工作台将共享同一 Linux 文件与进程环境。
- **跨系统模型服务已验证**：opencode 已多次调用 Windows 侧部署的 VL 视觉模型服务，链路无问题；WSL 侧访问 Windows 模型服务不再是阻塞项。
- **取消托盘通知**：监督告警不再做系统托盘 L1 通知，改为应用内展示。
- **中文输入法**：opencode 内中文输入正常，不作为风险项。
- **不再保留 Windows 适配**：应用仅支持 WSL/Linux；检测到 Windows 直接拒绝运行。原 Windows 打包配置 `lzy-agentic.spec` 已删除，`scripts/` 下脚本仅作历史验证资料保留。
- **Web UI 架构调研**：用户提出不再做 WSLg/Tkinter 界面，改为 WSL 后端服务 + Windows 浏览器访问。已验证 localhost 端口转发可用，评估结论见 `docs/web-ui-feasibility.md`。
- **ComfyUI 暂不纳入**：ComfyUI 属短剧业务，当前项目范围只有三类 qie-ai 底座（llamacpp / strata hy4 / strata inkling）；下列 v2 历史内容中的 ComfyUI 描述仅作记录。
- **核心流程对账**：任务书由 Ornith 直接调用两次（生成+审核）；详细方案面向所有任务类型，hy4flash 与 35b 出方案、inkling 评审、两快模型决议，不通过直接人工；执行阶段 hy4flash→35b 审核→（有问题则 35b 修正→inkling 审核），任一审核通过即提前结束；最终由 27b 审核后人工介入。取消原 inkling/27b 多次仲裁循环。权威流程见 `docs/v3-design.md`。
- **启动与防误关调整**：后端不做系统常驻，改为命令启动；启动前检查 qie-ai/推理机/小模型是否健在且空闲，否则提示并退出；启动后自动打开 Windows 浏览器。防误关首版采用 `beforeunload` 二次确认 + 后端状态可恢复；自定义浏览器壳作为可选项，暂不做。
- **浏览器壳选型**：用户同意引入前端二进制，调研后选 Tauri 2（系统 WebView2，本机已装 158.0.4370.61），支持自定义关闭确认/托盘，后续可打包 Linux/macOS；详见 `docs/browser-shell-research.md`。环境自检方案已确认。
- **新增基础设施管理入口**：Web 前端第二个一级模块，覆盖开发环境/网络/工具软件/调试日志/自动测试/浏览器/微软办公套件/图像处理/三维建模/游戏引擎/音视频等分类，功能是登记路径与参数、安装检测、升级维护、数据清理；详见 `docs/infrastructure-module.md`。功能需求至此基本完备。
- **新增保险柜入口**：与任务、基础设施并列的第三个一级入口，用于存放敏感信息；当前只占位，细节后续细化。
- **v4 总设计定稿**：新增 `docs/v4-design.md`，汇总核心任务流程、Web/WS 架构、File Explorer、启动自检、Tauri 2 Shell、基础设施与保险柜入口，作为唯一权威文档；本轮不开始实施。
- **v4 细节调整**：依赖沿用用户级全局安装（`pip install --user fastapi uvicorn`）；token 改为必填以支持未来 SSH+nginx 公网发布；取消文件上传与大小上限，附件仅走文件/目录多选或粘贴 URL；Tauri Shell 改为无边框科幻皮肤、启动最大化、无托盘/默认窗口按钮，页面内自定义关闭按钮二次确认；保险柜用途明确为用户名密码/密钥文件，暂不做方案。已清理旧空目录 `dist/`、`dist/sessions/`、`sessions/`。
- **壳子落地与文案调整**（2026-12-11）：Tauri 2 壳已实现并入库（`gui/`）。顶栏「opencode 调用网络」更名为「引擎」，连同切换控件移到右上与状态芯片同排，按钮只留 `lan-llm`/`wan-llm`，去掉内网/外网与"仅新会话生效"文字；移除右上 TOKEN 显示区；左侧导航栏底部新增自绘窗口按钮（最小化 / 最大化还原 / 退出，仅图标、退出用电源图标与危险色）；窗口改为隐藏创建、前端首帧后先最大化再显示以消除启动白窗；「退出并停止后端」改由 `POST /api/shutdown` 触发后端 SIGTERM 优雅退出；新增单实例唤醒；窗口标题固定 `LZY AGENTIC`、顶栏面包屑固定「// 天枢座舱」，均不随页面切换变化；全局禁用文字选中（输入框/代码/表格放行）。

## 当前基线：WSL 原生平台（2026-12-10）

平台迁移已完成，功能重设计暂停，等待新方案。

| 项 | 现状 |
|---|---|
| 运行环境 | WSL Ubuntu-26.04 + WSLg；Python 3.14.4 / Tkinter 8.6 |
| 启动方式 | `python3 lzy_agentic.py`（源码目录 `/mnt/c/Users/zxw/Documents/lzy-agentic`） |
| 规划服务地址 | 默认依次探测 `http://127.0.0.1:8094/v1` 与 `/etc/resolv.conf` 中的宿主地址；可用 `LZY_PLANNER_URL` 显式指定 |
| 会话目录 | 默认脚本/EXE 旁侧 `sessions/`；可用 `LZY_SESSIONS_DIR` 覆盖 |
| 模型名 | `LZY_PLANNER_MODEL`，默认 `ornith` |
| 单实例 | `~/.local/state/lzy-agentic/instance.lock` + `flock` |
| 主题 | 固定暗色，无系统主题跟随、无标题栏适配 |
| 托盘通知 | 已取消，不再列入路线图 |
| 模型启停 | 只做探测与提示，不代为启停任何外部进程 |
| 平台限制 | 启动时检测 `sys.platform == "win32"` 并以错误退出；无 Windows 代码分支 |

已验证：WSL 中语法检查、模块导入、界面常驻试运行均通过；Windows Python 导入时按预期输出拒绝信息并退出。

暂停项：原 v2 路线中的 M1–M4（launcher / observer / supervisor / 干预）全部暂停，不再基于当前流程方案继续开发。

## v3 方案草案：向导式任务工作台（2026-12-10）

> 本节为历史草案，已由 `docs/v3-design.md` 取代；仅保留决策演进记录。

- 仓库：`https://github.com/zhuxiangwei/lzy-agentic.git`，本地已 `git init` 并绑定 `origin`。
- **不再需要二进制打包**，交付方式为源码 + WSL 运行。

### 界面

主窗口只显示：过往任务列表 + 「新任务」按钮。点击后进入向导：

1. 选择任务类型：需求分析 / 方案调研 / 系统运维 / 软件开发 / 项目测试 / 资料审核。
2. 选择项目工作目录，支持多个文件夹。
3. 填写任务设定：opencode 有自己的全局设定，这里只做补充和自定义。
4. 输入任务内容：文字 + 任意数量附件（图片、视频等）。
5. 调用 Windows 侧 Ornith 生成任务书并展示；用户确认后点击执行，把任务书文件交给 opencode。

### 执行流程（非代码开发任务）

第一轮次（方案收敛）：

1. 用 WSL 的 `qie-ai` 依次切换推理机，hyflash 与 qwen4 35b a3b 分别做任务分析，各产出详细执行方案。
2. inkling 2 mini 评审两个方案：
   - 无严重分歧 → 相互借鉴合并；合并稿再交 hyflash 与 qwen4 35b a3b 复核，双方同意则第一轮完成。
   - 有严重分歧或复核不通过 → inkling 2 mini 裁决，最多两次。
3. inkling 裁决两次仍不一致 → qwen 3.8 27b 裁决，最多两次。
4. 27b 两次仍无法一致 → 终止任务，出报告交人工介入。

第二轮次（执行与审核）：

1. hy4flash 执行任务。
2. qwen4 35b、inkling 2 mini、qwen 3.8 27b 依次独立审核，各出审核报告。
3. 所有审核报告再提交给 hy4flash、qwen4 35b、inkling 2 mini、qwen 3.8 27b 复审。
4. 无问题则成功；有问题则出问题报告，请求人工介入。

### 待确认问题（已在 `docs/v3-design.md` 中定稿）

- 软件开发任务是否复用同一套多模型评审流程。
- qie-ai 切换模型是否必须重启服务、切换耗时，以及精确的模型标识映射。
- 「严重分歧」「同意」「无问题」的判定标准与结构化输出格式。
- 多目录如何确定主工作目录与只读参考目录。
- 视频附件的处理方式（是否抽帧、是否交给 VL 模型）。
- 是否需要并发任务，还是单推理服务下严格串行。
- 失败后是否支持断点续跑，以及人工介入后的恢复路径。

---

## 1. 现状

### 1.1 已实现

| 模块 | 文件 | 能力 |
|---|---|---|
| 主界面 | `lzy_agentic.py` | Tkinter 三页签：对话输入 / 提示词 / 对话记录；暗色主题；单实例互斥 |
| 模型托管 | `lzy_agentic.py` | 探测 8094 → 拉起 `start_ornith.ps1` → 轮询 `/health`，300s 超时 |
| 对话引擎 | `gen_spec.py` | OpenAI 兼容 `/chat/completions`，SSE 双通道（`reasoning_content` / `content`） |
| 只读工具 | `tools.py` | `current_time` / `list_dir` / `read_file`，最多 6 轮工具循环 |
| 结构化提问 | `lzy_agentic.py` | `[[NEED_INPUT]]` + `workbench-questions` JSON → 表单对话框 → 答案回填 |
| 规划文档 | `prompt.md` | 固定七章节，`[[FINAL_DOCUMENT]]` 标记 |
| 会话落盘 | `gen_spec.py` | `sessions/*.json` + `.md`，含 history、tool_events、rounds、usage |
| 打包 | `lzy-agentic.spec` | 原 Windows PyInstaller 配置，已删除；当前无打包方案 |

### 1.2 边界

- 只能读，不能写、不能跑命令、不能联网
- 产物是规划文档，执行靠人手
- 未实现：任务执行、过程可视化、任务级告警与干预、规划与执行记录关联

---

## 2. 目标

规划由 Ornith 做，执行交给 opencode v2 的 TUI，工作台旁路观察。

```
需求 ──[Ornith 规划]──> 规划文档 ──[拉起 opencode]──> 执行会话 ──[事件流]──> 监督与告警
```

---

## 3. 架构

```
┌────────────────────── Windows · lzy-agentic ──────────────────────┐
│  ┌──────────────┐                ┌──────────────┐                 │
│  │ 规划页        │                │ 任务页        │                 │
│  │ 对话/提示词   │                │ 列表/时间线   │                 │
│  │ 对话记录      │                │ 告警/成本     │                 │
│  └──────┬───────┘                └──────┬───────┘                 │
│  ┌──────▼───────┐  ┌──────────┐  ┌──────▼───────┐  ┌───────────┐  │
│  │ gen_spec      │  │ tools.py │  │ observer     │  │ supervisor│  │
│  │ Ornith 8094   │  │ 只读工具  │  │ /api/event   │  │ 规则+告警  │  │
│  └──────┬───────┘  └──────────┘  └──────┬───────┘  └─────┬─────┘  │
│         │                               │                │        │
│         ▼                               ▼                ▼        │
│  sessions/*.json  ◄── task_id ──►  SQLite: task/event/alert       │
│                                                                   │
│  ┌──────────────────────┐                                         │
│  │ launcher              │──► 独立控制台窗口                       │
│  │ qie_ai + wsl.exe -e   │                                         │
│  └──────────────────────┘                                         │
└───────────────────────────────────────────────────────────────────┘
                                  │
┌─────────────────────────────────┼─────────────────────────────────┐
│ WSL Ubuntu-26.04                ▼                                 │
│   opencode v2 共享后台 server  ←── observer 连接                   │
│        ▲                                                          │
│   TUI 客户端                                                      │
│   qie_ai: llamacpp / strata / comfyui                             │
└───────────────────────────────────────────────────────────────────┘
```

| 层 | 归属 | 职责 | 状态 |
|---|---|---|---|
| 规划 | Ornith 8094 | 澄清需求、生成文档 | 已有 |
| 启动 | launcher | 切服务、拉起窗口 | 新增 |
| 执行 | opencode v2 | 改代码、跑命令 | 已验证 |
| 观察 | observer | 订阅事件、归并时间线 | 新增 |
| 监督 | supervisor | 规则、告警、干预 | 新增 |

---

## 4. 模块

### 4.1 保留

`gen_spec.py` 的模型调用与落盘、`tools.py`、`prompt.md`、主题与单实例逻辑。

### 4.2 改动

| 位置 | 改动 |
|---|---|
| 主窗口 | 增第四页签「任务」 |
| 底部文案 | 改为「发送到执行」按钮 |
| 规划产物 | 增加「作为任务执行」入口 |
| 会话记录 | 增 `task_id` 字段 |

### 4.3 新增

```
v2client.py    读 service.json、Basic 鉴权、请求封装
launcher.py    推理服务切换 + 启动 TUI + 会话绑定
observer.py    订阅 /api/event + 续读 + 归并
supervisor.py  规则引擎 + 告警 + 分级动作
store.py       SQLite 读写
```

Python 标准库，无第三方依赖。

---

## 5. 执行层

### 5.1 启动

```python
subprocess.Popen(
    [
        r"C:\Program Files\WSL\wsl.exe",
        "-d", "Ubuntu-26.04",
        "--cd", wsl_cwd,
        "-e", "/home/zxw/.opencode/bin/opencode",
    ],
    creationflags=subprocess.CREATE_NEW_CONSOLE,
    close_fds=True,
)
```

- 不用 `wt.exe`，参数不会传递
- 必须 `CREATE_NEW_CONSOLE`
- 参数用列表传

启动后应有两条进程：`serve --service` 与 TUI 本体。

### 5.2 服务发现与鉴权

```
~/.local/state/opencode/service.json
{ "id": "...", "version": "2.4.3", "url": "http://127.0.0.1:49374", "pid": 941, "password": "..." }
```

| 方式 | 输出 |
|---|---|
| `opencode service status` | `http://127.0.0.1:<port>` |
| 读 `service.json` | url + password，Windows 可用 `\\wsl.localhost\...` |

鉴权：HTTP Basic，用户名固定 `opencode`，密码取 `password`。

```python
auth = "Basic " + base64.b64encode(("opencode:" + password).encode()).decode()
```

一次性请求可用 `opencode api GET <path>`，自动带凭据。

### 5.3 事件

订阅 `GET /api/event`（SSE）。

| 分类 | 事件 |
|---|---|
| 生命周期 | `session.created` / `inbox.enqueued` / `inbox.delivered` / `execution.started` / `execution.succeeded` / `renamed` |
| 步骤 | `session.step.started` / `first-token` / `streamed` / `ended` |
| 推理 | `session.reasoning.started` / `delta` / `ended` |
| 文本 | `session.text.started` / `delta` / `ended` |
| 工具 | `session.tool.input.started` / `input.ended` / `called` / `progress` / `success` |
| 成本 | `session.usage.updated` |
| 其他 | `shell.created` / `form.created` / `experimental.job.updated` |

```json
{
  "id": "evt_...",
  "created": 1796198258489,
  "type": "session.execution.started",
  "location": {"directory": "/home/zxw"},
  "data": {"sessionID": "ses_..."},
  "durable": {"aggregateID": "...", "seq": 12}
}
```

`durable.seq` 用于续读；心跳为 `: heartbeat`。

### 5.4 接口

**建会话**

```http
POST /api/session
{"location": {"directory": "/tmp/proj"}}
```

其他字段名（`directory` / `cwd` / `path` / `worktree`）无效，会回落 `/home/zxw`。

**发消息**（异步，立即返回）

```http
POST /api/session/{id}/prompt
{"text": "任务", "model": {"providerID": "local-llm", "modelID": "hy4-flash-sq-128"}}
```

**读消息**

```json
{"data": [
  {"type": "user", "text": "..."},
  {"type": "assistant", "agent": "build",
   "model": {"providerID": "...", "id": "..."},
   "content": [
     {"type": "reasoning", "text": "..."},
     {"type": "text", "text": "最终回答"},
     {"type": "tool", "name": "edit",
      "state": {"status": "completed", "input": {}, "content": []},
      "time": {"created": 1, "ran": 2, "completed": 3}}
   ],
   "tokens": {}, "finish": "stop"},
  {"type": "idle", "outcome": "succeeded"}
]}
```

**其他**

| 用途 | 端点 |
|---|---|
| 会话详情 | `GET /api/session/{id}` |
| 中断 | `POST /api/session/{id}/interrupt` |
| 会话列表 | `GET /api/session` |

响应统一包 `{"data": ...}`。

### 5.5 会话绑定

```
规划文档 → task 记录 → 切服务 → 拉 TUI → 匹配新增会话 → 回填 opencode_session_id
```

匹配：启动前记录 `/api/session` 现有 id，启动后取新增且 `location.directory == task.cwd` 的会话。

---

## 6. 数据

`sessions/*.json` 保留为规划记录。执行记录入 SQLite：`%LOCALAPPDATA%\lzy-agentic\workbench.db`

```sql
task(
  id TEXT PRIMARY KEY, title TEXT, cwd TEXT, model TEXT,
  plan_path TEXT, opencode_session_id TEXT, server_url TEXT,
  inference_service TEXT, started_at TEXT, ended_at TEXT,
  status TEXT          -- running / done / failed / interrupted
)

event(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id TEXT, seq INTEGER,
  kind TEXT,           -- step / signal / cost / state
  tool TEXT, payload TEXT, ts TEXT
)

alert(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id TEXT, rule TEXT, level TEXT,
  ts TEXT, acked INTEGER DEFAULT 0
)

action(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id TEXT, kind TEXT, detail TEXT, ts TEXT
)
```

`event` 保留 30 天，`task` / `action` 永久。

---

## 7. 监督

### 7.1 规则

| 规则 | 条件 | 级别 |
|---|---|---|
| 连续失败 | 同一工具连续失败 ≥ 3 次 | 高 |
| 心跳丢失 | 无事件 ≥ 90s 且会话未结束 | 高 |
| 写越界 | 写入路径不在 `task.cwd` 之下 | 高 |
| 单步超时 | 单次工具调用 > 300s | 中 |
| 成本超阈 | 单任务 token 超预算 | 中 |
| 空转 | 连续 5 次工具调用无文件变更 | 低 |

阈值走配置文件。

### 7.2 动作

| 级别 | 能力 | 默认 |
|---|---|---|
| L0 | 记录、展示 | 开 |
| L1 | 托盘通知 + 侧栏置顶 | 开 |
| L2 | 提示词草稿，人工确认后发 | 开 |
| L3 | 自动批准白名单权限 | 关 |
| L4 | 中断 | 关 |

### 7.3 边界

- 权限确认在 TUI 内完成，工作台只提示
- L2 以上写 `action` 表
- 工作台只发消息、批权限、中断，不改会话内容

---

## 8. 模型与推理服务

```bash
qie_ai llamacpp   # 27B，重启
qie_ai strata     # Hy4-Flash SQ-128，重启
qie_ai comfyui    # ComfyUI，重启
qie_ai status     # 查看
```

| 用途 | 服务 | 模型 | 位置 |
|---|---|---|---|
| 规划 | Ornith | `ornith` | Windows 127.0.0.1:8094 |
| 执行 | strata / llamacpp | `hy4-flash-sq-128` / 27B | WSL |
| 标题摘要 | llama-helper | `qwen3-1.7b-local` | WSL 127.0.0.1:8090 |

推理机单服务，切换需重启。模型选择是任务前置步骤，不是 prompt 参数。

```
qie_ai status → 比对 → 不一致则切换 → 轮询 /v1/models 就绪 → 拉 TUI
```

服务端对未知模型名静默兜底，不报错。模型正确性以 `qie_ai status` 为准。

---

## 9. 路线

| 阶段 | 内容 | 状态 |
|---|---|---|
| M0 | 装 v2、迁配置、验证服务/鉴权/事件/启动 | 完成 |
| M1 | launcher：切服务 + 选目录 + 拉窗口 + task 落库 | 待做 |
| M2 | observer：订阅事件 + 时间线页签 | 待做 |
| M3 | supervisor：规则 + 告警面板 | 待做 |
| M4 | 干预：L2 草稿、L3 白名单、L4 中断 + 审计 | 待做 |

---

## 10. 验证结果

| 项 | 结果 |
|---|---|
| v2 安装 | 2.4.3，`~/.opencode/bin/opencode` |
| 配置迁移 | `opencode.jsonc` / `AGENTS.md` / `tools.md` 可用 |
| 服务发现 | `service status` 返回 URL；`service.json` 含 password |
| 鉴权 | Basic，用户名 `opencode` |
| Windows 访问 | 读 `\\wsl.localhost\...\service.json`，`/api/info` 返回 200 |
| 建会话 | `location.directory` 生效 |
| 发任务 | 顶层 `text` + `model` |
| 事件流 | `/api/event`，20+ 类型，带 `durable.seq` |
| TUI 启动 | `wsl.exe -e` + `CREATE_NEW_CONSOLE`，进程独立存活 |
| skills | `skills` 数组格式；superpowers 13 个技能索引并可调用 |
| 真实改文件 | 4 轮工具调用写入 `main.py`，`outcome=succeeded`，13 秒 |

遗留：

| 项 | 说明 |
|---|---|
| `/api/skill` | 只返回内置技能，判断加载看日志或直接调用 |
| 权限 | 当前全放行 |
| 中断 | 快任务返回 `interrupted:false` |
| 多窗口并行 | 共享 server 单例，需 `--standalone`，未验证 |
| free 模型 | 未测，不纳入 |

---

## 11. 风险

| 风险 | 应对 |
|---|---|
| v2 接口变动 | 端点集中在 `v2client.py` |
| 推理机切换有重启成本 | 任务开始前一次性切好 |
| 模型名兜底 | 以 `qie_ai status` 为准 |
| 共享 server 单例 | 并行任务用 `--standalone` |
| WSL 冷启动 | 启动前探活并提示 |
| 事件量大 | 只落四类，payload 截断 |
| 路径含空格 | 参数数组传参 |

---

## 12. 界面衔接

```
[对话输入] [提示词] [对话记录] [任务]
                                  ├─ 任务卡片：标题 / 模型 / 目录 / 服务 / 状态 / 耗时
                                  ├─ 时间线：step · tool · cost
                                  └─ 告警区
```

规划完成后，「对话记录」页出现「发送到执行」：写入任务描述 → 选目录与模型 → 切服务 → 拉窗口。原有「复制结果」「保存为 Markdown」保留。
