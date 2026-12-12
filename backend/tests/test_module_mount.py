import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.main import _MODULE_CSP, app  # noqa: E402


class ModuleMountTest(unittest.TestCase):
    def test_modules_mounted_for_same_origin_pages(self):
        mounts = [r.path for r in app.routes if r.__class__.__name__ == "Mount"]
        self.assertIn("/modules", mounts)

    def test_no_artifact_version_routes(self):
        paths = [r.path for r in app.routes]
        self.assertFalse(any("/api/artifacts" in p for p in paths))

    def test_csp_allows_same_origin_and_blocks_external(self):
        self.assertIn("connect-src 'self'", _MODULE_CSP)
        self.assertIn("default-src 'none'", _MODULE_CSP)
        self.assertNotIn("https://", _MODULE_CSP)


if __name__ == "__main__":
    unittest.main()
