"""Insight aggregation tests (offline, no database)."""
import asyncio
import unittest

from vira.devices.insights.aggregate import aggregate_events


def _event(event_type, payload, day="2026-01-02"):
    return {"event_type": event_type, "occurred_at": f"{day}T10:00:00+00:00",
            "payload": payload}


class InsightAggregationTests(unittest.TestCase):
    def test_aggregates_apps_sessions_focus_and_health(self):
        events = [
            _event("device.app.usage", {
                "total_foreground_ms": 600000,
                "categories": {"social": 400000, "productivity": 200000},
                "apps": [
                    {"package": "com.instagram.android", "label": "Instagram",
                     "category": "social", "foreground_ms": 400000},
                    {"package": "code", "label": "VS Code",
                     "category": "productivity", "foreground_ms": 200000},
                ],
            }),
            _event("device.session.state", {
                "interactive_ms": 900000, "unlocks": 12, "interactions": 30,
            }),
            _event("device.focus.state", {
                "focus_ms": 200000, "distraction_ms": 400000,
                "focus_score": 33, "state": "distracted",
            }),
            _event("device.focus.session", {
                "duration_seconds": 1500, "completed": True, "label": "Study",
            }),
            _event("device.battery.state", {"level_percent": 72, "charging": True}),
            _event("device.health.state", {
                "storage_percent": 93, "thermal_c": 47.0,
                "warnings": ["Low storage: 93% used"],
            }),
        ]
        result = aggregate_events(events, 7)
        self.assertEqual(result["totals"]["app_ms"], 600000)
        self.assertEqual(result["totals"]["screen_ms"], 900000)
        self.assertEqual(result["totals"]["unlocks"], 12)
        self.assertEqual(result["totals"]["focus_sessions"], 1)
        self.assertEqual(result["totals"]["completed_focus_sessions"], 1)
        self.assertEqual(result["top_apps"][0]["label"], "Instagram")
        self.assertEqual(result["categories"][0]["category"], "social")
        self.assertEqual(result["battery"]["level_percent"], 72)
        self.assertIn("Low storage", result["health"]["warnings"][0])
        self.assertIn("Top app: Instagram", result["summary"])
        self.assertEqual(result["daily"][0]["screen_ms"], 900000)

    def test_empty_window_is_safe(self):
        result = aggregate_events([], 7)
        self.assertEqual(result["top_apps"], [])
        self.assertEqual(result["totals"]["app_ms"], 0)
        self.assertIn("no app data", result["summary"])

    def test_include_apps_false_redacts_summary(self):
        events = [_event("device.app.usage", {
            "total_foreground_ms": 600000,
            "categories": {"social": 400000, "productivity": 200000},
            "apps": [{"package": "com.instagram.android", "label": "Instagram",
                      "category": "social", "foreground_ms": 400000}],
        })]
        result = aggregate_events(events, 7, include_apps=False)
        self.assertIn("hidden for privacy", result["summary"])
        self.assertNotIn("Instagram", result["summary"])


if __name__ == "__main__":
    unittest.main()


class InsightsToolTests(unittest.TestCase):
    def setUp(self):
        import tempfile, uuid
        from datetime import datetime, timezone
        from pathlib import Path
        from vira.identity.auth import auth, database
        from vira.devices.core import DeviceService, EventIngestionService
        from vira.devices.core.policy import EventPolicy

        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "insights.sqlite3"
        database.init_db()
        auth.create_admin("root", "rootpass1")
        user = database.get_user_by_id(1)
        self.principal = auth.UserPrincipal(
            user_id=1, username=user["username"], roles=(user["role"],),
            session_id="s", public_id=user["public_id"])
        self.devs = DeviceService(EventPolicy())
        self.ing = EventIngestionService(EventPolicy())
        reg = self.devs.register_device(self.principal, "Laptop", "linux", "laptop")
        self.device_id = reg["device_id"]
        self.device_principal = self.devs.authenticate_credential(
            reg["credential"]["token"])
        self.devs.heartbeat(self.device_principal, self.device_id)
        event = {
            "event_id": str(uuid.uuid4()),
            "type": "device.app.usage",
            "schema_version": 1,
            "occurred_at": datetime.now(timezone.utc).isoformat(),
            "source_component": "active_window",
            "payload": {
                "total_foreground_ms": 3600000,
                "categories": {"productivity": 2400000, "social": 1200000},
                "apps": [
                    {"package": "code", "label": "VS Code",
                     "category": "productivity", "foreground_ms": 2400000},
                    {"package": "instagram", "label": "Instagram",
                     "category": "social", "foreground_ms": 1200000},
                ],
            },
        }
        self.ing.ingest_sync(self.device_principal, self.device_id, [event])

    def tearDown(self):
        self.tmp.cleanup()

    def _ingest(self, event_type, payload):
        import uuid
        from datetime import datetime, timezone
        event = {
            "event_id": str(uuid.uuid4()),
            "type": event_type,
            "schema_version": 1,
            "occurred_at": datetime.now(timezone.utc).isoformat(),
            "source_component": "test",
            "payload": payload,
        }
        self.ing.ingest_sync(self.device_principal, self.device_id, [event])

    def test_v2_weekly_report_explains_every_recommendation(self):
        from vira.devices.insights.v2 import build_summary

        self._ingest("device.session.state", {
            "interactive_ms": 7200000, "unlocks": 60, "interactions": 120})
        self._ingest("device.focus.state", {
            "focus_ms": 600000, "distraction_ms": 2400000,
            "focus_score": 20, "state": "distracted"})
        self._ingest("device.health.state", {
            "storage_percent": 93, "warnings": ["Low storage: 93% used"]})
        self._ingest("device.battery.state", {
            "level_percent": 10, "charging": False})

        report = build_summary(self.device_id, 7)
        self.assertEqual(report["version"], 2)
        self.assertEqual(report["period"], "week")
        self.assertEqual(report["range"]["days"], 7)
        self.assertEqual(len(report["daily"]), 7)
        self.assertEqual(len(report["trends"]["daily"]), 7)
        self.assertIn("screen_ms", report["comparisons"])
        self.assertIn("focus_score", report["comparisons"])
        self.assertTrue(report["recommendations"])

        ids = {item["id"] for item in report["recommendations"]}
        self.assertTrue({"focus_score_low", "category_dominates", "device_health",
                         "battery_low"} <= ids)

        for recommendation in report["recommendations"]:
            evidence = recommendation["evidence"]
            self.assertEqual(evidence["device_id"], self.device_id)
            self.assertEqual(evidence["date_from"], report["range"]["from"])
            self.assertEqual(evidence["date_to"], report["range"]["to"])
            self.assertTrue(evidence["aggregate"])
            self.assertTrue(evidence["rows"])
            self.assertEqual(evidence["source"], "insight_daily")
            for row in evidence["rows"]:
                self.assertEqual(row["source"], "insight_daily")
                self.assertGreaterEqual(row["date"], report["range"]["from"])
                self.assertLessEqual(row["date"], report["range"]["to"])

    def test_v2_privacy_mode_hides_app_names(self):
        from vira.devices.insights.v2 import build_summary
        report = build_summary(self.device_id, 7, include_apps=False)
        rendered = str(report)
        self.assertNotIn("Instagram", rendered)
        self.assertNotIn("VS Code", rendered)
        self.assertTrue(report["recommendations"])

    def test_feedback_mutes_a_recommendation(self):
        from vira.devices.insights import store
        from vira.devices.insights.v2 import build_summary

        self._ingest("device.focus.state", {
            "focus_ms": 600000, "distraction_ms": 2400000,
            "focus_score": 20, "state": "distracted"})
        before = build_summary(self.device_id, 7, user_id=1)
        self.assertIn("focus_score_low", {item["id"] for item in before["recommendations"]})

        feedback = store.record_feedback(
            1, "focus_score_low", False, device_id=self.device_id,
            note="I do not want this suggestion")
        self.assertTrue(feedback["muted"])

        after = build_summary(self.device_id, 7, user_id=1)
        self.assertNotIn("focus_score_low", {item["id"] for item in after["recommendations"]})
        self.assertEqual(len(store.list_feedback(1, self.device_id)), 1)

    def test_focus_goal_and_approval_gated_action(self):
        from vira.identity.auth import database
        from vira.devices.insights import actions, store
        from vira.devices.insights.v2 import build_summary
        from vira.security import approvals
        from vira.devices.core import commands

        goal = store.upsert_goal(
            1, device_id=self.device_id, kind="focus", target_minutes=120,
            focus_windows=[{"weekday": "mon", "start": "09:00", "end": "11:00"}],
        )
        self.assertEqual(goal["target_minutes"], 120)
        report = build_summary(self.device_id, 7, user_id=1)
        self.assertEqual(report["goals"][0]["id"], goal["id"])
        self.assertEqual(report["goal_progress"][0]["target_minutes"], 120)

        pending = actions.request_focus_session(
            1, self.device_id, minutes=25, label="Study", goal_id=goal["id"])
        self.assertEqual(pending["status"], "approval_required")
        self.assertIn("approval", pending)
        audit = database.list_audit_by_type("insight", limit=20)
        self.assertIn("insight.action.requested", {row["action"] for row in audit})

        approvals.decide(pending["approval"]["id"], True, 1, "approved for test")
        queued = actions.request_focus_session(
            1, self.device_id, minutes=25, label="Study", goal_id=goal["id"])
        self.assertEqual(queued["status"], "queued")
        self.assertTrue(queued["command"]["id"])
        self.assertEqual(queued["action"]["status"], "queued")
        self.assertEqual(
            commands.list_for_device(self.device_id)[0]["kind"], "focus.start")
        audit = database.list_audit_by_type("insight", limit=20)
        self.assertIn("insight.action.queued", {row["action"] for row in audit})

    def test_refresh_daily_prunes_stale_window_rows(self):
        import json
        from datetime import datetime, timedelta, timezone
        from vira.identity.auth import database
        from vira.devices.insights.rollup import refresh_daily

        day = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
        now = datetime.now(timezone.utc).isoformat()
        with database.transaction() as conn:
            conn.execute(
                "INSERT INTO insight_daily "
                "(device_id, day, app_ms, updated_at) VALUES (?, ?, 1, ?)",
                (self.device_id, day, now),
            )
        refresh_daily(3)
        with database.get_connection() as conn:
            stale = conn.execute(
                "SELECT COUNT(*) FROM insight_daily WHERE device_id = ? AND day = ?",
                (self.device_id, day),
            ).fetchone()[0]
        self.assertEqual(stale, 0)

    def test_event_loader_covers_the_previous_long_window(self):
        import hashlib
        import json
        from datetime import datetime, timedelta, timezone
        from vira.security import secrets
        from vira.identity.auth import database
        from vira.devices.insights.service import load_events

        occurred = (datetime.now(timezone.utc) - timedelta(days=100)).isoformat()
        payload = secrets.encrypt_text(json.dumps({
            "total_foreground_ms": 1000,
            "apps": [],
        }))
        with database.transaction() as conn:
            conn.execute(
                "INSERT INTO device_events "
                "(event_id, device_id, source_component, event_type, event_class, "
                "schema_version, occurred_at, received_at, correlation_id, payload, "
                "payload_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("old-event", self.device_id, "test", "device.app.usage",
                 "device", 1, occurred, occurred, "corr-old", payload,
                 hashlib.sha256(payload.encode("utf-8")).hexdigest()),
            )
        _, events = load_events(self.device_id, 180)
        self.assertTrue(any(event["event_type"] == "device.app.usage"
                            for event in events))

    def test_tool_summarises_selected_device(self):
        from vira.tools import ToolContext
        from vira.tools.packs.vira_core.tools import ViraInsightsTool
        result = asyncio.run(ViraInsightsTool().invoke(
            {"device_id": self.device_id, "days": 7},
            ToolContext(user_id=1)))
        self.assertTrue(result.ok)
        text = result.data.text
        self.assertIn("VS Code", text)
        self.assertIn("Focus score", text)
        self.assertIn("Laptop", text)

    def test_tool_rejects_unknown_device(self):
        from vira.tools import ToolContext
        from vira.tools.packs.vira_core.tools import ViraInsightsTool
        result = asyncio.run(ViraInsightsTool().invoke(
            {"device_id": "not-a-device", "days": 7},
            ToolContext(user_id=1)))
        self.assertFalse(result.ok)


if __name__ == "__main__":
    unittest.main()
