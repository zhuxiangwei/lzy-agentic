# 自动化规则引擎设计

> 状态：需求定稿、待开发。日期：2026-12-12
> 关联：控制台（任务列表与选线）、工具箱（工具登记）、[档案库](archive-module.md)
> 一句话：条件触发 → 自动生成**不启动**的任务 → 人工批准执行。

---

## 1. 核心模型：一切皆是条件触发

规则**不按"周期/定时/触发"分类**——那些只是条件的不同形态。规则统一表达为：

```
当 <条件> 满足 → 执行 <动作：创建一个 draft 任务>
```

- **条件**是可插拔的，先实现定时类，其余逐步加入
- **动作**固定且唯一：走现有 `POST /api/tasks` 路径创建一个 `draft` 状态任务，**不自动启动**
- 任务进入控制台任务列表，由人工检视任务书、选择时间点批准执行（复用现有"确认，立即执行"）

### 1.1 首批条件类型

| 条件类型 | 语义 | 关键参数 | 终止 |
|---|---|---|---|
| `once` | 单次定时，到点触发一次 | `at`（ISO 时间） | 触发后 `status=exhausted` |
| `fixed_count` | 按间隔触发 N 次 | `interval`、`max_runs` | `run_count >= max_runs` 时 `exhausted` |
| `forever` | 按间隔持续触发 | `interval`、可选 `until` | 到达 `until` 时 `exhausted` |

**时间语义（统一口径，不得各写一套）**：

| 项 | 规定 |
|---|---|
| `at` / `until` 格式 | ISO 8601 带时区偏移，如 `2026-12-13T09:00:00+08:00` |
| `next_run_at` 存储 | 同上，**存本地时间带偏移**（用户按本地时间理解"明天 9 点"），调度器用同一时区比较 |
| `interval` 格式 | **整数 + 单位**：`30s` / `15m` / `2h` / `1d`；禁止 `daily` 这类词，也禁止裸数字。解析失败即规则校验不通过 |
| 触发判定 | `enabled=1 AND status=active AND next_run_at <= now` |

**停机补偿**：服务停机错过触发时点时，按 `catch_up` 配置处理（默认 `skip`）：

| 值 | 行为 | 适用 |
|---|---|---|
| `skip`（默认） | 直接推进到下一个未来时点，不补 | 定时生成任务的场景——补跑只会造出一堆同质任务 |
| `once` | 只补一次，然后推进到下一个未来时点 | 需要"至少跑过一次"的巡检类 |
| `all` | 按错过次数逐个补 | 慎用：可能瞬时生成大量任务 |

> 后续候选条件（本期不做）：工具缺失/版本落后、git 仓库脏、档案目录新增文件、磁盘空间阈值、任务完成事件。条件类型以注册表方式扩展，新增类型不改调度器。

### 1.2 为什么规则必须结构化存数据库（而非提示词一段话）

规则本体若存成自然语言提示词，以下几件事都无法可靠完成：

- **计数**：`once`/`fixed_count`/`forever` 需要 `run_count`、`max_runs` 持久化
- **调度扫描**：调度器需 SQL 查 `enabled=1 AND next_run_at <= now`
- **去重**：需要唯一约束与"已生成任务"关联，防止重复建任务
- **表单录入**：用户增删改需要字段与 UI 一一对应
- **映射到现有建任务路径**：title/type/cwd/request_text 需是明确字段

结论：**规则本体 = 结构化数据库表**；可选一段 `prompt_template` 文本仅作为生成任务时 `request_text` 的模板（占位符如 `{{now}}`、`{{rule_name}}`），不承担规则语义。

---

## 2. 数据模型

### 2.1 `automation_rule` 表

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | TEXT PK | 规则 ID（`r-xxxx`） |
| `name` | TEXT | 规则名（用户可读） |
| `enabled` | INTEGER | 用户开关（1/0）。**与 `status` 正交**：enabled 表达"我想不想用"，status 表达"还能不能用" |
| `status` | TEXT | `active` / `exhausted`。耗尽由系统置位，用户重新启用时若仍可触发则回 `active` |
| `condition_type` | TEXT | `once` / `fixed_count` / `forever`（可扩展） |
| `condition_config` | TEXT(JSON) | 条件参数：`at` / `interval` / `max_runs` / `until` / `catch_up` |
| `run_count` | INTEGER | 已触发次数（**仅计条件触发，手动触发不计**） |
| `next_run_at` | TEXT | 下次触发时间（ISO 8601 带偏移），调度器扫描依据；`exhausted` 时置 NULL |
| `task_title` | TEXT | 生成任务的标题模板（支持占位符） |
| `task_type` | TEXT | 生成任务的类型（取 `TASK_TYPES`） |
| `task_cwd` | TEXT | 生成任务的工作目录（**必填**，走现有校验；缺失则规则校验不通过） |
| `pipeline` | TEXT | `relay` / `race`。**必填**，表单默认按 `task_type` 带出（见 [pipelines §5.1](pipelines.md)），可改 |
| `prompt_template` | TEXT | 生成任务 `request_text` 的模板（占位符：`{{now}}` / `{{rule_name}}` / `{{run_count}}` / `{{next_run_at}}`） |
| `last_task_id` | TEXT | 最近一次生成的任务 ID（追溯用） |
| `last_trigger_kind` | TEXT | `scheduled` / `manual`（区分最后一次是条件触发还是人工触发） |
| `created_at` / `updated_at` | TEXT | 时间戳 |

### 2.2 状态机

```
        创建
         ↓
   ┌─────────────┐  用户关闭   ┌──────────────┐
   │ active      │ ──────────► │ enabled=0    │
   │ enabled=1   │ ◄────────── │ status=active│
   └─────┬───────┘   用户开启   └──────────────┘
         │ 条件满足且触发
         ↓
   ┌──────────────────────┐
   │ 推进 run_count /      │
   │ next_run_at           │
   └─────┬────────────┬────┘
         │ 仍可触发     │ 已耗尽（once 触发过 / 达到 max_runs / 过 until）
         ↓             ↓
    回到 active    status=exhausted（enabled 保持原值，next_run_at=NULL）
```

规则校验（创建/修改时，任一不通过即拒绝）：

1. `task_cwd` 必填且是已存在的目录（复用任务的 cwd 校验）
2. `task_type` 属于 `TASK_TYPES`
3. `pipeline` 属于 `relay` / `race`
4. `condition_type` 合法，且 `condition_config` 能解析出该类型必需参数
5. `interval` / `at` / `until` 格式合法（见 §1.1）
6. `fixed_count` 的 `max_runs >= 1`

### 2.3 去重约束

- 同规则在**同一触发时刻**只允许生成一个任务：调度器按"读 next_run_at → 推进 → 提交"的顺序加锁执行，保证单实例下不重复
- 若提交任务失败，**不推进** `next_run_at`，留待下轮重试（避免"推进成功但任务没建成"的空漏）
- `last_task_id` 仅供追溯，不用于跨周期去重（不同周期本就应生成不同任务）

---

## 3. 调度器：独立单例进程

- **形态**：后端独立进程（与 uvicorn 服务分离），由 `start.sh` 拉起、`/api/shutdown` 停止
- **单例模式**：必须保证全局只有一个调度实例。方案：
  - 启动时抢**文件锁**（如 `backend/data/.scheduler.lock`，`fcntl.flock` 非阻塞），抢不到即退出并记录日志
  - 锁文件随进程存活持有，进程退出自动释放；崩溃后锁自动释放，不会永久卡死
  - 启动日志明确打印"调度器已启动（单例）"或"已有调度器在运行，本次退出"
- **扫描周期**：默认 30 s，可配置
- **触发动作**：内部直接调建任务函数（不走 HTTP），流程严格按序：
  1. 读当前 `next_run_at`（记为 `due_at`）
  2. 按 §2.2 推进 `run_count` / `next_run_at` / `status`（**先于建任务**，保证不重复）
  3. 提交 draft 任务；**失败则回滚第 2 步**（§2.3）
  4. 记 `last_task_id` / `last_trigger_kind=scheduled`
- **补偿**：扫描时若 `next_run_at` 早于 now 超过一个周期，按 §1.1 的 `catch_up` 处理
- **失败处理**：建任务失败（cwd 不存在、类型非法等）记录错误日志与事件，规则保留并回滚推进量，下轮重试；连续失败 5 次置 `enabled=0` 并记事件，等人工修正
- **手动触发**（`POST .../trigger`）：走同一建任务流程，但**不推进** `run_count` / `next_run_at`（不是条件满足，是人工干预），只记 `last_task_id` / `last_trigger_kind=manual`
- **不并发**：与后端"全局单任务队列"一致，调度器只负责建任务，不触发执行

---

## 4. 前端：自动化入口

侧栏「自动化」入口，页面 = **骨架 + 结构化数据**（规则要调度，必须入库，不能是 HTML 产物）：

- **规则列表**：名称、条件类型、下次触发、已触发次数、启用状态、状态（active/exhausted）、最近任务
- **新增/编辑表单**：对应 §2.1 字段；条件类型选择后动态显示参数区；`task_cwd` 复用只读文件选择器；`pipeline` 默认按 `task_type` 带出、可改
- **启停开关**、**立即触发一次**（二次确认，提示"不计入触发次数"）、**删除规则**（二次确认）
- **AI 建议规则**（可选增强，走产物机制）：生成一个任务 → 产出规则草案 JSON（`/api/artifacts/automation`）→ 人工确认后写入 `automation_rule` 表
- 生成的历史任务链接到控制台对应任务详情

### 4.1 API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/automation/rules` | 规则列表 |
| POST | `/api/automation/rules` | 新增（按 §2.2 校验） |
| PUT | `/api/automation/rules/{id}` | 修改（同样校验） |
| DELETE | `/api/automation/rules/{id}` | 删除 |
| POST | `/api/automation/rules/{id}/toggle` | 启停（body: `{enabled: true/false}`） |
| POST | `/api/automation/rules/{id}/trigger` | 立即触发一次（不计数） |
| GET | `/api/automation/rules/{id}/tasks` | 该规则生成过的任务 |

### 4.2 与产物化的边界

| 内容 | 形态 | 理由 |
|---|---|---|
| 规则本体 | **结构化表** | 需调度、计数、去重、表单映射 |
| 规则页面骨架 | 代码（列表 + 表单） | 交互密集，产物化无收益 |
| AI 建议的规则草案 | 产物（`/api/artifacts/automation`） | 一次性内容，人工确认后转存表 |

---

> 侧栏入口名称、任务类型展示名等全局命名，见 [通用约定 §4](conventions.md)。

## 5. 本期不做的边界

- 条件类型只做 `once` / `fixed_count` / `forever`，其余候选条件仅登记不实现
- 规则不触发任务执行，只生成 draft 任务；手动触发不计入次数
- 圆桌会议流水线不实现（需求登记于 [pipelines §3.3](pipelines.md)）
- 保险柜按原设计保持占位，**不接入 AI 流水线**（敏感信息不过 AI）
- 工具登记浏览与任务附件浏览仅为**只读选择**（选文件/目录），无创建/复制/写入、无右键菜单与快捷键；附件可多选、工具路径单选

---

## 6. 实施顺序建议

1. `automation_rule` 表 + CRUD API（含 §2.2 全部校验）
2. 单例调度进程（文件锁 + 扫描 + 补偿 + 生成 draft 任务 + 失败回滚）
3. 自动化前端页面（列表 + 表单 + 启停 + 手动触发）
4. 圆桌会议流水线（仅当有极难问题需求时启动）
5. 条件类型扩展（按需求逐个加，不动调度器）
