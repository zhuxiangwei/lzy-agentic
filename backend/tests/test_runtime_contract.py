import json
import sys
import unittest
from pathlib import Path
from unittest.mock import PropertyMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import pipeline, status  # noqa: E402
from app.ornith import OrnithClient  # noqa: E402


class StatusSnapshotTest(unittest.TestCase):
    def test_snapshot_reports_only_qie_opencode_and_pipeline(self):
        with patch.object(status, "qie_ready", return_value=True), \
             patch.object(status, "opencode_ready", return_value=True, create=True), \
             patch.object(type(pipeline.worker), "busy", new_callable=PropertyMock, return_value=False):
            snap = status.snapshot()

        self.assertEqual(
            set(snap),
            {"qie_ready", "opencode_ready", "pipeline_busy"},
        )


class OrnithChatTest(unittest.TestCase):
    def test_chat_does_not_send_temperature(self):
        captured = {}

        class FakeResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"choices":[{"message":{"content":"ok"},"finish_reason":"stop"}]}'

        def fake_urlopen(req, timeout=None):
            captured["body"] = json.loads(req.data)
            return FakeResponse()

        with patch("urllib.request.urlopen", fake_urlopen):
            OrnithClient(host="127.0.0.1").chat("hi")

        self.assertNotIn("temperature", captured["body"])


if __name__ == "__main__":
    unittest.main()
