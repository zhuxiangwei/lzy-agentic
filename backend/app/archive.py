"""档案库（§5）：多仓库知识地图——宏观星座网 + 微观目录树。

纯只读：只读目录与 git 工作区状态，不做任何 git 写操作
（不拉取/更新/提交/推送/diff/切分支）。
"""
from __future__ import annotations

import os
import re
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import tx

GIT_TIMEOUT = 20
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist",
             "build", "target", ".next", ".cache", ".idea"}


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _uid() -> str:
    return f"a-{uuid.uuid4().hex[:8]}"


def _git(path: Path, *args: str) -> str:
    """只读 git 命令；失败返回空串，绝不抛异常。"""
    try:
        r = subprocess.run(["git", "-C", str(path), *args],
                           capture_output=True, text=True, timeout=GIT_TIMEOUT)
        return r.stdout if r.returncode == 0 else ""
    except (subprocess.SubprocessError, OSError):
        return ""


def _parse_remote(url: str) -> tuple[str, str, str]:
    """解析 remote 为 (host, owner, name)。支持 https / http / ssh / scp 风格。"""
    if not url:
        return "", "", ""
    u = url.strip()
    u = re.sub(r"^[a-z][a-z0-9+.-]*://", "", u, flags=re.I)  # 去协议头 https://
    u = re.sub(r"^[\w.-]+@", "", u)                          # 去 user@
    # 形如 host[:port][:/]group/repo[.git]
    m = re.match(r"^([\w.-]+)(?::\d+)?[:/](.+?)(?:\.git)?/?$", u)
    if not m:
        return "", "", ""
    host = m.group(1).lower()
    parts = [p for p in m.group(2).split("/") if p]
    if not parts:
        return host, "", ""
    name = parts[-1]
    owner = "/".join(parts[:-1]) if len(parts) > 1 else ""
    return host, owner.lower(), name


def _count_files(path: Path) -> tuple[int, int]:
    """统计文件数与目录数（跳过依赖/构建目录）。"""
    files = dirs = 0
    for root, dirnames, filenames in os.walk(path):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        dirs += len(dirnames)
        files += sum(1 for f in filenames if f != ".git")
        if files > 200000:
            break
    return files, dirs


def create_source(path: str, name: str | None = None) -> dict[str, Any]:
    """导入一个目录为档案源：读 git remote、统计规模。"""
    p = Path(path).expanduser().resolve(strict=False)
    if not p.is_dir():
        raise ValueError(f"不是目录: {p}")
    if str(p) in ("/", "/mnt", "/mnt/c", str(Path.home())):
        raise ValueError("不允许导入根目录或家目录顶层，请选择具体仓库")
    with tx() as conn:
        dup = conn.execute("SELECT id FROM archive_source WHERE path=?", (str(p),)).fetchone()
    if dup:
        raise ValueError(f"该目录已导入: {p}")
    is_git = (p / ".git").exists()
    remote = _git(p, "remote", "get-url", "origin").strip() if is_git else ""
    host, owner, rname = _parse_remote(remote)
    last = _git(p, "log", "-1", "--format=%cI").strip() if is_git else ""
    files, dirs = _count_files(p)
    now = _now()
    sid = _uid()
    row = {
        "id": sid, "name": name or p.name, "path": str(p),
        "is_git": 1 if is_git else 0, "remote_url": remote,
        "remote_host": host, "remote_owner": owner, "remote_name": rname,
        "file_count": files, "dir_count": dirs,
        "last_commit_at": last or None, "created_at": now, "updated_at": now,
    }
    with tx() as conn:
        conn.execute(
            "INSERT INTO archive_source (id,name,path,is_git,remote_url,remote_host,"
            "remote_owner,remote_name,file_count,dir_count,last_commit_at,created_at,updated_at) "
            "VALUES (:id,:name,:path,:is_git,:remote_url,:remote_host,:remote_owner,"
            ":remote_name,:file_count,:dir_count,:last_commit_at,:created_at,:updated_at)", row)
    refresh_links()
    return get_source(sid) or row


_MOD_CACHE: dict[str, tuple[float, bool]] = {}


def modified_state(path: str, is_git: bool) -> bool:
    """该仓库是否有未提交改动；结果缓存 30 秒（星座网脉冲用）。"""
    import time as _time

    now = _time.monotonic()
    hit = _MOD_CACHE.get(path)
    if hit and (now - hit[0]) < 30:
        return hit[1]
    mod = bool(_modified_paths(Path(path))) if is_git else False
    _MOD_CACHE[path] = (now, mod)
    return mod


def invalidate_modified(path: str | None = None) -> None:
    if path:
        _MOD_CACHE.pop(path, None)
    else:
        _MOD_CACHE.clear()


def list_sources() -> list[dict[str, Any]]:
    with tx() as conn:
        rows = conn.execute("SELECT * FROM archive_source ORDER BY name").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["modified"] = modified_state(d["path"], bool(d["is_git"]))
        out.append(d)
    return out


def get_source(sid: str) -> dict[str, Any] | None:
    with tx() as conn:
        r = conn.execute("SELECT * FROM archive_source WHERE id=?", (sid,)).fetchone()
    return dict(r) if r else None


def remove_source(sid: str) -> bool:
    """移除档案源：只解除关联，不删除磁盘文件。"""
    with tx() as conn:
        ok = conn.execute("DELETE FROM archive_source WHERE id=?", (sid,)).rowcount > 0
        conn.execute("DELETE FROM archive_link WHERE from_source_id=? OR to_source_id=?",
                     (sid, sid))
    return ok


def refresh_links() -> int:
    """按 remote 重新提取强关联。人工否决标记（rejected）保留。"""
    srcs = list_sources()
    pairs: dict[tuple[str, str, str], str] = {}
    for i, a in enumerate(srcs):
        for b in srcs[i + 1:]:
            if a["remote_host"] and a["remote_host"] == b["remote_host"]:
                if a["remote_owner"] and a["remote_owner"] == b["remote_owner"]:
                    pairs[(a["id"], b["id"], "same_owner")] = \
                        f"host={a['remote_host']} owner={a['remote_owner']}"
                elif a["remote_owner"] and b["remote_owner"]:
                    pairs[(a["id"], b["id"], "same_host")] = \
                        f"host={a['remote_host']}"
            elif a["path"] and b["path"] and \
                    Path(a["path"]).parent == Path(b["path"]).parent:
                pairs[(a["id"], b["id"], "same_parent_dir")] = \
                    f"parent={Path(a['path']).parent}"
    now = _now()
    with tx() as conn:
        conn.execute("DELETE FROM archive_link WHERE kind IN "
                     "('same_owner','same_host','same_parent_dir') AND rejected=0")
        for (f, t, kind), ev in pairs.items():
            # same_owner=同一 host+owner（最可靠）；same_host=同一 Git 服务；
            # same_parent_dir 几乎必然成立、信息量低，降为 weak 默认不显示
            strength = {"same_owner": "strong", "same_host": "medium"}.get(kind, "weak")
            conn.execute(
                "INSERT OR IGNORE INTO archive_link (from_source_id,to_source_id,kind,"
                "evidence,strength,rejected,created_at) VALUES (?,?,?,?,?,0,?)",
                (f, t, kind, ev, strength, now))
        n = conn.execute("SELECT COUNT(*) c FROM archive_link WHERE rejected=0").fetchone()["c"]
    return n


def list_links(include_rejected: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT * FROM archive_link"
    if not include_rejected:
        sql += " WHERE rejected=0"
    with tx() as conn:
        rows = conn.execute(sql).fetchall()
    return [dict(r) for r in rows]


def reject_link(link_id: int, rejected: bool = True) -> bool:
    with tx() as conn:
        return conn.execute("UPDATE archive_link SET rejected=? WHERE id=?",
                            (1 if rejected else 0, link_id)).rowcount > 0


def _modified_paths(root: Path) -> set[str]:
    """git status --porcelain 的变更路径（相对路径，布尔化，不细分类型）。"""
    out = _git(root, "status", "--porcelain")
    paths: set[str] = set()
    for line in out.splitlines():
        if len(line) < 4:
            continue
        raw = line[3:].strip()
        if "->" in raw:
            raw = raw.split("->")[-1].strip()
        raw = raw.strip('"')
        paths.add(raw)
    return paths


def scan_tree(sid: str, depth: int = 2) -> dict[str, Any]:
    """按需扫描某仓库的目录树，附修改标记。depth 为逐层展开的层数上限。"""
    src = get_source(sid)
    if not src:
        raise ValueError("档案源不存在")
    root = Path(src["path"])
    if not root.is_dir():
        raise ValueError(f"目录已不存在: {root}")
    mod = _modified_paths(root) if src["is_git"] else set()

    def mark(rel: str, name: str) -> bool:
        """该节点是否有改动：文件精确匹配，目录看是否有前缀命中。"""
        if rel in mod:
            return True
        pre = (rel + "/") if rel else ""
        return any(m.startswith(pre) for m in mod) if pre else bool(mod)

    def walk(p: Path, rel: str, level: int) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        try:
            children = sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))
        except OSError:
            return items
        for c in children:
            if c.name in SKIP_DIRS or c.name.startswith(".git"):
                continue
            crel = f"{rel}/{c.name}" if rel else c.name
            is_dir = c.is_dir()
            node: dict[str, Any] = {
                "name": c.name, "path": str(c), "rel": crel,
                "kind": "dir" if is_dir else "file",
                "modified": mark(crel, c.name),
            }
            if is_dir:
                node["children"] = walk(c, crel, level + 1) if level < depth else []
                node["has_more"] = level >= depth
            else:
                try:
                    node["size"] = c.stat().st_size
                except OSError:
                    node["size"] = 0
            items.append(node)
        return items

    return {
        "source": src,
        "tree": walk(root, "", 1),
        "modified_count": sum(1 for m in mod if m),
    }
