"""Device registration, event ingestion, consent, commands and insights tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from httpx import Response

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.devices.contracts import DeviceEvent, DeviceRegisterRequest
from vira_server.devices.service import DeviceService
from vira_server.devices.store import DeviceStore
from vira_server.platform.settings import ServerSettings


class DeviceServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        database = database_from_settings(self.settings)
        registry = build_ownership_registry()
        self.store = DeviceStore(database, registry)
        self.devices = DeviceService(self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def test_register_and_authenticate(self):
        registration = self.devices.register(DeviceRegisterRequest(
            user_id=1,
            name="Laptop",
            platform="linux",
            capabilities=("screen_time",),
        ))
        principal = self.devices.authenticate(registration.credential)
        self.assertEqual(principal.device_id, registration.device.device_id)
        self.assertEqual(principal.scopes, ("events:write", "commands:read", "commands:ack"))

    def test_invalid_credential_is_rejected(self):
        with self.assertRaises(Exception):
            self.devices.authenticate("invalid")

    def test_consent_and_event_ingestion(self):
        registration = self.devices.register(DeviceRegisterRequest(
            user_id=1, name="Phone", platform="android",
        ))
        device_id = registration.device.device_id
        self.devices.set_consent(1, device_id, "screen_time", True)
        event = DeviceEvent(
            event_id="event-1",
            device_id=device_id,
            event_type="screen_time",
            occurred_at="2026-12-04T10:00:00+00:00",
            payload={"focus_minutes": 25, "screen_minutes": 60},
        )
        result = self.devices.ingest([event])
        self.assertEqual(result.accepted, 1)
        self.assertEqual(result.rejected, 0)
        duplicate = self.devices.ingest([event])
        self.assertEqual(duplicate.rejected, 1)

    def test_event_without_consent_is_rejected(self):
        registration = self.devices.register(DeviceRegisterRequest(
            user_id=1, name="Phone", platform="android",
        ))
        event = DeviceEvent(
            event_id="event-1",
            device_id=registration.device.device_id,
            event_type="screen_time",
            occurred_at="2026-12-04T10:00:00+00:00",
        )
        result = self.devices.ingest([event])
        self.assertEqual(result.accepted, 0)
        self.assertEqual(result.rejected, 1)

    def test_command_and_insight(self):
        registration = self.devices.register(DeviceRegisterRequest(
            user_id=1, name="Phone", platform="android",
        ))
        device_id = registration.device.device_id
        command = self.devices.create_command(1, device_id, "sync", {"force": True})
        self.assertEqual(command.status, "queued")
        self.assertEqual(len(self.devices.list_commands(1, device_id)), 1)
        self.devices.set_consent(1, device_id, "screen_time", True)
        self.devices.ingest([DeviceEvent(
            event_id="event-1",
            device_id=device_id,
            event_type="screen_time",
            occurred_at="2026-12-04T10:00:00+00:00",
            payload={"focus_minutes": 25, "screen_minutes": 60},
        )])
        insight = self.devices.refresh_insight(1, device_id, "2026-12-04")
        self.assertEqual(insight.focus_minutes, 25)
        self.assertEqual(len(self.devices.list_insights(1, device_id)), 1)

    def test_foreign_device_access_is_rejected(self):
        registration = self.devices.register(DeviceRegisterRequest(
            user_id=1, name="Phone", platform="android",
        ))
        with self.assertRaises(Exception):
            self.devices.list_consents(2, registration.device.device_id)


class DeviceApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        self.client_context = TestClient(create_app(self.settings))
        self.client = self.client_context.__enter__()
        self.client.post("/api/v1/auth/setup", json={
            "username": "admin", "password": "password123",
        })
        self.client.post("/api/v1/auth/login", json={
            "username": "admin", "password": "password123",
        })

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_register_consent_events_commands_and_insights(self):
        registered = self.client.post("/api/v1/devices", json={
            "name": "Laptop",
            "platform": "linux",
            "capabilities": ["screen_time"],
        })
        self.assertEqual(registered.status_code, 200)
        payload = registered.json()
        device_id = payload["device"]["device_id"]
        credential = payload["credential"]
        consent = self.client.post(f"/api/v1/devices/{device_id}/consent", json={
            "event_type": "screen_time",
            "granted": True,
        })
        self.assertEqual(consent.status_code, 200)
        events = self.client.post(
            "/api/v1/client/events",
            headers={"x-device-credential": credential},
            json={"events": [{
                "event_id": "event-1",
                "device_id": "ignored",
                "event_type": "screen_time",
                "occurred_at": "2026-12-04T10:00:00+00:00",
                "payload": {"focus_minutes": 20, "screen_minutes": 40},
            }]},
        )
        self.assertEqual(events.status_code, 200)
        self.assertEqual(events.json()["accepted"], 1)
        command = self.client.post(f"/api/v1/devices/{device_id}/commands", json={
            "command_type": "sync",
            "payload": {"force": True},
        })
        self.assertEqual(command.status_code, 200)
        insight = self.client.post(f"/api/v1/devices/{device_id}/insights/refresh", json={
            "day": "2026-12-04",
        })
        self.assertEqual(insight.status_code, 200)
        self.assertEqual(insight.json()["focus_minutes"], 20)
        self.assertEqual(self.client.get("/api/v1/devices").status_code, 200)

    def test_device_event_body_cannot_choose_device_id(self):
        registered: Response = self.client.post("/api/v1/devices", json={
            "name": "Event Phone",
            "platform": "android",
        })
        payload: dict = registered.json()
        device_id: str = payload["device"]["device_id"]
        credential: str = payload["credential"]
        consent: Response = self.client.post(
            f"/api/v1/devices/{device_id}/consent",
            json={"event_type": "screen_time", "granted": True},
        )
        self.assertEqual(consent.status_code, 200)

        internal: Response = self.client.post(
            "/api/v1/client/events",
            headers={"x-device-credential": credential},
            json={"events": [{
                "event_id": "internal-no-device-id",
                "event_type": "screen_time",
                "occurred_at": "2026-12-04T10:00:00+00:00",
                "payload": {"focus_minutes": 10, "screen_minutes": 20},
            }]},
        )
        self.assertEqual(internal.status_code, 200)
        self.assertEqual(internal.json()["accepted"], 1)

        client_api: Response = self.client.post(
            "/app/v1/client/events",
            headers={"x-device-credential": credential},
            json={"events": [{
                "event_id": "client-no-device-id",
                "event_type": "screen_time",
                "occurred_at": "2026-12-04T10:01:00+00:00",
                "payload": {"focus_minutes": 10, "screen_minutes": 20},
            }]},
        )
        self.assertEqual(client_api.status_code, 200)
        self.assertEqual(client_api.json()["accepted"], 1)

        spoofed: Response = self.client.post(
            "/api/v1/client/events",
            headers={"x-device-credential": credential},
            json={"events": [{
                "event_id": "internal-spoofed-device-id",
                "device_id": "some-other-device",
                "event_type": "screen_time",
                "occurred_at": "2026-12-04T10:02:00+00:00",
                "payload": {"focus_minutes": 10, "screen_minutes": 20},
            }]},
        )
        self.assertEqual(spoofed.status_code, 200)
        self.assertEqual(spoofed.json()["accepted"], 1)

        insight: Response = self.client.post(
            f"/api/v1/devices/{device_id}/insights/refresh",
            json={"day": "2026-12-04"},
        )
        self.assertEqual(insight.status_code, 200)
        self.assertEqual(insight.json()["event_count"], 3)

    def test_device_routes_require_user_auth(self):
        self.client.post("/api/v1/auth/logout")
        self.assertEqual(self.client.get("/api/v1/devices").status_code, 401)


if __name__ == "__main__":
    unittest.main()
