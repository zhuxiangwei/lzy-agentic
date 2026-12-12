# Web UI 架构

> 状态：方案已采纳，实现细节见权威文档 `docs/v4-design.md`
> 目标：WSL 运行主体服务，Windows 浏览器/Shell 访问 Web 系统操作任务

---

## 环境事实

| 项 | 结果 |
|---|---|
| Windows 访问 WSL 服务 | `127.0.0.1:49374` 转发生效（opencode 返回 401） |
| WSL 网络模式 | NAT 模式即可，localhost 端口转发自动生效，无需镜像网络或 portproxy |
| WSL | Python 3.14.4、pip 25.1.1；有 `jinja2`、`websockets`，无 FastAPI/Flask/aiohttp；Node 22 / npm 9 |
| 资源 | 8 CPU / 20GB 内存，足够单任务串行流水线 |

---

## 目标架构

```
Windows 侧 Tauri Shell（系统 WebView2）
    │  http://127.0.0.1:<port>?token=<token>
    ▼
WSL 后端服务（Python FastAPI + uvicorn）
    ├─ HTTP：任务/基础设施 CRUD、文件选择器、URL 登记、静态页
    ├─ WebSocket（主通道）：实时事件 + 控制命令
    ├─ File Explorer：基于 Linux 路径的只读目录/文件浏览
    ├─ 状态机 + MD 产物 + git 痕迹数据库
    └─ 模型适配层
         ├─ qie-ai：只切换底座（llamacpp / strata hy4 / strata inkling）
         ├─ opencode：内外网双 provider（lan-llm / wan-llm）+ providerID/modelID 指定模型
         └─ Windows 部署：Ornith（按需启停）
```

`qie_ai` 只切底座；具体模型在 opencode 中有内外两套平行 provider，模型名后半段相同，provider 前缀由全局设定「引擎」决定（v4 §2.1/§5）。两个 Qwen 走 `llamacpp`，Hy4 与 Inkling 分别走 `strata hy4` / `strata inkling`。

---

## 路径与文件选择

后端提供只读 File Explorer：`GET /api/fs/browse?path=...`，前端做路径面包屑、目录树、多选。

- 访问范围写死为个人目录两根：WSL `$HOME` 与 Windows `%USERPROFILE%`（`/mnt/c/Users/<user>`）；不做白名单配置；`resolve` 后按前缀比较，`..` 与符号链接逃逸被挡。
- 向导第 2 步必须选择项目文件夹作工作目录，取第一个选中目录，其余为只读参考；未选则阻止下一步。
- `task.cwd` = 用户选定的项目文件夹（opencode 工作目录）；后端存储目录只放内部会话/产物/报告，永远不作为工作目录。
- 全部用 Linux 绝对路径传递，不复制项目目录。

---

## 附件通道

- 不做文件上传，不设大小上限。
- 附件只通过三种方式加入：文件管理器多选文件、多选目录、粘贴多个 URL。
- 本地文件/目录传绝对路径并写入 `inputs/manifest.md`；URL 原样登记进 `manifest.md`（类型/地址/备注），后端不下载正文，不引入二手内容。
- 依赖只需 `fastapi + uvicorn`，用户级全局安装（`pip install --user`）。

---

## 实时通信

- 后台单任务 worker，HTTP 请求不同步等待模型跑完。
- WebSocket 推实时事件：步骤开始/结束、当前模型、产物路径、判定结论、错误、模型提问列表框、终止通知；控制命令：确认任务书、提问回答、终止、发起归档。失败不续跑、无人工裁决。
- HTTP 只承担 CRUD、静态页、文件选择器查询、URL 登记；无文件上传端点。
- 事件结构 `{type, task_id, step, model, level, message, artifact, verdict, ts}`；状态每步落库，页面刷新后重连回放。

---

## 安全与端口

- 只绑定 `127.0.0.1`，不监听 `0.0.0.0`。
- token 必填：URL 参数传入，HTTP/WS 校验；静态页与根路径豁免（页面本身无敏感数据）。
- 端口默认 `8765`，避开 49374 / 8090 / 8094。
- 未来经 SSH 隧道 + nginx 反代发布公网，TLS 由 nginx 终止，后端仍只监听本地并保留 token 校验。

---

## 服务生命周期与自检

`start.sh` 手动执行：环境自检 → 后台持久化启动后端（日志写文件）→ 轮询端口就绪 → 拉起 Tauri Shell（或浏览器兜底）访问 `http://127.0.0.1:<port>?token=<token>`。关闭终端不影响后端；停止须显式操作。

启动自检仅两项：

| 检查项 | 方法 | 不通过处理 |
|---|---|---|
| qie-ai 可用 | `qie_ai status` 能返回 JSON（助手 `:8099` 可达），不解析忙闲/单元细节 | 中文提示并退出 |
| opencode serve 正常 | `49374` 带鉴权探活（裸 HTTP 401 属预期）；未运行则先拉起 | 拉起失败 → 退出 |

其余依赖不做启动预检：Ornith 用时直接重启，用不了即报错终止；A–D 模型经 opencode 调用，opencode 报错即终止；底座切换在执行期进行。进入执行由用户确认，资源获取靠执行期重启模型服务，不做执行前空闲判定。

---

## 浏览器误关闭的应对

- 网页层 `beforeunload` 弹二次确认（通用文案，拦不住任务管理器/关机）。
- 后端状态每步落库，WS 断开只视为"前端离线"，不终止任务；重开页面回放状态。
- 自定义浏览器壳采用 Tauri 2（Windows WebView2 已装 158.0.4370.61）：无边框皮肤、隐藏创建、页面就绪后最大化显示；页面内自绘窗口控制（最小化 / 最大化还原 / 退出），退出二次确认。详见 `docs/browser-shell-research.md`。

---

## 待确认

1. SSH 隧道 + nginx 公网发布细节。
2. Tauri 2 异形/透明窗口在三平台的实际表现。
