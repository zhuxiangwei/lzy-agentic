"""任务服务层：CRUD、状态迁移、事件落库与广播。"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from .db import row_to_dict, tx
from .events import hub

TASK_TYPES = {"需求", "调研", "运维", "开发", "测试", "审核"}

# 状态机（§7.1）。draft→taskbook_review→plan_dual→plan_merge→plan_confirm
# →execution_A→review_B→(revise_B→review_C)→final_review_D→done/aborted
STAGES = ["draft", "taskbook_review", "plan_dual", "plan_merge", "plan_confirm",
          "execution_A", "review_B", "revise_B", "review_C", "final_review_D", "done"]


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def record_event(task_id: str | None, level: str, message: str) -> dict[str, Any]:
    ts = _now()
    with tx() as conn:
        cur = conn.execute(
            "INSERT INTO event(task_id, level, message, ts) VALUES (?,?,?,?)",
            (task_id, level, message, ts),
        )
        event = {"id": cur.lastrowid, "task_id": task_id, "level": level,
                 "message": message, "ts": ts}
    hub.emit_sync({"type": "event", **event})
    return event


def create_task(title: str, task_type: str, cwd: str,
                ref_dirs: list[str] | None = None) -> dict[str, Any]:
    if task_type not in TASK_TYPES:
        raise ValueError(f"未知任务类型: {task_type}")
    if not cwd:
        raise ValueError("工作目录必填")
    tid = _uid("t")
    ts = _now()
    storage_dir = f"{cwd}/.lzy-agentic/tasks/{tid}"
    with tx() as conn:
        conn.execute(
            """INSERT INTO task(id,title,type,cwd,ref_dirs,storage_dir,status,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (tid, title, task_type, cwd,
             json.dumps(ref_dirs or [], ensure_ascii=False),
             storage_dir, "draft", ts, ts),
        )
    record_event(tid, "info", f"任务已创建：{title}")
    return get_task(tid)  # type: ignore[return-value]


def list_tasks(status: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM task"
    args: list[Any] = []
    if status:
        sql += " WHERE status=?"
        args.append(status)
    sql += " ORDER BY updated_at DESC"
    with tx() as conn:
        rows = conn.execute(sql, args).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["ref_dirs"] = json.loads(d.get("ref_dirs") or "[]")
        result.append(d)
    return result


def get_task(task_id: str) -> dict[str, Any] | None:
    with tx() as conn:
        row = conn.execute("SELECT * FROM task WHERE id=?", (task_id,)).fetchone()
    d = row_to_dict(row)
    if d:
        d["ref_dirs"] = json.loads(d.get("ref_dirs") or "[]")
    return d


def set_status(task_id: str, status: str, note: str | None = None) -> dict[str, Any] | None:
    if status not in STAGES and status != "aborted":
        raise ValueError(f"未知状态: {status}")
    ts = _now()
    with tx() as conn:
        conn.execute("UPDATE task SET status=?, updated_at=? WHERE id=?",
                     (status, ts, task_id))
    if note:
        record_event(task_id, "info", note)
    hub.emit_sync({"type": "task_updated", "task_id": task_id, "status": status, "ts": ts})
    return get_task(task_id)


def delete_task(task_id: str) -> bool:
    with tx() as conn:
        cur = conn.execute("DELETE FROM task WHERE id=?", (task_id,))
        conn.execute("DELETE FROM step WHERE task_id=?", (task_id,))
        conn.execute("DELETE FROM artifact WHERE task_id=?", (task_id,))
    return cur.rowcount > 0


def task_detail(task_id: str) -> dict[str, Any] | None:
    task = get_task(task_id)
    if not task:
        return None
    with tx() as conn:
        steps = [dict(r) for r in conn.execute(
            "SELECT * FROM step WHERE task_id=? ORDER BY started_at", (task_id,)).fetchall()]
        events = [dict(r) for r in conn.execute(
            "SELECT * FROM event WHERE task_id=? ORDER BY id", (task_id,)).fetchall()]
        artifacts = [dict(r) for r in conn.execute(
            "SELECT * FROM artifact WHERE task_id=? ORDER BY created_at", (task_id,)).fetchall()]
    task["steps"] = steps
    task["events"] = events
    task["artifacts"] = artifacts
    return task
