# lzy-agentic

WSL 任务工作台：把需求整理成任务书，组织多个本地模型做方案、执行与审核，并通过 Web 界面操作。

> 当前状态：后端与前端三入口主体已实现，Windows 壳子已构建为 `lzy-agentic.exe`；收尾核对（2026-12-12）发现 6 处 P0 运行时断裂与 25 处功能缺口（去重；空闲判定相关项已随同日需求变更移除，余 5 处 P0，定稿记录见审计报告第七、八节），**开发冻结待修复**——逐条见 [实现核对报告](audit/requirements-audit.md)，文档问题见 [文档审计报告](audit/docs-audit.md)。设计见 v4 总设计，接口一览见其 §8.2。

## 架构

- 后端：WSL 中的 Python 服务，负责状态机、MD 产物、SQLite 索引、模型调度和 WebSocket 推送。
- 前端：浏览器页面，提供任务、基础设施、保险柜三个入口。
- Shell：Tauri 2 无边框自绘窗口，隐藏创建并在页面就绪后最大化显示；窗口控制（最小化 / 最大化还原 / 退出）由页面按钮承担，退出走二次确认；单实例；已可打包 msi / nsis，后续可出 Linux / macOS 版。
- 调用链：Ornith 出任务书 → 多模型出详细方案 → opencode 执行 → 多级审核，结果即终审（无人工评价环节，归档由人工发起）。

## 功能模块

- **任务**：五步向导、任务列表、实时时间线、审核报告、人工介入。
- **基础设施**：开发工具的路径、参数、安装检测、升级维护、数据清理登记与管理。
- **保险柜**：存放用户名密码、密钥文件等敏感信息；当前仅预留入口。

## 设计文档

- [v4 总设计](docs/v4-design.md) — 唯一权威实现设计
- [平台架构](docs/platform-architecture.md) — 顶层定位：壳子/控制台/能力边界/自举闭环/产物契约
- [流水线抽象](docs/pipelines.md) — 接力迭代 / AB 赛马 / 圆桌会议，用户可选
- [Web UI 架构](docs/web-ui-feasibility.md)
- [浏览器壳选型](docs/browser-shell-research.md)
- [基础设施模块](docs/infrastructure-module.md)
- [Shell 构建与对接契约](docs/gui-shell.md)
- [自动化规则引擎设计](docs/automation-rules-design.md) — 条件触发 → 生成不启动的任务，人工批准执行（待开发）

## 仓库

https://github.com/zhuxiangwei/lzy-agentic.git
