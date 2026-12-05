"""Unified project version checks."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from vira_server import __version__
from vira_server.client_api import SERVER_VERSION as CLIENT_VERSION
from vira_server.platform.settings import ServerSettings

ROOT = Path(__file__).resolve().parents[2]
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
PUBSPEC_VERSION = re.compile(r"^version:\s*([^\s+]+)", re.MULTILINE)
CHANGELOG = ROOT / "docs" / "project" / "CHANGELOG.md"


class VersionTests(unittest.TestCase):
    def test_server_matches_version_file(self):
        self.assertEqual(__version__, VERSION)

    def test_runtime_metadata_matches_version_file(self):
        self.assertEqual(ServerSettings().server_version, VERSION)
        self.assertEqual(CLIENT_VERSION, VERSION)

    def test_container_includes_version_file(self):
        dockerfile = (ROOT / "deploy" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("COPY --chown=vira:vira VERSION ./VERSION", dockerfile)

    def test_companion_matches_version_file(self):
        text = (ROOT / "vira_client" / "pubspec.yaml").read_text(encoding="utf-8")
        match = PUBSPEC_VERSION.search(text)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), VERSION)

    def test_console_matches_version_file(self):
        package = json.loads(
            (ROOT / "vira_server" / "web" / "frontend" / "package.json").read_text(
                encoding="utf-8"))
        self.assertEqual(package["version"], VERSION)

    def test_changelog_has_version_section(self):
        text = CHANGELOG.read_text(encoding="utf-8")
        self.assertIn(f"## [{VERSION}]", text)

    def test_version_is_pre_1_0(self):
        self.assertTrue(VERSION.startswith("0."))
        self.assertGreater(VERSION.count("."), 1)


if __name__ == "__main__":
    unittest.main()
