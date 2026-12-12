"""任务服务层：CRUD、状态迁移、事件落库与广播。"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from .db import row_to_dict, tx
from .events import hub

# 任务类型：机器用英文 id，人用中文 label（conventions §1.5）
TASK_TYPES = {
    "requirement": "需求分析",
    "research": "方案调研",
    "ops": "系统运维",
    "coding": "代码编写",
    "test": "项目测试",
    "review": "资料审核",
    "evolve": "自我进化",
}


def task_type_label(task_type: str) -> str:
    return TASK_TYPES.get(task_type, task_type)


# 流水线（pipelines §3/§5）：圆桌会议仅登记，当前不可选
PIPELINES = {"relay": "接力迭代", "race": "AB 赛马", "roundtable": "圆桌会议"}
SELECTABLE_PIPELINES = ("relay", "race")

# 任务类型默认流水线（pipelines §5.1）：只是默认值，创建时可改选
DEFAULT_PIPELINE = {
    "requirement": "race",
    "research": "race",
    "ops": "relay",
    "coding": "race",
    "test": "relay",
    "review": "relay",
    "evolve": "race",
}


def pipeline_label(pipeline: str | None) -> str:
    return PIPELINES.get(pipeline or "", "—")


def resolve_pipeline(task_type: str, pipeline: str | None) -> str:
    """用户选择优先；未选则按任务类型回填默认流水线。"""
    chosen = pipeline or DEFAULT_PIPELINE.get(task_type, "relay")
    if chosen not in SELECTABLE_PIPELINES:
        raise ValueError(f"未知流水线: {chosen}（可选 {', '.join(SELECTABLE_PIPELINES)}）")
    return chosen

# 状态机（§7.1）。draft→taskbook_review→plan_dual→plan_merge→plan_confirm
# →execution_A→review_B→(revise_B→review_C)→final_review_D→done/aborted
STAGES = ["draft", "taskbook_review", "plan_dual", "plan_merge", "plan_confirm",
          "execution_A", "review_B", "revise_B", "review_C", "final_review_D", "done"]


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def record_event(task_id: str | None, level: str, message: str, *,
                 step: str | None = None, model: str | None = None,
                 artifact: str | None = None, verdict: str | None = None) -> dict[str, Any]:
    ts = _now()
    with tx() as conn:
        cur = conn.execute(
            "INSERT INTO event(task_id, step, model, level, message, artifact, verdict, ts) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (task_id, step, model, level, message, artifact, verdict, ts),
        )
        event = {"id": cur.lastrowid, "task_id": task_id, "step": step, "model": model,
                 "level": level, "message": message, "artifact": artifact,
                 "verdict": verdict, "ts": ts}
    hub.emit_sync({"type": "event", **event})
    return event


def record_step(task_id: str, name: str, *, model: str = "", status: str = "done",
                output_path: str | None = None, verdict: str | None = None,
                commit_sha: str | None = None, session_id: str | None = None,
                step_id: str | None = None) -> dict[str, Any]:
    """登记流水线步骤（§11）。同 task+name 多轮（如 revise#N）用 step_id 区分。

    返回该 step 行；调用方拿 id 供 record_artifact 关联。
    """
    sid = step_id or _uid("s")
    ts = _now()
    with tx() as conn:
        row = conn.execute(
            "SELECT id FROM step WHERE id=?", (sid,)
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE step SET status=?, output_path=?, verdict=?, commit_sha=?, "
                "session_id=?, ended_at=? WHERE id=?",
                (status, output_path, verdict, commit_sha, session_id, ts, sid))
        else:
            conn.execute(
                "INSERT INTO step(id,task_id,name,model,status,input_paths,output_path,"
                "verdict,commit_sha,session_id,started_at,ended_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (sid, task_id, name, model, status, None, output_path, verdict,
                 commit_sha, session_id, ts, ts),
            )
    return {"id": sid, "task_id": task_id, "name": name, "model": model,
            "status": status, "output_path": output_path, "verdict": verdict,
            "commit_sha": commit_sha, "session_id": session_id}


def record_artifact(task_id: str, path: str, kind: str = "MD",
                    step: str | None = None) -> dict[str, Any]:
    """登记产物（幂等：同任务同路径重复登记则更新 sha256 与时间）。"""
    import hashlib
    from pathlib import Path

    p = Path(path)
    sha = ""
    if p.is_file():
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
    ts = _now()
    with tx() as conn:
        row = conn.execute(
            "SELECT id FROM artifact WHERE task_id=? AND path=?", (task_id, str(p))
        ).fetchone()
        if row:
            conn.execute("UPDATE artifact SET kind=?, sha256=?, step_id=? WHERE id=?",
                         (kind, sha, step, row["id"]))
            aid = row["id"]
        else:
            aid = _uid("a")
            conn.execute(
                "INSERT INTO artifact(id,task_id,step_id,path,kind,sha256,created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (aid, task_id, step, str(p), kind, sha, ts),
            )
    return {"id": aid, "task_id": task_id, "path": str(p), "kind": kind,
            "sha256": sha, "step_id": step, "created_at": ts}


def create_task(title: str, task_type: str, cwd: str,
                ref_dirs: list[str] | None = None,
                settings_note: str = "",
                attachments: list[dict[str, Any]] | None = None,
                network: str = "lan-llm",
                request_text: str = "",
                module: str | None = None,
                pipeline: str | None = None) -> dict[str, Any]:
    from pathlib import Path

    from . import gitops  # 局部导入，避免与顶层 db/events 模块的加载顺序耦合

    if task_type not in TASK_TYPES:
        raise ValueError(f"未知任务类型: {task_type}")
    pipeline = resolve_pipeline(task_type, pipeline)
    if task_type == "evolve":
        if module not in gitops.MODULES:
            raise ValueError(f"evolve 任务必须指定有效模块: {module}")
        cwd = str(gitops.module_repo(module))
        Path(cwd).mkdir(parents=True, exist_ok=True)
    elif not cwd:
        raise ValueError("工作目录必填")
    tid = _uid("t")
    ts = _now()
    # 建任务专用分支与 worktree，产物落 worktree 内、随分支 commit 留痕（§4.1）
    try:
        info = gitops.create_worktree(cwd, tid)
    except gitops.GitError as exc:
        raise ValueError(str(exc))

    storage = Path(info.storage_dir)
    refs = ref_dirs or []
    # 落盘 meta.yaml（§3 向导产出）：任务类型、目录、网络、时间
    meta = {
        "task_id": tid,
        "title": title,
        "task_type": task_type,
        "module": module,
        "pipeline": pipeline,
        "cwd": str(Path(cwd).resolve()),
        "ref_dirs": refs,
        "worktree": str(info.worktree),
        "branch": info.branch,
        "base_branch": info.base_branch,
        "network": network,
        "created_at": ts,
    }
    import yaml
    (storage / "meta.yaml").write_text(
        yaml.safe_dump(meta, allow_unicode=True, sort_keys=False), encoding="utf-8")

    # 落盘 00-task-setup.md（§3 步骤 2/3）：目录与补充设定
    lines = [f"# 任务设定：{title}", "", "## 目录", ""]
    lines.append(f"- 主工作目录：`{Path(cwd).resolve()}`")
    for r in refs:
        lines.append(f"- 参考目录（只读）：`{r}`")
    lines += ["", "## opencode 补充设定", ""]
    lines.append(settings_note.strip() if settings_note.strip() else "（未填写，沿用全局设定）")
    lines += ["", "## 全局网络", "", f"- provider：`{network}`"]
    (storage / "00-task-setup.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 附件清单（§3 步骤 4）：本地路径与 URL 只登记不下载；需求正文单列 request.md
    atts = attachments or []
    if atts or request_text.strip():
        inp = storage / "inputs"
        inp.mkdir(parents=True, exist_ok=True)
        if request_text.strip():
            (inp / "request.md").write_text(
                f"# 任务需求\n\n{request_text.strip()}\n", encoding="utf-8")
        mani = ["# 附件清单", "", "| 类型 | 来源 | 备注 |", "|---|---|---|"]
        if request_text.strip():
            mani.append("| 需求 | `inputs/request.md` | 任务需求正文 |")
        for a in atts:
            mani.append(f"| {a.get('kind', '文件')} | `{a.get('path', '')}` | {a.get('note', '')} |")
        (inp / "manifest.md").write_text("\n".join(mani) + "\n", encoding="utf-8")

    with tx() as conn:
        conn.execute(
            """INSERT INTO task(id,title,type,module,pipeline,cwd,ref_dirs,worktree_path,
                                 base_branch,storage_dir,status,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (tid, title, task_type, module, pipeline, cwd,
             json.dumps(refs, ensure_ascii=False),
             str(info.worktree), info.base_branch,
             str(info.storage_dir), "draft", ts, ts),
        )
    # 初始落盘提交（worktree 建好即有 commit 基线）
    try:
        gitops.commit(info.worktree, step="task_setup", model="human", note="任务初始化")
    except gitops.GitError:
        pass
    record_event(tid, "info", f"任务已创建：{title}（分支 {info.branch}）")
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


def delete_task(task_id: str) -> dict[str, Any]:
    """删除任务：清 worktree/分支（痕迹 tag 保留），再删库记录。"""
    from . import gitops

    task = get_task(task_id)
    if not task:
        return {"deleted": False, "error": "任务不存在"}
    if task["status"] not in ("draft", "aborted", "done"):
        raise ValueError(f"任务运行中（{task['status']}），先终止再删除")
    cleanup = {"worktree_removed": False, "branch_deleted": False}
    try:
        cleanup = gitops.discard_worktree(task["cwd"], task_id)
    except gitops.GitError:
        pass
    with tx() as conn:
        conn.execute("DELETE FROM artifact WHERE task_id=?", (task_id,))
        conn.execute("DELETE FROM step WHERE task_id=?", (task_id,))
        cur = conn.execute("DELETE FROM task WHERE id=?", (task_id,))
        deleted = cur.rowcount > 0
    return {"deleted": deleted, **cleanup}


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


def archive_task(task_id: str) -> dict[str, Any]:
    """人工发起归档（§4.2）：交付→删流转件→squash 合并→推送→释放。

    仅已结束（done）任务可归档；归档是独立流程，不改任务状态机。
    """
    from pathlib import Path

    from . import gitops

    task = get_task(task_id)
    if not task:
        raise ValueError("任务不存在")
    if task["status"] != "done":
        raise ValueError(f"仅已结束（done）任务可归档，当前状态 {task['status']}")
    info = gitops.WorktreeInfo(
        task_id=task_id,
        branch=gitops.branch_name(task_id),
        worktree=Path(task["worktree_path"]),
        storage_dir=Path(task["storage_dir"]),
        base_branch=task["base_branch"] or "master",
        created_at=task["created_at"],
    )
    if task["type"] == "evolve":
        result = gitops.archive_evolve_task(info, task["cwd"])
        record_event(
            task_id, "info",
            f"模块发布完成：发布 {result['published']}，释放 {result['released']}",
        )
        return result

    result = gitops.archive_task(info, task["cwd"])
    record_event(
        task_id, "info",
        f"归档完成：交付 {result['delivered']}，合并 {result['merged']}，"
        f"推送 {result['pushed']}，释放 {result['released']}",
    )
    return result
