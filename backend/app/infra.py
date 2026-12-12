"""工具箱登记与只读文件选择器（v4 §10 / §3.1）。

工具由 AI 任务导入登记；人工只查看、拉黑、拖拽调整分类。
后端不执行任何工具命令，检测/升级/清理由任务在 opencode 权限内完成。
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import row_to_dict, tx

CATEGORIES = ["开发环境", "网络", "工具软件", "调试和日志", "自动测试", "浏览器",
              "办公套件", "图像处理", "三维建模", "游戏引擎", "音视频"]
PATH_KINDS = {"file", "dir", "url", "cmd"}


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _dump(value: Any) -> str:
    return json.dumps(value if value is not None else [], ensure_ascii=False)


def _load(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def _row_tool(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["args"] = _load(d.get("args"), {})
    d["env"] = _load(d.get("env"), {})
    d["cleanup_rules"] = _load(d.get("cleanup_rules"), [])
    d["enabled"] = bool(d["enabled"])
    d["blacklisted"] = bool(d.get("blacklisted", 0))
    return d


def log_action(tool_id: str | None, action: str, status: str,
               message: str = "", detail: Any = None) -> dict[str, Any]:
    ts = _now()
    with tx() as conn:
        cur = conn.execute(
            "INSERT INTO infra_action(tool_id, action, status, message, detail, ts) "
            "VALUES (?,?,?,?,?,?)",
            (tool_id, action, status, message, _dump(detail), ts))
        return {"id": cur.lastrowid, "tool_id": tool_id, "action": action,
                "status": status, "message": message, "detail": detail, "ts": ts}


def list_actions(tool_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    sql = "SELECT * FROM infra_action"
    args: list[Any] = []
    if tool_id:
        sql += " WHERE tool_id=?"
        args.append(tool_id)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    with tx() as conn:
        rows = conn.execute(sql, args).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["detail"] = _load(d.get("detail"), None)
        out.append(d)
    return out


def list_tools(category: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM infra_tool"
    args: list[Any] = []
    if category and category != "全部":
        sql += " WHERE category=?"
        args.append(category)
    sql += " ORDER BY category, name"
    with tx() as conn:
        rows = conn.execute(sql, args).fetchall()
    return [_row_tool(r) for r in rows]


def get_tool(tool_id: str) -> dict[str, Any] | None:
    with tx() as conn:
        row = conn.execute("SELECT * FROM infra_tool WHERE id=?", (tool_id,)).fetchone()
    return _row_tool(row) if row else None


def export_tools() -> list[dict[str, Any]]:
    return list_tools()


def _valid_tool(data: dict[str, Any]) -> None:
    if str(data.get("category", "")).strip() not in CATEGORIES:
        raise ValueError("分类必须在固定 11 类内")
    if str(data.get("path_kind", "file")).strip() not in PATH_KINDS:
        raise ValueError("未知路径类型")
    if not str(data.get("name", "")).strip() or not str(data.get("path", "")).strip():
        raise ValueError("名称与路径必填")


def import_tools(tools: list[dict[str, Any]], replace: bool = False) -> dict[str, Any]:
    """AI 任务批量登记工具；只写数据，不执行命令。"""
    if not isinstance(tools, list):
        raise ValueError("导入内容必须是工具数组")
    for data in tools:
        if not isinstance(data, dict):
            raise ValueError("工具项必须是对象")
        _valid_tool(data)

    created: list[str] = []
    updated: list[str] = []
    with tx() as conn:
        if replace:
            conn.execute("DELETE FROM infra_tool")
            conn.execute("DELETE FROM infra_action WHERE tool_id IS NOT NULL")
        for data in tools:
            tid = str(data.get("id") or _uid("tool"))
            row = conn.execute("SELECT id FROM infra_tool WHERE id=?", (tid,)).fetchone()
            fields = (
                str(data["category"]).strip(), str(data["name"]).strip(),
                str(data.get("path_kind", "file")).strip(), str(data["path"]).strip(),
                _dump(data.get("args", {})), _dump(data.get("env", {})),
                data.get("version_cmd"), data.get("check_cmd"), data.get("upgrade_cmd"),
                _dump(data.get("cleanup_rules", [])),
                1 if data.get("enabled", True) else 0,
                data.get("notes"), _now(),
            )
            if row:
                conn.execute(
                    """UPDATE infra_tool SET category=?,name=?,path_kind=?,path=?,args=?,env=?,
                       version_cmd=?,check_cmd=?,upgrade_cmd=?,cleanup_rules=?,enabled=?,notes=?,
                       updated_at=? WHERE id=?""",
                    (*fields, tid))
                updated.append(tid)
            else:
                conn.execute(
                    """INSERT INTO infra_tool(id,category,name,path_kind,path,args,env,
                       version_cmd,check_cmd,upgrade_cmd,cleanup_rules,enabled,notes,
                       created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (tid, *fields[:-1], fields[-1], fields[-1]))
                created.append(tid)
    _sync_blacklist()
    log_action(None, "import", "ok", f"导入 {len(created)} 新建 / {len(updated)} 更新")
    return {"created": created, "updated": updated, "total": len(created) + len(updated)}


def set_category(tool_id: str, category: str) -> dict[str, Any] | None:
    """人工拖拽分类；只改 category，不覆盖 AI 登记的其他字段。"""
    if category not in CATEGORIES:
        raise ValueError("分类必须在固定 11 类内")
    with tx() as conn:
        cur = conn.execute("UPDATE infra_tool SET category=?, updated_at=? WHERE id=?",
                           (category, _now(), tool_id))
        if not cur.rowcount:
            return None
    log_action(tool_id, "set_category", "ok", f"分类调整为 {category}")
    return get_tool(tool_id)


def list_blacklist() -> list[dict[str, Any]]:
    with tx() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM infra_blacklist ORDER BY created_at DESC").fetchall()]


def add_blacklist(*, name: str | None = None, path: str | None = None,
                  reason: str = "") -> dict[str, Any]:
    """加入黑名单：只禁用执行，不删除、不隐藏登记。"""
    if not name and not path:
        raise ValueError("黑名单需提供 name 或 path")
    bid = _uid("bl")
    with tx() as conn:
        conn.execute(
            "INSERT INTO infra_blacklist(id,name,path,reason,created_at) VALUES (?,?,?,?,?)",
            (bid, name or None, path or None, reason, _now()))
    _sync_blacklist()
    log_action(None, "add_blacklist", "ok", reason or f"拉黑 {name or path}")
    return {"id": bid, "name": name, "path": path, "reason": reason}


def remove_blacklist(bid: str) -> bool:
    with tx() as conn:
        cur = conn.execute("DELETE FROM infra_blacklist WHERE id=?", (bid,))
        removed = cur.rowcount > 0
    if removed:
        _sync_blacklist()
        log_action(None, "remove_blacklist", "ok", bid)
    return removed


def _sync_blacklist() -> None:
    rows = list_tools()
    entries = list_blacklist()
    with tx() as conn:
        for tool in rows:
            blocked = any(
                (e["name"] and e["name"] == tool["name"]) or
                (e["path"] and e["path"] == tool["path"])
                for e in entries
            )
            conn.execute("UPDATE infra_tool SET blacklisted=? WHERE id=?",
                         (1 if blocked else 0, tool["id"]))


# ── 文件选择器（§3.1）───────────────────────────────────────────
def _allowed_roots() -> list["Path"]:
    roots: list[Path] = []
    home = Path(os.path.expanduser("~")).resolve(strict=False)
    roots.append(home)
    user = os.environ.get("USER") or os.environ.get("LOGNAME") or home.name
    win_home = Path(f"/mnt/c/Users/{user}")
    if win_home.is_dir():
        roots.append(win_home.resolve(strict=False))
    return roots


def _is_allowed(path: "Path", roots: list["Path"]) -> bool:
    try:
        real = path.resolve(strict=False)
    except (OSError, RuntimeError):
        return False
    return any(real == root or root in real.parents for root in roots)


_TOOL_ROOTS_CACHE: tuple[float, list["Path"]] = (0.0, [])


def _tool_roots() -> list["Path"]:
    import time as _time

    global _TOOL_ROOTS_CACHE
    cached_at, cached = _TOOL_ROOTS_CACHE
    if cached and (_time.monotonic() - cached_at) < 300:
        return cached
    roots: list[Path] = []
    ps = shutil.which("powershell.exe") or "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
    if Path(ps).exists():
        cmd = ("Get-CimInstance Win32_LogicalDisk | "
               "Where-Object {$_.DriveType -eq 3} | "
               "Select-Object -ExpandProperty DeviceID")
        try:
            r = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-Command", cmd],
                               capture_output=True, text=True, timeout=30)
            for line in (r.stdout or "").splitlines():
                letter = line.strip().rstrip(":\\").upper()
                if len(letter) == 1 and letter.isalpha():
                    p = Path(f"/mnt/{letter.lower()}")
                    if p.is_dir():
                        roots.append(p)
        except (subprocess.SubprocessError, OSError):
            pass
    for entry in os.environ.get("PATH", "").split(":"):
        if not entry.startswith("/"):
            continue
        p = Path(entry).resolve(strict=False)
        if p.is_dir() and p not in roots:
            roots.append(p)
    if not roots:
        roots = _allowed_roots()
    _TOOL_ROOTS_CACHE = (_time.monotonic(), roots)
    return roots


def browse(path: str | None = None, scope: str = "attachment") -> dict[str, Any]:
    """只读列目录：scope=attachment 限个人目录；scope=tool 开放固定磁盘 + PATH。"""
    roots = _tool_roots() if scope == "tool" else _allowed_roots()
    root = Path(path).expanduser() if path else roots[0]
    if not root.is_dir():
        raise ValueError(f"不是目录: {root}")
    if not _is_allowed(root, roots):
        raise ValueError(f"路径不在允许范围内（{', '.join(str(r) for r in roots)}）")
    entries = []
    for child in sorted(root.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
        if child.is_symlink() and not _is_allowed(child, roots):
            continue
        try:
            st = child.stat()
        except OSError:
            continue
        entries.append({
            "name": child.name,
            "kind": "dir" if child.is_dir() else "file",
            "path": str(child),
            "meta": f"{st.st_size // 1024} KB" if child.is_file() else "",
        })
    return {"path": str(root), "entries": entries, "roots": [str(r) for r in roots]}
