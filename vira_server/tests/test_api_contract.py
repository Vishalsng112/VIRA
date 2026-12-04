"""HTTP path contract snapshot for the new server."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from vira_server.api.app import create_app
from vira_server.platform.settings import ServerSettings

ROOT = Path(__file__).resolve().parent


class ApiContractTests(unittest.TestCase):
    def test_paths_match_snapshot(self):
        expected = json.loads((ROOT / "contracts" / "api_paths.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(ServerSettings(data_dir=Path(tmp)))
            actual = sorted(app.openapi()["paths"])
        self.assertEqual(actual, expected)

    def test_error_schema_is_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(ServerSettings(data_dir=Path(tmp)))
            schemas = app.openapi()["components"]["schemas"]
        self.assertIn("HTTPValidationError", schemas)


if __name__ == "__main__":
    unittest.main()
