# lzy-agentic v3 设计定稿

> **已被 `docs/v4-design.md` 取代，仅保留历史记录。**
> 日期：2026-12-10；核心流程对账修订：2026-12-10 20:20
> 仓库：https://github.com/zhuxiangwei/lzy-agentic.git
> 运行平台：仅 WSL/Linux；Windows 环境拒绝运行
> 交付方式：源码运行，不做二进制打包

---

## 1. 设计原则

1. **向导式收集，任务书确认后执行**：用户先把上下文一次性给够；Ornith 出任务书并自审（两次直接调用，不经 opencode），用户确认后才进入长链路。
2. **Markdown 是流程主干介质**：每个步骤都把输入、输出、判定写成 `.md` 文件，模型之间通过文件路径传递，不做隐式内存拼接。
3. **模型严格串行**：推理机不能并发；按需切换、按需启停。切换与加载耗时视为可忽略。
4. **Windows 侧部署按需启停**：Ornith 与 qwen 3 VL 属于同一部署，只在调用窗口内启动，调用结束立即停止，释放内存。
5. **不做模型间仲裁循环**：方案阶段一次评审 + 两个快模型决议；执行阶段只保留 35b 修正后由 inkling 复核一次；不通过直接人工介入。
6. **结构化判定，提示词约束**：所有评审输出统一结构，由程序严格解析；解析失败按阻塞处理。
7. **失败必留人出口**：任一阻塞即生成报告并人工介入；最终审核后也必经人工确认，任务才结束。

---

## 2. 界面与向导

Web 前端有三个一级入口：

- **任务**（v3 核心流程）：任务列表 + 「新任务」按钮 + 五步向导。任务列表显示标题、类型、状态、创建时间、最后更新时间。
- **基础设施**：工具登记、检测、升级维护、数据清理（详见 `docs/infrastructure-module.md`）。
- **保险柜**：用于存放敏感信息，仅预留入口，细节待后续细化。

以下向导与产物约定只针对「任务」入口；基础设施与保险柜模块不参与任务执行流程。

### 向导步骤

| 步骤 | 内容 | 产物 |
|---|---|---|
| 1 | 选择任务类型：需求分析 / 方案调研 / 系统运维 / 软件开发 / 项目测试 / 资料审核 | `meta.yaml` 中的 `task_type` |
| 2 | **必须**选择任务的项目文件夹作为工作目录，支持多选文件夹；第一个为主工作目录（不可为空），其余为只读参考目录。未指定时阻止进入下一步并提示 | `00-task-setup.md` 中的目录清单 |
| 3 | 填写任务设定：仅作为 opencode 全局设定的补充和自定义，不覆盖全局设定 | `00-task-setup.md` 中的“补充设定”段 |
| 4 | 输入任务内容：文字 + 任意数量附件（图片、视频等） | `inputs/` 与 `inputs/manifest.md` |
| 5 | 直接调用 Windows 侧 Ornith **两次**：第一次生成任务书，第二次审核任务书；展示任务书与审核结果，用户可编辑，确认无误后点击执行。不经 opencode | `01-taskbook.md`、`01-taskbook-review.md` |

同一套向导与两轮次流程适用于全部六种任务类型，包括软件开发。软件开发任务的“执行”即 opencode 在指定目录内改代码；审核对象为执行记录、变更摘要与测试结果。

### 附件处理

- 所有附件复制到任务目录 `inputs/`，文件名做安全化处理，并写入 `inputs/manifest.md`（原名、类型、大小、哈希、用途）。
- 图片与视频交给 qwen 3 VL 做视觉解析：VL 部署按需启动，生成 `inputs/vision-notes.md` 后立即停止。
- 视频先抽关键帧再送 VL；抽帧工具不可用时不阻断任务，只记录路径并提示人工关注。
- “数量不限”指 UI 不主动设上限，但 manifest 中完整登记，超限或过大文件在向导内给出警告。

---

## 3. 任务目录与产物

**严格区分两个目录：**

- `task.cwd`：用户选定的任务项目文件夹，是 opencode 实际工作的目录，**必须指定**。
- 后端存储目录：`~/.local/share/lzy-agentic/tasks/<task_id>/`，仅用于内部会话、MD 产物、报告和索引，**永远不作为工作目录**。

每个任务在后端存储目录下建立独立目录：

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

- 每一步**只读上一步的 MD，写自己的 MD**，不覆盖前序产物。
- opencode 调用时 `cwd` 固定为 `task.cwd`（用户选定的项目文件夹）；`01-taskbook.md` 等产物路径来自后端存储目录，两者不得混用。
- 用户确认后的任务书版本为准。
- 所有 MD 带 YAML frontmatter：`task_id`、`step`、`model`、`created_at`、`verdict`。

---

## 4. 模型与调度

| 角色 | 模型 | 调用方式 | qie-ai 底座切换 | 生命周期 |
|---|---|---|---|---|
| 任务书生成 + 审核 | Ornith | Windows 侧直接调用，两次 | 同部署按需启停 | 两次调用后立即停止 |
| 视觉解析 | qwen 3 VL | Windows 侧直接调用 | 同部署按需启停 | 调用后立即停止 |
| 详细方案 + 任务执行 | Hy4-Flash | `local-llm/hy4-flash-sq-128`（opencode） | `strata hy4` | 串行切换 |
| 详细方案 + 首轮审核 + 修正执行 | Qwen4 35B A3B | `local-llm/Qwen4-35B-A3B-BF16`（opencode） | `llamacpp` | 串行切换 |
| 方案评审 + 修正后执行审核 | Inkling 2 Mini | `local-llm/inkling-2-mini-sq-20`（opencode） | `strata inkling` | 串行切换 |
| 最终审核 | Qwen3.8 27B | `local-llm/Qwen3.8-27B-UD-Q8_K_XL`（opencode） | `llamacpp` | 串行切换 |

调度约束：

- 全局单任务队列；同一时刻只跑一个任务。
- 每次模型调用前写一条 `step` 记录，调用后写产物路径与判定。
- Windows 部署的启停包装成统一接口：`start_windows_deployment()` / `stop_windows_deployment()`，异常时也必须保证停止。
- 模型标识、切换命令、启停命令、超时时间全部放配置文件，不写死在流程代码里。

环境核实：`qie_ai status` 正常。它只负责粗粒度切换模型部署底座；本项目当前只使用 `qie_ai llamacpp | strata hy4 | strata inkling`（ComfyUI 属于短剧业务，暂不纳入）。具体模型标识已在 `/home/zxw/.config/opencode/opencode.jsonc` 中配置，调用时直接指定 `providerID/modelID`：

- `local-llm/hy4-flash-sq-128`
- `local-llm/Qwen4-35B-A3B-BF16`
- `local-llm/inkling-2-mini-sq-20`
- `local-llm/Qwen3.8-27B-UD-Q8_K_XL`

不需要在业务代码里重复定义模型名；qie-ai 底座与 opencode 模型标识的对应关系在配置表中维护。

---

## 5. 结构化判定协议

所有评审、裁决、复审提示词必须要求模型以如下结构结尾：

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
- `MAJOR` / `REJECT` 或 `blocking: true`：阻塞，按流程触发 35b 修正或人工介入，不再进入模型间仲裁。
- `divergence: major` 表示两份方案存在严重分歧。
- 解析失败、字段缺失、结论矛盾一律按阻塞处理。

---

## 6. 核心流程（对账后）

### 步骤 A：任务书（Ornith 直接调用，两次）

1. 第一次调用 Ornith：根据向导收集内容生成任务书，写 `01-taskbook.md`。
2. 第二次调用 Ornith：审核任务书，写 `01-taskbook-review.md`。
3. 两次都是直接调用模型，**不经过 opencode**；Windows 部署按需启动，调用结束后立即停止。
4. 向导第 5 步展示任务书与审核结果，用户可编辑；确认后才点击执行。审核发现阻塞问题时提示用户修改或重新生成，不自动进入后续步骤。

### 步骤 B：任务详细方案（适用于全部六种任务类型）

1. hy4flash 通过 opencode 产出详细执行方案，写 `10-plan-hy4flash.md`。
2. qwen4 35b a3b 通过 opencode 产出详细执行方案，写 `11-plan-qwen4.md`。
3. inkling 2 mini 评审两份方案，写 `12-review-inkling.md`。
4. 无严重分歧：编排器融合两份方案并吸收 inkling 建议，写 `13-plan-merged.md`；再交 hy4flash 与 qwen4 35b a3b 分别阅读并决议，写 `14-plan-confirm-hy4flash.md`、`15-plan-confirm-qwen4.md`。
   - 两者均通过 → 本步骤结束。
   - 任一不通过 → 写 `90-report.md`，人工介入。
5. 有严重分歧 → 直接写 `90-report.md`，人工介入。
6. 不再追加第二次 inkling 评审，也不安排 27b 仲裁。

### 步骤 C：任务执行与审核

1. hy4flash 通过 opencode 在 `task.cwd` 内执行任务书，写 `20-execution-hy4flash.md`。
2. qwen4 35b a3b 审核执行结果，写 `21-review-qwen4.md`：
   - 无问题 → 本步骤提前结束，进入步骤 D。
   - 有问题 → 出审核报告；随后由 qwen4 35b a3b 执行修正，写 `22-execution-qwen4.md`。
3. inkling 2 mini 审核修正后的执行结果，写 `23-review-inkling.md`：
   - 无问题 → 本步骤结束，进入步骤 D。
   - 有问题 → 写 `90-report.md`，人工介入，不再自动重试。

### 步骤 D：最终审核

1. qwen 3.8 27b 对步骤 C 的最终产物做一次审核，写 `30-final-review-27b.md`。
2. 无论审核结论如何，均进入人工介入：展示报告，等待人工确认或驳回。
3. 人工确认后任务置 `done`；人工驳回则按用户选择处理。

`MINOR` 不阻塞流程，但必须进入最终报告的待办清单；`MAJOR` / `REJECT` / `blocking: true` 按上述分支处理。

---

## 7. 人工介入与恢复

任务状态：`draft` → `taskbook_review` → `queued` → `plan_generation` → `plan_review` → `plan_confirm` → `execution_hy4flash` → `review_qwen4` →（`execution_qwen4` → `review_inkling`）→ `final_review_27b` → `human_review` → `done` / `aborted`。

人工介入可能发生在三处：方案决议不通过、执行审核不通过、最终审核完成后。

人工介入界面展示：

- 触发原因与阻塞判定；
- 相关 MD 产物列表；
- 三个操作：修改任务书后重跑 / 补充材料后从失败步骤续跑 / 终止任务。

每一步的产物和状态都落库，因此“补充后续跑”从失败步骤恢复，不重跑已完成步骤。

---

## 8. 数据模型

SQLite：`%LOCALAPPDATA%\lzy-agentic\workbench.db`（WSL 下可用 `XDG_DATA_HOME`，默认 `~/.local/share/lzy-agentic/workbench.db`）。

| 表 | 关键字段 |
|---|---|
| `task` | id, title, type, cwd（必填）, ref_dirs, storage_dir（内部）, model_config, status, created_at, updated_at |
| `step` | id, task_id, name, model, status, input_paths, output_path, verdict, started_at, ended_at |
| `artifact` | id, task_id, step_id, path, kind, sha256 |
| `event` | id, task_id, level, message, ts |
| `report` | id, task_id, kind, path, created_at |

MD 文件是流程事实来源，数据库只做索引、状态与查询。

---

## 9. 配置项

| 配置键 | 说明 |
|---|---|
| `models.hy4flash` | `local-llm/hy4-flash-sq-128` + qie-ai 底座 `strata hy4` |
| `models.qwen4_35b_a3b` | `local-llm/Qwen4-35B-A3B-BF16` + 底座 `llamacpp` |
| `models.inkling_2_mini` | `local-llm/inkling-2-mini-sq-20` + 底座 `strata inkling` |
| `models.qwen_3_8_27b` | `local-llm/Qwen3.8-27B-UD-Q8_K_XL` + 底座 `llamacpp` |
| `models.ornith` | Windows 部署的助手模型标识与启停命令 |
| `models.qwen3_vl` | 与 Ornith 同部署的视觉模型标识 |
| `windows_deployment.start/stop` | 按需启停命令 |
| `paths.tasks_root` | 后端内部会话/产物存储根目录，**不作为工作目录** |
| `prompts.*` | 各步骤提示词模板，含判定协议 |

精确模型标识与启停命令在实施前填入配置，不写死在代码里。

---

## 10. 边界

- 仅 WSL/Linux；Windows 检测直接拒绝运行。
- 不做二进制打包。
- 不做托盘通知。
- 单任务串行，不支持并发。
- 不做模型间仲裁循环：方案或审核不通过直接人工介入。
- 模型之间只通过 MD 文件传递上下文；不依赖隐式会话状态。
- 首版按本设计实现，不引入 v2 的 observer / supervisor / 干预模块。
