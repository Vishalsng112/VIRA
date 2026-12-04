"""Device pairing, fleet, push, access, sensor and client compatibility tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.core.contracts import ForbiddenError, NotFoundError, ValidationError
from vira_server.devices.contracts import (
    CommandAckRequest,
    DeviceEvent,
    DeviceRegisterRequest,
    PushRequest,
    PushTokenRequest,
)
from vira_server.devices.events import EventRateLimiter
from vira_server.devices.push import PushOutcome
from vira_server.devices.service import DeviceService
from vira_server.devices.store import DeviceStore
from vira_server.platform.settings import ServerSettings


class FakePushSender:
    provider = "fake"

    def __init__(self) -> None:
        self.calls = []

    def send(self, tokens, title, body, data):
        self.calls.append((list(tokens), title, body, dict(data)))
        return PushOutcome(self.provider, sent=len(tokens))


class DeviceParityServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        database = database_from_settings(self.settings)
        registry = build_ownership_registry()
        self.store = DeviceStore(database, registry)
        self.devices = DeviceService(self.store, self.settings)

    def tearDown(self):
        self.tmp.cleanup()

    def _register(self, user_id: int = 1, visibility: str = "shared"):
        return self.devices.register(DeviceRegisterRequest(
            user_id=user_id,
            name="Phone",
            platform="android",
            capabilities=("screen_time",),
            visibility=visibility,
        ))

    def test_pairing_qr_claim_and_cancel(self):
        pairing = self.devices.create_pairing(1, "Laptop", ttl_seconds=60)
        self.assertTrue(pairing.qr_payload.startswith("data:image/svg+xml;base64,"))
        fetched = self.devices.get_pairing(1, pairing.pairing_id)
        self.assertEqual(fetched.code, pairing.code)
        registration = self.devices.claim_pairing(
            pairing.code, "Laptop", "linux", "1.0", ("screen_time",)
        )
        self.assertEqual(registration.device.user_id, 1)
        self.assertTrue(registration.credential)
        with self.assertRaises(Exception):
            self.devices.claim_pairing(pairing.code, "Again", "linux")
        with self.assertRaises(NotFoundError):
            self.devices.claim_pairing("BADCODE", "Nope", "linux")
        second = self.devices.create_pairing(1, "Phone")
        self.assertTrue(self.devices.cancel_pairing(1, second.pairing_id))
        with self.assertRaises(NotFoundError):
            self.devices.get_pairing(2, second.pairing_id)

    def test_event_schema_validation_and_rate_limit(self):
        registration = self._register()
        device_id = registration.device.device_id
        self.devices.set_consent(1, device_id, "screen_time", True)
        invalid = self.devices.ingest([DeviceEvent(
            event_id="bad-1",
            device_id=device_id,
            event_type="screen_time",
            occurred_at="2026-12-04T10:00:00+00:00",
            payload={"focus_minutes": 10},
        )])
        self.assertEqual(invalid.rejected, 1)
        unknown = self.devices.ingest([DeviceEvent(
            event_id="bad-2",
            device_id=device_id,
            event_type="unknown",
            occurred_at="2026-12-04T10:00:00+00:00",
        )])
        self.assertEqual(unknown.rejected, 1)
        limited = DeviceService(
            self.store,
            self.settings,
            rate_limiter=EventRateLimiter(limit=2),
        )
        events = [
            DeviceEvent(
                event_id=f"event-{index}",
                device_id=device_id,
                event_type="screen_time",
                occurred_at="2026-12-04T10:00:00+00:00",
                payload={"focus_minutes": 1, "screen_minutes": 2},
            )
            for index in range(3)
        ]
        result = limited.ingest(events)
        self.assertEqual(result.accepted, 2)
        self.assertEqual(result.rate_limited, 1)

    def test_command_delivery_and_acknowledgement(self):
        registration = self._register()
        device_id = registration.device.device_id
        principal = self.devices.authenticate(registration.credential)
        command = self.devices.create_command(1, device_id, "sync", {"force": True})
        pending = self.devices.client_commands(principal)
        self.assertEqual(pending[0].command_id, command.command_id)
        self.assertEqual(self.store.get_command(command.command_id).status, "delivered")
        acknowledged = self.devices.acknowledge_command(
            principal,
            command.command_id,
            CommandAckRequest(status="succeeded", result="done"),
        )
        self.assertEqual(acknowledged.status, "succeeded")
        self.assertEqual(acknowledged.result, "done")
        with self.assertRaises(NotFoundError):
            self.devices.acknowledge_command(
                principal, "missing", CommandAckRequest()
            )

    def test_push_tokens_delivery_and_unconfigured(self):
        registration = self._register()
        device_id = registration.device.device_id
        token = self.devices.register_push_token(1, device_id, "token-1", "fcm")
        self.assertEqual(len(self.devices.list_push_tokens(1, device_id)), 1)
        unconfigured = self.devices.send_push(
            1, device_id, PushRequest(title="Hi", body="There")
        )
        self.assertEqual(unconfigured.status, "unconfigured")
        sender = FakePushSender()
        configured = DeviceService(self.store, self.settings, push_sender=sender)
        delivered = configured.send_push(
            1, device_id, PushRequest(title="Hi", body="There")
        )
        self.assertEqual(delivered.status, "sent")
        self.assertEqual(delivered.provider, "fake")
        self.assertTrue(sender.calls)
        self.assertTrue(configured.delete_push_token(1, device_id, token.token_id))
        no_tokens = configured.send_push(
            1, device_id, PushRequest(title="Hi", body="There")
        )
        self.assertEqual(no_tokens.status, "no_tokens")

    def test_fleet_trend_and_insight_quality(self):
        first = self._register()
        self._register(user_id=1)
        device_id = first.device.device_id
        self.devices.set_consent(1, device_id, "screen_time", True)
        self.devices.ingest([DeviceEvent(
            event_id="event-1",
            device_id=device_id,
            event_type="screen_time",
            occurred_at="2026-12-04T10:00:00+00:00",
            payload={"focus_minutes": 25, "screen_minutes": 60},
        )])
        insight = self.devices.refresh_insight(1, device_id, "2026-12-04")
        self.assertEqual(insight.event_count, 1)
        self.assertEqual(insight.top_event_types, ("screen_time",))
        trend = self.devices.trend(1, device_id)
        self.assertEqual(trend[0].day, "2026-12-04")
        fleet = self.devices.fleet(1)
        self.assertEqual(fleet.devices, 2)
        self.assertEqual(fleet.platforms["android"], 2)

    def test_access_grants_and_visibility(self):
        registration = self._register(visibility="shared")
        device_id = registration.device.device_id
        self.assertEqual(self.devices.get_device(1, device_id).visibility, "shared")
        with self.assertRaises(NotFoundError):
            self.devices.get_device(2, device_id)
        grant = self.devices.grant_access(1, device_id, 2, "view")
        self.assertEqual(self.devices.get_device(2, device_id).device_id, device_id)
        self.assertIn(device_id, [item.device_id for item in self.devices.list_devices(2)])
        with self.assertRaises(ForbiddenError):
            self.devices.create_command(2, device_id, "sync", {})
        self.devices.grant_access(1, device_id, 2, "control")
        self.devices.create_command(2, device_id, "sync", {})
        grants = self.devices.list_access(1, device_id)
        self.assertTrue(self.devices.revoke_access(1, device_id, grants[0].grant_id))

    def test_sensors_and_access_providers(self):
        summary = self.devices.host_sensors()
        names = {reading.sensor for reading in summary.readings}
        self.assertIn("system", names)
        self.assertIn("hardware", names)
        self.assertIn("network", names)
        endpoints = self.devices.access_endpoints()
        providers = {endpoint.provider for endpoint in endpoints}
        self.assertEqual(providers, {"lan", "tailscale", "cloudflare"})
        configured = DeviceService(
            self.store,
            ServerSettings(
                data_dir=Path(self.tmp.name),
                cloudflare_tunnel_hostname="vira.example.com",
                public_base_url="http://192.0.2.10:8000",
            ),
        )
        values = {item.provider: item for item in configured.access_endpoints()}
        self.assertEqual(values["cloudflare"].url, "https://vira.example.com")
        self.assertEqual(values["lan"].url, "http://192.0.2.10:8000")


class DeviceParityApiTests(unittest.TestCase):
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

    def test_pairing_flow_and_client_compatibility(self):
        pairing = self.client.post("/api/v1/devices/pairing", json={
            "device_name": "Laptop",
        })
        self.assertEqual(pairing.status_code, 200)
        self.assertTrue(pairing.json()["qr_payload"].startswith("data:image/svg+xml"))
        code = pairing.json()["code"]
        claimed = self.client.post("/api/v1/devices/pairing/claim", json={
            "code": code,
            "name": "Laptop",
            "platform": "linux",
            "capabilities": ["screen_time"],
        })
        self.assertEqual(claimed.status_code, 200)
        device_id = claimed.json()["device"]["device_id"]
        credential = claimed.json()["credential"]
        self.client.post(f"/api/v1/devices/{device_id}/consent", json={
            "event_type": "screen_time", "granted": True,
        })
        ingested = self.client.post(
            "/api/v1/client/events",
            headers={"authorization": f"Bearer {credential}"},
            json={"events": [{
                "event_id": "event-1",
                "device_id": "ignored",
                "event_type": "screen_time",
                "occurred_at": "2026-12-04T10:00:00+00:00",
                "payload": {"focus_minutes": 20, "screen_minutes": 40},
            }]},
        )
        self.assertEqual(ingested.status_code, 200)
        self.assertEqual(ingested.json()["accepted"], 1)
        invalid = self.client.post(
            "/api/v1/client/events",
            headers={"x-device-credential": credential},
            json={"events": [{
                "event_id": "event-2",
                "device_id": "ignored",
                "event_type": "screen_time",
                "occurred_at": "2026-12-04T11:00:00+00:00",
                "payload": {"focus_minutes": 20},
            }]},
        )
        self.assertEqual(invalid.json()["rejected"], 1)
        command = self.client.post(f"/api/v1/devices/{device_id}/commands", json={
            "command_type": "sync",
            "payload": {"force": True},
        })
        pending = self.client.get(
            "/api/v1/client/commands",
            headers={"x-device-credential": credential},
        )
        self.assertEqual(pending.status_code, 200)
        self.assertEqual(pending.json()[0]["command_id"], command.json()["command_id"])
        ack = self.client.post(
            f"/api/v1/client/commands/{command.json()['command_id']}/ack",
            headers={"x-device-credential": credential},
            json={"status": "succeeded", "result": "done"},
        )
        self.assertEqual(ack.status_code, 200)
        self.assertEqual(ack.json()["status"], "succeeded")

    def test_fleet_trend_sensors_access_and_update(self):
        registered = self.client.post("/api/v1/devices", json={
            "name": "Phone", "platform": "android",
        })
        device_id = registered.json()["device"]["device_id"]
        self.assertEqual(self.client.get("/api/v1/devices/fleet").status_code, 200)
        self.assertEqual(
            self.client.get("/api/v1/devices/sensors/host").status_code, 200
        )
        self.assertEqual(
            self.client.get("/api/v1/devices/access").status_code, 200
        )
        updated = self.client.patch(f"/api/v1/devices/{device_id}", json={
            "name": "New Phone", "visibility": "shared",
        })
        self.assertEqual(updated.json()["name"], "New Phone")
        trend = self.client.get(f"/api/v1/devices/{device_id}/trend")
        self.assertEqual(trend.status_code, 200)
        grant = self.client.post(f"/api/v1/devices/{device_id}/access", json={
            "grantee_user_id": 2, "role": "view",
        })
        self.assertEqual(grant.status_code, 200)
        self.assertTrue(self.client.get(
            f"/api/v1/devices/{device_id}/access"
        ).json())
        self.assertTrue(self.client.delete(
            f"/api/v1/devices/{device_id}/access/{grant.json()['grant_id']}"
        ).json()["revoked"])

    def test_push_token_and_delivery_endpoints(self):
        registered = self.client.post("/api/v1/devices", json={
            "name": "Phone", "platform": "android",
        })
        device_id = registered.json()["device"]["device_id"]
        token = self.client.post(f"/api/v1/devices/{device_id}/push-tokens", json={
            "token": "token-1", "provider": "fcm",
        })
        self.assertEqual(token.status_code, 200)
        delivered = self.client.post(f"/api/v1/devices/{device_id}/push", json={
            "title": "Hello", "body": "World",
        })
        self.assertEqual(delivered.status_code, 200)
        self.assertEqual(delivered.json()["status"], "unconfigured")
        self.assertTrue(self.client.get(
            f"/api/v1/devices/{device_id}/deliveries"
        ).json())
        self.assertTrue(self.client.delete(
            f"/api/v1/devices/{device_id}/push-tokens/{token.json()['token_id']}"
        ).json()["deleted"])


if __name__ == "__main__":
    unittest.main()
