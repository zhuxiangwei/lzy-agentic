import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import infra  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import init_db  # noqa: E402


class ToolboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        data_dir = Path(self.tmp.name)
        self.patcher = patch.object(settings, "data_dir", data_dir)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.db_patcher = patch.object(settings, "db_path", data_dir / "workbench.db")
        self.db_patcher.start()
        self.addCleanup(self.db_patcher.stop)
        init_db()

    def test_import_and_manual_category_change(self):
        result = infra.import_tools([{
            "category": "开发环境", "name": "python3", "path": "/usr/bin/python3",
            "path_kind": "file",
        }])
        tool_id = result["created"][0]
        self.assertEqual(infra.get_tool(tool_id)["category"], "开发环境")

        infra.set_category(tool_id, "网络")
        self.assertEqual(infra.get_tool(tool_id)["category"], "网络")

    def test_blacklist_only_disables_execution(self):
        result = infra.import_tools([{
            "category": "开发环境", "name": "python3", "path": "/usr/bin/python3",
            "path_kind": "file",
        }])
        tool_id = result["created"][0]

        entry = infra.add_blacklist(name="python3")
        self.assertTrue(infra.get_tool(tool_id)["blacklisted"])
        self.assertIsNotNone(infra.get_tool(tool_id))

        infra.remove_blacklist(entry["id"])
        self.assertFalse(infra.get_tool(tool_id)["blacklisted"])

    def test_no_backend_command_execution_api(self):
        for name in ("check_tool", "upgrade_tool", "cleanup_preview", "cleanup_execute"):
            self.assertFalse(hasattr(infra, name), name)


if __name__ == "__main__":
    unittest.main()
