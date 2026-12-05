"""Generic API rate limiting tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.api.middleware import TrustedProxyMiddleware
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
                self.assertEqual(third.json()["error"]["code"], "rate_limited")
                self.assertEqual(
                    third.json()["error"]["correlation_id"],
                    third.headers["x-correlation-id"],
                )
                self.assertEqual(third.headers["x-frame-options"], "DENY")
                self.assertEqual(client.get("/livez").status_code, 200)


class TrustedProxyTests(unittest.TestCase):
    def _app(self) -> FastAPI:
        app = FastAPI()
        app.add_middleware(
            TrustedProxyMiddleware,
            trusted_proxies=("127.0.0.1", "10.0.0.0/8"),
        )

        @app.get("/who")
        def who(request: Request) -> dict[str, str]:
            return {
                "client": request.client.host if request.client else "",
            }

        return app

    def test_trusted_peer_cf_header_is_used(self):
        with TestClient(self._app(), client=("127.0.0.1", 1234)) as client:
            response = client.get(
                "/who", headers={"cf-connecting-ip": "203.0.113.9"}
            )
        self.assertEqual(response.json()["client"], "203.0.113.9")

    def test_trusted_peer_uses_first_x_forwarded_for_hop(self):
        with TestClient(self._app(), client=("10.1.2.3", 1234)) as client:
            response = client.get(
                "/who",
                headers={"x-forwarded-for": "198.51.100.4, 10.1.2.3"},
            )
        self.assertEqual(response.json()["client"], "198.51.100.4")

    def test_untrusted_peer_ignores_forwarded_headers(self):
        with TestClient(self._app(), client=("198.51.100.7", 1234)) as client:
            response = client.get(
                "/who", headers={"cf-connecting-ip": "203.0.113.9"}
            )
        self.assertEqual(response.json()["client"], "198.51.100.7")

    def test_invalid_forwarded_value_keeps_peer(self):
        with TestClient(self._app(), client=("127.0.0.1", 1234)) as client:
            response = client.get(
                "/who", headers={"cf-connecting-ip": "not-an-ip"}
            )
        self.assertEqual(response.json()["client"], "127.0.0.1")


if __name__ == "__main__":
    unittest.main()
