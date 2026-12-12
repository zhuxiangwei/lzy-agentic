import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import gitops, tasks  # noqa: E402


class TaskTypeTest(unittest.TestCase):
    def test_evolve_is_registered_with_label(self):
        self.assertEqual(tasks.TASK_TYPES["evolve"], "自我进化")

    def test_task_type_label_returns_label(self):
        self.assertEqual(tasks.task_type_label("evolve"), "自我进化")


class ModuleRepoTest(unittest.TestCase):
    def test_module_repo_uses_modules_root(self):
        with patch.object(gitops.settings, "modules_root", Path("/tmp/mods")):
            self.assertEqual(
                gitops.module_repo("toolbox"),
                Path("/tmp/mods/toolbox"),
            )

    def test_module_repo_rejects_unknown_module(self):
        with self.assertRaises(ValueError):
            gitops.module_repo("unknown")


class ArchiveDispatchTest(unittest.TestCase):
    def test_evolve_task_uses_evolve_archive(self):
        task = {
            "id": "t-1",
            "type": "evolve",
            "status": "done",
            "cwd": "/tmp/mods/toolbox",
            "worktree_path": "/tmp/wt",
            "storage_dir": "/tmp/wt/.lzy-agentic/tasks/t-1",
            "base_branch": "master",
            "created_at": "2026-01-01T00:00:00+08:00",
        }
        with patch.object(tasks, "get_task", return_value=task), \
             patch.object(gitops, "archive_evolve_task", return_value={"published": True, "released": True}) as arch, \
             patch.object(tasks, "record_event"):
            result = tasks.archive_task("t-1")

        arch.assert_called_once()
        self.assertTrue(result["released"])


class PipelineSelectionTest(unittest.TestCase):
    def test_default_pipeline_matches_doc_table(self):
        self.assertEqual(tasks.DEFAULT_PIPELINE, {
            "requirement": "race", "research": "race", "ops": "relay",
            "coding": "race", "test": "relay", "review": "relay", "evolve": "race",
        })

    def test_resolve_pipeline_user_choice_overrides_default(self):
        self.assertEqual(tasks.resolve_pipeline("ops", None), "relay")
        self.assertEqual(tasks.resolve_pipeline("ops", "race"), "race")
        self.assertEqual(tasks.resolve_pipeline("evolve", None), "race")

    def test_resolve_pipeline_rejects_unselectable(self):
        with self.assertRaises(ValueError):
            tasks.resolve_pipeline("coding", "roundtable")


if __name__ == "__main__":
    unittest.main()
