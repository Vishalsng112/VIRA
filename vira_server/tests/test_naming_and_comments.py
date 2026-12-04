"""Naming and comment policy for the new server package."""

from __future__ import annotations

import io
import re
import tokenize
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROHIBITED_FILES = {
    "base.py",
    "common.py",
    "utils.py",
    "helpers.py",
    "misc.py",
    "miscellaneous.py",
    "shared.py",
}
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*\.py$")
DIRECTORY_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


class NamingAndCommentTests(unittest.TestCase):
    def _sources(self):
        return sorted(
            path
            for path in ROOT.rglob("*.py")
            if not {"__pycache__", "node_modules", "dist"} & set(path.parts)
        )

    def test_no_prohibited_file_names(self):
        for path in self._sources():
            with self.subTest(path=path):
                self.assertNotIn(path.name, PROHIBITED_FILES)

    def test_module_names_are_lower_snake_case(self):
        for path in self._sources():
            if path.name in {"__init__.py", "__main__.py"}:
                continue
            with self.subTest(path=path):
                self.assertRegex(path.name, NAME_PATTERN)

    def test_package_directories_are_lower_snake_case(self):
        for path in ROOT.rglob("*"):
            if not path.is_dir() or {"__pycache__", "node_modules", "dist"} & set(path.parts):
                continue
            with self.subTest(path=path):
                self.assertRegex(path.name, DIRECTORY_PATTERN)

    def test_no_inline_or_block_comments(self):
        for path in self._sources():
            with self.subTest(path=path):
                text = path.read_text(encoding="utf-8")
                comments = [
                    token.string
                    for token in tokenize.generate_tokens(io.StringIO(text).readline)
                    if token.type is tokenize.COMMENT
                ]
                self.assertEqual(comments, [])


if __name__ == "__main__":
    unittest.main()
