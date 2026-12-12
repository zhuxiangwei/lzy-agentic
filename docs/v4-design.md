# lzy-agentic v4 总设计

> 日期：2026-12-11
> 仓库：https://github.com/zhuxiangwei/lzy-agentic.git
> 状态：**已进入实施**（后端 `backend/`、前端 `web/`、Tauri 2 Shell `gui/` 均已落地）
> 权威文档：本文汇总并取代 `web-ui-feasibility.md`、`browser-shell-research.md`、`infrastructure-module.md` 的决策；细节可回看这些文档。
> 实现核对：2026-12-12 完成 211 项代码核对与文档审计（`audit/requirements-audit.md`、`audit/docs-audit.md`），存在未完成项，开发冻结待修复。
> 维护原则：**覆盖式更新，不追加**。文档永远只保留当前现状，变更直接改写原文、不叠加"变更记录/历史版本"章节；演进过程交给 git 历史追溯，避免文档膨胀失真。

---

## 1. 项目定位与总体架构

`lzy-agentic` 是一个运行在 WSL 中的**可自我编程的应用平台**：壳子提供运行时，控制台把需求转成任务书并组织多模型按流水线协作，能力集合由后端提供，四个业务入口（工具箱 / 自动化 / 档案库 / 保险柜）提供骨架与构建引导。控制台是引擎本体，不是产物化模块。详见 [平台架构](platform-architecture.md)。

```
Windows 侧
  └─ Tauri 2 Shell（系统 WebView2；可打包 Linux/macOS）
       └─ http://127.0.0.1:<port>  ──► WSL 后端服务（Python）
                                        ├─ HTTP：任务/工具箱 CRUD、档案库、保险柜入口、文件选择器、URL 登记
                                        ├─ WebSocket（主通道）：实时事件 + 控制命令
                                        ├─ 状态机 + 流水线产物 + git 痕迹数据库 + SQLite 索引
                                        ├─ 模型适配层：qie-ai 底座切换、opencode 内外网 provider + 模型调用、Windows 部署按需启停
                                        └─ start.sh：环境自检 → 后台启动服务 → 等待就绪 → 拉起 Shell
```

### 1.1 平台与交付

- 后端仅支持 WSL/Linux；Windows 环境检测直接拒绝运行。
- 后端源码运行，**不做二进制打包**。
- 依赖采用**全局安装、不建虚拟环境**，沿用当前 WSL 用户级 site：`pip install --user fastapi uvicorn`；不建 venv、不装 `python-multipart`（无文件上传）。现有 `websockets` 在用户 site，`jinja2` 来自系统包。依赖清单不单独维护（无 requirements 文件），以本节描述为准，目标机一次性装好即可。
- 前端是浏览器页面；Windows 额外打包 **Tauri 2 Shell** 管理窗口生命周期（已出 msi / nsis），普通浏览器兜底。
- Tauri 2 用系统 WebView2 / WKWebView / WebKitGTK，同一套前端代码打包 Windows / Linux / macOS。

### 1.2 运行环境核实结果

| 项 | 结果 |
|---|---|
| Windows 访问 WSL 服务 | `127.0.0.1:49374` → 401；NAT 模式 localhost 转发已生效 |
| WSL | Python 3.14.4、pip 25.1.1；有 `jinja2`、`websockets`，无 FastAPI/Flask/aiohttp；Node 22 / npm 9 |
| qie-ai | `qie_ai status` 正常；底座 `llamacpp` active，conflicts 为空。该状态只反映底座/端口/单元，**不含推理忙闲信息**。各底座 enabled/active 随切换变化，不作配置基线。推理机是独立主机 `faex1`（`192.168.3.123`）；可用性判定以 `qie_ai status` 能否返回为准（§9.2），不做执行前空闲判定 |
| Windows WebView2 | 已安装，版本 `158.0.4370.61` |

模型服务不做启动预检：执行期按需重启/切换（§7 执行确认），失败即报错并终止任务。

---

## 2. Web 前端：五个一级入口 + 全局设定

四个业务入口是**预设应用入口**：代码只提供骨架与构建引导，真实内容由用户通过控制台跑任务产出（见 [平台架构](platform-architecture.md)）。

- **控制台**：任务列表（标题、类型、状态、创建时间、更新时间）、五步向导、任务详情（时间线、MD 产物、审核报告、人工介入）。**这是执行引擎本体，不走产物化**。
- **工具箱**：11 个分类，登记路径与参数、安装检测、升级维护、数据清理、操作日志，详见第 10 节。
- **自动化**：条件触发规则 → 生成不启动的任务，人工批准执行；详见 [自动化规则引擎设计](automation-rules-design.md)。
- **档案库**：骨架（导入目录 / 构建入口 / 产物容器 / 版本列表）+ AI 任务产出的内容；代码不做任何视图渲染与关联推断；只读，不做任何 git 写操作；详见 [自动化规则引擎设计](automation-rules-design.md) §5。
- **保险柜**：存放用户名密码、密钥文件等敏感信息，**当前仅预留入口，暂不做方案**；存储、加密、访问控制等细节后续细化（见 §14）。**不接入 AI 流水线**。

### 2.1 全局设定：引擎

UI 顶栏右侧常驻一个全局切换项「引擎」，与状态芯片同排，二选一，是**全局设定**（不是每任务设定），决定所有新建 opencode 会话走哪套 provider。切换控件由「引擎」标签 + `lan-llm` / `wan-llm` 两枚按钮组成，按钮上只显示 provider 标识，不重复内网/外网字样，也不再附带"仅新会话生效"之类的说明文字：

- **`lan-llm`**（默认，内网）：`http://192.168.3.123:8080/v1`，在家/局域网内使用，低延迟。
- **`wan-llm`**（外网）：`https://dashenzhiyan.com/v1`，外出/公网使用，约 1 Mbps。

选择结果写入全局配置，后端据此拼接模型 id 的 provider 前缀（`<provider>/<modelID>`，见 §5）；两套 provider 的模型清单一致，切换网络不改模型名后半段。**生效规则**：只对切换后新建的会话生效；正在执行的会话仍用切换前的 provider，不被打断（每任务新会话、失败重跑也新会话，见 §8）。因全局单任务 worker 串行，同一时刻只有一个会话在跑，切换网络不会造成两个会话混用不同 provider。

---

## 3. 任务向导

| 步骤 | 内容 | 产物 |
|---|---|---|
| 1 | 选择任务类型：需求分析 / 方案调研 / 系统运维 / **代码编写** / 项目测试 / 资料审核；**同一步内选择流水线**，默认值按类型带出（见 [pipelines §5.1](pipelines.md)），可自行改选 | `meta.yaml` 的 `task_type`、`pipeline` |
| 2 | **必须**选择项目文件夹作为工作目录；支持多选，第一个为主工作目录，其余只读参考；未指定则阻止下一步。主目录非 git 仓库时自动 `git init` 建本地仓库（不联网、不建远端）；worktree 分支在**提交任务时建立**，本步仅选定与校验目录（见 §4.1） | `00-task-setup.md` |
| 3 | 填写任务设定：仅补充 opencode 的额外设定，不覆盖全局；「引擎」是全局设定（§2.1），不在此处重复选择 | `00-task-setup.md` 补充段 |
| 4 | 输入文字 + 任意数量附件（图片、视频等） | `inputs/`、`inputs/manifest.md` |
| 5 | 提交任务，任务书由流水线的步骤 A 生成（Ornith）；本步只收集输入，不生成任务书 | `meta.yaml`、`inputs/` |

> 步骤 1 的流水线选择是**当前未实现的新增需求**（见 §7.0）。实现前，`task_type` 直接决定提示词，不记录 `pipeline` 字段。

### 3.1 路径与附件

- 后端提供只读 File Explorer：`GET /api/fs/browse?path=...&scope=...`，前端做面包屑、目录列表、多选。**只有选择能力**——无创建/复制/写入、无右键菜单、无导航快捷键，响应较久时显示加载动画。
- **两种 scope**（白名单写死，不做配置；校验前先 `resolve`，再按前缀比较，`..` 与符号链接逃逸因此被挡）：
  - `scope=attachment`（任务附件/工作目录）：仅 WSL `$HOME`（`/home/<user>`）与 Windows `%USERPROFILE%`（映射为 `/mnt/c/Users/<user>`）
  - `scope=tool`（工具登记路径）：Windows **固定磁盘**（按 DriveType=3 判定，排除 USB/网络/光盘，缓存 5 分钟）映射的 `/mnt/<盘符>` + WSL `PATH` 中的绝对目录
- 多选/单选：任务附件**可多选**，工具登记路径**单选**。
- `task.cwd` 必须是用户选定的项目文件夹；产物目录永远不作为工作目录。
- **不做文件上传，不设大小上限**。附件只通过内置文件管理器多选文件/目录、粘贴 URL 三种方式加入。本地文件传绝对路径登记进 `manifest.md`；**URL 原样登记进 `manifest.md`（类型/地址/备注），后端不下载正文**——任务书只依据一手材料（需求文字 + 本地路径清单）规划，不引入 URL 抓取来的二手内容。

---

## 4. 任务目录、产物与 git 痕迹数据库

产物目录：`<worktree>/.lzy-agentic/tasks/<task_id>/`，即任务 worktree 分支内的隐藏目录（见 §4.1），使流水线流转件与代码改动同处一个分支、同一条 commit 线，审核模型可直接读取代码与产物，opencode 执行结果也落在同一上下文。任务运行期承载流转件；任务完成后的归档（交付、删流转件、合并、推送、释放）是**人工发起的独立流程**（见 §4.2），不属于任务自动流程。

```
<worktree>/.lzy-agentic/tasks/<task_id>/
├── meta.yaml
├── 00-task-setup.md
├── 01-taskbook.md              # 任务书：Ornith 与人工均就地改写
├── 01-taskbook-review.md
├── inputs/
│   ├── manifest.md
│   └── <附件>
├── 10-plan-hy4flash.md         # 方案 A
├── 11-plan-qwen4.md            # 方案 B
├── 12-plan-merged.md           # 融合方案书
├── 12-verdict.yaml             # C 融合判定（独立短文件，§6）
├── 13-confirm-hy4flash.md      # A 复核融合方案
├── 14-confirm-qwen4.md         # B 复核融合方案
├── 20-execution.md             # 执行产物：修正轮就地改写
├── 21-review-qwen4.md
├── 22-review-inkling.md
├── 30-final-review-27b.md
└── 90-report.md
```

### 4.1 git worktree 痕迹数据库（最高优先级原则）

**git 历史是流水线的事实来源与痕迹数据库，优先级高于 SQLite；MD 是当前快照，SQLite 只做查询索引。** 凡能用 git 记录的，一律记录，贯穿任务书、方案书、执行与审核全流程。

**单仓库 + 任务 worktree 分支**：

- 前提：`task.cwd` 应是 git 仓库；向导第 2 步若为普通目录则自动 `git init` 建本地仓库（纯本地、不配远端），随后做一次初始提交（空仓库无法建 worktree），再开始任务。此初始化写入 `.git/` 是任务前提，不视为污染。无远端仓库开任务时 UI 显示一行风险提示（痕迹仅本地保存，丢失风险自负），不阻断流程。
- **worktree 在提交任务时建立**：向导第 2 步仅选定并校验工作目录（必填、多选），提交任务（`POST /api/tasks`）时记录原分支与时间戳，用 `git worktree add` 检出专用分支 `lzy/<task_id>`；此后流水线全程在该 worktree 内进行（任务书也写在此 worktree 的产物目录），**用户主目录与 HEAD 完全不动**。
- 产物目录 `<worktree>/.lzy-agentic/tasks/<task_id>/` 是分支内的普通文件夹；代码改动与 MD 产物**在同一个分支、同一条 commit 线上**演进。
- 前置校验**从拉取开始**：有远端时先 `git fetch` 拉最新（只读），无远端则跳过；基于最新基线建 worktree 分支；`fetch` 时间、工作区检查时间、分支创建时间、原分支名均记时间戳备查，形成开工审计链。

**提交与留痕**：

- 每一步模型调用或人工改动落盘后立即 commit（代码 + 产物在同一 commit 或相邻 commit，同一条线），message 含 `step`、`model`、`verdict`、轮次（如 `revise#2`）；`step.commit_sha` 记录该步提交。
- 关键里程碑用 **tag** 固定，命名空间为 `lzy/<task_id>/<tag>`（避免多任务重名覆盖）：`taskbook-generated`、`taskbook-confirmed`、`plan-merged`、`plan-accepted`、`executed`、`execution-revised#N`、`review-c-passed`、`final-reviewed`。tag 是痕迹的永久锚点，删分支也不删 tag，commit 通过 tag 仍可达。
- 任务书（两版）与执行产物（多轮修正）就地改写同一文件、路径不变，靠 tag 与 commit 序号保留全部版本；审核基于 git log / diff 判断，不看当前快照。
- 人工改动产物或代码后更新 `artifact.sha256` 与 step 记录。

### 4.2 任务归档（人工发起，不属自动流程）

**自动流程到 27b 终审产物输出即结束**。交付成果、删流转件、合并分支、推送、删除 worktree 等归档动作**由用户手动点击"归档任务"发起**，系统不自动执行；用户不发起则任务停留于终审产物状态，任务本身已结束。

发起归档后按序执行：

1. **交付**：把成果文档（`90-report.md`、终审结论等沉淀物）从产物目录交付到项目文档体系 `docs/tasks/<task_id>/`；任务书、双方案、中间审核报告等过程件**不交付**，其价值由 git 历史承载。
2. **删流转件**：工作区产物目录 `.lzy-agentic/` 删除——删的是工作副本，痕迹仍在 commit / tag 里。
3. **合并（squash）**：把 `lzy/<task_id>` 用 `git merge --squash` 压成**单个 commit** 合回原分支，不让任务过程 commit 污染主干历史；交付文档随该 commit 进项目文档体系，产物目录已删不进主干。
4. **推送**：有远端则把任务分支连同全部 `lzy/<task_id>/*` tag 推到远端，远端分支保留不自动删除；无远端则跳过，痕迹留本地分支 + tag，日后可自行补推。
5. **释放**：痕迹落定后删除本地 worktree 与本地任务分支，释放磁盘。

- **合并冲突**：变数大，归档失败，由发起归档的人自行处理，不纳入任务流程的终止语义。
- **远端任务分支的删除时机**由用户自行判断（回溯、对比、长期留档等），系统始终保留远端分支与 tag；用户日后删分支时 tag 仍锚定 commit 可达。
- 合并、推送、删分支动作记入操作日志。

---

## 5. 模型与调度

四模型在 opencode 中有两套平行 provider，模型名后半段相同：`lan-llm`（内网 `http://192.168.3.123:8080/v1`，低延迟）与 `wan-llm`（外网 `https://dashenzhiyan.com/v1`，~1 Mbps）。调用标识的 provider 前缀由**全局设定「引擎」**决定，表中记为 `<provider>`。

| 角色 | 模型 | 模型 ID（后段） | qie-ai 底座 | 生命周期 |
|---|---|---|---|---|
| 任务书生成 + 就地审核 | Ornith | Windows 侧直接调用 | 同部署按需启停 | 任务书确认后立即停止 |
| 方案 A / 执行 A / 审核 B | Hy4-Flash | `<provider>/hy4-flash-sq-128` | `strata hy4` | 串行切换 |
| 方案 B / 就地修正 B / 复核 B | Qwen4 35B A3B | `<provider>/Qwen4-35B-A3B-BF16` | `llamacpp` | 串行切换 |
| 方案 C 融合 / 复核 C | Inkling 2 Mini | `<provider>/inkling-2-mini-sq-20` | `strata inkling` | 串行切换 |
| 终审 D | Qwen3.8 27B | `<provider>/Qwen3.8-27B-UD-Q8_K_XL` | `llamacpp` | 串行切换 |

`<provider>` = 全局设定值 `lan-llm`（内网，默认）或 `wan-llm`（外网）；两套 provider 的模型清单一致，切换网络不改模型名后半段，只换前缀。切底座（`qie_ai`）后模型名后半段按表切换到目标底座承载的模型，前缀保持不变——两套 provider 都要能对应到该模型。

调度约束：

- 全局单任务队列，不并发；底座只用 `llamacpp` / `strata hy4` / `strata inkling`，`qie_ai` 只切底座，模型由 opencode 的 `providerID/modelID` 指定。每次模型调用显式携带模型标识：`providerID` 取全局设定「引擎」（`lan-llm` / `wan-llm`），`modelID` 随步骤取对应底座承载的模型（A=hy4-flash-sq-128、B=Qwen4-35B-A3B-BF16、C=inkling-2-mini-sq-20、D=Qwen3.8-27B-UD-Q8_K_XL），配对见上表。
- **底座切换是独立串行步骤**：`qie_ai` 切换经局域网 `:8099` 由后端直接发起，**不经 opencode 会话**；四底座互斥，每次切换 = 改自启 + 整机重启（物理耗时 27–55 s，含服务加载，实际耗时不固定）。切换期间不发起其他调用，**必须等目标底座 active 且推理端口就绪才继续下一步**。
  - 超时口径（`models.py` 常量 `SWITCH_TIMEOUT = 300` 秒）：命令等待与就绪轮询共用该值。切换命令因整机重启可能超时不返回，**命令超时不判失败**，转由就绪轮询判定；只有轮询也超过 300 s 仍未就绪才算切换失败（流水线置 aborted）。就绪检查以 `qie_ai status` 的 `units[目标].active == active` 且 `ports.8080 == true` 为准。
- 每次调用前写 `step` 记录，调用后写产物路径与判定；Windows 部署启停封装为统一接口，异常也必须停止。
- 模型标识、底座映射、启停命令、超时**集中定义在专用模块并写死**（`models.py` / `ornith.py` / `pipeline.py` 常量），不引入配置文件——单用户定制产品，写死即定稿口径。
- **Ornith 部署**：`C:\local-desk\start_ornith.ps1`，`llama-server.exe` + param 参数 + 参数数组 + 前台运行，端口 8094，默认 `--host 127.0.0.1`。从 WSL 调用须改写为 `0.0.0.0` 或网关 IP，后台启动 + 轮询 `/health` + 用完停止。
  - 超时口径（`ornith.py`）：启动脚本命令 30 s（仅拉起后台进程）、就绪轮询 180 s、停止命令 30 s（失败不阻断）、调用 `chat` 3600 s（与 opencode 模型调用超时一致）。这些是进程管理/推理耗时，与底座切换的 `SWITCH_TIMEOUT` 相互独立。
- **不涉及视觉模型**：Ornith 为纯文本（无 mmproj、无 `--mmproj`，架构 `qwen35moe`），附件图片/视频只登记路径，不做视觉解析。

### 5.1 Ornith 任务书专用配置

Ornith 仅用于任务书生成 + 就地审核，确认后即释放，按高质量优先配置：

- **上下文 64K**：`-Context 65536`，覆盖需求 + 附件摘要 + 任务书正文。
- **思考默认开启**：`--reasoning on` + `--reasoning-effort xhigh` + `--reasoning-budget 16384`（`-ReasoningBudget` 可调），保证两轮深度思考；`--reasoning-format deepseek` 把思考分离到 `reasoning_content`，不混入 MD 正文。
- **输出上限 24576**（`-MaxOutput` 可调），覆盖思考 + 正文；审核轮输出短，可在 API 请求体单独传 `max_tokens` 调低，不改进程。
- 参数集中在 `start_ornith.ps1` 与配置项，不写死在流程代码里。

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

- `PASS` 无问题；`MINOR` 有建议但不阻塞，其建议由终审模型汇总进 `30-final-review-27b.md`，作为最终报告的一部分供人工参考（即「MINOR 待办」）。
- `MAJOR` / `REJECT` / `blocking: true`：阻塞，按流水线规则处理，不做模型间仲裁；**该规则适用于步骤 A/B/C，终审 D 例外**（见 §7 步骤 D）。
- `divergence: major`：两份方案严重分歧，融合步骤据此终止任务。
- **判定载体**：判定结构通常写在评审产物正文末尾；**C 融合步骤例外**——其方案正文较长，模型常在长文末尾漏写 YAML，故改为写入独立短文件 `12-verdict.yaml`，后端解析时优先读该文件、缺失才回退 `12-plan-merged.md` 正文（§7 步骤 B）。其他步骤仍在各自产物正文末尾给出判定。
- 解析失败、字段缺失、结论矛盾一律按阻塞处理，终止任务；**终审 D 例外**：其结构解析失败不影响任务完成，报告正文照常保留。

---

## 7. 核心流水线

### 7.0 流水线抽象与选线

流水线的**定义与拓扑见 [流水线抽象](pipelines.md)**（唯一权威，本节不重复）。本节只记录实现现状与差距：

| 项 | 现状 |
|---|---|
| 流水线定义 | 已在 `pipelines.md` 定稿：接力迭代 / AB 赛马 / 圆桌会议（未实现） |
| 用户选线 | **未实现**——向导缺选线步骤，`task_type` 直接决定提示词 |
| 默认流水线映射 | **未实现**——映射表见 pipelines §5.1 |
| 当前实际执行 | 固定步骤链（见下），是「AB 赛马（方案）+ 接力迭代（执行审核）」的串接，但两个抽象未显式化 |

**重构方向**（不推翻重写）：把下方固定步骤链抽象为「拓扑 + 模型分配 + 终止条件」，任务只声明"用哪条流水线 + 投喂什么关键词"。现有 A/B/C/D 分工、判定协议、git 痕迹、worktree、人工确认点全部保留。

---

任务是一条**有序流水线**：每一环以上一环的产物为输入，产出本环产物，文件即接口、就地改写、git 留痕。任一环阻塞或不被接受，任务即**终止**（`aborted`），不自动重试、不进归档，后续由人工自行收拾。四模型贯穿始终：A = hy4flash，B = qwen4 35b，C = inkling，D = qwen 3.8 27b。下文 tag 名均按 §4.1 自动加 `lzy/<task_id>/` 前缀。**六种任务类型当前共享本步骤链，差异仅体现在各步提示词**——这是待重构的现状，目标态见 §7.0；`task_type` 现阶段是元数据与提示词选择依据。

```
任务书(Ornith) → 方案书(A、B 出双案 → C 融合 → A、B 复核)
              → 执行(A 执行 → B 审核/修正 → C 复核)
              → 终审(D 输出) → 任务结束 done
任一阻塞/不接受 → aborted（不归档）
任务结束后，用户可手动发起归档（§4.2）
```

**执行确认与资源获取**：用户点击「生成任务书 / 开始执行」时，前端弹确认框——「将切换/重启所需模型服务并占用推理资源，是否确定进入执行？」；确认才发起流水线，取消则不发起。进入执行后按步骤切换/重启所需模型服务（`qie_ai` 底座切换含整机重启、Ornith 按需启停），**资源获取由重启机制保证，不做事前空闲判定**（原 §9.2.1 已移除）。运行期失败按**可感知边界**处理：Ornith（助手模型）与底座切换（`qie_ai`）由后端直接调用、直接感知——Ornith 启停失败/调用失败/返回 `tool_calls`、底座切换失败 → 前端弹错误，任务按 §7.1 置 `aborted`；A–D 四个流水线模型经 opencode 调用，后端**不直接感知**其背后的模型服务，只处理 opencode 的返回——opencode 报错（会话/请求失败、错误事件、错误码）即视为该步失败 → 前端弹错误，任务置 `aborted`。

### 步骤 A：任务书

- **输入**：需求文字 + 附件清单 + 项目目录。
- **产出**：Ornith 生成任务书 → `01-taskbook.md`（就地写入），打 tag `taskbook-generated`；审核结果写 `01-taskbook-review.md`。
- **任务书确认**：展示任务书供用户编辑，**编辑即确认，无驳回**；确认后打 tag `taskbook-confirmed`（同一文件的确认版，非 review 产物）并进入步骤 B。
- **任务书审核阻塞**：属**模型交互**——Ornith 以结构化提问请求补充信息，前端弹列表框（见 §7.2），用户回答后 Ornith 就地改写并重审；非人工审核阻塞。极端无法继续时终止任务。

### 步骤 B：方案流水线（全部六种任务类型）

1. **A、B 出双方案**：输入 `01-taskbook.md`（确认版），A、B 各自产出 `10-plan-hy4flash.md`、`11-plan-qwen4.md`。
2. **C 融合**：输入两份方案书，C 审核并产出唯一 `12-plan-merged.md`，判定另写独立短文件 `12-verdict.yaml`（§6）；打 tag `plan-merged`；判定 `divergence: major` 或阻塞则**终止任务**。
3. **A、B 复核接受度**：输入 `12-plan-merged.md`，A、B 各自产出 `13-confirm-hy4flash.md`、`14-confirm-qwen4.md`；任一不接受则**终止任务**，均接受则打 tag `plan-accepted` 并进入步骤 C。

### 步骤 C：执行流水线

1. **A 执行**：输入 `12-plan-merged.md` + 代码仓库，A 在任务 worktree 执行并产出 `20-execution.md`；代码改动与产物在同一分支提交，tag `executed`。
2. **B 审核 / 就地修正**：输入 `20-execution.md` + 其 git diff，B 产出 `21-review-qwen4.md`。
   - 无问题：直接进入第 3 步。
   - 有问题：B 就地改写 `20-execution.md` 并提交（信息标注 `revise#N`），保留前后差异供 C 复核。
3. **C 复核**：输入修正后的 `20-execution.md` + 其 git diff，C 产出 `22-review-inkling.md`，打 tag `review-c-passed`；到位则进入步骤 D，否则写 `90-report.md` **终止任务**。

### 步骤 D：终审流水线

1. **D 终审**：输入 `20-execution.md` + `21-review-qwen4.md` + `22-review-inkling.md` + 全流程 git 历史，D 产出 `30-final-review-27b.md`，打 tag `final-reviewed`。
2. **终审只是报告输出**：终审产物即最终结果，其 `verdict`（含 PASS/MINOR/MAJOR/REJECT）仅写入报告供人工参考，**不触发任何后续流程**——不终止、不返工、不进入人工评价；终审结构解析失败也不影响任务完成。输出后任务 `done`，归档（交付/合并/推送/释放）是人工发起的独立流程（§4.2）。
3. **MINOR 待办**：各环节产生的 `MINOR` 建议由终审模型汇总进 `30-final-review-27b.md`，作为最终报告的一部分；不另生成 `90-report.md`。

### 7.1 状态机

`draft`（向导：选目录 → 填设定/附件，提交时建 worktree）→ `taskbook_review`（流水线步骤 A：生成+确认任务书）→ `plan_dual` → `plan_merge` → `plan_confirm` → `execution_A` → `review_B` →（`revise_B` → `review_C`）→ `final_review_D` → `done` / `aborted`。

`revise_B` 表示 B 就地改写 `20-execution.md` 的修正轮（产物路径不变）。**终止点**（→ `aborted`）：任务书审核极端阻塞、融合终止、复核不接受、C 复核不通过、步骤 A/B/C 判定解析失败（终审 D 除外）；终止任务不进归档，后续人工自行收拾。**人工断点**：任务书确认（编辑即确认、无驳回）、模型提问（§7.2）。**归档不在状态机内**，由用户手动发起（§4.2）。每步产物与状态落库；**失败不续跑会话，直接在新建会话中重跑该任务**（§8）。

### 7.2 模型提问对话框与工具请求

**对话框形态**：统一为**列表框**——列出模型给出的若干选项（每项含 `label` + `description`），底部附一条"自定义回答"输入框；用户选一项或直接填自定义回答，回传给模型继续。

**多问串行**：模型一次给出多个提问（Ornith 最多 3 问）时，列表框逐问串行展示——一次只呈现一问，回答提交后呈现下一问，全部回答完毕再继续流程。

**opencode 执行期的模型提问**：opencode 原生带 `question` 工具，协议为 `question.asked` 事件 + `question/{requestID}/reply` 回复 API（详见 §8），结构含 `custom?` 字段直接支持自定义回答，与列表框一一对应。链路：opencode 发出 `question.asked` → 后端经 WS 推 Web 列表框 → 用户选择/自定义 → 调 reply API → opencode 继续。不另造提问机制，只做协议到 WS 的桥接。

**Ornith 的任务书提问**：Ornith 经 OpenAI 兼容 API 直接调用、不经 opencode；任务书生成/审核阶段需要用户补充信息时，由提示词约定其输出结构化 `questions`，后端解析后推 WS 弹同一套列表框，用户回答作为补充输入重新调用，**就地改写 `01-taskbook.md` 并重审**。

**Ornith 的工具请求**：任务书阶段只需要需求文字 + 附件清单，**不传 tools 定义**，从源头禁止工具请求；若模型仍返回 `tool_calls` 或格式异常，按阻塞终止任务——绝不执行工具、绝不提权。执行期真实工具能力只属于 opencode，受其 permission 白名单约束。

---

## 8. 后端服务与通信

- **技术选型**：Python FastAPI + uvicorn；原生 HTML/JS 前端，无构建步骤；不采用 Node 作主体后端。
- **分工**：HTTP 负责 CRUD、文件选择器、URL 登记、静态页（无文件上传端点）；WebSocket 负责实时事件（步骤开始/结束、当前模型、产物路径、判定、错误、终止通知、模型提问列表框）与控制命令（确认任务书、提问回答、终止、发起归档）。事件结构 `{type, task_id, step, model, level, message, artifact, verdict, ts}`。
- **提问回答的转发关系**：用户在 Web 列表框作答 → WS 控制命令把答案送到后端 → 后端调用 opencode HTTP API 的 `question/{requestID}/reply` 回复 opencode。WS 只负责"前端到后端"这段，reply API 负责"后端到 opencode"那段，二者是上下游、不是两套机制；Ornith 的提问没有 reply API，用户答案作为补充输入重新调用 Ornith（§7.2）。
- 后台单任务 worker，HTTP 请求不同步等待模型；状态每步落库，页面刷新重连并回放。
- **失败即人工介入**：流水线任一步阻塞即置 `aborted`，**不自动重试、不做状态机续跑**——当前不实现复杂的失败恢复。`sessionID` 只记入 step 记录备查，不作为恢复依据。人工处理方式：看审核报告与 git 痕迹，然后终止、删除或重建任务。
- **opencode 无头运行**：全局常驻 `opencode serve --service`（启动时拉起、不随任务起停），后端经 opencode HTTP API（与 `@opencode-ai/sdk` 等价语义，Python 侧直连）订阅事件流、发送指令；opencode 的 TUI **不呈现**（Tauri Shell 内只有 WebView，无终端通道）。**不用 `opencode run`**——一次性跑完遇 question 无人应答会卡死/失败；也不传 opencode 的 `--worktree` 参数，避免与本方案 worktree 嵌套。
- **每任务新会话（原则）**：每个任务用 opencode HTTP API `POST /session` 新建独立会话，指定本方案的 worktree 目录为工作目录；会话之间隔离、不复用，避免任务间干扰。后端单任务 worker 保证同一时刻只有一个会话在调用推理机，不违背模型串行约束。任务结束/中止时用 `POST /session/{id}/abort` 收尾（若仍在跑）。`sessionID` 只记入 step 记录备查，不作为恢复依据。
- **question 桥接**（协议对齐 `@opencode-ai/sdk` v2.4.5，后端经 HTTP API 实现）：opencode 自带 question 协议——事件 `question.asked` / `question.replied` / `question.rejected`，结构含 `question`、`header`、`options[{label,description}]`、`multiple?`、`custom?`（`custom` 即"自定义回答"）；后端收到 `question.asked` 经 WS 推 Web 列表框，用户答完调 `POST /api/session/{sessionID}/question/{requestID}/reply`（或 `/reject`），opencode 继续。§7.2 的列表框直接使用此协议，不另造机制。

### 8.1 安全与端口

- 只绑定 `127.0.0.1`，不监听 `0.0.0.0`。
- **token 必填**：固定值写入配置、可自行修改；前端 URL 参数传入；`/api/*` 与 WS 全部校验（静态页与根路径豁免：页面本身无敏感数据，token 由页面携带后才可调用 API/WS）。
- 端口固定（默认 `8765`），避开 49374 / 8090 / 8094。前端断开不等于任务终止，重开页面恢复接管。
- 未来可经 SSH 隧道 + nginx 反向代理发布公网，TLS 由 nginx 终止，后端仍只监听本地并保留 token 校验。

---

### 8.2 接口一览（实现口径）

> 路径中的 `{id}` 为 `{task_id}` / `{tool_id}` / `{sid}` / `{link_id}` 的简写，实际参数名以代码为准；`?scope=` 等查询参数按需附加。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查（带 token） |
| GET | `/api/status` | 运行状态芯片：qie 可用、opencode 服务正常、流水线忙闲 |
| GET/PUT | `/api/settings` | 运行时设定（引擎 lan-llm / wan-llm），持久化 `settings.json` |
| GET/POST | `/api/tasks` | 任务列表 / 创建（建 worktree、落 inputs、登记附件） |
| GET/DELETE | `/api/tasks/{id}` | 任务详情（含 steps/artifacts/events）/ 删除（清 worktree 与分支，tag 保留） |
| GET | `/api/tasks/{id}/status` | 只读查询任务状态（轮询兜底） |
| POST | `/api/tasks/{id}/status` | 更新状态 |
| POST | `/api/tasks/{id}/taskbook` | 生成任务书（Ornith） |
| POST | `/api/tasks/{id}/archive` | 人工归档：交付→删流转件→squash 合并→推送→释放 |
| GET | `/api/tasks/{id}/artifact` | 取产物正文 |
| GET | `/api/fs/browse?scope=` | 只读文件浏览（白名单 + 拒绝 `..`/符号链接逃逸）。`scope=attachment` 限个人目录（任务附件/工作目录）；`scope=tool` 开放 Windows 固定磁盘 + WSL PATH（工具登记） |
| GET/POST | `/api/infra/tools` | 工具列表 / 登记 |
| PUT/DELETE | `/api/infra/tools/{id}` | 修改 / 删除 |
| POST | `/api/infra/tools/{id}/check`、`/upgrade`、`/cleanup/preview`、`/cleanup/execute` | 检测 / 升级 / 清理预览 / 清理执行 |
| GET | `/api/infra/export` | 导出工具登记为 JSON |
| POST | `/api/infra/import` | 导入工具登记（按 id 更新或新建，不执行命令） |
| GET | `/api/infra/actions` | 操作日志 |
| GET/POST | `/api/archive/sources` | 档案源列表 / 导入目录（读 remote、统计规模） |
| DELETE | `/api/archive/sources/{sid}` | 移除档案源（仅解除关联，不删磁盘文件） |
| GET | `/api/archive/sources/{sid}/tree` | 扫描目录树（含 git status 修改标记，`depth` 控制层数） |
| GET | `/api/archive/context` | 给 AI 任务的分析素材（档案源事实清单，无任何推断） |
| POST | `/api/archive/refresh` | 刷新各仓库修改状态（清缓存重扫） |
| GET | `/api/artifacts/{module}` | 模块产物版本列表（不含 HTML 正文） |
| POST | `/api/artifacts/{module}` | 提交产物草稿（html + data + prompt） |
| GET | `/api/artifacts/{module}/published` | 返回可加载的 HTML（注入 `window.__LZY_DATA__` + CSP） |
| POST | `/api/artifacts/{module}/{id}/publish` | 发布产物（旧 published 转 archived） |
| DELETE | `/api/artifacts/{module}/{id}` | 删除产物草稿（已发布版本不可删） |
| POST | `/api/shutdown` | 停止后端（壳子"退出并停止后端"调用） |
| WS | `/ws` | 事件推送 + 控制命令（abort/archive/confirm_taskbook/answer_question） |

---

## 9. 启动、自检与 Shell

### 9.1 启动链路

`start.sh` 手动执行：

1. 环境自检（两项）：qie-ai 可用（`qie_ai status` 能返回）、opencode serve 正常（未运行先拉起）。
2. 不满足：中文提示并退出，不启动服务、不开前端。
3. 满足：后台持久化启动后端（不随终端关闭），日志写文件。
4. 轮询端口就绪后，拉起 Tauri Shell（或浏览器）访问 `http://127.0.0.1:<port>?token=<token>`。
5. 关闭终端不影响后端；停止须显式操作（Shell 的"退出并停止后端"或命令行）。

### 9.2 自检项

| 检查项 | 方法 | 不通过处理 |
|---|---|---|
| qie-ai 可用 | `qie_ai status` 能返回 JSON（助手服务 `:8099` 可达）即可用；不解析忙闲/单元细节 | 中文提示并退出 |
| opencode serve 正常 | 经 `49374` 带鉴权探活（裸 HTTP 401 属预期，鉴权通过才算正常）；未运行则先拉起 `opencode serve --service` | 拉起失败 → 退出 |

> 其余依赖**不做启动预检**：Ornith 用时直接重启使用，用不了即报错终止（§7）；A–D 模型经 opencode 调用，其背后推理服务的可用性不由本项目检测——opencode 报错即终止任务（§7）；底座切换在执行期进行。小模型属 opencode 管辖，不在本项目范围。

### 9.3 Tauri 2 Shell

- Windows 用系统 WebView2（已装 `158.0.4370.61`），macOS 用 WKWebView，Linux 用 WebKitGTK。
- **无边框皮肤窗口**：无系统标题栏、托盘、系统窗口按钮。窗口以隐藏方式创建，前端首帧就绪后**先最大化再显示**，避免启动瞬间闪现默认尺寸白窗。
- **自绘窗口控制**：左侧导航栏底部竖排三枚图标按钮（无文字）——最小化、最大化/还原、退出；退出用电源图标并以危险色区分。
- **窗口标题固定**为 `LZY AGENTIC`，不随页面内路由或详情切换变化；顶栏面包屑固定显示「// 天枢座舱」，同样不随入口切换。
- **单实例**：重复启动不新开窗口，而是唤醒（还原+置前）已有窗口后让新进程退出。`start.sh` 拉起壳子前会先结束旧壳进程再启动，以保证加载最新 URL——这是启动脚本的显式重启策略，与单实例唤醒不冲突。
- Shell 只负责窗口生命周期。关闭按钮 / Alt+F4 → Rust 捕获 `CloseRequested` → `api.prevent_close()` → 前端弹二次确认，选项为**仅退出界面（后端继续）/ 退出并停止后端 / 取消**。
- 确认关窗走 `destroy()`（不触发 `CloseRequested`，避免"关闭→再拦截"死循环）；页面尚未就绪（未加载/加载失败）时直接放行关闭，防止卡死。
- **退出并停止后端**：注入脚本 `POST /api/shutdown`，后端先返回响应、再对自身发 SIGTERM 优雅退出，脚本随即关窗；停止失败也关窗。
- 无边框下的拖拽区只挂在顶栏左右两栏与品牌区，双击顶栏空白处切换最大化/还原，避免拖动吞掉控件点击。
- 浏览器兜底保留 `beforeunload` + 后端可恢复。备选壳 Wails 3；不采用 Electron / Neutralinojs / pywebview / Qt WebEngine。

---

## 10. 工具箱模块（原「基础设施」）

侧栏入口名为**工具箱**（模块内部仍沿用 `infra` 命名，接口前缀不变）。

- 11 个分类：开发环境、网络、工具软件、调试和日志、自动测试、浏览器、办公套件、图像处理、三维建模、游戏引擎、音视频。
- 字段：`id`、`category`、`name`、`path_kind`、`path`、`args`、`env`、`version_cmd`、`check_cmd`、`upgrade_cmd`、`cleanup_rules`、`enabled`、`notes`。
- 功能：登记编辑、安装检测（已安装/未检测到/检测失败）、升级维护、数据清理、操作日志。
- 安全：不提供任意命令输入框，只执行白名单预定义命令；升级/清理先预览、二次确认；清理先扫描只读清单 → 警告 + 列路径 + 确认 → 备份 → 回收站 → 每批最多 10 项、失败即停；禁止个人目录递归清理；动作写 `infra_action`，失败不静默重试。
- 与 `start.sh` 联动：qie-ai 等登记为工具箱条目，自检读取同一份配置（**现状：尚未联动**——自检走环境变量与内置路径，登记与自检两处维护，待开发实现）。

端点：`GET/POST/PUT/DELETE /api/infra/tools`、`POST /api/infra/tools/{id}/{check|upgrade|cleanup/preview|cleanup/execute}`、`GET /api/infra/actions`。

---

## 11. 数据模型

SQLite 默认 `backend/data/workbench.db`（可用 `LZY_DATA_DIR` 覆盖目录、`LZY_DB` 覆盖文件路径），只做索引、状态与查询；事实来源是产物 MD + git 痕迹数据库。运行时可改的设定（引擎选择等）持久化到同目录 `settings.json`，与库分开。

| 表 | 关键字段 |
|---|---|
| `task` | id, title, type, cwd（必填）, ref_dirs, worktree_path, branch, base_branch, storage_dir（指向 `<worktree>/.lzy-agentic`）, model_config, status, created_at, updated_at |
| `step` | id, task_id, name, model, status, input_paths, output_path, verdict, commit_sha, started_at, ended_at |
| `artifact` | id, task_id, step_id, path, kind, sha256, created_at |
| `event` | id, task_id, level, message, ts, step, model, artifact, verdict |
| `infra_tool` | id, category, name, path_kind, path, args, env, version_cmd, check_cmd, upgrade_cmd, cleanup_rules, enabled, notes, created_at, updated_at |
| `infra_action` | id, tool_id, action, status, message, detail, ts |
| `archive_source` | id, name, path, is_git, remote_url, file_count, dir_count, last_commit_at, created_at, updated_at（只记事实，不做关联推断） |
| `module_artifact` | id, module, version, status（draft/published/archived）, html, data, prompt, generated_by, created_at, published_at |

`report` 表在设计中预留（独立报告实体），当前实现未启用——终止报告与审核结论已分别落在 `90-report.md` 产物和 `step.verdict` 中。

`step.commit_sha` 记录该步在任务 worktree 分支上的提交；代码与产物同处一条 commit 线，配合 tag 构成追溯链。

---

## 12. 配置项

| 配置键 | 说明 | 现状（2026-12-12 核对） |
|---|---|---|
| `opencode.network` | 全局设定「引擎」：`lan`（内网 `lan-llm`，默认）/ `wan`（外网 `wan-llm`）；决定模型 id 的 provider 前缀 | ✅ 已落地（`settings.json` 键 `network`） |
| `models.*` | 各角色的模型名后半段 + qie-ai 底座映射（provider 前缀由 `opencode.network` 拼出） | ◼ 写死（定稿）：`models.py` 常量 |
| `models.ornith` | Windows 部署标识、启停命令；`context` / `reasoning_budget` / `max_output` / `temperature` 由 `start_ornith.ps1` 参数承载 | ◼ 写死（定稿）：`ornith.py` 常量 |
| `windows_deployment.start/stop` | 启停命令（含 host 改写、后台启动、health 轮询） | ◼ 写死（定稿）：`ornith.py` 启停实现 |
| `paths.tasks_root` | 产物目录相对名，默认 `.lzy-agentic`，位于任务 worktree 分支根下，不作为工作目录 | ◼ 写死（定稿）：`.lzy-agentic` 常量 |
| `server.port` | 后端端口，默认 8765 | ✅ 已落地（`LZY_PORT`） |
| `server.token` | **必填**，固定值可改；HTTP/WS 校验，前端 URL 参数传入 | ✅ 已落地（`LZY_TOKEN`，start.sh 生成/复用 token 文件） |
| `prompts.*` | 各步骤提示词模板，含判定协议与任务书提问的 `questions` 输出约定 | ◼ 写死（定稿）：`pipeline.py` 内集中定义 |
| `infra.*` | 工具箱工具登记与安全规则 | ◐ 等价承载：由 `infra_tool` 表字段与 `infra.py` 安全规则实现，非 config 键 |
| `artifacts.*` | 产物模块白名单（`archive` / `toolbox` / `automation`）、单份 HTML 上限 | ◼ 写死：`artifacts.py` 的 `MODULES` 与 4MB 上限 |
| `automation.*` | 调度扫描周期（默认 30s）、锁文件路径、连续失败次数上限（5） | ◼ 写死（待实现时集中定义） |
| `archive.*` | 仓库修改状态的缓存 TTL（30s） | ◼ 写死：`archive.py` |

> `paths.fs_whitelist` 键已删除：File Explorer 白名单按 §3.1 写死，分 `attachment`（个人目录）与 `tool`（固定磁盘 + PATH）两种 scope。

精确模型标识、启停命令与超时参数写死于专用模块（`models.py` / `ornith.py` / `pipeline.py`），为定稿口径，不做配置化。

---

## 13. 边界

- 仅 WSL/Linux 后端，Windows 检测拒绝运行；后端不打包，Tauri Shell 单独打包，可出 Linux/macOS 版。
- 单任务串行；流水线严格按序，任一阻塞即终止任务（`aborted`），不自动重试；归档由人工发起，不属自动流程。
- 不做执行前空闲判定：进入执行由用户确认（§7），资源获取靠执行期模型服务重启；运行期服务不可用即报错终止。
- 模型之间只通过 MD 文件传递上下文，不依赖隐式会话状态；不引入视觉解析模型，附件图片/视频只登记路径。
- 模型提问统一走列表框；Ornith 无工具能力，执行期工具能力只属 opencode 且受 permission 白名单约束。
- 不做托盘通知；Tauri Shell 无边框自绘，窗口控制（最小化 / 最大化还原 / 退出）全部由页面按钮承担。
- 保险柜仅占位，细节待定；不引入 v2 的 observer / supervisor / 干预模块。
- **平台编程边界**：平台（AI 任务）只能生成浏览器可执行的内容（HTML/CSS/JS）与数据产物；不得修改后端代码与接口。需要 HTML 以外的能力时，由人工新增后端接口后再由平台调用（见 [平台架构](platform-architecture.md) §3）。
- **产物安全**：产物默认只能调用只读接口；写操作必须由后端转成任务并走人工确认，禁止产物直接执行写操作。
- **产物所有权**：平台层代码可随版本升级，用户层产物（各模块内容）永不覆盖，仅追加版本。

---

## 14. 待定事项（不阻塞定稿）

1. 保险柜的存储、加密与访问控制方案。
2. SSH 隧道 + nginx 公网发布细节。
3. Tauri 2 异形/透明窗口在三平台的实际表现，实施时验证。

> **命名口径**：项目名 / 代号 / 可执行文件名 / 窗口标题均为 `lzy-agentic`（窗口标题固定显示 `LZY AGENTIC`）。页面顶栏面包屑「// 天枢座舱」仅为产品宣传文案，与项目名区分；将来若改宣传名，只替换这处文案（面包屑），项目名、窗口标题、README 标题与代号均不变。
