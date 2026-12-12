"""模块产物（§5）：AI 任务产出的页面与数据，按版本管理，人工确认后发布。

平台层代码只负责"装载与呈现"，内容全部来自产物。
产物默认只读：页面在 iframe 沙箱内渲染，数据由后端注入，不回调写接口。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from .db import tx

MODULES = {"archive", "toolbox", "automation"}


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _uid() -> str:
    return f"pa-{uuid.uuid4().hex[:8]}"


def _check_module(module: str) -> str:
    if module not in MODULES:
        raise ValueError(f"未知模块: {module}（可选 {', '.join(sorted(MODULES))}）")
    return module


def submit(module: str, html: str, data: Any = None, prompt: str = "",
           generated_by: str | None = None) -> dict[str, Any]:
    """提交一份产物为 draft：自动取该模块下一个版本号。"""
    _check_module(module)
    if not isinstance(html, str) or not html.strip():
        raise ValueError("产物 html 不能为空")
    if len(html) > 4_000_000:
        raise ValueError("产物过大（上限 4MB）")
    now = _now()
    pid = _uid()
    with tx() as conn:
        row = conn.execute(
            "SELECT COALESCE(MAX(version),0) v FROM module_artifact WHERE module=?",
            (module,)).fetchone()
        version = int(row["v"]) + 1
        conn.execute(
            "INSERT INTO module_artifact (id,module,version,status,html,data,prompt,"
            "generated_by,created_at,published_at) VALUES (?,?,?,?,?,?,?,?,?,NULL)",
            (pid, module, version, "draft", html,
             json.dumps(data, ensure_ascii=False) if data is not None else None,
             prompt, generated_by, now))
    return {"id": pid, "module": module, "version": version, "status": "draft"}


def list_versions(module: str) -> list[dict[str, Any]]:
    """版本列表（不含 html 正文，避免大响应）。"""
    _check_module(module)
    with tx() as conn:
        rows = conn.execute(
            "SELECT id,module,version,status,prompt,generated_by,created_at,published_at,"
            "LENGTH(html) html_size FROM module_artifact WHERE module=? "
            "ORDER BY version DESC", (module,)).fetchall()
    return [dict(r) for r in rows]


def get_published(module: str) -> dict[str, Any] | None:
    """取当前已发布产物（含 html 与 data）。"""
    _check_module(module)
    with tx() as conn:
        row = conn.execute(
            "SELECT * FROM module_artifact WHERE module=? AND status='published' "
            "ORDER BY version DESC LIMIT 1", (module,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["data"] = json.loads(d["data"]) if d.get("data") else None
    return d


def publish(module: str, pid: str) -> dict[str, Any]:
    """发布指定版本：同模块其它 published 降为 archived。"""
    _check_module(module)
    now = _now()
    with tx() as conn:
        row = conn.execute("SELECT id FROM module_artifact WHERE id=? AND module=?",
                           (pid, module)).fetchone()
        if not row:
            raise ValueError("产物不存在")
        conn.execute("UPDATE module_artifact SET status='archived' "
                     "WHERE module=? AND status='published'", (module,))
        conn.execute("UPDATE module_artifact SET status='published', published_at=? "
                     "WHERE id=?", (now, pid))
    return {"ok": True, "id": pid, "status": "published"}


def remove(module: str, pid: str) -> bool:
    """删除草稿；已发布版本不允许直接删（先发布别的版本）。"""
    _check_module(module)
    with tx() as conn:
        row = conn.execute("SELECT status FROM module_artifact WHERE id=? AND module=?",
                           (pid, module)).fetchone()
        if not row:
            return False
        if row["status"] == "published":
            raise ValueError("不能删除已发布版本，请先发布其他版本")
        return conn.execute("DELETE FROM module_artifact WHERE id=?", (pid,)).rowcount > 0


def render_html(module: str) -> str | None:
    """返回可直接给 iframe 的 HTML：注入数据与只读标记。"""
    art = get_published(module)
    if not art:
        return None
    html = art["html"] or ""
    payload = json.dumps({"module": module, "version": art["version"],
                          "data": art["data"]}, ensure_ascii=False)
    inject = f'<script>window.__LZY_DATA__={payload};</script>'
    low = html.lower()
    ix = low.rfind("</head>")
    if ix >= 0:
        return html[:ix] + inject + html[ix:]
    return inject + html
