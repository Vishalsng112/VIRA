"""Stage 1: move tool rewrites imports and text references."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REFACTOR = ROOT / "scripts" / "refactor"
sys.path.insert(0, str(REFACTOR))


def _libcst_available() -> bool:
    return importlib.util.find_spec("libcst") is not None


@unittest.skipUnless(_libcst_available(), "libcst is not installed")
class MoveToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        package = self.root / "vira" / "old"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("VALUE = 1\n", encoding="utf-8")
        (package / "tool.py").write_text("VALUE = 2\n", encoding="utf-8")
        (package / "consumer.py").write_text(
            "from .tool import VALUE\n", encoding="utf-8")
        (self.root / "use.py").write_text(
            "from vira.old.tool import VALUE\nprint(VALUE)\n",
            encoding="utf-8",
        )
        (self.root / "doc.md").write_text(
            "See `vira/old/tool.py`.\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.root, check=True)

    def test_move_rewrites_imports_and_text(self):
        import move

        result = move.move(
            self.root, self.root / "vira" / "old",
            self.root / "vira" / "new")
        self.assertFalse((self.root / "vira" / "old").exists())
        self.assertTrue((self.root / "vira" / "new" / "tool.py").is_file())
        self.assertIn(
            "from vira.new.tool import VALUE",
            (self.root / "use.py").read_text(encoding="utf-8"),
        )
        self.assertIn(
            "vira/new/tool.py",
            (self.root / "doc.md").read_text(encoding="utf-8"),
        )
        self.assertIn(
            "from vira.new.tool import VALUE",
            (self.root / "vira" / "new" / "consumer.py").read_text(
                encoding="utf-8"),
        )
        self.assertGreaterEqual(len(result["changed_files"]), 2)
        self.assertEqual(
            move._check(self.root, self.root / "vira" / "old",
                        self.root / "vira" / "new", ()),
            [],
        )

    def test_dry_run_does_not_change_files(self):
        import move

        before = (self.root / "use.py").read_text(encoding="utf-8")
        result = move.move(
            self.root, self.root / "vira" / "old",
            self.root / "vira" / "new", dry_run=True)
        self.assertTrue(result["dry_run"])
        self.assertTrue((self.root / "vira" / "old").exists())
        self.assertEqual(
            (self.root / "use.py").read_text(encoding="utf-8"), before)


if __name__ == "__main__":
    unittest.main()
