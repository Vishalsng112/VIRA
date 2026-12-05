"""Generic API rate limiting tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.platform.settings import ServerSettings


class RateLimitTests(unittest.TestCase):
    def test_api_requests_are_limited(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(ServerSettings(
                data_dir=Path(tmp),
                api_rate_limit_per_minute=2,
            ))
            with TestClient(app) as client:
                first = client.get("/api/v1/auth/me")
                second = client.get("/api/v1/auth/me")
                third = client.get("/api/v1/auth/me")
                self.assertEqual(first.status_code, 401)
                self.assertEqual(second.status_code, 401)
                self.assertEqual(third.status_code, 429)
                self.assertEqual(client.get("/livez").status_code, 200)


if __name__ == "__main__":
    unittest.main()
