"""Job, outbox, backup, alert and operations API tests."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.api.kernel_host import KernelHost
from vira_server.core.contracts import UnavailableError
from vira_server.operations.service import (
    AlertService,
    BackupService,
    JobService,
    OutboxService,
)
from vira_server.operations.store import (
    AlertStore,
    BackupStore,
    JobStore,
    OutboxStore,
)
from vira_server.platform.events import EventBus
from vira_server.platform.settings import ServerSettings


class OperationsServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.registry = build_ownership_registry()
        self.job_store = JobStore(self.database, self.registry)
        self.outbox_store = OutboxStore(self.database, self.registry)
        self.alert_store = AlertStore(self.database, self.registry)
        self.backup_store = BackupStore(self.database, self.registry)

    def tearDown(self):
        self.tmp.cleanup()

    def test_job_claim_complete(self):
        service = JobService(self.job_store)
        processed = []

        async def handler(payload: dict) -> None:
            processed.append(payload)

        service.register("sample", handler)
        job = service.enqueue("sample", {"value": 1})
        self.assertTrue(asyncio.run(service.run_once("worker-1")))
        self.assertEqual(processed, [{"value": 1}])
        self.assertEqual(service.get(job.job_id).status.value, "succeeded")

    def test_expired_lease_is_reclaimed(self):
        service = JobService(self.job_store)
        job = service.enqueue("noop", {})
        first = self.job_store.claim("worker-1", lease_seconds=0)
        self.assertEqual(first.job_id, job.job_id)
        second = self.job_store.claim("worker-2")
        self.assertEqual(second.job_id, job.job_id)
        self.assertEqual(self.job_store.get(job.job_id).status.value, "running")

    def test_job_failure_dead_letters(self):
        service = JobService(self.job_store)

        async def failing(payload: dict) -> None:
            raise RuntimeError("failure")

        service.register("bad", failing)
        job = service.enqueue("bad", {}, max_attempts=1)
        self.assertTrue(asyncio.run(service.run_once("worker-1")))
        self.assertEqual(service.get(job.job_id).status.value, "dead_letter")

    def test_outbox_publish_and_alerts(self):
        bus = EventBus()
        received = []

        async def handler(event) -> None:
            received.append(event.event_id)

        bus.subscribe("sample", "test", handler)
        outbox = OutboxService(self.outbox_store, bus)
        event_id = outbox.enqueue("sample", {"value": 1})
        self.assertEqual(asyncio.run(outbox.publish_pending()), 1)
        self.assertEqual(received, [event_id])
        alerts = AlertService(self.job_store, self.outbox_store, self.alert_store)
        self.assertEqual(alerts.collect(), [])

    def test_backup_create_and_restore(self):
        backup = BackupService(self.backup_store, self.settings)
        record = backup.create()
        self.assertTrue(record.encrypted)
        self.assertTrue(record.path.endswith(".sqlite3.enc"))
        self.assertFalse(Path(record.path).read_text().startswith("SQLite"))
        key_path = self.settings.data_dir / "backup.key"
        self.assertTrue(key_path.exists())
        self.assertEqual(key_path.stat().st_mode & 0o777, 0o600)
        self.assertTrue(backup.restore(record.backup_id))
        self.assertEqual(len(backup.list()), 1)
        second = BackupService(self.backup_store, self.settings).create()
        self.assertTrue(second.encrypted)
        self.assertTrue(backup.restore(second.backup_id))

    def test_backup_uses_configured_sqlite_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = ServerSettings(
                data_dir=Path(tmp) / "data",
                database_url=f"sqlite:///{Path(tmp) / 'custom.sqlite3'}",
            )
            apply_migrations(settings)
            database = database_from_settings(settings)
            registry = build_ownership_registry()
            service = BackupService(BackupStore(database, registry), settings)
            record = service.create()
            self.assertTrue(Path(record.path).exists())
            self.assertTrue(service.restore(record.backup_id))

    def test_backup_rejects_postgres_backend(self):
        settings = ServerSettings(
            data_dir=Path(self.tmp.name),
            database_url="postgresql://user:password@localhost/vira",
        )
        service = BackupService(self.backup_store, settings)
        with self.assertRaises(UnavailableError):
            service.create()

    def test_restored_database_boots(self):
        backup = BackupService(self.backup_store, self.settings)
        record = backup.create()
        self.assertTrue(backup.restore(record.backup_id))
        host = KernelHost(self.settings)
        __import__("asyncio").run(host.boot())
        self.assertTrue(host.is_started())
        __import__("asyncio").run(host.shutdown())


class OperationsApiTests(unittest.TestCase):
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

    def test_jobs_backups_and_alerts(self):
        job = self.client.post("/api/v1/jobs", json={
            "type": "noop",
            "payload": {"value": 1},
        })
        self.assertEqual(job.status_code, 200)
        created = job.json()
        self.assertTrue(created["created_at"])
        listed = self.client.get("/api/v1/jobs")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()[0]["type"], "noop")
        self.assertEqual(listed.json()[0]["created_at"], created["created_at"])
        backup = self.client.post("/api/v1/operations/backups")
        self.assertEqual(backup.status_code, 200)
        backups = self.client.get("/api/v1/operations/backups")
        self.assertEqual(backups.status_code, 200)
        alerts = self.client.post("/api/v1/operations/alerts/collect")
        self.assertEqual(alerts.status_code, 200)

    def test_operations_require_admin(self):
        self.client.post("/api/v1/auth/logout")
        self.assertEqual(self.client.get("/api/v1/jobs").status_code, 401)


if __name__ == "__main__":
    unittest.main()
