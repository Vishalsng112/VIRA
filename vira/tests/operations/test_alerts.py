"""Operational alerting and anomaly checks."""
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from vira.identity.auth import auth, database
from vira.devices.core import DeviceService
from vira.devices.core.policy import EventPolicy
from vira.operations.jobs import queue as jobs
from vira.operations.maintenance.alerts import collect_alerts


class AlertTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "alerts.sqlite3"
        database.init_db()
        auth.create_admin("operator", "operatorpass1")
        self.user_id = 1

    def tearDown(self):
        self.tmp.cleanup()

    def _device(self):
        service = DeviceService(EventPolicy())
        user_record = database.get_user_by_id(self.user_id)
        user = auth.UserPrincipal(
            user_id=self.user_id,
            username=user_record["username"],
            roles=("admin",),
            session_id="s",
            public_id=user_record["public_id"],
        )
        registered = service.register_device(user, "Laptop", "linux", "laptop")
        device_id = registered["device_id"]
        with database.transaction() as conn:
            conn.execute(
                "UPDATE devices SET status = 'active', last_seen_at = NULL, "
                "ingest_error_count = 12, queue_backlog = 2500 WHERE id = ?",
                (device_id,),
            )
            conn.execute(
                "UPDATE device_credentials SET expires_at = ? WHERE device_id = ?",
                ((datetime.now(timezone.utc) + timedelta(days=2)).isoformat(), device_id),
            )
        return device_id

    def _seed_conditions(self):
        device_id = self._device()

        database.enqueue_outbox_event({
            "event_id": str(uuid.uuid4()),
            "type": "device.health.state",
            "kind": "event",
            "source": "test",
            "correlation_id": "c1",
            "device_id": device_id,
        })
        with database.get_connection() as conn:
            event_id = conn.execute("SELECT id FROM outbox_events LIMIT 1").fetchone()["id"]
        database.mark_outbox_retry(event_id, "dead", datetime.now(timezone.utc).isoformat(),
                                   dead_letter=True)

        job_id = jobs.enqueue("test.dead", {})
        with database.transaction() as conn:
            conn.execute("UPDATE jobs SET status = 'dead' WHERE id = ?", (job_id,))

        conversation = database.create_conversation(self.user_id, "Failures")
        message = database.append_message(conversation, self.user_id, "user", "run")
        for _ in range(3):
            run_id = database.create_run(conversation, self.user_id, message["id"], None, "c")
            database.update_run(run_id, "failed", error="model timeout")

    def test_conditions_produce_alerts_with_runbook_links(self):
        self._seed_conditions()
        report = collect_alerts(
            disk_percent=96.0,
            db_size_bytes=6 * 1024 ** 3,
        )

        ids = {item["id"] for item in report["alerts"]}
        self.assertTrue({
            "outbox_dead_letter", "jobs_dead", "devices_stale",
            "credentials_expiring", "agent_failures_24h", "ingest_anomalies",
            "disk_pressure", "database_size",
        } <= ids, ids)
        self.assertEqual(report["status"], "error")
        self.assertGreaterEqual(report["summary"]["error"], 3)

        for alert in report["alerts"]:
            self.assertTrue(alert["message"])
            self.assertIn(alert["level"], {"error", "warning", "info"})
            self.assertTrue(alert["runbook"].endswith("alerting.md"))
            self.assertIn(f"#{alert['id']}", alert["runbook_url"])
            self.assertIn("metric", alert)
            self.assertIn("value", alert)
            self.assertIn("threshold", alert)

        checks = {item["name"]: item for item in report["checks"]}
        self.assertEqual(checks["outbox_dead_letter"]["status"], "error")
        self.assertEqual(checks["disk_pressure"]["status"], "error")
        self.assertEqual(checks["database_size"]["status"], "error")
        self.assertEqual(checks["ingest_anomalies"]["status"], "warn")

    def test_clean_state_is_quiet(self):
        report = collect_alerts(disk_percent=10.0, db_size_bytes=1024)
        self.assertEqual(report["alerts"], [])
        self.assertEqual(report["status"], "ok")
        self.assertTrue(all(item["status"] == "ok" for item in report["checks"]))


if __name__ == "__main__":
    unittest.main()
