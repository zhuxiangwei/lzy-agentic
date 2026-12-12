# 档案库模块设计

> 状态：骨架已实现（导入 / 构建入口 / 产物容器 / 版本列表），产物机制已通（`artifacts.py`），具体内容待任务产出。日期：2026-12-12
> 关联：[平台架构](platform-architecture.md) §5 产物契约 · [通用约定](conventions.md) · [流水线抽象](pipelines.md)
> 定位：骨架为代码、内容为产物。**代码不做任何视图渲染与关联推断。**

## 1. 定位：骨架 + 产物

档案库**不是一个写死的页面，而是"骨架 + 产物"**：

| 层 | 内容 | 归属 |
|---|---|---|
| **骨架** | 路由、空态、导入目录、构建入口、产物容器（iframe）、版本列表 | 代码（稳定） |
| **产物** | 星图/目录树/统计等一切视图，以及节点语义、关联、分组 | AI 任务产出（可反复重生成） |

**代码不做任何内容推断**：不解析 remote 猜关联、不决定布局、不渲染具体视图。这些都属于"内容"，由任务读素材后产出 HTML。

- **初始为空**：安装后无内容，用户手动导入目录（可多个）作为分析素材
- **纯只读**：不拉取、不更新、不提交、不推送、不 diff、不切分支；移除导入不删磁盘文件
- **产物先草稿后发布**：AI 产出进 draft，人工确认后才 published 生效；旧版本保留可回滚

## 2. 骨架提供什么

1. **导入目录**：复用只读文件选择器（`scope=attachment`），写入 `archive_source` 表
2. **构建入口**：点「构建档案地图」弹出任务书模板（关键词），可编辑、可复制到新建任务
3. **产物容器**：`<iframe sandbox="allow-scripts">` 加载 `/api/artifacts/archive/published`
4. **版本列表**：显示各版本的 status / 时间 / 体积，用于确认与回滚
5. **刷新状态**：清缓存重扫各仓库的修改状态

## 3. 事实数据（供任务作为输入）

骨架只提供客观事实，不提供任何推断：

| 数据 | 来源 | 用途 |
|---|---|---|
| 仓库清单 | `archive_source` 表 | 任务素材 |
| remote 原文 | `git remote get-url origin` | 任务素材（由 AI 判断关联） |
| 文件/目录数 | 目录遍历（跳过 node_modules 等） | 任务素材（规模） |
| 最后提交时间 | `git log -1 --format=%cI` | 任务素材（活跃度） |
| 是否有未提交改动 | `git status --porcelain` 布尔化 | 任务素材 + 骨架标记 |

**已否决的实现**（不得再加入代码）：

- ~~`_parse_remote` 解析 host/owner 后自动推断关联~~ —— 关联应由 AI 语义分析产出
- ~~`same_owner` / `same_host` / `same_parent_dir` 规则生成边~~ —— 硬编码推断，误报且单薄
- ~~按 `remote_host` 分簇、环形布局~~ —— 布局属于内容，不是代码的事
- ~~`renderArchive` 里写死星图 + 列表 + 目录树~~ —— 视图属于产物

## 4. 产物契约

```json
// POST /api/artifacts/archive
{
  "html": "<!DOCTYPE html>…",      // 单文件页面，内联 CSS/JS
  "data": { "sources": [...], "links": [...] },  // 注入为 window.__LZY_DATA__
  "prompt": "构建档案库页面…",      // 生成时投喂的关键词，可追溯
  "generated_by": "t-xxxx"          // 可选，关联任务
}
```

**页面约束**（写入任务书）：

1. 单文件 HTML，内联样式与脚本；禁止外网资源（可引用本地 `/vendor/force-graph.min.js`）
2. 数据只从 `window.__LZY_DATA__` 读取；**不得调用任何后端接口**（产物只读）
3. 视觉遵循现有风格：深色、等宽字体、青色主色、克制留白
4. 页面自带图例与空态说明

**加载方式**：`GET /api/artifacts/archive/published` 返回 HTML，后端在 `</head>` 前注入
`window.__LZY_DATA__`，并下发 CSP（`default-src 'none'`，仅允许 inline 样式/脚本与本地资源）。
前端用 `<iframe sandbox="allow-scripts">` 加载——**没有 same-origin，产物无法读取父页面**。

## 5. 版本与确认

```
任务产出 → POST /api/artifacts/archive（draft）
   ↓ 人工在版本列表里确认
POST /api/artifacts/{id}/publish（published，旧版本转 archived）
   ↓ 不满意
重新构建 → 新 draft → 发布 → 旧版本仍可回滚
```

已发布版本不允许直接删除（需先发布其他版本）。

## 6. 本期边界

- 做：导入目录、构建入口、产物容器、版本发布与回滚、事实数据接口
- 不做：任何硬编码的视图渲染、关联推断、布局算法
- 不做：检索引擎、标签分类、任务/规则关联、版本历史查看、任何 git 写操作
