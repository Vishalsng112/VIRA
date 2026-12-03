"""Guardrails for the package restructure described in code_rebase.md."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REFACTOR = ROOT / "scripts" / "refactor"
sys.path.insert(0, str(REFACTOR))

import check as refactor_check  # noqa: E402
import inventory as refactor_inventory  # noqa: E402


class ImportLayerTests(unittest.TestCase):
    def test_guardrails_pass_for_the_current_stage(self):
        result = refactor_check.check_repository(ROOT)
        self.assertTrue(result.ok, "\n".join(result.errors))
        self.assertIn(result.mode, {"baseline", "strict"})
        self.assertGreaterEqual(
            result.details["top_level_packages"], 1)
        self.assertGreaterEqual(result.details["python_files"], 1)

    def test_inventory_reports_no_import_cycles(self):
        data = refactor_inventory.inventory(ROOT)
        self.assertEqual(data["cycles"], [])

    def test_stale_reference_detection_works(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "vira" / "old.py"
            path.parent.mkdir(parents=True)
            path.write_text("from vira.tools import catalog\n")
            hits = refactor_inventory.stale_references(
                root, ["vira.tools"])
            self.assertTrue(hits)
            self.assertEqual(hits[0]["path"], "vira/old.py")

    def test_vague_file_detection_works(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "vira" / "base.py"
            path.parent.mkdir(parents=True)
            path.write_text("VALUE = 1\n")
            found = refactor_inventory.vague_files(root)
            self.assertIn("vira/base.py", found)


if __name__ == "__main__":
    unittest.main()
