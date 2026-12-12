"""git 痕迹层：任务 worktree、产物 commit、里程碑 tag（v4 §4）。

git 历史是流水线的事实来源，MD 是当前快照，SQLite 只做查询索引。
代码改动与 MD 产物在同一分支、同一条 commit 线上演进。
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from typing import Any
from datetime import datetime, timezone
from pathlib import Path

from .config import settings


class GitError(RuntimeError):
    """git 命令失败。"""


MODULES = {"archive", "toolbox", "automation", "vault"}


def module_repo(module: str) -> Path:
    """返回平台模块本地 git 仓库根目录。"""
    if module not in MODULES:
        raise ValueError(f"未知模块: {module}")
    return settings.modules_root / module


def _run(args: list[str], cwd: Path | str) -> str:
    r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
    if r.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout.strip()


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


@dataclass
class WorktreeInfo:
    task_id: str
    branch: str          # lzy/<task_id>
    worktree: Path       # 物理位置
    storage_dir: Path    # 产物目录 <worktree>/.lzy-agentic/tasks/<task_id>
    base_branch: str     # 原分支（归档时 squash 合回）
    created_at: str


def branch_name(task_id: str) -> str:
    return f"lzy/{task_id}"


def _is_repo(cwd: Path) -> bool:
    return (cwd / ".git").exists() or (cwd / ".git").is_file()


def _ensure_repo(cwd: Path) -> None:
    """确保 cwd 是可用 git 仓库；普通目录则 git init 并补一次初始提交。

    空仓库无法建 worktree，故允许空提交。此写入 .git/ 是任务前提，不视为污染。
    """
    if not _is_repo(cwd):
        _run(["init", "-q"], cwd)
    # 没有任何 commit 时补一个空提交，否则 worktree add 会失败
    has_head = subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD"],
                              cwd=str(cwd), capture_output=True).returncode == 0
    if not has_head:
        _run(["commit", "--allow-empty", "-m", "lzy: init repository"], cwd)


def create_worktree(cwd: str | Path, task_id: str) -> WorktreeInfo:
    """为任务建立专用分支与 worktree，并建好产物目录。

    流水线全程在该 worktree 内进行，用户主仓库 HEAD 与工作区完全不动。
    """
    cwd = Path(cwd).resolve()
    if not cwd.is_dir():
        raise GitError(f"工作目录不存在: {cwd}")

    _ensure_repo(cwd)
    base_branch = _run(["rev-parse", "--abbrev-ref", "HEAD"], cwd) or "HEAD"

    # 有远端则先拉最新基线（只读）；无远端跳过。失败不阻塞建仓。
    try:
        if _run(["remote"], cwd):
            _run(["fetch", "-q", "--all"], cwd)
    except GitError:
        pass

    branch = branch_name(task_id)
    worktree = settings.data_dir / "worktrees" / task_id
    if worktree.exists():
        raise GitError(f"worktree 已存在: {worktree}")

    worktree.parent.mkdir(parents=True, exist_ok=True)
    _run(["worktree", "add", "-b", branch, str(worktree)], cwd)

    storage_dir = worktree / ".lzy-agentic" / "tasks" / task_id
    storage_dir.mkdir(parents=True, exist_ok=True)

    return WorktreeInfo(
        task_id=task_id,
        branch=branch,
        worktree=worktree,
        storage_dir=storage_dir,
        base_branch=base_branch,
        created_at=_now(),
    )


def commit(worktree: str | Path, *, step: str, model: str = "",
           verdict: str = "", revise_round: int | None = None,
           note: str = "") -> str:
    """落盘后立即提交，返回 commit sha。

    message 含 step / model / verdict / 轮次（revise#N），供 git log 追溯。
    工作区无改动（如确认任务书但未编辑）时不报错，直接返回当前 HEAD——
    该步不会产生新提交，但流水线继续，痕迹仍由前置提交承载。
    """
    worktree = Path(worktree)
    _run(["add", "-A"], worktree)
    # 有暂存改动才提交，避免 "nothing to commit" 中断流水线
    if not _run(["status", "--porcelain"], worktree).strip():
        return _run(["rev-parse", "HEAD"], worktree)
    parts = [f"step={step}"]
    if model:
        parts.append(f"model={model}")
    if verdict:
        parts.append(f"verdict={verdict}")
    if revise_round is not None:
        parts.append(f"revise#{revise_round}")
    message = " | ".join(parts) + (f" — {note}" if note else "")
    _run(["commit", "-m", message], worktree)
    return _run(["rev-parse", "HEAD"], worktree)


def add_tag(worktree: str | Path, task_id: str, tag: str) -> str:
    """打里程碑 tag，命名空间 lzy/<task_id>/<tag>，避免多任务重名。

    tag 是痕迹的永久锚点，删分支也不删 tag。
    """
    name = f"lzy/{task_id}/{tag}"
    _run(["tag", name], Path(worktree))
    return name


# 归档只交付沉淀物；过程件（任务书/双方案/中间审核）不交付，价值由 git 历史承载。
DELIVERABLES = ("90-report.md", "30-final-review-27b.md")


def _require_branch(repo: Path, branch: str) -> None:
    cur = _run(["rev-parse", "--abbrev-ref", "HEAD"], repo)
    if cur != branch:
        raise GitError(f"归档需在原分支 {branch} 上执行，当前在 {cur}；请先切回再发起")


def archive_task(info: WorktreeInfo, project_root: str | Path) -> dict:
    """人工发起的归档（§4.2）：交付→删流转件→squash 合并→推送→释放。

    合并冲突或失败即中止，由发起人自行处理，不属任务的终止语义。
    """
    import shutil

    project_root = Path(project_root).resolve()
    result = {"delivered": [], "cleaned": False, "merged": False,
              "pushed": False, "released": False, "error": ""}

    # 1) 交付：成果文档进项目文档体系 docs/tasks/<task_id>/
    deliver_dir = project_root / "docs" / "tasks" / info.task_id
    deliver_dir.mkdir(parents=True, exist_ok=True)
    for name in DELIVERABLES:
        src = info.storage_dir / name
        if src.exists():
            shutil.copy2(src, deliver_dir / name)
            result["delivered"].append(name)

    # 2) 删工作区流转件并提交——产物不进主干，痕迹仍在历史 commit / tag
    work_files = info.worktree / ".lzy-agentic"
    if work_files.exists():
        shutil.rmtree(work_files)
        _run(["add", "-A"], info.worktree)
        try:
            _run(["commit", "-m", f"archive: {info.task_id}（删流转件）"], info.worktree)
        except GitError:
            pass
    result["cleaned"] = True

    # 3) squash 压成单 commit 合回原分支，交付文档随此 commit 进文档体系
    _require_branch(project_root, info.base_branch)
    _run(["merge", "--squash", info.branch], project_root)
    deliver_dir = project_root / "docs" / "tasks" / info.task_id
    if deliver_dir.exists():
        _run(["add", str(deliver_dir)], project_root)
    try:
        _run(["commit", "-m", f"archive: {info.task_id}（squash 合入）"], project_root)
    except GitError as exc:
        if "nothing to commit" not in str(exc):
            raise
    result["merged"] = True

    # 4) 推送任务分支与 tag（有远端才推；失败不阻塞释放，痕迹留本地）
    if _run(["remote"], project_root):
        try:
            _run(["push", "origin", info.branch], project_root)
            _run(["push", "origin", "--tags"], project_root)
            result["pushed"] = True
        except GitError as exc:
            result["error"] = f"推送失败（痕迹仍留本地分支/tag）：{exc}"

    # 5) 释放：删本地 worktree 与任务分支
    _run(["worktree", "remove", "--force", str(info.worktree)], project_root)
    _run(["branch", "-D", info.branch], project_root)
    result["released"] = True
    return result


def archive_evolve_task(info: WorktreeInfo, project_root: str | Path) -> dict[str, Any]:
    """平台模块任务归档：合并 worktree 即发布，无远端推送。"""
    import shutil

    project_root = Path(project_root).resolve()
    result = {"published": False, "cleaned": False, "released": False, "error": ""}

    work_files = info.worktree / ".lzy-agentic"
    if work_files.exists():
        shutil.rmtree(work_files)
        _run(["add", "-A"], info.worktree)
        try:
            _run(["commit", "-m", f"archive: {info.task_id}（删任务产物）"], info.worktree)
        except GitError:
            pass
    result["cleaned"] = True

    _require_branch(project_root, info.base_branch)
    _run(["merge", "--squash", info.branch], project_root)
    try:
        _run(["commit", "-m", f"evolve: {info.task_id}（发布）"], project_root)
    except GitError as exc:
        if "nothing to commit" not in str(exc):
            raise
    result["published"] = True

    _run(["worktree", "remove", "--force", str(info.worktree)], project_root)
    _run(["branch", "-D", info.branch], project_root)
    result["released"] = True
    return result


def discard_worktree(project_root: str | Path, task_id: str) -> dict[str, Any]:
    """删除任务时丢弃 worktree 与分支（不归档、不留交付）。

    与 archive 的区别：不交付、不合并，只清理。tag 保留（痕迹不删）。
    失败不抛错，返回状态供调用方提示。
    """
    project_root = Path(project_root).resolve()
    worktree = settings.data_dir / "worktrees" / task_id
    branch = branch_name(task_id)
    result = {"worktree_removed": False, "branch_deleted": False}
    try:
        _run(["worktree", "remove", "--force", str(worktree)], project_root)
        result["worktree_removed"] = True
    except GitError:
        pass
    try:
        _run(["branch", "-D", branch], project_root)
        result["branch_deleted"] = True
    except GitError:
        pass
    # worktree 目录仍残留时兜底删除
    if worktree.exists():
        import shutil
        try:
            shutil.rmtree(worktree, ignore_errors=True)
            result["worktree_removed"] = True
        except OSError:
            pass
    return result

