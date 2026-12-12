# 文档总索引

> 本文件是**文档体系的导航与权威声明**。根目录 [README](../README.md) 是项目门面，本文件回答"想了解 X 该看哪份文档、以哪份为准"。

---

## 1. 权威层级

文档分三层，**上层定义为什么，下层定义怎么做**。冲突时以上层为准；下层不得重复上层内容，只能引用。

```
第一层 · 顶层定位（不常变）
  platform-architecture.md    平台是什么：四层、能力边界、自举闭环、产物契约
        │ 引用
第二层 · 引擎定义（随架构演进）
  pipelines.md                模型怎么协作：三种拓扑、原语、用户选线
        │ 引用
第三层 · 实现设计（随代码演进）
  v4-design.md                具体怎么做：表、接口、步骤、状态机
```

| 文档 | 权威范围 | 不负责 |
|---|---|---|
| `platform-architecture.md` | 平台定位、能力边界、产物契约、演进路线 | 具体表结构与接口 |
| `pipelines.md` | 流水线拓扑、原语、选线规则、终止条件 | 步骤 A–D 的提示词与判定细节 |
| `v4-design.md` | 数据模型、接口、状态机、五步向导、安全与端口 | 平台定位论述、流水线拓扑理论 |

## 2. 模块文档

| 文档 | 内容 | 状态 |
|---|---|---|
| `automation-rules-design.md` | 自动化规则引擎（§1–§4、§6–§8）+ 档案库（§5） | **待拆分**：两个独立模块暂合并，见 §5 说明 |
| `infrastructure-module.md` | 工具箱：登记、检测、升级、清理 | 已实现 |
| `web-ui-feasibility.md` | Web UI 方案依据（历史调研） | 已采纳，保留依据 |
| `browser-shell-research.md` | Tauri 2 选型依据（历史调研） | 已采纳，保留依据 |
| `gui-shell.md` | 桌面壳构建、图标、桥接契约 | 已实现 |

> `web-ui-feasibility.md` 与 `browser-shell-research.md` 是**历史决策依据**，不作为现行规范；现行规范以上表前三层为准。

## 3. 需求矩阵

每条需求对应：定义在哪（文档 §）、实现在哪（代码）、当前状态。

| 需求 | 定义 | 实现 | 状态 |
|---|---|---|---|
| 平台四层结构 | platform §2 | 整体架构 | 已实现 |
| 能力边界（仅浏览器） | platform §3 | — | 约束（非功能） |
| 产物机制（版本/发布/只读） | platform §5.5 | `artifacts.py` | 已实现 |
| 自举闭环 | platform §4 | — | 目标态（部分达成） |
| 流水线 · 接力迭代 | pipelines §3.1 | `pipeline.py`（与 AB 串接） | 已实现（未抽象） |
| 流水线 · AB 赛马 | pipelines §3.2 | `pipeline.py`（方案阶段） | 已实现（未抽象） |
| 流水线 · 圆桌会议 | pipelines §3.3 | — | **需求登记，未实现** |
| 用户选线 | pipelines §5 | 向导（缺） | **未实现** |
| 任务类型默认流水线 | pipelines §5 | — | **未实现** |
| 五步任务向导 | v4 §3 | `web/app.js` | 已实现（缺选线步骤） |
| 任务书 / 方案 / 执行 / 终审 | v4 §7 | `pipeline.py` | 已实现 |
| 结构化判定协议 | v4 §6 | `pipeline.py` | 已实现 |
| 任务状态机 | v4 §7.1 | `tasks.py` | 已实现 |
| git worktree 痕迹 | v4 §4.1 | `tasks.py` | 已实现 |
| 任务归档 | v4 §4.2 | `tasks.py` | 已实现 |
| 启动自检 | v4 §9.2 | `preflight.py` | 已实现 |
| 工具箱 · 登记与检测 | infrastructure-module | `infra.py` | 已实现 |
| 工具箱 · 产物化 | platform §6 | — | **未实现** |
| 档案库 · 骨架（导入/构建/产物容器） | automation-rules-design §5 | `archive.py` + `web/app.js` | 已实现 |
| 档案库 · 内容产物化 | automation-rules-design §5.4 | `artifacts.py`（机制已通） | 机制已实现，内容待任务产出 |
| 自动化规则引擎 | automation-rules-design §1–§4 | — | **未实现** |
| 自动化 · 单例调度 | automation-rules-design §3 | — | **未实现** |
| 保险柜 | v4 §2 | — | 占位 |

## 4. 阅读路径

| 你的目的 | 建议顺序 |
|---|---|
| 了解这个项目是什么 | 根 README → platform-architecture → 本文件 §3 需求矩阵 |
| 改流水线 / 引擎逻辑 | pipelines.md → v4 §6 判定协议 → v4 §7 步骤 |
| 改接口 / 数据模型 | v4 §8.2 接口 → v4 §11 数据模型 → 对应模块文档 |
| 加新模块 / 新页面 | platform §5 产物契约 → platform §4 自举闭环 → 模块文档 |
| 排查"文档与代码不符" | 本文件 §3 需求矩阵 → 对应文档 § → 代码 |

## 5. 已知待办

| 项 | 说明 |
|---|---|
| 拆分 `automation-rules-design.md` | 自动化与档案库应各自独立成文 |
| 历史调研归档 | `web-ui-feasibility` / `browser-shell-research` 可移入 `docs/archive/` |
| 流水线抽象显式化 | v4 §7 的固定步骤链待改为"拓扑 + 模型分配 + 终止条件" |
