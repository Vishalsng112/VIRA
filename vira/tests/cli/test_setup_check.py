"""Guided setup self-test used by the dashboard."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from vira.cli import doctor
from vira.core import errors
from vira.identity.auth import auth, database
from vira.identity.ports import UserPrincipal
from vira.cli.setup_check import run_self_test


class _Supervisor:
    @staticmethod
    def states():
        return {"service.health": "running", "service.logger": "running"}


class _Orchestrator:
    async def get_status(self):
        return {
            "running": True,
            "agents": [{"id": "chatbot"}],
            "tools": {"total": 21},
        }


class _Kernel:
    supervisor = _Supervisor()
    agent_service = _Orchestrator()


class SetupSelfTestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "setup.sqlite3"
        database.init_db()
        auth.create_admin("owner", "ownerpass1")
        self.user_id = 1

    def tearDown(self):
        self.tmp.cleanup()

    def test_self_test_reports_real_tool_and_database_checks(self):
        ok = lambda name, summary: doctor.Check(name, "ok", summary)
        with mock.patch.object(doctor, "check_ollama", return_value=ok("ollama", "reachable")), \
             mock.patch.object(doctor, "check_model", return_value=ok("model", "ready")), \
             mock.patch.object(doctor, "check_database", return_value=ok("database", "writable")), \
             mock.patch.object(doctor, "check_master_key", return_value=ok("master_key", "found")):
            report = run_self_test(self.user_id, _Kernel())

        checks = {check["name"]: check for check in report["checks"]}
        self.assertTrue(report["ok"], report)
        self.assertEqual(checks["server"]["status"], "ok")
        self.assertEqual(checks["modules"]["status"], "ok")
        self.assertEqual(checks["orchestration"]["status"], "ok")
        self.assertEqual(checks["tool_runtime"]["status"], "ok")
        self.assertEqual(checks["database_boundary"]["status"], "ok")
        self.assertIn("checks", report)
        self.assertIn("next_step", report)
        for check in report["checks"]:
            self.assertIn(check["status"], {"ok", "warn", "fail", "skip"})
            self.assertTrue(check["summary"])

    def test_endpoint_requires_admin_and_returns_the_report(self):
        from vira.api.routes.setup import build_setup_router

        admin = UserPrincipal(
            user_id=1, username="owner", roles=("admin",),
            session_id="s", public_id="p",
        )
        member = UserPrincipal(
            user_id=2, username="member", roles=("user",),
            session_id="s2", public_id="p2",
        )
        current = {"user": admin}
        app = FastAPI()
        app.add_exception_handler(
            errors.Forbidden,
            lambda request, exc: JSONResponse(status_code=403, content={"detail": str(exc)}),
        )
        app.include_router(build_setup_router(_Kernel(), lambda: current["user"]))
        client = TestClient(app)

        with mock.patch(
            "vira.api.routes.setup.run_self_test",
            return_value={"ok": True, "status": "ok", "checks": []},
        ):
            response = client.get("/api/v1/setup/self-test")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["ok"])

        current["user"] = member
        response = client.get("/api/v1/setup/self-test")
        self.assertEqual(response.status_code, 403)

    def test_stopped_modules_are_reported_as_failures(self):
        class BrokenModules:
            @staticmethod
            def states():
                return {"service.health": "running",
                        "service.logger": "stopped"}

        class BrokenKernel:
            supervisor = BrokenModules()
            agent_service = _Orchestrator()

        report = run_self_test(self.user_id, BrokenKernel())
        checks = {check["name"]: check for check in report["checks"]}
        self.assertEqual(checks["modules"]["status"], "fail")
        self.assertFalse(report["ok"])
        self.assertIn("service.logger", checks["modules"]["detail"])


if __name__ == "__main__":
    unittest.main()
