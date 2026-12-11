"""流水线 worker（§7）：后台单任务驱动，跑核心流水线执行阶段（步骤 C）。

A 执行 → B 审核/就地修正 → C 复核。每步 models.switch_model 切 qie-ai 底座，
opencode 跑，产出落盘 + commit/tag + 状态推进 + verdict 判定（§6）。
方案/终审阶段待接入。
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from . import gitops, models, tasks
from .opencode import OpenCodeClient, OpenCodeError
from .verdict import parse_verdict


class PipelineWorker:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._session: str | None = None
        self.client = OpenCodeClient()

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start_execution(self, task_id: str) -> None:
        """后台启动执行阶段（全局单任务串行）。"""
        if self.busy:
            raise ValueError("已有任务在执行")
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, args=(task_id,), daemon=True)
        self._thread.start()

    def abort(self) -> None:
        self._stop.set()
        if self._session:
            try:
                self.client.interrupt(self._session)
            except OpenCodeError:
                pass

    def _run(self, task_id: str) -> None:
        try:
            task = tasks.get_task(task_id)
            if not task:
                raise ValueError("任务不存在")
            self._execution_stage(task)   # A 执行
            self._review_stage_B(task)    # B 审核/就地修正
            self._review_stage_C(task)    # C 复核
            self._final_review_D(task)    # D 终审
        except Exception as exc:
            tasks.record_event(task_id, "error", f"流水线异常: {exc}")
            tasks.set_status(task_id, "aborted", f"流水线异常: {exc}")

    def _run_model(self, worktree: Path, model: dict[str, str],
                   prompt: str, out_path: Path) -> str:
        """建 opencode 会话跑 prompt；模型 write 到 out_path，读它（空则退 text）。"""
        session = self.client.create_session(directory=str(worktree), model=model)
        sid = session["id"]
        self._session = sid
        chunks: list[str] = []
        done = threading.Event()
        stop_ev = threading.Event()
        ready = threading.Event()

        def on_event(ev: dict[str, Any]) -> None:
            if ev.get("type") == "server.connected":
                ready.set()
                return
            if self._stop.is_set():
                return
            d = ev.get("data", {})
            if d.get("sessionID") != sid:
                return
            t = ev.get("type")
            if t == "session.text.delta":
                chunks.append(d.get("delta", ""))
            elif t in ("session.execution.succeeded", "session.execution.failed"):
                done.set()

        listener = threading.Thread(target=self.client.subscribe_events,
                                    args=(on_event, stop_ev), daemon=True)
        listener.start()
        ready.wait(timeout=10)  # 等 SSE 订阅建立，否则丢早期输出
        self.client.prompt(sid, prompt)
        done.wait(timeout=3600)  # 与 opencode 的模型超时一致
        stop_ev.set()
        self._session = None

        content = out_path.read_text() if out_path.exists() else ""
        if not content.strip():
            content = "".join(chunks).strip()
        out_path.write_text((content or "（无输出）") + "\n", encoding="utf-8")
        try:
            self.client.delete_session(sid)
        except OpenCodeError:
            pass
        return content

    def _execution_stage(self, task: dict[str, Any]) -> None:
        task_id = task["id"]
        worktree = Path(task["worktree_path"])
        storage = Path(task["storage_dir"])
        name = models.model_name("A")

        tasks.set_status(task_id, "execution_A", "进入执行阶段")
        tasks.record_event(task_id, "info", "A 执行开始",
                           step="execution_A", model=name)
        model = models.switch_model("A")
        self._run_model(worktree, model, self._prompt_exec(task),
                        storage / "20-execution.md")
        gitops.commit(worktree, step="execution_A", model=name,
                      verdict="PASS", note="执行产物")
        gitops.add_tag(worktree, task_id, "executed")
        tasks.record_event(task_id, "info", "A 执行完成",
                           step="execution_A", model=name,
                           artifact="20-execution.md", verdict="PASS")
        tasks.set_status(task_id, "review_B", "执行完成，进入审核")

    def _review_stage_B(self, task: dict[str, Any]) -> None:
        """步骤 C.2：B 审核 → 21-review-qwen4.md；阻塞则就地改写 20-execution.md。"""
        task_id = task["id"]
        worktree = Path(task["worktree_path"])
        storage = Path(task["storage_dir"])
        name = models.model_name("B")

        tasks.set_status(task_id, "review_B", "B 审核开始")
        tasks.record_event(task_id, "info", "B 审核开始",
                           step="review_B", model=name)
        model = models.switch_model("B")
        review_md = self._run_model(worktree, model, self._prompt_review_B(task),
                                    storage / "21-review-qwen4.md")
        verdict = parse_verdict(review_md)
        tasks.record_event(task_id, "info", f"B 审核结论 {verdict.verdict}",
                           step="review_B", model=name,
                           artifact="21-review-qwen4.md", verdict=verdict.verdict)

        if verdict.is_blocking:
            tasks.set_status(task_id, "revise_B", "B 就地修正")
            tasks.record_event(task_id, "info", "B 就地改写执行产物",
                               step="revise_B", model=name)
            self._run_model(worktree, model, self._prompt_revise_B(task),
                            storage / "20-execution.md")
            gitops.commit(worktree, step="revise_B", model=name,
                          verdict="PASS", note="revise#1")
            tasks.record_event(task_id, "info", "B 修正完成",
                               step="revise_B", model=name,
                               artifact="20-execution.md", verdict="PASS")
        tasks.set_status(task_id, "review_C", "进入 C 复核")

    def _review_stage_C(self, task: dict[str, Any]) -> None:
        """步骤 C.3：C 复核 → 22-review-inkling.md；到位进 D，否则写 90-report 终止。"""
        task_id = task["id"]
        worktree = Path(task["worktree_path"])
        storage = Path(task["storage_dir"])
        name = models.model_name("C")

        tasks.set_status(task_id, "review_C", "C 复核开始")
        tasks.record_event(task_id, "info", "C 复核开始",
                           step="review_C", model=name)
        model = models.switch_model("C")
        review_md = self._run_model(worktree, model, self._prompt_review_C(task),
                                    storage / "22-review-inkling.md")
        verdict = parse_verdict(review_md)
        tasks.record_event(task_id, "info", f"C 复核结论 {verdict.verdict}",
                           step="review_C", model=name,
                           artifact="22-review-inkling.md", verdict=verdict.verdict)

        if verdict.is_blocking:
            (storage / "90-report.md").write_text(
                f"# 任务终止报告\n\nC 复核未通过：{verdict.verdict}\n\n"
                f"{verdict.reasons}\n", encoding="utf-8")
            gitops.commit(worktree, step="review_C", model=name,
                          verdict=verdict.verdict, note="C 复核未通过")
            tasks.record_event(task_id, "error", f"C 复核未通过：{verdict.verdict}",
                               step="review_C", model=name, verdict=verdict.verdict)
            tasks.set_status(task_id, "aborted", "C 复核未通过")
            return

        gitops.add_tag(worktree, task_id, "review-c-passed")
        tasks.set_status(task_id, "final_review_D", "C 复核通过，进入终审")

    def _final_review_D(self, task: dict[str, Any]) -> None:
        """步骤 D：D 终审（Qwen3.8-27B）→ 30-final-review-27b.md，打 tag，任务 done。"""
        task_id = task["id"]
        worktree = Path(task["worktree_path"])
        storage = Path(task["storage_dir"])
        name = models.model_name("D")

        tasks.set_status(task_id, "final_review_D", "D 终审开始")
        tasks.record_event(task_id, "info", "D 终审开始",
                           step="final_review_D", model=name)
        model = models.switch_model("D")
        prompt = (
            f"你是终审模型 D。请对任务《{task['title']}》做最终审核。\n"
            f"阅读执行报告 {storage}/20-execution.md、B 审核 {storage}/21-review-qwen4.md、"
            f"C 复核 {storage}/22-review-inkling.md，并查看工作目录的 git 提交历史（git log）。\n"
            f"用 write 工具把终审报告写入：{storage}/30-final-review-27b.md\n"
            f"报告末尾包含结构化判定 YAML：\n"
            f"verdict: PASS|MINOR|MAJOR|REJECT\ndivergence: none|minor|major\n"
            f"blocking: true|false\nreasons: |\n  说明\nrequired_changes: |\n  改进\n"
        )
        review_md = self._run_model(worktree, model, prompt,
                                    storage / "30-final-review-27b.md")
        verdict = parse_verdict(review_md)
        tasks.record_event(task_id, "info", f"D 终审结论 {verdict.verdict}",
                           step="final_review_D", model=name,
                           artifact="30-final-review-27b.md", verdict=verdict.verdict)
        gitops.add_tag(worktree, task_id, "final-reviewed")
        tasks.set_status(task_id, "done", "终审完成，任务结束")

    # ── prompts ──
    @staticmethod
    def _prompt_exec(task: dict[str, Any]) -> str:
        storage = task["storage_dir"]
        return (
            f"用 write 工具写一个执行报告到文件：{storage}/20-execution.md\n"
            f"内容为 Markdown 格式，描述任务《{task['title']}》（类型：{task['type']}）"
            f"的执行过程与结果。直接写入该文件，不要只在对话里回复。"
        )

    @staticmethod
    def _prompt_review_B(task: dict[str, Any]) -> str:
        storage = task["storage_dir"]
        return (
            f"你是审核模型 B。请审核执行报告 {storage}/20-execution.md"
            f"（任务《{task['title']}》），用 write 工具把审核报告写入：\n"
            f"  {storage}/21-review-qwen4.md\n"
            f"报告末尾必须包含如下结构化判定 YAML：\n"
            f"verdict: PASS|MINOR|MAJOR|REJECT\n"
            f"divergence: none|minor|major\nblocking: true|false\n"
            f"reasons: |\n  问题说明\nrequired_changes: |\n  改进项\n"
        )

    @staticmethod
    def _prompt_revise_B(task: dict[str, Any]) -> str:
        storage = task["storage_dir"]
        return (
            f"执行报告 {storage}/20-execution.md 审核发现问题。请就地改写该文件"
            f"（用 write 工具覆盖），修正问题并保留改进。"
        )

    @staticmethod
    def _prompt_review_C(task: dict[str, Any]) -> str:
        storage = task["storage_dir"]
        return (
            f"你是复核模型 C。请复核执行报告 {storage}/20-execution.md"
            f"（任务《{task['title']}》），用 write 工具把复核报告写入：\n"
            f"  {storage}/22-review-inkling.md\n"
            f"报告末尾必须包含如下结构化判定 YAML：\n"
            f"verdict: PASS|MINOR|MAJOR|REJECT\n"
            f"divergence: none|minor|major\nblocking: true|false\n"
            f"reasons: |\n  问题说明\nrequired_changes: |\n  改进项\n"
        )


worker = PipelineWorker()
