# lzy-agentic

WSL 任务工作台：把需求整理成任务书，组织多个本地模型做方案、执行与审核，并通过 Web 界面操作。

> 当前状态：v4 设计已定稿，尚未开始实施。后端源码运行，不做二进制打包；Windows 前端计划用 Tauri 2 打包自定义 Shell。

## 架构

- 后端：WSL 中的 Python 服务，负责状态机、MD 产物、SQLite 索引、模型调度和 WebSocket 推送。
- 前端：浏览器页面，提供任务、基础设施、保险柜三个入口。
- Shell：Tauri 2 无边框自绘窗口，启动最大化，自定义关闭按钮二次确认；后续可打包 Linux / macOS 版。
- 调用链：Ornith 出任务书 → 多模型出详细方案 → opencode 执行 → 多级审核 → 人工确认。

## 功能模块

- **任务**：五步向导、任务列表、实时时间线、审核报告、人工介入。
- **基础设施**：开发工具的路径、参数、安装检测、升级维护、数据清理登记与管理。
- **保险柜**：存放用户名密码、密钥文件等敏感信息；当前仅预留入口。

## 设计文档

- [v4 总设计](docs/v4-design.md) — 唯一权威设计
- [Web UI 架构](docs/web-ui-feasibility.md)
- [浏览器壳选型](docs/browser-shell-research.md)
- [基础设施模块](docs/infrastructure-module.md)
- [历史方案](docs/workplan.md)

## 仓库

https://github.com/zhuxiangwei/lzy-agentic.git
