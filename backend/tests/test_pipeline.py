"""流水线分派与两条拓扑的行为测试（文档先行后的安全网）。

用假 runner 注入替代 opencode/模型调用，只验证拓扑流转与终止口径。
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import pipeline  # noqa: E402

PASS = "交付物正文。\n\n```yaml\nverdict: PASS\ndivergence: none\nblocking: false\nreasons: ok\n```\n"
REJECT = "交付物正文。\n\n```yaml\nverdict: REJECT\nblocking: true\nreasons: 不认可\n```\n"


def make_task(root: Path, pipe: str) -> dict:
    storage = root / ".lzy-agentic" / "tasks" / "t1"
    storage.mkdir(parents=True, exist_ok=True)
    (storage / "01-taskbook.md").write_text("# 任务书\n\n做点事\n", encoding="utf-8")
    return {
        "id": "t1", "title": "测试任务", "type": "coding", "pipeline": pipe,
        "cwd": str(root), "worktree_path": str(root),
        "storage_dir": str(storage), "status": "taskbook_review",
    }


class DispatchTest(unittest.TestCase):
    def test_relay_dispatches_to_relay_runner(self):
        task = make_task(Path("/tmp/nonexistent"), "relay")
        worker = pipeline.PipelineWorker()
        with patch.object(pipeline.tasks, "get_task", return_value=task), \
             patch.object(worker, "_run_relay") as relay, \
             patch.object(worker, "_run_race") as race:
            worker._run_after_confirm("t1")
        relay.assert_called_once_with(task)
        race.assert_not_called()

    def test_race_dispatches_to_race_runner(self):
        task = make_task(Path("/tmp/nonexistent"), "race")
        worker = pipeline.PipelineWorker()
        with patch.object(pipeline.tasks, "get_task", return_value=task), \
             patch.object(worker, "_run_relay") as relay, \
             patch.object(worker, "_run_race") as race:
            worker._run_after_confirm("t1")
        race.assert_called_once_with(task)
        relay.assert_not_called()


class RelayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.task = make_task(Path(self.tmp.name), "relay")
        self.worker = pipeline.PipelineWorker()

    def _run(self, verdicts):
        """verdicts: 每棒返回的文本；按调用顺序消费。"""
        calls = []
        it = iter(verdicts)

        def fake_run(worktree, model, prompt, out_path):
            calls.append((model.get("name"), Path(out_path).name))
            return next(it)

        statuses = []
        with patch.object(pipeline.models, "switch_model", side_effect=lambda r: {"name": r}), \
             patch.object(self.worker, "_run_model", side_effect=fake_run), \
             patch.object(self.worker, "_commit_step"), \
             patch.object(self.worker, "_abort_with_report") as abort, \
             patch.object(pipeline.tasks, "set_status", side_effect=lambda tid, s, note=None: statuses.append(s)), \
             patch.object(pipeline.tasks, "record_event"), \
             patch.object(pipeline.gitops, "add_tag"):
            self.worker._run_relay(self.task)
        return calls, statuses, abort

    def test_first_baton_accept_finishes_early(self):
        calls, statuses, abort = self._run([PASS])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "A")
        self.assertIn("done", statuses)
        abort.assert_not_called()

    def test_all_reject_reaches_D_then_aborts(self):
        calls, statuses, abort = self._run([REJECT, REJECT, REJECT, REJECT])
        self.assertEqual([c[0] for c in calls], ["A", "B", "C", "D"])
        abort.assert_called_once()

    def test_second_baton_accept_skips_rest(self):
        calls, statuses, abort = self._run([REJECT, PASS])
        self.assertEqual([c[0] for c in calls], ["A", "B"])
        abort.assert_not_called()


class RaceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.task = make_task(Path(self.tmp.name), "race")
        self.worker = pipeline.PipelineWorker()

    def _run(self, verdicts):
        calls = []
        it = iter(verdicts)

        def fake_run(worktree, model, prompt, out_path):
            calls.append((model.get("name"), Path(out_path).name))
            return next(it)

        statuses = []
        with patch.object(pipeline.models, "switch_model", side_effect=lambda r: {"name": r}), \
             patch.object(self.worker, "_run_model", side_effect=fake_run), \
             patch.object(self.worker, "_commit_step"), \
             patch.object(self.worker, "_abort_with_report") as abort, \
             patch.object(pipeline.tasks, "set_status", side_effect=lambda tid, s, note=None: statuses.append(s)), \
             patch.object(pipeline.tasks, "record_event"), \
             patch.object(pipeline.gitops, "add_tag"):
            self.worker._run_race(self.task)
        return calls, statuses, abort

    def test_both_confirm_delivers(self):
        # A/B 产出 + C 融合 + A/B 复核，共 5 次模型调用，全 PASS
        calls, statuses, abort = self._run([PASS] * 5)
        self.assertEqual([c[0] for c in calls], ["A", "B", "C", "A", "B"])
        abort.assert_not_called()
        self.assertIn("done", statuses)

    def test_one_confirm_reject_aborts(self):
        calls, statuses, abort = self._run([PASS, PASS, PASS, PASS, REJECT])
        self.assertEqual(len(calls), 5)
        abort.assert_called_once()

    def test_merge_reject_aborts_before_confirm(self):
        calls, statuses, abort = self._run([PASS, PASS, REJECT])
        self.assertEqual([c[0] for c in calls], ["A", "B", "C"])
        abort.assert_called_once()


if __name__ == "__main__":
    unittest.main()
