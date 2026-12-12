# lzy-agentic v4 总设计

> 状态：定稿。
> 权威：本文是实现层唯一依据，汇总并取代 `archive/` 下历史调研与各模块文档的决策。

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
- 依赖采用**全局安装、不建虚拟环境**，沿用当前 WSL 用户级 site：`pip install --user fastapi uvicorn pyyaml requests`；不建 venv、不装 `python-multipart`（无文件上传）。现有 `websockets` 在用户 site，`jinja2` 来自系统包。依赖清单不单独维护（无 requirements 文件），以本节描述为准，目标机一次性装好即可。
- 前端是浏览器页面；Windows 额外打包 **Tauri 2 Shell** 管理窗口生命周期（已出 msi / nsis），普通浏览器兜底。
- Tauri 2 用系统 WebView2 / WKWebView / WebKitGTK，同一套前端代码打包 Windows / Linux / macOS。

### 1.2 运行环境核实

环境事实不写死在文档中，现场核实方式：

| 项 | 核实方式 |
|---|---|
| Windows 访问 WSL 服务 | 在 Windows 侧访问 `http://127.0.0.1:49374`，裸 HTTP 401 属预期；鉴权探活见 §9.2 |
| WSL 依赖 | 用 `python3 --version`、`pip --version`、`node --version` 现查；依赖清单见 §1.1 |
| qie-ai | `qie_ai status`；只看能否返回，不解析忙闲/单元细节，底座随切换变化 |
| Windows WebView2 | 检查系统 WebView2 Runtime 是否存在 |

模型服务不做启动预检：执行期按需重启/切换（§7 执行确认），失败即报错并终止任务。

---

## 2. Web 前端：五个一级入口 + 全局设定

四个业务入口是**预设应用入口**：代码只提供骨架与构建引导，真实内容由用户通过控制台跑任务产出（见 [平台架构](platform-architecture.md)）。

- **控制台**：任务列表（标题、类型、状态、创建时间、更新时间）、五步向导、任务详情（时间线、MD 产物、审核报告、人工介入）。**这是执行引擎本体，不走产物化**。
- **工具箱**：11 个分类，AI 自动搜索并按分类登记；人工查看、拉黑、拖拽调整分类；检测/升级/清理由任务发起并在控制台人工执行，详见第 10 节。
- **自动化**：条件触发规则 → 生成不启动的任务，人工批准执行；详见 [自动化规则引擎设计](automation-rules.md)。
- **档案库**：骨架（导入目录 / 构建入口 / 展示容器）+ AI 任务产出的最终展示页面；无版本/发布机制；代码不做任何视图渲染与关联推断；只读，不做任何 git 写操作；详见 §2.2。
- **保险柜**：存放用户名密码、密钥文件等敏感信息，**当前仅预留入口，暂不做方案**；存储、加密、访问控制等细节后续细化（见 §14）。**不接入 AI 流水线**。

### 2.1 全局设定：引擎

UI 顶栏右侧常驻一个全局切换项「引擎」，与状态芯片同排，二选一，是**全局设定**（不是每任务设定），决定所有新建 opencode 会话走哪套 provider。切换控件由「引擎」标签 + `lan-llm` / `wan-llm` 两枚按钮组成，按钮上只显示 provider 标识，不重复内网/外网字样，也不再附带"仅新会话生效"之类的说明文字：

- **`lan-llm`**（默认，内网）：`http://192.168.3.123:8080/v1`，在家/局域网内使用，低延迟。
- **`wan-llm`**（外网）：`https://dashenzhiyan.com/v1`，外出/公网使用，约 1 Mbps。

选择结果写入全局配置，后端据此拼接模型 id 的 provider 前缀（`<provider>/<modelID>`，见 §5）；两套 provider 的模型清单一致，切换网络不改模型名后半段。**生效规则**：只对切换后新建的会话生效；正在执行的会话仍用切换前的 provider，不被打断（每次模型调用新会话，见 §8）。因全局单任务 worker 串行，同一时刻只有一个会话在跑，切换网络不会造成两个会话混用不同 provider。

### 2.2 档案库模块

档案库是纯展示入口：骨架为代码，展示内容为 AI 任务产出的最终页面。无版本、发布、回滚机制；页面不满意就重跑任务并重新归档覆盖。

- **骨架**：导入目录（复用 `scope=attachment` 只读选择器）、构建入口（创建任务）、展示容器（加载 `/modules/archive/index.html?token=...`）、刷新状态。
- **事实数据**：仓库清单、remote 原文、文件/目录数、最后提交时间、未提交改动布尔值；代码只采集事实，不推断关联、不渲染视图。
- **展示产物**：单文件 HTML，样式与脚本内联；外部依赖在任务阶段下载到部署目录后按本地路径引用。页面从 URL 读取 token 调用同源 `/api/*`，禁止外网。
- **部署与重跑**：草稿留在任务 worktree；任务归档把最终页面与依赖覆盖到 `data/modules/archive/`（见 §4.2 与 [平台架构](platform-architecture.md) §5.5）。旧版不保留。

**边界**：不做版本列表、发布/回滚、历史查看、关联推断、布局算法、任何 git 写操作。

---

## 3. 任务向导

| 步骤 | 内容 | 产物 |
|---|---|---|
| 1 | 选择任务类型：需求分析 / 方案调研 / 系统运维 / **代码编写** / 项目测试 / 资料审核 / **自我进化**；**同一步内选择流水线**，默认值按类型带出（见 [pipelines §5.1](pipelines.md)），可自行改选 | `meta.yaml` 的 `task_type`、`pipeline` |
| 2 | **必须**选择项目文件夹作为工作目录；支持多选，第一个为主工作目录，其余只读参考；未指定则阻止下一步。主目录非 git 仓库时自动 `git init` 建本地仓库（不联网、不建远端）；worktree 分支在**提交任务时建立**，本步仅选定与校验目录（见 §4.1） | `00-task-setup.md` |
| 3 | 填写任务设定：仅补充 opencode 的额外设定，不覆盖全局；「引擎」是全局设定（§2.1），不在此处重复选择 | `00-task-setup.md` 补充段 |
| 4 | 输入文字 + 任意数量附件（图片、视频等） | `inputs/`、`inputs/manifest.md` |
| 5 | 提交任务，任务书由流水线的步骤 A 生成（Ornith）；本步只收集输入，不生成任务书 | `meta.yaml`、`inputs/` |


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

**自动流程到 27b 终审产物输出即结束**。归档动作**由用户手动点击"归档任务"发起**，系统不自动执行；用户不发起则任务停留于终审产物状态，任务本身已结束。

归档按任务类型分两类：

**A. 外部项目任务（`task_type != evolve`）**

工作目录是用户选定的项目仓库，worktree 就是该仓库的专用分支；归档只整合 git 痕迹，不产生新目录。

1. **交付**：把成果文档（`90-report.md`、终审结论等）交付到项目文档体系 `docs/tasks/<task_id>/`；过程件不交付，由 git 历史承载。
2. **删流转件**：工作副本 `.lzy-agentic/` 删除，痕迹仍在 commit / tag 里。
3. **合并（squash）**：把 `lzy/<task_id>` 压成单个 commit 合回原分支。
4. **推送**：有远端则推任务分支与 tag；无远端则留本地。
5. **释放**：删除本地 worktree 与任务分支。

**B. 平台模块任务（`task_type = evolve`）**

工作目录直接是 `<exe目录>/data/modules/<module>/` 的本地 git 仓库；四个模块各有独立仓库：`archive` / `toolbox` / `automation` / `vault`。开发与发布都在该仓库的 `lzy/<task_id>` worktree 分支上完成，**合并即发布**，不复制产物。

1. **发布**：把 worktree 分支 squash 合并到仓库主分支，页面、样式、脚本与本地依赖随主分支生效。
2. **删产物**：删除任务产物目录 `.lzy-agentic/`；痕迹留在 commit / tag 中。
3. **释放**：删除本地 worktree 与任务分支。本地仓库无远端推送。

页面动态数据通过同源 `/api/*` 获取，不写死在 HTML；保险柜 `vault` 仅占位目录。

- **合并冲突**：由发起归档的人自行处理，不纳入任务流程的终止语义。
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

- 全局单任务队列，不并发；qie 底座共三种：`llamacpp` / `strata hy4` / `strata inkling`，互斥切换；`llamacpp` 承载 B（Qwen4-35B-A3B-BF16）与 D（Qwen3.8-27B-UD-Q8_K_XL）两个模型。`qie_ai` 只切底座，模型由 opencode 的 `providerID/modelID` 指定。每次模型调用显式携带模型标识：`providerID` 取全局设定「引擎」（`lan-llm` / `wan-llm`），`modelID` 随步骤取对应底座承载的模型（A=hy4-flash-sq-128、B=Qwen4-35B-A3B-BF16、C=inkling-2-mini-sq-20、D=Qwen3.8-27B-UD-Q8_K_XL），配对见上表。Ornith 为 Windows 独立部署，不计入 qie 底座，也不受 qie 管理。
- **底座切换是独立串行步骤**：`qie_ai` 切换经局域网 `:8099` 由后端直接发起，**不经 opencode 会话**；三种底座互斥，每次切换 = 改自启 + 整机重启（耗时随机器与加载状态变化，以就绪探测为准）。切换期间不发起其他调用，**必须等目标底座 active 且推理端口就绪才继续下一步**。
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

流水线的**定义、拓扑与选线规则见 [流水线抽象](pipelines.md)**（唯一权威，本节不重复）。

本设计采用固定步骤链：AB 赛马用于方案阶段，接力迭代用于执行与审核阶段。抽象方向是把步骤链表述为「拓扑 + 模型分配 + 终止条件」，任务只声明"用哪条流水线 + 投喂什么关键词"；现有 A/B/C/D 分工、判定协议、git 痕迹、worktree、人工确认点全部保留。

> 实现状态见 [根 README](../README.md) §3。

---

任务是一条**有序流水线**：每一环以上一环的产物为输入，产出本环产物，文件即接口、就地改写、git 留痕。任一环阻塞或不被接受，任务即**终止**（`aborted`），不自动重试、不进归档，后续由人工自行收拾。四模型贯穿始终：A = hy4flash，B = qwen4 35b，C = inkling，D = qwen 3.8 27b。下文 tag 名均按 §4.1 自动加 `lzy/<task_id>/` 前缀。七种任务类型共享本步骤链，差异仅在各步提示词。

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

### 步骤 B：方案流水线（全部七种任务类型）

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
- **一次性会话（原则）**：每次模型调用用 opencode HTTP API `POST /session` 新建独立会话，指定本方案的 worktree 目录为工作目录；调用完成会话自然结束，不主动 abort。后端单任务 worker 保证同一时刻只有一个会话在调用推理机，不违背模型串行约束。仅人工终止任务时，对仍在运行的当前会话发中断；`sessionID` 只记入 step 记录备查，不作为恢复依据。
- **question 桥接**（协议对齐 `@opencode-ai/sdk` v2.4.5，后端经 HTTP API 实现）：opencode 自带 question 协议——事件 `question.asked` / `question.replied` / `question.rejected`，结构含 `question`、`header`、`options[{label,description}]`、`multiple?`、`custom?`（`custom` 即"自定义回答"）；后端收到 `question.asked` 经 WS 推 Web 列表框，用户答完调 `POST /api/session/{sessionID}/question/{requestID}/reply`（或 `/reject`），opencode 继续。§7.2 的列表框直接使用此协议，不另造机制。

### 8.1 安全与端口

- 只绑定 `127.0.0.1`，不监听 `0.0.0.0`。
- **token 必填且静态**：由 `start.sh` 生成/复用 `backend/data/token`；代码中不保存任何兜底 token。token 只通过带参 URL 传给壳子和页面；`/api/*` 与 WS 全部校验（静态页与根路径豁免）。
- 端口固定（默认 `8765`），避开 49374 / 8090 / 8094。前端断开不等于任务终止，重开页面恢复接管。
- 未来可经 SSH 隧道 + nginx 反向代理发布公网，TLS 由 nginx 终止，后端仍只监听本地并保留 token 校验。

---

### 8.2 接口一览（实现口径）

> 路径中的 `{id}` 为 `{task_id}` / `{tool_id}` / `{sid}` / `{link_id}` 的简写，实际参数名以代码为准；`?scope=` 等查询参数按需附加。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查（带 token） |
| GET | `/api/status` | 运行状态芯片：qie 可用、opencode 服务状态、流水线忙闲 |
| GET/PUT | `/api/settings` | 运行时设定（引擎 lan-llm / wan-llm），持久化 `settings.json` |
| GET/POST | `/api/tasks` | 任务列表 / 创建（建 worktree、落 inputs、登记附件） |
| GET/DELETE | `/api/tasks/{id}` | 任务详情（含 steps/artifacts/events）/ 删除（清 worktree 与分支，tag 保留） |
| GET | `/api/tasks/{id}/status` | 只读查询任务状态（轮询兜底） |
| POST | `/api/tasks/{id}/status` | 更新状态 |
| POST | `/api/tasks/{id}/taskbook` | 生成任务书（Ornith） |
| POST | `/api/tasks/{id}/archive` | 人工归档：交付→删流转件→squash 合并→推送→释放 |
| GET | `/api/tasks/{id}/artifact` | 取产物正文 |
| GET | `/api/fs/browse?scope=` | 只读文件浏览（白名单 + 拒绝 `..`/符号链接逃逸）。`scope=attachment` 限个人目录；`scope=tool` 开放 Windows 固定磁盘 + WSL PATH |
| GET | `/api/infra/tools` | 工具列表（含黑名单标记） |
| POST | `/api/infra/tools/import` | AI 任务批量登记/更新工具（不执行命令） |
| PUT | `/api/infra/tools/{id}/category` | 人工拖拽调整分类 |
| GET | `/api/infra/blacklist` | 黑名单列表 |
| POST | `/api/infra/blacklist` | 加入黑名单（仅禁用执行） |
| DELETE | `/api/infra/blacklist/{id}` | 解除黑名单 |
| GET | `/api/infra/export` | 导出工具登记为 JSON |
| GET | `/api/infra/actions` | 操作日志 |
| GET/POST | `/api/archive/sources` | 档案源列表 / 导入目录（读 remote、统计规模） |
| DELETE | `/api/archive/sources/{sid}` | 移除档案源（仅解除关联，不删磁盘文件） |
| GET | `/api/archive/sources/{sid}/tree` | 扫描目录树（含 git status 修改标记，`depth` 控制层数） |
| GET | `/api/archive/context` | 给 AI 任务的分析素材（档案源事实清单，无任何推断） |
| POST | `/api/archive/refresh` | 刷新各仓库修改状态（清缓存重扫） |
| GET | `/modules/{module}/{path}` | 静态挂载最终部署产物目录（同源加载，URL 带 token） |

> 最终产物部署由 `POST /api/tasks/{id}/archive` 完成，不提供 `/api/artifacts/*` 版本/发布接口。
| POST | `/api/shutdown` | 停止后端（壳子"退出并停止后端"调用） |
| WS | `/ws` | 事件推送 + 控制命令（abort/archive/confirm_taskbook/answer_question） |

---

## 9. 启动、自检与 Shell

### 9.1 启动链路

`start.sh` 手动执行：

1. 环境自检（两项）：qie-ai 助手可达、opencode serve 鉴权通过（未运行先拉起）。
2. 不满足：中文提示并退出，不启动服务、不开前端。
3. 满足：后台持久化启动后端（不随终端关闭），日志写文件。
4. 轮询端口就绪后，创建/更新 Windows 桌面快捷方式，目标为 Tauri Shell 并带参数 `LZY_SHELL_URL=http://127.0.0.1:<port>?token=<token>`；`start.sh` 不直接拉起壳子。
5. 用户双击快捷方式启动壳子；直接双击 exe 因缺少 `LZY_SHELL_URL` 会被拒绝并退出。
6. 关闭终端不影响后端；停止须显式操作（Shell 的"退出并停止后端"或命令行）。

### 9.2 自检项

**必须自检**（任一不通过即中文提示并退出，不启动服务、不开前端）：

| 检查项 | 方法 | 不通过处理 |
|---|---|---|
| qie-ai 助手可达 | `qie_ai status` 能返回 JSON；不解析忙闲/单元细节 | 中文提示并退出 |
| opencode serve 鉴权通过 | 经 `49374` 带鉴权探活（未运行先拉起 `opencode serve --service`）；裸 HTTP 401 不算通过 | 拉起失败或鉴权未通过 → 退出 |

**不做启动自检**：Ornith（用时启停）、A–D 模型与其背后推理服务（执行期由 opencode 报错感知）、qie 底座切换（执行期进行）、GPU/推理机空闲、工具箱登记项、视觉模型。运行态状态芯片只报 qie 可用、opencode 服务状态、流水线忙闲，不报推理机空闲。

### 9.3 Tauri 2 Shell

- Windows 用系统 WebView2，macOS 用 WKWebView，Linux 用 WebKitGTK；WebView2 是否安装现场核实。
- **无边框皮肤窗口**：无系统标题栏、托盘、系统窗口按钮。窗口以隐藏方式创建，前端首帧就绪后**先最大化再显示**，避免启动瞬间闪现默认尺寸白窗。
- **自绘窗口控制**：左侧导航栏底部竖排三枚图标按钮（无文字）——最小化、最大化/还原、退出；退出用电源图标并以危险色区分。
- **窗口标题固定**为 `LZY AGENTIC`，不随页面内路由或详情切换变化；顶栏面包屑固定显示「// 天枢座舱」，同样不随入口切换。
- **单实例**：重复双击快捷方式不新开窗口，而是唤醒（还原+置前）已有窗口后让新进程退出。
- **拒绝私自启动**：缺少 `LZY_SHELL_URL` 参数时（直接双击 exe），弹窗提示"不允许私自启动"，用户确认后退出。该参数由 `start.sh` 创建的快捷方式唯一提供。
- Shell 只负责窗口生命周期。关闭按钮 / Alt+F4 → Rust 捕获 `CloseRequested` → `api.prevent_close()` → 前端弹二次确认，选项为**仅退出界面（后端继续）/ 退出并停止后端 / 取消**。
- 确认关窗走 `destroy()`（不触发 `CloseRequested`，避免"关闭→再拦截"死循环）；页面尚未就绪（未加载/加载失败）时直接放行关闭，防止卡死。
- **退出并停止后端**：注入脚本 `POST /api/shutdown`，后端先返回响应、再对自身发 SIGTERM 优雅退出，脚本随即关窗；停止失败也关窗。
- 无边框下的拖拽区只挂在顶栏左右两栏与品牌区，双击顶栏空白处切换最大化/还原，避免拖动吞掉控件点击。
- 浏览器兜底保留 `beforeunload` + 后端可恢复。备选壳 Wails 3；不采用 Electron / Neutralinojs / pywebview / Qt WebEngine。

**构建与目录**

- 前置：Rust 稳定版（MSVC 目标）、系统 WebView2、Node/npm（Tauri CLI）、Pillow（图标脚本）；后端启动后才有页面可加载。
- `gui/` 目录：`package.json`、`scripts/gen_icons.py`、`src-tauri/` 下 `Cargo.toml`、`build.rs`、`tauri.conf.json`、`capabilities/default.json`、`icons/`、`src/{main.rs, lib.rs, bridge.js}`。
- 构建：`cd gui && npm install && npm run icons && npm run dev|build`（打包目标 msi + nsis）。

**加载与桥接**

- `withGlobalTauri: true` 使前端直接用 `window.__TAURI__` 的 `invoke` / `listen`，无需前端构建。
- capabilities 通过 `remote.urls` 放行 `http://127.0.0.1:*` / `http://localhost:*`。
- `bridge.js` 作为 initialization_script 注入：首帧后 invoke `show_window`；接管 `[data-action]`（`close-ui` / `close-stop` / `win-minimize` / `win-maximize`）；设置拖拽区；锁定标题；监听 `shell://close-requested`。
- 壳选型结论固化于此（原历史调研文档已删除）：采用 Tauri 2，备选 Wails 3，不采用 Electron / Neutralinojs / pywebview / Qt WebEngine。

---

## 10. 工具箱模块

侧栏入口名为**工具箱**（模块内部仍沿用 `infra` 命名）。工具清单由 AI 任务自动搜索并按分类登记；人工只查看、拉黑、拖拽调整分类。

11 个分类固定为：开发环境、网络、工具软件、调试和日志、自动测试、浏览器、办公套件、图像处理、三维建模、游戏引擎、音视频。

| 字段 | 说明 |
|---|---|
| `id` / `category` / `name` | 唯一标识、分类、显示名 |
| `path_kind` | 形态：`file` / `dir` / `url` / `cmd` |
| `path` / `args` / `env` | 路径、默认参数、环境变量 |
| `version_cmd` / `check_cmd` / `upgrade_cmd` / `cleanup_rules` | AI 登记的命令元数据；执行由任务在 opencode 权限内完成 |
| `blacklisted` | 是否被人工拉黑；拉黑仅禁用执行 |
| `enabled` / `notes` | 是否参与视图、备注 |

**功能边界**

- **AI 自动登记**：进入工具箱点按钮创建任务，AI 自动搜索工具并按分类登记，经导入接口写入 `infra_tool`；不提供人工登记/编辑命令的表单。同名或同路径去重，分类必须属于固定 11 类。
- **人工操作**：查看列表、拉黑/解除、拖拽工具到分类标签调整分类。拖拽只改 `category`，人工结果优先，后续 AI 不得覆盖。
- **黑名单**：只禁用执行，不隐藏、不删除登记；列表明确标记，AI 任务不得调用被拉黑工具。
- **执行**：检测/升级/清理由任务在 opencode 权限内完成；后端不提供任意命令执行端点。升级/清理仍需预览与二次确认；清理遵循扫描只读 → 确认 → 备份 → 回收站 → 每批最多 10 项、失败即停。
- **日志**：任务发起、执行结果、分类调整、黑名单变更写入 `infra_action`。

**安全与自检边界**

- 后端不提供任意命令执行能力，也不提供人工登记/编辑端点。
- 启动自检只做 §9.2 两项；工具箱登记项不参与自检，不在启动时执行命令。
- 工具清单视图由任务产出，登记数据与黑名单仍为结构化表（见 §11）。

端点：`GET /api/infra/tools`、`POST /api/infra/tools/import`、`PUT /api/infra/tools/{id}/category`、`GET/POST /api/infra/blacklist`、`DELETE /api/infra/blacklist/{id}`、`GET /api/infra/actions`、`GET /api/infra/export`。

---

## 11. 数据模型

SQLite 默认 `backend/data/workbench.db`（可用 `LZY_DATA_DIR` 覆盖目录、`LZY_DB` 覆盖文件路径），只做索引、状态与查询；事实来源是产物 MD + git 痕迹数据库。运行时可改的设定（引擎选择等）持久化到同目录 `settings.json`，与库分开。

| 表 | 关键字段 |
|---|---|
| `task` | id, title, type, cwd（必填）, ref_dirs, worktree_path, branch, base_branch, storage_dir（指向 `<worktree>/.lzy-agentic`）, model_config, status, created_at, updated_at |
| `step` | id, task_id, name, model, status, input_paths, output_path, verdict, commit_sha, started_at, ended_at |
| `artifact` | id, task_id, step_id, path, kind, sha256, created_at |
| `event` | id, task_id, level, message, ts, step, model, artifact, verdict |
| `infra_tool` | id, category, name, path_kind, path, args, env, version_cmd, check_cmd, upgrade_cmd, cleanup_rules, blacklisted, enabled, notes, created_at, updated_at |
| `infra_blacklist` | id, name, path, reason, created_at |
| `infra_action` | id, tool_id, action, status, message, detail, ts |
| `archive_source` | id, name, path, is_git, remote_url, file_count, dir_count, last_commit_at, created_at, updated_at（只记事实，不做关联推断） |

最终部署产物不入库，放在 `<exe目录>/data/modules/<module>/`；lzy-agentic 自身产物直接覆盖框架目录。

`report` 表在设计中预留（独立报告实体），当前实现未启用——终止报告与审核结论已分别落在 `90-report.md` 产物和 `step.verdict` 中。

`step.commit_sha` 记录该步在任务 worktree 分支上的提交；代码与产物同处一条 commit 线，配合 tag 构成追溯链。

---

## 12. 配置项

除下方标注"可配置"者，其余一律**写死于专用模块，不做配置化**（单用户定制产品，写死即口径）。

| 配置键 | 说明 | 承载 |
|---|---|---|
| `opencode.network` | 全局设定「引擎」：`lan`（内网 `lan-llm`，默认）/ `wan`（外网 `wan-llm`）；决定模型 id 的 provider 前缀 | 可配置：`settings.json` 键 `network` |
| `server.port` | 后端端口，默认 8765 | 可配置：`LZY_PORT` |
| `server.token` | **必填且静态**：HTTP/WS 校验，URL 参数传入；代码无兜底值 | `LZY_TOKEN`（start.sh 生成/复用 `backend/data/token`） |
| `models.*` | 各角色的模型名后半段 + qie-ai 底座映射（provider 前缀由 `opencode.network` 拼出） | `models.py` 常量 |
| `models.ornith` | Windows 部署标识与启停命令由 `ornith.py` 常量承载；`context` / `reasoning_budget` / `max_output` / 采样参数由 `start_ornith.ps1` 固定，API 不重复传 | `ornith.py` 常量 + `start_ornith.ps1` 启动参数 |
| `windows_deployment.start/stop` | 启停命令（含 host 改写、后台启动、health 轮询） | `ornith.py` 启停实现 |
| `paths.tasks_root` | 产物目录相对名，默认 `.lzy-agentic`，位于任务 worktree 分支根下，不作为工作目录 | `.lzy-agentic` 常量 |
| `prompts.*` | 各步骤提示词模板，含判定协议与任务书提问的 `questions` 输出约定 | `pipeline.py` 内集中定义 |
| `infra.*` | 工具箱分类、黑名单规则、执行禁用边界 | `infra_tool` / `infra_blacklist` 表字段 + 任务侧约束 |
| `paths.modules_root` | 四个模块本地 git 仓库根目录，静态挂载到 `/modules/` | `LZY_MODULES_ROOT`（`start.sh` 从 exe 目录推导并转 WSL 路径）；Windows 侧 `<exe目录>/data/modules/{archive,toolbox,automation,vault}/` |
| `automation.*` | 调度扫描周期 30s、锁文件路径、连续失败上限 5 | 待实现时集中定义 |
| `archive.*` | 仓库修改状态缓存 TTL 30s | `archive.py` |

---

## 13. 边界

- 仅 WSL/Linux 后端，Windows 检测拒绝运行；后端不打包，Tauri Shell 单独打包，可出 Linux/macOS 版。
- 单任务串行；流水线严格按序，任一阻塞即终止任务（`aborted`），不自动重试；归档由人工发起，不属自动流程。
- 不做执行前空闲判定：进入执行由用户确认（§7），资源获取靠执行期模型服务重启；运行期服务不可用即报错终止。
- 模型之间只通过 MD 文件传递上下文，不依赖隐式会话状态；不引入视觉解析模型，附件图片/视频只登记路径。
- 模型提问统一走列表框；Ornith 无工具能力，执行期工具能力只属 opencode 且受 permission 白名单约束。
- 不做托盘通知；Tauri Shell 无边框自绘，窗口控制（最小化 / 最大化还原 / 退出）全部由页面按钮承担。
- 保险柜仅占位，细节待定；不引入 v2 的 observer / supervisor / 干预模块。

> 平台编程边界、产物安全与产物所有权见 [平台架构](platform-architecture.md) §3、§5，此处不重复。

---

## 14. 待定事项

1. 保险柜的存储、加密与访问控制方案。
2. SSH 隧道 + nginx 公网发布细节；未来登录模块（二期），使壳子可在其他电脑访问服务。
3. Tauri 2 异形/透明窗口在三平台的实际表现，实施时验证。

> **命名口径**：项目名 / 代号 / 可执行文件名 / 窗口标题均为 `lzy-agentic`（窗口标题固定显示 `LZY AGENTIC`）。页面顶栏面包屑「// 天枢座舱」仅为产品宣传文案，与项目名区分；将来若改宣传名，只替换这处文案（面包屑），项目名、窗口标题、README 标题与代号均不变。
