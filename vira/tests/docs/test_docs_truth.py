"""Docs truth checks: relative links and removed paths."""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _load_checker():
    spec = importlib.util.spec_from_file_location(
        "check_docs", ROOT / "scripts" / "check_docs.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


check_docs = _load_checker()


class DocsTruthTests(unittest.TestCase):
    def test_current_repository_has_no_broken_docs(self):
        failures = []
        for path in check_docs.markdown_files():
            failures.extend(check_docs.check_file(path))
        self.assertEqual(failures, [])

    def test_missing_relative_link_is_reported(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            page = Path(tmp) / "page.md"
            page.write_text("[missing](does-not-exist.md)\n", encoding="utf-8")
            failures = check_docs.check_file(page)
        self.assertEqual(len(failures), 1)
        self.assertIn("missing target", failures[0])
        self.assertIn("does-not-exist.md", failures[0])

    def test_external_and_anchor_links_are_ignored(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            page = Path(tmp) / "page.md"
            page.write_text(
                "[web](https://example.com)\n[anchor](#section)\n[mail](mailto:a@b.c)\n",
                encoding="utf-8",
            )
            self.assertEqual(check_docs.check_file(page), [])

    def test_removed_path_is_reported(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            page = Path(tmp) / "page.md"
            page.write_text("See `vira/tools.py`.\n", encoding="utf-8")
            failures = check_docs.check_file(page)
        self.assertEqual(len(failures), 1)
        self.assertIn("removed path", failures[0])


if __name__ == "__main__":
    unittest.main()
