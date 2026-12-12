"""FastAPI 应用：静态托管 web/、token 校验、任务 REST、WebSocket 事件。

仅监听 127.0.0.1；所有 HTTP/WS 请求需带 token（查询参数或 X-LZY-Token 头）。
"""
from __future__ import annotations

import asyncio
import json
import os
import signal
import time
from typing import Any

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import tasks
from .config import settings
from .db import init_db
from .events import hub

app = FastAPI(title="LZY Agentic", docs_url=None, redoc_url=None)


# ── token 校验 ────────────────────────────────────────────────
def _token_from(request_or_ws: Any) -> str:
    # 查询参数优先（前端 URL ?token=），其次请求头
    qp = getattr(request_or_ws, "query_params", None)
    if qp is not None:
        t = qp.get("token")
        if t:
            return t
    # WebSocket 没有 headers 时的兜底交给调用方；HTTP 走 headers
    headers = getattr(request_or_ws, "headers", None)
    if headers is not None:
        return headers.get("x-lzy-token", "")
    return ""


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    path = request.url.path
    # 静态资源与根页面不拦截（页面自身带 token 供后续 API 调用）；API 一律校验
    if not path.startswith("/api/"):
        return await call_next(request)
    if _token_from(request) != settings.token:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return await call_next(request)


# ── 生命周期 ─────────────────────────────────────────────────
@app.on_event("startup")
async def _startup() -> None:
    init_db()
    hub.bind_loop(asyncio.get_running_loop())


# ── 数据模型 ─────────────────────────────────────────────────
class TaskCreate(BaseModel):
    title: str
    type: str
    cwd: str
    ref_dirs: list[str] = []
    settings_note: str = ""
    attachments: list[dict[str, Any]] = []
    network: str = "lan-llm"
    request_text: str = ""
    module: str | None = None


# ── REST ─────────────────────────────────────────────────────
@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "service": "lzy-agentic", "version": "0.1.0"}


@app.get("/api/status")
async def api_status() -> dict[str, Any]:
    """运行状态（§9.2 自检）：qie-ai 就绪、推理机空闲，供顶部状态芯片。"""
    from . import status as status_probe

    try:
        return status_probe.snapshot()
    except Exception as exc:  # 探测异常降级为不可用，不把状态端点打成 500
        return {"qie_ready": False, "opencode_ready": False,
                "pipeline_busy": False, "error": str(exc)}


@app.get("/api/settings")
async def api_get_settings() -> dict[str, Any]:
    """全局设定（§2.1）：当前网络 provider。"""
    return settings.load_runtime()


@app.put("/api/settings")
async def api_put_settings(body: dict[str, Any]) -> dict[str, Any]:
    """更新全局设定；切换网络只影响之后新建的会话。"""
    net = body.get("network")
    if net is not None and net not in ("lan-llm", "wan-llm"):
        raise HTTPException(status_code=400, detail="network 只能是 lan-llm 或 wan-llm")
    return settings.save_runtime({k: str(v) for k, v in body.items() if v is not None})


@app.get("/api/tasks")
async def api_list_tasks(status: str | None = None) -> dict[str, Any]:
    return {"tasks": tasks.list_tasks(status)}


@app.post("/api/tasks")
async def api_create_task(body: TaskCreate) -> dict[str, Any]:
    try:
        return tasks.create_task(body.title, body.type, body.cwd, body.ref_dirs,
                                 settings_note=body.settings_note,
                                 attachments=body.attachments,
                                 network=body.network,
                                 request_text=body.request_text,
                                 module=body.module)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/tasks/{task_id}")
async def api_task_detail(task_id: str) -> dict[str, Any]:
    detail = tasks.task_detail(task_id)
    if not detail:
        raise HTTPException(status_code=404, detail="task not found")
    return detail


@app.post("/api/tasks/{task_id}/status")
async def api_set_status(task_id: str, body: dict[str, str]) -> dict[str, Any]:
    try:
        updated = tasks.set_status(task_id, body.get("status", ""), body.get("note"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not updated:
        raise HTTPException(status_code=404, detail="task not found")
    return updated


@app.delete("/api/tasks/{task_id}")
async def api_delete_task(task_id: str) -> dict[str, Any]:
    try:
        return tasks.delete_task(task_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@app.post("/api/tasks/{task_id}/archive")
async def api_archive_task(task_id: str) -> dict[str, Any]:
    """人工发起归档（§4.2）：仅已结束（done）任务可归档。"""
    from . import gitops

    if not tasks.get_task(task_id):
        raise HTTPException(status_code=404, detail="task not found")
    try:
        return tasks.archive_task(task_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except gitops.GitError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/tasks/{task_id}/artifact")
async def api_task_artifact(task_id: str, name: str) -> dict[str, Any]:
    """读取任务产物 MD（只允许 storage_dir 内的单层文件名，防路径穿越）。"""
    from pathlib import Path

    task = tasks.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="task not found")
    # 只接受纯文件名，拒绝任何路径分隔符或 ..
    if not name or "/" in name or "\\" in name or ".." in name:
        raise HTTPException(status_code=400, detail="非法产物名")
    storage = Path(task["storage_dir"]).resolve()
    target = (storage / name).resolve()
    if storage not in target.parents and target.parent != storage:
        raise HTTPException(status_code=400, detail="越界路径")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="产物不存在")
    return {"name": name, "content": target.read_text(encoding="utf-8", errors="replace")}


@app.post("/api/tasks/{task_id}/taskbook")
async def api_taskbook(task_id: str) -> dict[str, Any]:
    """步骤 A：Ornith 生成+审核任务书（后台跑，HTTP 不阻塞）。"""
    from . import pipeline

    if not tasks.get_task(task_id):
        raise HTTPException(status_code=404, detail="task not found")
    try:
        pipeline.worker.start_taskbook(task_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {"started": True, "task_id": task_id}


@app.get("/api/tasks/{task_id}/status")
async def api_task_status(task_id: str) -> dict[str, Any]:
    task = tasks.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="task not found")
    return {"id": task["id"], "status": task["status"], "updated_at": task["updated_at"]}


from . import infra  # noqa: E402  基础设施与文件选择器路由


@app.get("/api/infra/tools")
async def infra_list(category: str | None = None) -> dict[str, Any]:
    return {"tools": infra.list_tools(category)}


@app.get("/api/infra/tools/{tool_id}")
async def infra_get(tool_id: str) -> dict[str, Any]:
    tool = infra.get_tool(tool_id)
    if not tool:
        raise HTTPException(status_code=404, detail="tool not found")
    return tool


@app.post("/api/infra/tools")
async def infra_create(body: dict[str, Any]) -> dict[str, Any]:
    try:
        return infra.create_tool(body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.put("/api/infra/tools/{tool_id}")
async def infra_update(tool_id: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        tool = infra.update_tool(tool_id, body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not tool:
        raise HTTPException(status_code=404, detail="tool not found")
    return tool


@app.delete("/api/infra/tools/{tool_id}")
async def infra_delete(tool_id: str) -> dict[str, Any]:
    return {"deleted": infra.delete_tool(tool_id)}


@app.post("/api/infra/tools/{tool_id}/check")
async def infra_check(tool_id: str) -> dict[str, Any]:
    try:
        return infra.check_tool(tool_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/infra/tools/{tool_id}/upgrade")
async def infra_upgrade(tool_id: str) -> dict[str, Any]:
    try:
        return infra.upgrade_tool(tool_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/infra/tools/{tool_id}/cleanup/preview")
async def infra_cleanup_preview(tool_id: str) -> dict[str, Any]:
    try:
        return infra.cleanup_preview(tool_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/infra/tools/{tool_id}/cleanup/execute")
async def infra_cleanup_execute(tool_id: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        return infra.cleanup_execute(tool_id, body.get("selected") or [])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/infra/actions")
async def infra_actions(tool_id: str | None = None) -> dict[str, Any]:
    return {"actions": infra.list_actions(tool_id)}


@app.get("/api/infra/export")
async def infra_export() -> dict[str, Any]:
    """导出工具登记（可存为 JSON 版本化）。"""
    return {"tools": infra.export_tools()}


@app.post("/api/infra/import")
async def infra_import(body: dict[str, Any]) -> dict[str, Any]:
    """导入工具登记；body: {tools: [...], replace?: bool}。不执行任何命令。"""
    try:
        return infra.import_tools(body.get("tools") or [],
                                  replace=bool(body.get("replace")))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/fs/browse")
async def fs_browse(path: str | None = None, scope: str = "attachment") -> dict[str, Any]:
    """文件选择器：只读列目录（§8/§10）。

    scope=attachment：个人目录（任务附件/工作目录）；
    scope=tool：Windows 固定磁盘 + WSL PATH（登记工具路径）。
    """
    if scope not in ("attachment", "tool"):
        raise HTTPException(status_code=400, detail="scope 必须是 attachment 或 tool")
    try:
        return infra.browse(path, scope=scope)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/shutdown")
async def api_shutdown(background: BackgroundTasks) -> dict[str, Any]:
    """前端「退出并停止后端」：先返回响应，再延迟给自身进程发 SIGTERM 优雅退出。

    延迟是为了让本响应的数据先送到前端（前端随后关窗），避免连接被提前中断。
    """

    def _terminate() -> None:
        time.sleep(0.4)
        try:
            os.kill(os.getpid(), signal.SIGTERM)
        except ProcessLookupError:
            pass

    # 在响应返回后执行，不阻塞本请求。
    background.add_task(_terminate)
    return {"ok": True, "note": "shutting down"}


# ── WebSocket ────────────────────────────────────────────────
@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    if _token_from(ws) != settings.token:
        await ws.close(code=4401)
        return
    await hub.connect(ws)
    try:
        await ws.send_text(json.dumps({"type": "hello", "ts": ""}, ensure_ascii=False))
        while True:
            msg = await ws.receive_text()  # 控制命令入口（abort/confirm/answer/archive）
            try:
                data = json.loads(msg)
            except ValueError:
                data = {}
            if data.get("type") == "ping":
                await ws.send_text(json.dumps({"type": "pong"}, ensure_ascii=False))
            elif data.get("type") == "control":
                from . import control

                ack = await control.handle(data)
                await ws.send_text(json.dumps(ack, ensure_ascii=False))
    except WebSocketDisconnect:
        await hub.disconnect(ws)
    except Exception:
        await hub.disconnect(ws)


# ── 档案库（§5）：只读事实数据，供 AI 任务作为输入 ──────────────
from . import archive  # noqa: E402


@app.get("/api/archive/sources")
async def archive_sources() -> dict[str, Any]:
    return {"sources": archive.list_sources()}


@app.post("/api/archive/sources")
async def archive_add(body: dict[str, Any]) -> dict[str, Any]:
    try:
        return archive.create_source(str(body.get("path") or ""),
                                     body.get("name") or None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/archive/sources/{sid}")
async def archive_remove(sid: str) -> dict[str, Any]:
    return {"deleted": archive.remove_source(sid)}


@app.post("/api/archive/refresh")
async def archive_refresh() -> dict[str, Any]:
    """刷新各仓库修改状态（清缓存重扫）。"""
    archive.invalidate_modified()
    return {"sources": archive.list_sources()}


@app.get("/api/archive/sources/{sid}/tree")
async def archive_tree(sid: str, depth: int = 2) -> dict[str, Any]:
    try:
        return archive.scan_tree(sid, depth=max(1, min(depth, 6)))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/archive/context")
async def archive_context() -> dict[str, Any]:
    """给 AI 任务的分析素材：档案源事实清单（无任何推断）。"""
    return archive.build_context()


# ── 模块产物（§5）：AI 产出的页面与数据，按版本发布 ──────────
from . import artifacts  # noqa: E402


@app.get("/api/artifacts/{module}")
async def artifacts_list(module: str) -> dict[str, Any]:
    try:
        return {"versions": artifacts.list_versions(module)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/artifacts/{module}")
async def artifacts_submit(module: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        return artifacts.submit(module, str(body.get("html") or ""),
                                body.get("data"), str(body.get("prompt") or ""),
                                body.get("generated_by") or None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/artifacts/{module}/published")
async def artifacts_published(module: str):
    """直接返回 HTML 给 iframe 加载（数据已注入）。"""
    try:
        html = artifacts.render_html(module)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if html is None:
        raise HTTPException(status_code=404, detail="该模块尚无已发布产物")
    return Response(content=html, media_type="text/html; charset=utf-8",
                    headers={"Content-Security-Policy": "default-src 'none'; "
                             "style-src 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
                             "img-src 'self' data:; font-src 'self' data:"})


@app.post("/api/artifacts/{module}/{pid}/publish")
async def artifacts_publish(module: str, pid: str) -> dict[str, Any]:
    try:
        return artifacts.publish(module, pid)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/artifacts/{module}/{pid}")
async def artifacts_remove(module: str, pid: str) -> dict[str, Any]:
    try:
        return {"deleted": artifacts.remove(module, pid)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ── 静态托管（放最后，避免覆盖 /api 与 /ws）──────────────────
if settings.web_dir.exists():
    app.mount("/", StaticFiles(directory=str(settings.web_dir), html=True), name="web")


@app.get("/favicon.ico")
async def favicon() -> FileResponse:
    icon = settings.web_dir / "favicon.ico"
    if icon.exists():
        return FileResponse(icon)
    raise HTTPException(status_code=404)
