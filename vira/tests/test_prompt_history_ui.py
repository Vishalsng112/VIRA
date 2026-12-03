"""The dashboard exposes prompt history and rollback for persisted agents."""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "vira" / "web" / "static"


class PromptHistoryUiTests(unittest.TestCase):
    def test_dashboard_has_prompt_history_controls(self):
        html = (STATIC / "dashboard.html").read_text(encoding="utf-8")
        for element_id in (
            "prompt-history-card",
            "prompt-history-note",
            "prompt-agent",
            "prompt-history-refresh",
            "prompt-version-list",
            "prompt-version-detail",
        ):
            self.assertIn(f'id="{element_id}"', html)

    def test_script_uses_version_api_and_confirms_rollback(self):
        script = (STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn("/versions?include_payload=true", script)
        self.assertIn("data-prompt-activate", script)
        self.assertIn("data-prompt-inspect", script)
        self.assertIn("Restore revision", script)


if __name__ == "__main__":
    unittest.main()
