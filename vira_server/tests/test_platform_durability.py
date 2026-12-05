"""Durability, conformance, logging, tracing and diagnostics tests."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pydantic import ValidationError

from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.core.contracts import ComponentContext, Health, Manifest
from vira_server.platform.conformance import ConformanceError, assert_manifest
from vira_server.platform.journal import JournalStore, LifecycleJournal
from vira_server.platform.lifecycle import ComponentSupervisor
from vira_server.platform.logging import JsonFormatter
from vira_server.platform.metrics import MetricsService
from vira_server.platform.reconcile import DesiredState, Reconciler
from vira_server.platform.runtime import PlatformRuntime
from vira_server.platform.scheduler import AsyncScheduler, SchedulerStore
from vira_server.platform.settings import ServerSettings, load_settings, settings_diagnostics
from vira_server.platform.state import DurableStateStore, StateCorruptionError
from vira_server.platform.tracing import correlation_scope


class DummyComponent:
    def __init__(self, component_id: str) -> None:
        self.manifest = Manifest(id=component_id, kind="service")
        self.started = False
        self.stopped = False

    async def start(self, context: ComponentContext) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    def health(self) -> Health:
        return Health()


class DurableStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.registry = build_ownership_registry()
        self.state = DurableStateStore(self.database, self.registry)

    def tearDown(self):
        self.tmp.cleanup()

    def test_state_survives_new_instance(self):
        self.state.set("counter", 1)
        state = DurableStateStore(self.database, self.registry)
        self.assertEqual(state.get("counter"), 1)
        self.assertTrue(state.delete("counter"))
        self.assertIsNone(state.get("counter"))

    def test_checkpoint_restore(self):
        self.state.set("counter", 1)
        checkpoint = self.state.checkpoint()
        self.assertTrue(checkpoint)
        self.state.set("counter", 2)
        self.assertTrue(self.state.restore_latest())
        self.assertEqual(self.state.get("counter"), 1)

    def test_corrupted_state_raises(self):
        with self.state.scope.transaction() as connection:
            connection.execute(
                "INSERT INTO platform_state (key, value, updated_at) VALUES (?, ?, ?)",
                ("broken", "{not json", "now"),
            )
        with self.assertRaises(StateCorruptionError):
            self.state.get("broken")


class SchedulerDurabilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_restore_pending_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = ServerSettings(data_dir=Path(tmp))
            apply_migrations(settings)
            database = database_from_settings(settings)
            registry = build_ownership_registry()
            store = SchedulerStore(database, registry)
            run_at = (datetime.now(timezone.utc) + timedelta(milliseconds=20)).isoformat()
            store.add("job-1", run_at, {"value": 1})
            completed = asyncio.Event()
            received = []

            async def handler(job_id, payload):
                received.append((job_id, payload))
                completed.set()

            scheduler = AsyncScheduler(handler, store)
            await scheduler.restore()
            await asyncio.wait_for(completed.wait(), timeout=1)
            self.assertEqual(received, [("job-1", {"value": 1})])
            self.assertEqual(store.pending(), [])


class ConformanceTests(unittest.TestCase):
    def test_manifest_validation(self):
        assert_manifest(Manifest(id="service.test", kind="service"))
        with self.assertRaises(ConformanceError):
            assert_manifest(Manifest(id="Invalid ID", kind="service"))


class ReconciliationTests(unittest.IsolatedAsyncioTestCase):
    async def test_reconcile_starts_and_stops(self):
        supervisor = ComponentSupervisor()
        first = DummyComponent("first")
        second = DummyComponent("second")
        supervisor.register(first)
        supervisor.register(second)
        await supervisor.start("first")
        result = await Reconciler(supervisor).reconcile(DesiredState(component_ids=("second",)))
        self.assertTrue(first.stopped)
        self.assertTrue(second.started)
        self.assertIn("second", result.started)
        self.assertIn("first", result.stopped)


class JournalTests(unittest.IsolatedAsyncioTestCase):
    async def test_lifecycle_is_persisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = ServerSettings(data_dir=Path(tmp))
            apply_migrations(settings)
            database = database_from_settings(settings)
            registry = build_ownership_registry()
            journal = LifecycleJournal(JournalStore(database, registry))
            supervisor = ComponentSupervisor(journal=journal)
            component = DummyComponent("demo")
            supervisor.register(component)
            await supervisor.start_all()
            await supervisor.stop_all()
            self.assertGreaterEqual(len(journal.persisted()), 2)


class ObservabilityTests(unittest.TestCase):
    def test_metrics_counters(self):
        metrics = MetricsService()
        metrics.record_request("GET", "/", 200)
        metrics.record_tool("core.echo", True)
        metrics.record_run("succeeded")
        snapshot = metrics.snapshot()
        self.assertEqual(snapshot["counters"]["http.requests"], 1)
        self.assertEqual(snapshot["counters"]["agent.runs.succeeded"], 1)

    def test_json_log_includes_correlation(self):
        with correlation_scope("corr-1"):
            record = logging.LogRecord(
                "vira.test", logging.INFO, __file__, 1, "hello", (), None
            )
            payload = json.loads(JsonFormatter().format(record))
        self.assertEqual(payload["correlation_id"], "corr-1")
        self.assertEqual(payload["message"], "hello")

    def test_json_log_redacts_exception_text(self):
        try:
            raise ValueError('{"password": "hunter2"}')
        except ValueError:
            record = logging.LogRecord(
                "vira.test",
                logging.ERROR,
                __file__,
                1,
                "failed",
                (),
                sys.exc_info(),
            )
        payload = json.loads(JsonFormatter().format(record))
        self.assertNotIn("hunter2", payload["exception"])
        self.assertIn("[REDACTED]", payload["exception"])

    def test_settings_diagnostics_and_unknown_key(self):
        settings = ServerSettings(data_dir=Path("/tmp/vira"))
        diagnostics = settings_diagnostics(settings)
        self.assertEqual(diagnostics["environment"], "production")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text("server:\n  api_port: 9000\n  unknown_key: true\n")
            with self.assertRaises(ValidationError):
                load_settings(path)

    def test_runtime_health_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = ServerSettings(data_dir=Path(tmp))
            apply_migrations(settings)
            runtime = PlatformRuntime(settings)
            report = runtime.health()
            self.assertIn("events", report.details)
            self.assertIn("scheduler_pending", report.details)


if __name__ == "__main__":
    unittest.main()
