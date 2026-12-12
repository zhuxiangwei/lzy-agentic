"""基础设施管理（§10）：登记、安装检测、升级、数据清理、操作日志；另含文件选择器。

安全原则（§10）：不提供任意命令输入框，只执行登记时的预定义命令；升级/清理先预览、
二次确认；清理先扫描只读清单→确认→备份→回收站→每批最多 10 项、失败即停；禁止个人目录递归清理。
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
CMD_TIMEOUT = 30
CLEAN_BATCH = 10

# 个人目录，禁止递归清理（§10）
_PERSONAL = {"Desktop", "Documents", "Downloads", "Music", "Pictures", "Videos",
             "Public", "Templates", ".ssh", ".gnupg"}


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


def create_tool(data: dict[str, Any]) -> dict[str, Any]:
    category = str(data.get("category", "")).strip()
    name = str(data.get("name", "")).strip()
    path = str(data.get("path", "")).strip()
    path_kind = str(data.get("path_kind", "file")).strip() or "file"
    if category not in CATEGORIES:
        raise ValueError(f"未知分类: {category}")
    if not name or not path:
        raise ValueError("名称与路径必填")
    if path_kind not in PATH_KINDS:
        raise ValueError(f"未知路径类型: {path_kind}")
    tid = data.get("id") or _uid("tool")
    ts = _now()
    with tx() as conn:
        conn.execute(
            """INSERT INTO infra_tool(id,category,name,path_kind,path,args,env,version_cmd,
                 check_cmd,upgrade_cmd,cleanup_rules,enabled,notes,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (tid, category, name, path_kind, path,
             _dump(data.get("args", {})), _dump(data.get("env", {})),
             data.get("version_cmd"), data.get("check_cmd"), data.get("upgrade_cmd"),
             _dump(data.get("cleanup_rules", [])),
             1 if data.get("enabled", True) else 0, data.get("notes"), ts, ts))
    log_action(tid, "create", "ok", f"登记工具 {name}")
    return get_tool(tid)  # type: ignore[return-value]


def update_tool(tool_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
    tool = get_tool(tool_id)
    if not tool:
        return None
    fields = {k: v for k, v in data.items()
              if k in {"category", "name", "path_kind", "path", "args", "env",
                       "version_cmd", "check_cmd", "upgrade_cmd", "cleanup_rules",
                       "enabled", "notes"}}
    if "category" in fields and fields["category"] not in CATEGORIES:
        raise ValueError(f"未知分类: {fields['category']}")
    if "path_kind" in fields and fields["path_kind"] not in PATH_KINDS:
        raise ValueError(f"未知路径类型: {fields['path_kind']}")
    sets, args = [], []
    for k, v in fields.items():
        sets.append(f"{k}=?")
        if k in {"args", "env", "cleanup_rules"}:
            args.append(_dump(v))
        elif k == "enabled":
            args.append(1 if v else 0)
        else:
            args.append(v)
    if sets:
        sets.append("updated_at=?")
        args.append(_now())
        args.append(tool_id)
        with tx() as conn:
            conn.execute(f"UPDATE infra_tool SET {', '.join(sets)} WHERE id=?", args)
    log_action(tool_id, "update", "ok", "更新工具登记")
    return get_tool(tool_id)


def delete_tool(tool_id: str) -> bool:
    with tx() as conn:
        cur = conn.execute("DELETE FROM infra_tool WHERE id=?", (tool_id,))
        conn.execute("DELETE FROM infra_action WHERE tool_id=?", (tool_id,))
    if cur.rowcount:
        log_action(tool_id, "delete", "ok", "删除工具登记")
    return cur.rowcount > 0


def _run(cmd: str, timeout: int = CMD_TIMEOUT) -> tuple[int, str, str]:
    """执行登记的预定义命令（白名单，非运行时用户输入）。"""
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                           timeout=timeout)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except subprocess.TimeoutExpired:
        return -1, "", f"命令超时（>{timeout}s）"
    except Exception as exc:
        return -1, "", str(exc)


def check_tool(tool_id: str) -> dict[str, Any]:
    """安装检测：check_cmd 判状态，version_cmd 取版本（§10）。"""
    tool = get_tool(tool_id)
    if not tool:
        raise ValueError("工具不存在")
    state = "not_found"
    version = ""
    if tool["check_cmd"]:
        code, out, err = _run(tool["check_cmd"])
        if code == 0:
            state = "installed"
        elif code == -1:
            state = "error"
        else:
            state = "not_found"
        if err and state == "error":
            version = err[:200]
    elif tool["path_kind"] in {"file", "dir"}:
        state = "installed" if Path(tool["path"]).exists() else "not_found"
    if tool["version_cmd"] and state == "installed":
        code, out, _ = _run(tool["version_cmd"])
        if code == 0:
            version = out[:200]
    log_action(tool_id, "check", "ok", f"检测: {state} {version}".strip(),
               {"state": state, "version": version})
    return {"state": state, "version": version}


def upgrade_tool(tool_id: str) -> dict[str, Any]:
    """升级维护：执行登记的 upgrade_cmd（§10）。"""
    tool = get_tool(tool_id)
    if not tool:
        raise ValueError("工具不存在")
    if not tool["upgrade_cmd"]:
        raise ValueError("该工具未登记升级命令")
    code, out, err = _run(tool["upgrade_cmd"], timeout=120)
    ok = code == 0
    msg = out[:500] if ok else (err[:500] or out[:500])
    log_action(tool_id, "upgrade", "ok" if ok else "failed", msg,
               {"code": code})
    return {"ok": ok, "message": msg}


# ── 数据清理（§10）────────────────────────────────────────────
def _personal_guard(path: Path) -> bool:
    """路径是家目录本身或落在其下个人目录内返回 True（禁止递归清理）。"""
    home = Path(os.path.expanduser("~")).resolve()
    resolved = path.resolve()
    if resolved == home:
        return True
    try:
        rel = resolved.relative_to(home)
    except ValueError:
        return False
    return bool(rel.parts) and rel.parts[0] in _PERSONAL


def _scan_rule(rule: dict[str, Any]) -> list[Path]:
    """按 cleanup_rule 扫描待清理项（只读）。"""
    base = Path(rule.get("path", "")).expanduser()
    pattern = rule.get("pattern", "")
    if pattern in ("", "*", "**", "*.*"):
        raise ValueError("清理规则必须指定具体 pattern，禁止宽泛通配符")
    recursive = bool(rule.get("recursive", False))
    if not base.exists():
        return []
    if base.is_file():
        return [base]
    it = base.rglob(pattern) if recursive else base.glob(pattern)
    return sorted(p for p in it if p.is_file())


def cleanup_preview(tool_id: str) -> dict[str, Any]:
    """清理预览：只读扫描，列路径与警告，不删任何东西。"""
    tool = get_tool(tool_id)
    if not tool:
        raise ValueError("工具不存在")
    rules = tool["cleanup_rules"] or []
    if not rules:
        raise ValueError("该工具未登记清理规则")
    items, warnings = [], []
    for rule in rules:
        base = Path(rule.get("path", "")).expanduser()
        if _personal_guard(base):
            warnings.append(f"跳过个人目录（禁止递归清理）: {base}")
            continue
        for p in _scan_rule(rule):
            items.append({"path": str(p), "size": p.stat().st_size})
    log_action(tool_id, "cleanup_preview", "ok",
               f"预览 {len(items)} 项", {"count": len(items)})
    return {"items": items, "warnings": warnings}


def _trash(path: Path) -> None:
    """移到回收站（freedesktop 标准：files + info），可还原到原位置。"""
    trash = Path(os.path.expanduser("~/.local/share/Trash"))
    files, info = trash / "files", trash / "info"
    files.mkdir(parents=True, exist_ok=True)
    info.mkdir(parents=True, exist_ok=True)
    dest = files / path.name
    n = 1
    while dest.exists() or (info / f"{dest.name}.trashinfo").exists():
        dest = files / f"{path.name}.{n}"
        n += 1
    shutil.move(str(path), str(dest))
    (info / f"{dest.name}.trashinfo").write_text(
        f"[Trash Info]\nPath={path.resolve()}\nDeletionDate={_now()}\n", encoding="utf-8")


def cleanup_execute(tool_id: str, selected: list[str]) -> dict[str, Any]:
    """执行清理：备份→回收站→每批最多 10 项、失败即停（§10）。"""
    tool = get_tool(tool_id)
    if not tool:
        raise ValueError("工具不存在")
    if len(selected) > CLEAN_BATCH:
        raise ValueError(f"每批最多清理 {CLEAN_BATCH} 项（本次 {len(selected)} 项），请分批执行")
    # 只允许清理规则内、且非个人目录的路径
    allowed = set()
    for rule in (tool["cleanup_rules"] or []):
        base = Path(rule.get("path", "")).expanduser()
        if _personal_guard(base):
            continue
        for p in _scan_rule(rule):
            allowed.add(str(p.resolve()))
    backup_dir = Path(os.path.expanduser("~/.local/share/lzy-backup")) / tool_id
    deleted, failed = [], []
    for raw in selected:
        p = Path(raw).expanduser()
        key = str(p.resolve())
        if key not in allowed:
            failed.append({"path": raw, "error": "不在清理规则内或属个人目录"})
            continue
        try:
            backup_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, backup_dir / p.name)  # 备份
            _trash(p)                              # 回收站
            deleted.append(raw)
        except Exception as exc:
            failed.append({"path": raw, "error": str(exc)})
            if len(failed) >= 1:  # 失败即停
                break
    log_action(tool_id, "cleanup_execute",
               "ok" if not failed else "failed",
               f"清理 {len(deleted)} 项，失败 {len(failed)}",
               {"deleted": deleted, "failed": failed})
    return {"deleted": deleted, "failed": failed}


# ── 文件选择器（§8）───────────────────────────────────────────
def _allowed_roots() -> list["Path"]:
    """允许浏览的根目录（§3.1）：固定为 WSL 的 $HOME 与 Windows 的 %USERPROFILE%。

    不做白名单配置——只允许访问用户自己的个人目录，其余一律拒绝。
    """
    roots: list[Path] = []
    home = Path(os.path.expanduser("~")).resolve(strict=False)
    roots.append(home)
    # Windows 用户目录在 WSL 下映射为 /mnt/c/Users/<用户名>
    user = os.environ.get("USER") or os.environ.get("LOGNAME") or home.name
    win_home = Path(f"/mnt/c/Users/{user}")
    if win_home.is_dir():
        roots.append(win_home.resolve(strict=False))
    return roots


def _is_allowed(path: "Path", roots: list["Path"]) -> bool:
    """resolve 后按前缀比较，天然挡住 `..` 与符号链接逃逸。"""
    try:
        real = path.resolve(strict=False)
    except (OSError, RuntimeError):
        return False
    for root in roots:
        if real == root or root in real.parents:
            return True
    return False


# 工具登记浏览的固定磁盘根缓存（PowerShell 调用较慢，缓存 5 分钟）
_TOOL_ROOTS_CACHE: tuple[float, list["Path"]] = (0.0, [])


def _tool_roots() -> list["Path"]:
    """工具登记浏览根：Windows 固定磁盘（非移动/网络/光盘）+ WSL PATH 中的目录。

    固定磁盘经 PowerShell Win32_LogicalDisk DriveType=3 判定，排除 USB(2)/
    网络(4)/光盘(5)。WSL 侧 C:\\ 映射为 /mnt/c。结果缓存 5 分钟（§3.1）。
    """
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
    # WSL PATH 中的原生目录（可执行文件所在，如 /usr/bin、/opt/...）
    for entry in os.environ.get("PATH", "").split(":"):
        if not entry.startswith("/"):
            continue
        p = Path(entry).resolve(strict=False)
        if p.is_dir() and p not in roots:
            roots.append(p)
    if not roots:  # 兜底：至少给个人目录，避免完全打不开
        roots = _allowed_roots()
    _TOOL_ROOTS_CACHE = (_time.monotonic(), roots)
    return roots


def browse(path: str | None = None, scope: str = "attachment") -> dict[str, Any]:
    """列目录（文件选择器）：单层条目，供向导选附件/工具登记选路径。

    scope=attachment（默认）：只允许 $HOME 与 %USERPROFILE%（§3.1）。
    scope=tool：Windows 固定磁盘 + WSL PATH 目录（§10 登记工具用）。
    本接口只读——只有列目录能力，无创建/复制/写入。
    """
    roots = _tool_roots() if scope == "tool" else _allowed_roots()
    root = Path(path).expanduser() if path else roots[0]
    if not root.is_dir():
        raise ValueError(f"不是目录: {root}")
    if not _is_allowed(root, roots):
        raise ValueError(f"路径不在允许范围内（{', '.join(str(r) for r in roots)}）")
    entries = []
    for child in sorted(root.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
        # 指向允许范围外的符号链接不列出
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


# ── 配置导入/导出（§10）────────────────────────────────────────
def export_tools() -> list[dict[str, Any]]:
    """导出全部工具登记为可版本化的 JSON 数据结构。"""
    return list_tools()


def import_tools(tools: list[dict[str, Any]], replace: bool = False) -> dict[str, Any]:
    """导入工具登记：按 id 存在则更新、否则创建；replace=True 先清空现有。

    导入只写登记数据，不执行任何 check/upgrade/cleanup 命令。
    """
    if not isinstance(tools, list):
        raise ValueError("导入内容必须是工具数组")
    created = updated = 0
    if replace:
        for t in list_tools():
            delete_tool(t["id"])
    for data in tools:
        if not isinstance(data, dict):
            continue
        tid = data.get("id")
        if tid and get_tool(str(tid)):
            update_tool(str(tid), data)
            updated += 1
        else:
            create_tool(data)
            created += 1
    return {"created": created, "updated": updated, "total": created + updated}
