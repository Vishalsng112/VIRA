"""Seeded cross-user fuzzing for auth, ingestion and tools."""
import asyncio
import random
import tempfile
import unittest
import uuid
from pathlib import Path

from vira.core import errors
from vira.identity.auth import auth, database
from vira.devices.core import DeviceService, EventIngestionService
from vira.devices.core.policy import EventPolicy
from vira.knowledge.rag import service as rag_service
from vira.tools import ToolContext
from vira.tools.packs.vira_core.tools import ViraInsightsTool

SEED = 20261202


def _principal(user_id: int) -> auth.UserPrincipal:
    user = database.get_user_by_id(user_id)
    return auth.UserPrincipal(
        user_id=user_id, username=user["username"], roles=(user["role"],),
        session_id="fuzz", public_id=user["public_id"],
    )


class CrossUserFuzzTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "fuzz.sqlite3"
        database.init_db()
        auth.create_admin("alice", "alicepass1")
        self.alice = 1
        self.bob = database.create_user("bob", "hash", "recovery", role="user")
        self.alice_principal = _principal(self.alice)
        self.bob_principal = _principal(self.bob)
        self.rng = random.Random(SEED)

        self.alice_secret = "alice-fuzz-private-launch-code"
        self.bob_secret = "bob-fuzz-private-salary-code"
        self.alice_conv = database.create_conversation(self.alice, "Alice private")
        database.append_message(self.alice_conv, self.alice, "user", self.alice_secret)
        self.bob_conv = database.create_conversation(self.bob, "Bob private")
        database.append_message(self.bob_conv, self.bob, "user", self.bob_secret)
        database.store_memory(self.alice, self.alice_secret, memory_type="long_term")
        database.store_memory(self.bob, self.bob_secret, memory_type="long_term")
        asyncio.run(rag_service.ingest(self.alice, "Alice notes", self.alice_secret))
        asyncio.run(rag_service.ingest(self.bob, "Bob notes", self.bob_secret))

        service = DeviceService(EventPolicy())
        alice_device = service.register_device(
            self.alice_principal, "Alice phone", "android", "phone")
        bob_device = service.register_device(
            self.bob_principal, "Bob laptop", "linux", "laptop")
        self.alice_device = alice_device["device_id"]
        self.bob_device = bob_device["device_id"]
        self.alice_device_principal = service.authenticate_credential(
            alice_device["credential"]["token"])
        self.bob_device_principal = service.authenticate_credential(
            bob_device["credential"]["token"])
        service.heartbeat(self.alice_device_principal, self.alice_device)
        service.heartbeat(self.bob_device_principal, self.bob_device)
        self.service = service
        self.ingestion = EventIngestionService(EventPolicy())

    def tearDown(self):
        self.tmp.cleanup()

    def test_seeded_cross_user_operations_never_leak(self):
        for _ in range(80):
            operation = self.rng.choice([
                "conversation", "memory", "rag", "device", "ingest", "tool", "auth",
            ])
            with self.subTest(operation=operation):
                if operation == "conversation":
                    self.assertIsNone(database.get_conversation(self.alice_conv, self.bob))
                    self.assertEqual(database.list_messages(self.alice_conv, self.bob), [])
                    self.assertNotIn(self.alice_secret, str(
                        database.list_messages(self.alice_conv, self.bob)))
                elif operation == "memory":
                    rows = database.search_memories(self.bob, self.alice_secret)
                    serialized = str(rows)
                    self.assertNotIn(self.alice_secret, serialized)
                    self.assertNotIn("Alice private", serialized)
                elif operation == "rag":
                    results = asyncio.run(rag_service.search(self.bob, self.alice_secret))
                    serialized = str(results)
                    self.assertNotIn(self.alice_secret, serialized)
                    self.assertNotIn("Alice notes", serialized)
                elif operation == "device":
                    with self.assertRaises(errors.NotFound):
                        self.service.authorize(self.bob_principal, self.alice_device)
                elif operation == "ingest":
                    event = {
                        "event_id": str(uuid.uuid4()),
                        "type": "device.telemetry.state",
                        "schema_version": 1,
                        "occurred_at": "2026-12-02T10:00:00+00:00",
                        "source_component": "fuzz",
                        "payload": {"secret": self.alice_secret},
                    }
                    with self.assertRaises(errors.Forbidden):
                        self.ingestion.ingest_sync(
                            self.bob_device_principal, self.alice_device, [event])
                elif operation == "tool":
                    envelope = asyncio.run(ViraInsightsTool().invoke(
                        {"device_id": self.alice_device, "days": 7},
                        ToolContext(user_id=self.bob)))
                    self.assertFalse(envelope.ok)
                    self.assertNotIn(self.alice_secret, envelope.model_dump_json())
                elif operation == "auth":
                    self.assertIsNone(auth.resolve_principal(
                        f"fuzz-{self.rng.getrandbits(128):032x}"))


if __name__ == "__main__":
    unittest.main()
