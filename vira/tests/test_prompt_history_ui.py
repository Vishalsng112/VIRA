"""The dashboard exposes prompt history and rollback for persisted agents."""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "vira" / "web" / "frontend" / "src"


class PromptHistoryUiTests(unittest.TestCase):
    def test_agent_page_has_prompt_history_controls(self):
        page = (SOURCE / "pages" / "AgentsPage.tsx").read_text(encoding="utf-8")
        for text in ("Revisions", "System prompt", "Save &", "Restore"):
            self.assertIn(text, page)

    def test_chat_inspector_hides_stream_deltas(self):
        page = (SOURCE / "pages" / "ChatPage.tsx").read_text(encoding="utf-8")
        self.assertIn('["assistant_delta", "metrics"]', page)
        self.assertIn('.includes(event.type)', page)

    def test_agent_page_uses_version_api(self):
        page = (SOURCE / "pages" / "AgentsPage.tsx").read_text(encoding="utf-8")
        self.assertIn("/versions?include_payload=true", page)
        self.assertIn("/activate", page)
        self.assertIn("diffLines", page)


if __name__ == "__main__":
    unittest.main()
