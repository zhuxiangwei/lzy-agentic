"""WS 控制命令骨架（§8）：前端动作 → 后端分发处理。

协议：前端经 WS 发 {type: "control", action, task_id, payload}，
后端处理后回 {type: "control_ack", action, task_id, ok, ...}。

动作：
- abort            终止任务（→ aborted）
- archive          发起归档（仅 done）
- confirm_taskbook 确认任务书（→ plan_dual，骨架：真实推进待流水线）
- answer_question  回答模型提问（骨架：真实转发待 opencode SDK）
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable

from . import tasks


async def _abort(task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    note = payload.get("note") or "人工终止"
    updated = tasks.set_status(task_id, "aborted", note)
    return {"status": "aborted", "found": bool(updated)}


async def _archive(task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {"result": tasks.archive_task(task_id)}


async def _confirm_taskbook(task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """确认任务书：可带编辑内容；打 tag 后启动方案流水线（§7 步骤 B）。"""
    from . import pipeline

    edited = payload.get("edited") if isinstance(payload, dict) else None
    result = pipeline.worker.confirm_taskbook(task_id, edited)
    return {"status": result.get("status", "plan_dual"), "found": True,
            "started": result.get("started", False)}


async def _answer_question(task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    # 骨架：真实实现需经 opencode SDK 的 question/{requestID}/reply 转发
    return {"note": "answer_question 待接入 opencode SDK", "echo": payload}


ACTIONS: dict[str, Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]] = {
    "abort": _abort,
    "archive": _archive,
    "confirm_taskbook": _confirm_taskbook,
    "answer_question": _answer_question,
}


async def handle(msg: dict[str, Any]) -> dict[str, Any]:
    """处理一条控制命令，返回应答（由调用方发回 WS）。"""
    action = str(msg.get("action", ""))
    task_id = str(msg.get("task_id", ""))
    payload = msg.get("payload") or {}
    fn = ACTIONS.get(action)
    if fn is None:
        return {"type": "control_ack", "action": action, "ok": False,
                "error": f"未知动作: {action}"}
    try:
        result = await fn(task_id, payload)
        return {"type": "control_ack", "action": action, "task_id": task_id,
                "ok": True, **result}
    except Exception as exc:  # 含 ValueError / GitError，统一回错误不崩 WS
        return {"type": "control_ack", "action": action, "task_id": task_id,
                "ok": False, "error": str(exc)}
