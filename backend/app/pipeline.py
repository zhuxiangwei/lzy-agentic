"""流水线 worker（§7）：后台单任务驱动，跑核心流水线。

向导建任务后依次：
- 步骤 A 任务书：Ornith 生成 + 就地审核 → 等用户确认（confirm_taskbook）
- 步骤 B 方案：A/B 出双方案 → C 融合 → A/B 复核接受度
- 步骤 C 执行：A 执行 → B 审核/就地修正 → C 复核
- 步骤 D 终审：D 终审 → done

每步 models.switch_model 切 qie-ai 底座，opencode 跑，产出落盘 + commit/tag
+ 状态推进 + verdict 判定（§6）。任一阻塞终止任务，不进归档。
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from . import gitops, models, tasks
from .events import hub
from .opencode import OpenCodeClient, OpenCodeError
from .ornith import OrnithClient, OrnithError
from .verdict import parse_verdict


class PipelineWorker:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._session: str | None = None
        self._current_task_id: str = ""
        self._pending_question: dict[str, Any] | None = None
        self._pending_taskbook_q: dict[str, Any] | None = None
        self.client = OpenCodeClient()

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _spawn(self, target: Any, *args: Any) -> None:
        if self.busy:
            raise ValueError("已有任务在流水线中")
        self._stop.clear()
        self._thread = threading.Thread(target=target, args=args, daemon=True)
        self._thread.start()

    # ── 步骤 A：任务书（Ornith，不经 opencode） ──
    def start_taskbook(self, task_id: str) -> None:
        self._spawn(self._run_taskbook, task_id)

    def start_execution(self, task_id: str) -> None:
        """单独启动执行阶段（步骤 C→D），用于方案已就绪后的重跑。"""
        self._spawn(self._run, task_id)

    def _run_taskbook(self, task_id: str) -> None:
        try:
            task = tasks.get_task(task_id)
            if not task:
                raise ValueError("任务不存在")
            self._taskbook_stage(task)
            # 停在 taskbook_review，等人工确认（confirm_taskbook）
        except Exception as exc:
            tasks.record_event(task_id, "error", f"任务书阶段异常: {exc}")
            tasks.set_status(task_id, "aborted", f"任务书阶段异常: {exc}")

    def _taskbook_stage(self, task: dict[str, Any]) -> None:
        task_id = task["id"]
        storage = Path(task["storage_dir"])
        name = models.model_name("ornith")
        storage.mkdir(parents=True, exist_ok=True)

        tasks.set_status(task_id, "taskbook_review", "任务书生成中")
        tasks.record_event(task_id, "info", "Ornith 生成任务书",
                           step="taskbook_generate", model=name)
        oc = OrnithClient()
        try:
            oc.ensure_started()
            # 读需求正文、附件清单与补充设定（§3 向导产物），一并喂给 Ornith
            request_text, manifest = self._read_inputs(storage)
            setup_note = ""
            setup_path = storage / "00-task-setup.md"
            if setup_path.is_file():
                setup_note = setup_path.read_text(encoding="utf-8").strip()
            # 生成：读需求 + 附件清单，产出任务书
            book = oc.chat(self._prompt_taskbook(task, request_text, manifest, setup_note))
            (storage / "01-taskbook.md").write_text(book.strip() + "\n", encoding="utf-8")
            self._commit_step(task, step="taskbook_generate", model=name,
                              note="任务书生成版",
                              artifacts=[str(storage / "01-taskbook.md")])
            gitops.add_tag(task["worktree_path"], task_id, "taskbook-generated")
            tasks.record_event(task_id, "info", "任务书生成完成",
                               step="taskbook_generate", model=name,
                               artifact="01-taskbook.md")
            # 就地审核（输出短，压低 max_tokens 省时间）；必须把任务书正文喂进去
            review = oc.chat(
                self._prompt_taskbook_review(task, book), max_tokens=8192)
            (storage / "01-taskbook-review.md").write_text(
                review.strip() + "\n", encoding="utf-8")
            verdict = parse_verdict(review)
            self._commit_step(task, step="taskbook_review", model=name,
                              verdict=verdict.verdict, note="任务书审核",
                              artifacts=[str(storage / "01-taskbook-review.md")])
            tasks.record_event(
                task_id, "info" if not verdict.is_blocking else "warn",
                f"任务书审核结论 {verdict.verdict}",
                step="taskbook_review", model=name,
                artifact="01-taskbook-review.md", verdict=verdict.verdict)
            if verdict.is_blocking:
                # §7.2：阻塞时让 Ornith 输出结构化问题，推 WS 列表框请用户补充
                self._ask_ornith(task, oc, verdict, book)
        finally:
            oc.stop()  # 用完立即释放（§5：任务书确认后停止）

    def _ask_ornith(self, task: dict[str, Any], oc: OrnithClient,
                    verdict: Any, book: str) -> None:
        """任务书审核阻塞 → Ornith 结构化提问 → WS 列表框（§7.2）。

        用户回答走 WS question 事件回传，由 answer_taskbook 重新生成任务书并重审。
        """
        task_id = task["id"]
        storage = Path(task["storage_dir"])
        try:
            raw = oc.chat(self._prompt_ask_supplement(task, verdict, book),
                          max_tokens=4096)
            (storage / "01-ask-raw.txt").write_text(raw.strip() + "\n", encoding="utf-8")
            questions = self._parse_questions(raw)
        except (OrnithError, ValueError):
            questions = []
        # 兜底：Ornith 没给出结构化问题时，用审核结论拼一个问题
        if not questions:
            questions = [{
                "header": "任务书需补充",
                "question": (verdict.reasons or "任务书信息不足，请补充关键信息")[:600],
                "options": [
                    {"label": "我已补充，重新生成", "description": "按补充信息重写任务书并重审"},
                ],
            }]
        self._pending_taskbook_q = {
            "task_id": task_id,
            "questions": questions,
        }
        (storage / "01-questions.json").write_text(
            json.dumps(questions, ensure_ascii=False, indent=2), encoding="utf-8")
        tasks.record_event(task_id, "warn",
                           f"任务书需补充信息（{len(questions)} 项）",
                           step="taskbook_question", model=models.model_name("ornith"))
        hub.emit_sync({
            "type": "question", "task_id": task_id,
            "session_id": "", "request_id": f"tbq-{task_id}",
            "questions": questions,
        })

    @staticmethod
    def _parse_questions(raw: str) -> list[dict[str, Any]]:
        """从 Ornith 输出解析结构化 questions JSON（容忍代码块/前后文字/嵌套）。"""
        import re
        text = (raw or "").strip()
        candidates: list[str] = []
        # 1) ```json ... ``` 代码块优先
        for m in re.finditer(r"```(?:json)?[ \t]*\n(.*?)\n[ \t]*```", text, re.S | re.I):
            candidates.append(m.group(1))
        # 2) 平衡括号扫描所有顶层 JSON 对象
        depth, start = 0, -1
        for i, ch in enumerate(text):
            if ch == "{":
                if depth == 0:
                    start = i
                depth += 1
            elif ch == "}":
                if depth > 0:
                    depth -= 1
                    if depth == 0 and start >= 0:
                        candidates.append(text[start:i + 1])
        # 3) 兜底整段
        candidates.append(text)

        for c in candidates:
            try:
                data = json.loads(c)
            except ValueError:
                continue
            items = data.get("questions") if isinstance(data, dict) else None
            if not isinstance(items, list):
                continue
            out = []
            for q in items:
                if not isinstance(q, dict):
                    continue
                opts = q.get("options") or []
                out.append({
                    "header": str(q.get("header", ""))[:60],
                    "question": str(q.get("question", ""))[:1000],
                    "options": [
                        {"label": str(o.get("label", o))[:60],
                         "description": str(o.get("description", ""))[:200]}
                        for o in opts if isinstance(o, (dict, str))
                    ],
                })
            if out:
                return out[:5]
        return []

    def answer_taskbook(self, answer: str) -> dict[str, Any]:
        """用户补充任务书信息 → 追加到 request 后重新生成任务书（§7.2）。"""
        q = self._pending_taskbook_q
        if not q:
            raise ValueError("当前没有待补充的任务书提问")
        task_id = q["task_id"]
        task = tasks.get_task(task_id)
        if not task:
            raise ValueError("任务不存在")
        storage = Path(task["storage_dir"])
        # 补充信息追加到需求正文，重跑步骤 A
        req = storage / "inputs" / "request.md"
        extra = f"\n\n## 用户补充\n\n{answer.strip()}\n"
        prev = req.read_text(encoding="utf-8") if req.is_file() else ""
        req.parent.mkdir(parents=True, exist_ok=True)
        req.write_text(prev.rstrip() + extra + "\n", encoding="utf-8")
        self._pending_taskbook_q = None
        tasks.record_event(task_id, "info", "用户补充任务书信息，重新生成",
                           step="taskbook_answer", model="human")
        self._spawn(self._rerun_taskbook, task_id)
        return {"answered": True, "task_id": task_id}

    def _rerun_taskbook(self, task_id: str) -> None:
        self._current_task_id = task_id
        try:
            task = tasks.get_task(task_id)
            if task:
                self._taskbook_stage(task)
        except Exception as exc:
            tasks.record_event(task_id, "error", f"任务书重生成异常: {exc}")
            tasks.set_status(task_id, "aborted", f"任务书重生成异常: {exc}")

    def confirm_taskbook(self, task_id: str, edited: str | None = None) -> dict[str, Any]:
        """用户确认任务书：可选写入编辑版 → 打 tag taskbook-confirmed → 启动方案流水线。"""
        task = tasks.get_task(task_id)
        if not task:
            raise ValueError("任务不存在")
        if task["status"] not in ("taskbook_review",):
            raise ValueError(f"当前状态 {task['status']} 不可确认任务书")
        storage = Path(task["storage_dir"])
        arts = None
        if edited is not None and edited.strip():
            (storage / "01-taskbook.md").write_text(edited.strip() + "\n",
                                                    encoding="utf-8")
            arts = [str(storage / "01-taskbook.md")]
        self._commit_step(task, step="taskbook_confirm", model="human",
                          note="用户确认任务书", artifacts=arts)
        gitops.add_tag(task["worktree_path"], task_id, "taskbook-confirmed")
        tasks.record_event(task_id, "info", "任务书已确认，进入方案流水线",
                           step="taskbook_confirm", model="human")
        # 异步启动方案阶段（B1→B2→B3→C→D）
        self._spawn(self._run_after_confirm, task_id)
        return {"status": "plan_dual", "started": True}

    # ── 步骤 B 起，串起后续全流程 ──
    def _run_after_confirm(self, task_id: str) -> None:
        self._current_task_id = task_id
        self._pending_question = None
        try:
            task = tasks.get_task(task_id)
            if not task:
                raise ValueError("任务不存在")
            if not self._plan_stage(task):
                return  # 方案阶段终止
            self._execution_stage(task)
            self._review_stage_B(task)
            self._review_stage_C(task)
            self._final_review_D(task)
        except Exception as exc:
            tasks.record_event(task_id, "error", f"流水线异常: {exc}")
            tasks.set_status(task_id, "aborted", f"流水线异常: {exc}")

    def _plan_stage(self, task: dict[str, Any]) -> bool:
        """步骤 B：A/B 双方案 → C 融合 → A/B 复核。返回 False 表示已终止。"""
        task_id = task["id"]
        worktree = Path(task["worktree_path"])
        storage = Path(task["storage_dir"])
        book = (storage / "01-taskbook.md").read_text(encoding="utf-8")

        # B1：A、B 各出方案
        tasks.set_status(task_id, "plan_dual", "A/B 出双方案")
        for role, out in (("A", "10-plan-hy4flash.md"), ("B", "11-plan-qwen4.md")):
            name = models.model_name(role)
            tasks.record_event(task_id, "info", f"{role} 出方案",
                               step="plan_dual", model=name)
            model = models.switch_model(role)
            self._run_model(worktree, model, self._prompt_plan(task, book, role),
                            storage / out)
            self._commit_step(task, step="plan_dual", model=name,
                              note=f"方案 {role}",
                              artifacts=[str(storage / out)])

        # B2：C 融合
        tasks.set_status(task_id, "plan_merge", "C 融合方案")
        tasks.record_event(task_id, "info", "C 融合两份方案",
                           step="plan_merge", model=models.model_name("C"))
        model = models.switch_model("C")
        merged = self._run_model(worktree, model, self._prompt_merge(task),
                                 storage / "12-plan-merged.md")
        # 判定从独立短文件读：长方案正文里追加 YAML 模型常漏写（§6）
        verdict_path = storage / "12-verdict.yaml"
        verdict_text = verdict_path.read_text(encoding="utf-8") if verdict_path.is_file() else merged
        verdict = parse_verdict(verdict_text)
        self._commit_step(task, step="plan_merge", model=models.model_name("C"),
                          verdict=verdict.verdict, note="融合方案",
                          artifacts=[str(storage / "12-plan-merged.md")])
        tasks.record_event(
            task_id, "info" if not verdict.should_abort else "error",
            f"融合结论 {verdict.verdict} / 分歧 {verdict.divergence}",
            step="plan_merge", model=models.model_name("C"),
            artifact="12-plan-merged.md", verdict=verdict.verdict)
        if verdict.should_abort:
            self._abort_with_report(task, "plan_merge", verdict)
            return False
        gitops.add_tag(worktree, task_id, "plan-merged")

        # B3：A、B 复核接受度
        tasks.set_status(task_id, "plan_confirm", "A/B 复核融合方案")
        for role, out in (("A", "13-confirm-hy4flash.md"), ("B", "14-confirm-qwen4.md")):
            name = models.model_name(role)
            tasks.record_event(task_id, "info", f"{role} 复核融合方案",
                               step="plan_confirm", model=name)
            model = models.switch_model(role)
            text = self._run_model(worktree, model,
                                   self._prompt_confirm_plan(task, role),
                                   storage / out)
            v = parse_verdict(text)
            self._commit_step(task, step="plan_confirm", model=name,
                              verdict=v.verdict, note=f"复核 {role}",
                              artifacts=[str(storage / out)])
            tasks.record_event(
                task_id, "info" if not v.is_blocking else "error",
                f"{role} 复核结论 {v.verdict}",
                step="plan_confirm", model=name, artifact=out, verdict=v.verdict)
            if v.is_blocking:
                self._abort_with_report(task, "plan_confirm", v)
                return False
        gitops.add_tag(worktree, task_id, "plan-accepted")
        tasks.record_event(task_id, "info", "融合方案通过双模型复核，进入执行",
                           step="plan_confirm")
        return True

    def _abort_with_report(self, task: dict[str, Any], step: str, verdict: Any) -> None:
        """终止任务并写 90-report（不归档，人工自行收拾）。"""
        task_id = task["id"]
        storage = Path(task["storage_dir"])
        (storage / "90-report.md").write_text(
            f"# 任务终止报告\n\n终止于 {step}：{verdict.verdict}\n"
            f"分歧：{verdict.divergence}\n\n{verdict.reasons}\n",
            encoding="utf-8")
        self._commit_step(task, step=step, model="",
                          verdict=verdict.verdict, note="终止报告",
                          artifacts=[str(storage / "90-report.md")])
        tasks.record_event(task_id, "error", f"任务终止：{verdict.verdict}",
                           step=step, artifact="90-report.md",
                           verdict=verdict.verdict)
        tasks.set_status(task_id, "aborted", f"{step} 未通过")

    def abort(self) -> None:
        self._stop.set()
        if self._session:
            try:
                self.client.interrupt(self._session)
            except OpenCodeError:
                pass

    def answer_question(self, answer: Any, request_id: str | None = None) -> dict[str, Any]:
        """把用户答案回传 opencode（§7.2）。

        opencode v2 协议：answers 按问题顺序，每项为选中 label 数组（二维）。
        兼容旧前端传单答案字符串，自动包成 [[answer]]。
        """
        q = self._pending_question
        if not q:
            raise ValueError("当前没有待回答的模型提问")
        rid = request_id or q.get("request_id")
        if not rid:
            raise ValueError("提问缺少 request_id")
        if isinstance(answer, list) and answer and isinstance(answer[0], list):
            answers = answer
        elif isinstance(answer, list):
            answers = [[str(x)] for x in answer]
        else:
            answers = [[str(answer)]]
        self.client.question_reply(q["session_id"], rid, answers)
        self._pending_question = None
        tasks.record_event(self._current_task_id, "info",
                           f"用户已回答提问 request={rid}", step="question", model="human")
        return {"answered": True, "request_id": rid}

    def reject_question(self, request_id: str | None = None) -> dict[str, Any]:
        q = self._pending_question
        if not q:
            raise ValueError("当前没有待回答的模型提问")
        rid = request_id or q.get("request_id")
        if not rid:
            raise ValueError("提问缺少 request_id")
        self.client.question_reject(q["session_id"], rid)
        self._pending_question = None
        tasks.record_event(self._current_task_id, "warn",
                           f"用户拒绝提问 request={rid}", step="question", model="human")
        return {"rejected": True, "request_id": rid}

    def _run(self, task_id: str) -> None:
        self._current_task_id = task_id
        self._pending_question = None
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
        self._last_session = sid  # 备查：由 _commit_step 记入 step.session_id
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
            elif t in ("question.asked", "question.v2.asked"):
                # 模型提问（§7.2）：记录待答上下文并推 WS，前端弹列表框
                req_id = d.get("id") or d.get("requestID") or ""
                self._pending_question = {
                    "task_id": self._current_task_id,
                    "session_id": sid,
                    "request_id": req_id,
                }
                questions = d.get("questions") or d.get("question") or []
                tasks.record_event(
                    self._current_task_id, "warn",
                    f"模型提问待回答（request={req_id}）",
                    step="question", model="")
                hub.emit_sync({
                    "type": "question", "task_id": self._current_task_id,
                    "session_id": sid, "request_id": req_id,
                    "questions": questions,
                })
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
        # 产物登记由调用方经 _commit_step 统一完成（关联到 step）
        try:
            self.client.delete_session(sid)
        except OpenCodeError:
            pass
        return content

    def _commit_step(self, task: dict[str, Any], *, step: str, model: str = "",
                     verdict: str = "", note: str = "",
                     artifacts: list[str] | None = None,
                     revise_round: int | None = None) -> str:
        """统一收尾：commit + 登记 step + 登记产物（§4.1/§11）。

        返回 commit sha；step 记录带 commit_sha，产物关联到该 step。
        """
        worktree = task["worktree_path"]
        sha = gitops.commit(worktree, step=step, model=model, verdict=verdict,
                            revise_round=revise_round, note=note)
        rec = tasks.record_step(task["id"], step, model=model, verdict=verdict or None,
                                commit_sha=sha, session_id=getattr(self, "_last_session", None),
                                output_path=(artifacts[0] if artifacts else None))
        for rel in artifacts or []:
            tasks.record_artifact(task["id"], rel, kind="MD", step=rec["id"])
        return sha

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
        self._commit_step(task, step="execution_A", model=name,
                          verdict="PASS", note="执行产物",
                          artifacts=[str(storage / "20-execution.md")])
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
        self._commit_step(task, step="review_B", model=name,
                          verdict=verdict.verdict, note="B 审核",
                          artifacts=[str(storage / "21-review-qwen4.md")])
        tasks.record_event(task_id, "info", f"B 审核结论 {verdict.verdict}",
                           step="review_B", model=name,
                           artifact="21-review-qwen4.md", verdict=verdict.verdict)

        if verdict.is_blocking:
            tasks.set_status(task_id, "revise_B", "B 就地修正")
            tasks.record_event(task_id, "info", "B 就地改写执行产物",
                               step="revise_B", model=name)
            self._run_model(worktree, model, self._prompt_revise_B(task),
                            storage / "20-execution.md")
            self._commit_step(task, step="revise_B", model=name,
                              verdict="PASS", note="revise#1", revise_round=1,
                              artifacts=[str(storage / "20-execution.md")])
            gitops.add_tag(worktree, task_id, "execution-revised#1")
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
        self._commit_step(task, step="review_C", model=name,
                          verdict=verdict.verdict, note="C 复核",
                          artifacts=[str(storage / "22-review-inkling.md")])
        tasks.record_event(task_id, "info", f"C 复核结论 {verdict.verdict}",
                           step="review_C", model=name,
                           artifact="22-review-inkling.md", verdict=verdict.verdict)

        if verdict.is_blocking:
            (storage / "90-report.md").write_text(
                f"# 任务终止报告\n\nC 复核未通过：{verdict.verdict}\n\n"
                f"{verdict.reasons}\n", encoding="utf-8")
            self._commit_step(task, step="review_C", model=name,
                              verdict=verdict.verdict, note="C 复核未通过",
                              artifacts=[str(storage / "90-report.md")])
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
        self._commit_step(task, step="final_review_D", model=name,
                          verdict=verdict.verdict, note="终审",
                          artifacts=[str(storage / "30-final-review-27b.md")])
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
            f"内容为 Markdown 格式，描述任务《{task['title']}》（类型：{tasks.task_type_label(task['type'])}）"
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

    # ── 步骤 A：任务书（Ornith，直接返回正文，不写文件） ──
    @staticmethod
    def _read_inputs(storage: Path) -> tuple[str, str]:
        """读需求正文与附件清单（不存在返回空串）。"""
        def _rd(p: Path) -> str:
            try:
                return p.read_text(encoding="utf-8").strip() if p.is_file() else ""
            except OSError:
                return ""
        return _rd(storage / "inputs" / "request.md"), _rd(storage / "inputs" / "manifest.md")

    @staticmethod
    def _prompt_ask_supplement(task: dict[str, Any], verdict: Any, book: str) -> str:
        return (
            "你是任务书审核模型。任务书审核未通过，需要向用户追问补充信息。\n\n"
            f"审核结论：{verdict.verdict}\n审核意见：\n{verdict.reasons[:1500]}\n\n"
            f"===== 任务书 =====\n{book[:4000]}\n===== 结束 =====\n\n"
            "请输出**纯 JSON**（不要代码块、不要解释），格式：\n"
            '{"questions":[{"header":"短标题","question":"要问的问题",'
            '"options":[{"label":"选项1","description":"说明"},{"label":"选项2","description":"说明"}]}]}\n'
            "最多 3 个问题，每个问题 2~3 个选项；选项应能帮助用户快速补充关键信息。"
        )

    @staticmethod
    def _prompt_taskbook(task: dict[str, Any], request_text: str = "",
                         manifest: str = "", setup_note: str = "") -> str:
        refs = "、".join(task.get("ref_dirs") or []) or "无"
        parts = [
            "你是任务书生成模型。请为以下任务撰写一份结构化任务书（Markdown）。\n",
            f"任务标题：{task['title']}",
            f"任务类型：{tasks.task_type_label(task['type'])}",
            f"工作目录：{task['cwd']}",
            f"参考目录：{refs}\n",
        ]
        if request_text:
            parts.append(f"===== 任务需求正文 =====\n{request_text}\n===== 需求结束 =====\n")
        if manifest:
            parts.append(f"===== 附件清单 =====\n{manifest}\n===== 清单结束 =====\n")
        if setup_note:
            parts.append(f"===== opencode 补充设定 =====\n{setup_note}\n")
        parts.append(
            "任务书需包含：目标、范围与边界、交付物、约束与风险、验收标准、执行步骤。\n"
            "直接输出任务书正文，不要解释、不要写文件名。"
        )
        return "\n".join(parts)

    @staticmethod
    def _prompt_taskbook_review(task: dict[str, Any], book: str) -> str:
        return (
            f"你是任务书审核模型。审核下列任务书是否完整、可执行、无矛盾。\n"
            f"任务类型：{tasks.task_type_label(task['type'])}；工作目录：{task['cwd']}。\n\n"
            f"===== 待审核任务书 =====\n{book}\n===== 任务书结束 =====\n\n"
            f"若发现阻塞问题，写清缺什么、需要用户补充什么信息。\n"
            f"回答末尾必须包含结构化判定 YAML：\n"
            f"verdict: PASS|MINOR|MAJOR|REJECT\nblocking: true|false\n"
            f"reasons: |\n  问题说明\nrequired_changes: |\n  需要补充的信息\n"
        )

    # ── 步骤 B：方案 ──
    @staticmethod
    def _prompt_plan(task: dict[str, Any], book: str, role: str) -> str:
        storage = task["storage_dir"]
        out = "10-plan-hy4flash.md" if role == "A" else "11-plan-qwen4.md"
        return (
            f"你是方案模型 {role}。基于下面的任务书，产出详细技术方案。\n"
            f"用 write 工具把方案写入：{storage}/{out}\n"
            f"方案需覆盖：技术选型、实施步骤、文件/模块改动清单、风险与回滚。\n\n"
            f"===== 任务书 =====\n{book}\n"
        )

    @staticmethod
    def _prompt_merge(task: dict[str, Any]) -> str:
        storage = task["storage_dir"]
        return (
            f"你是融合模型 C。阅读两份方案：\n"
            f"  {storage}/10-plan-hy4flash.md\n  {storage}/11-plan-qwen4.md\n"
            f"审核并融合为唯一一份方案，用 write 工具写入：{storage}/12-plan-merged.md\n\n"
            f"若两份方案存在**严重分歧**（关键技术路线不可调和），不要强行融合。\n\n"
            f"方案写完后，用 write 工具**另写一个判定文件**：{storage}/12-verdict.yaml\n"
            f"内容仅以下 YAML（不要放进方案正文）：\n"
            f"verdict: PASS|MINOR|MAJOR|REJECT\n"
            f"divergence: none|minor|major\nblocking: true|false\n"
            f"reasons: |\n  说明\nrequired_changes: |\n  改进\n"
        )

    @staticmethod
    def _prompt_confirm_plan(task: dict[str, Any], role: str) -> str:
        storage = task["storage_dir"]
        out = "13-confirm-hy4flash.md" if role == "A" else "14-confirm-qwen4.md"
        return (
            f"你是方案复核模型 {role}。阅读融合方案 {storage}/12-plan-merged.md，"
            f"判断是否接受它作为最终执行依据（用 write 工具把结论写入：{storage}/{out}）。\n"
            f"接受则 verdict: PASS；不接受则 verdict: MAJOR 并说明理由。\n"
            f"结论末尾必须包含结构化判定 YAML：\n"
            f"verdict: PASS|MINOR|MAJOR|REJECT\nblocking: true|false\n"
            f"reasons: |\n  说明\nrequired_changes: |\n  改进\n"
        )


worker = PipelineWorker()
