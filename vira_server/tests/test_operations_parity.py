"""Maintenance, alerts, backups, outbox, worker and operations API tests."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from httpx import Response

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.integrations.contracts import NotificationCreateRequest
from vira_server.integrations.store import NotificationStore
from vira_server.operations.contracts import MaintenanceResult, WorkerHealth
from vira_server.operations.maintenance import MaintenanceService
from vira_server.operations.service import AlertService, BackupService, JobService
from vira_server.operations.store import AlertStore, BackupStore, JobStore, OutboxStore
from vira_server.platform.settings import ServerSettings


class MaintenanceParityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.settings = ServerSettings(data_dir=self.root / "data")
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.ownership = build_ownership_registry()
        self.jobs = JobStore(self.database, self.ownership)
        self.outbox = OutboxStore(self.database, self.ownership)
        self.backups = BackupService(BackupStore(self.database, self.ownership), self.settings)
        self.alert_store = AlertStore(self.database, self.ownership)
        self.alerts = AlertService(
            self.jobs,
            self.outbox,
            self.alert_store,
            self.settings,
            self.backups,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_worker_health_reports_heartbeats_and_stale_workers(self):
        self.jobs.heartbeat("worker-1")
        aggregate: WorkerHealth = self.jobs.worker_health()
        self.assertTrue(aggregate.active)
        self.assertEqual(aggregate.worker_id, "worker-1")
        self.assertEqual(aggregate.active_workers, ["worker-1"])
        detail: WorkerHealth = self.jobs.worker_health("worker-1")
        self.assertTrue(detail.active)
        self.assertEqual(detail.worker_id, "worker-1")
        with self.database.transaction() as connection:
            connection.execute(
                "UPDATE worker_heartbeats SET last_seen_at = ? WHERE worker_id = ?",
                ("2000-01-01T00:00:00+00:00", "worker-1"),
            )
        stale: WorkerHealth = self.jobs.worker_health()
        self.assertFalse(stale.active)
        self.assertEqual(stale.active_workers, [])
        self.assertEqual(stale.worker_id, "")

    def test_retention_rollup_reindex_and_backup_handlers(self):
        service = JobService(self.jobs)

        async def noop(payload):
            return None

        service.register("noop", noop)
        job = service.enqueue("noop", {})
        asyncio.run(service.run_once("worker"))
        with self.database.transaction() as connection:
            connection.execute(
                "UPDATE jobs SET updated_at = '2000-01-01T00:00:00+00:00' WHERE job_id = ?",
                (job.job_id,),
            )
        devices = SimpleNamespace(
            list_devices=lambda user_id: [
                SimpleNamespace(device_id="device-1")
            ],
            refresh_insight=lambda user_id, device_id, day: None,
        )
        knowledge = SimpleNamespace(
            reindex_all=lambda is_admin=False: {
                "knowledge": 1, "memories": 1, "chunks": 1,
            }
        )
        identity = SimpleNamespace(
            list_users=lambda limit=100: [SimpleNamespace(user_id=1)]
        )
        maintenance = MaintenanceService(
            self.jobs,
            self.outbox,
            self.backups,
            self.alerts,
            knowledge,
            devices,
            identity,
            self.settings,
        )
        retention = maintenance.retention()
        self.assertGreaterEqual(retention.affected, 1)
        rollup = maintenance.rollup()
        self.assertEqual(rollup.affected, 1)
        reindex = maintenance.reindex()
        self.assertEqual(reindex.affected, 3)
        backup = maintenance.backup()
        self.assertGreaterEqual(backup.affected, 1)
        self.assertTrue(self.backups.list())

    def test_backup_encryption_and_retention(self):
        settings = self.settings.model_copy(update={
            "backup_encryption_key": "backup-secret",
            "backup_retention_count": 2,
        })
        (settings.data_dir / "backup.key").unlink(missing_ok=True)
        service = BackupService(BackupStore(self.database, self.ownership), settings)
        first = service.create()
        self.assertTrue(first.encrypted)
        self.assertTrue(first.path.endswith(".sqlite3.enc"))
        self.assertFalse(Path(first.path).read_text().startswith("SQLite"))
        self.assertFalse((settings.data_dir / "backup.key").exists())
        self.assertTrue(service.restore(first.backup_id))
        second = service.create()
        third = service.create()
        self.assertTrue(second.path)
        self.assertTrue(third.path)
        removed = service.prune(2)
        self.assertGreaterEqual(removed, 1)

    def test_restore_while_running(self):
        service = self.backups
        first = service.create()
        with self.database.transaction() as connection:
            connection.execute("CREATE TABLE marker (value TEXT)")
            connection.execute("INSERT INTO marker VALUES ('present')")
        self.assertTrue(service.restore_running(first.backup_id))
        with self.database.transaction() as connection:
            row = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='marker'"
            ).fetchone()
        self.assertIsNone(row)

    def test_alert_rules_deduplication_acknowledgement_and_notification(self):
        job_service = JobService(self.jobs)

        async def failing(payload):
            raise RuntimeError("boom")

        job_service.register("bad", failing)
        job = job_service.enqueue("bad", {}, max_attempts=1)
        asyncio.run(job_service.run_once("worker"))
        notifications = NotificationStore(self.database, self.ownership)
        identity = SimpleNamespace(
            list_users=lambda limit=100: [
                SimpleNamespace(user_id=1, role="admin")
            ]
        )
        alerts = AlertService(
            self.jobs,
            self.outbox,
            self.alert_store,
            self.settings,
            self.backups,
            notifications,
            identity,
        )
        created = alerts.collect()
        self.assertTrue(any(alert.component == "jobs" for alert in created))
        self.assertTrue(notifications.list_for_user(1))
        self.assertEqual(alerts.collect(), [])
        self.assertTrue(alerts.acknowledge(created[0].alert_id))
        stored = {alert.alert_id: alert for alert in self.alert_store.list()}
        self.assertTrue(stored[created[0].alert_id].acknowledged)

    def test_multi_worker_claims_each_job_once(self):
        service = JobService(self.jobs)
        processed = []

        async def handler(payload):
            await asyncio.sleep(0.001)
            processed.append(payload["index"])

        service.register("noop", handler)
        for index in range(20):
            service.enqueue("noop", {"index": index})

        async def worker(worker_id):
            while await service.run_once(worker_id):
                pass

        asyncio.run(_gather(worker, "a", "b"))
        self.assertEqual(sorted(processed), list(range(20)))


async def _gather(worker, *ids):
    await asyncio.gather(*(worker(worker_id) for worker_id in ids))


class OperationsParityApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        self.app = create_app(self.settings)
        self.client_context = TestClient(self.app)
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

    def test_maintenance_worker_broker_and_outbox(self):
        operations = self.app.state.host.module("operations")
        for name in (
            "maintenance.retention",
            "device.rollup",
            "knowledge.reindex",
            "backup.create",
            "agent.run_due_schedules",
            "identity.purge_sessions",
        ):
            self.assertIn(name, operations.jobs.handlers)
        retention = self.client.post("/api/v1/operations/maintenance/retention")
        self.assertEqual(retention.status_code, 200)
        reindex = self.client.post("/api/v1/operations/maintenance/reindex")
        self.assertEqual(reindex.status_code, 200)
        operations.jobs.store.heartbeat("api-worker")
        worker: Response = self.client.get("/api/v1/operations/worker/health")
        self.assertEqual(worker.status_code, 200)
        self.assertTrue(worker.json()["active"])
        self.assertEqual(worker.json()["worker_id"], "api-worker")
        self.assertEqual(worker.json()["active_workers"], ["api-worker"])
        specific: Response = self.client.get(
            "/api/v1/operations/worker/health",
            params={"worker_id": "api-worker"},
        )
        self.assertTrue(specific.json()["active"])
        broker = self.client.get("/api/v1/operations/broker")
        self.assertEqual(broker.json()["backend"], "database")
        self.client.post("/api/v1/agents/assistant/runs", json={"message": "outbox"})
        outbox = self.client.get("/api/v1/operations/outbox")
        self.assertEqual(outbox.status_code, 200)
        self.assertTrue(any(
            item["event_type"] == "agent.run.finished" for item in outbox.json()
        ))

    def test_outbox_publish_rejects_unexpected_body(self):
        self.client.post("/api/v1/agents/assistant/runs", json={
            "message": "outbox publish body contract",
        })
        bodyless: Response = self.client.post("/api/v1/operations/outbox/publish")
        self.assertEqual(bodyless.status_code, 200)
        self.assertGreaterEqual(bodyless.json()["published"], 1)
        rejected: Response = self.client.post(
            "/api/v1/operations/outbox/publish",
            json={"event_type": "tester.event", "payload": {"ok": True}},
        )
        self.assertEqual(rejected.status_code, 422)
        self.assertEqual(rejected.json()["error"]["code"], "validation.invalid")

    def test_backup_restore_live_prune_and_alerts(self):
        backup = self.client.post("/api/v1/operations/backups")
        backup_id = backup.json()["backup_id"]
        self.assertEqual(
            self.client.post(
                f"/api/v1/operations/backups/{backup_id}/restore-live"
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                "/api/v1/operations/backups/prune",
                params={"keep": 1},
            ).status_code,
            200,
        )
        alerts = self.client.post("/api/v1/operations/alerts/collect")
        self.assertEqual(alerts.status_code, 200)
        if alerts.json():
            self.assertTrue(self.client.post(
                f"/api/v1/operations/alerts/{alerts.json()[0]['alert_id']}/ack"
            ).json()["acknowledged"])


if __name__ == "__main__":
    unittest.main()
