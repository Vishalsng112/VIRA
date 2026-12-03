"""Kernel control-plane API tests."""
import unittest
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vira.api.routes.kernel import build_kernel_router
from vira.platform.kernel.controller import KernelController
from vira.platform.kernel.supervisor import ComponentSupervisor
from vira.tests.platform.test_kernel_supervisor import Dummy


class KernelControlApiTests(unittest.TestCase):
    def setUp(self):
        self.supervisor = ComponentSupervisor()
        self.supervisor.register(Dummy("a"))
        self.controller = KernelController(self.supervisor)

        async def health():
            return {"running": True, "kernel_state": "RUNNING"}

        self.kernel = SimpleNamespace(
            supervisor=self.supervisor,
            controller=self.controller,
            event_bus=None,
            health_check=health,
            is_running=lambda: True,
        )
        app = FastAPI()
        app.include_router(build_kernel_router(self.kernel, lambda: None))
        self.client = TestClient(app)

    def test_health_and_component_listing(self):
        response = self.client.get("/api/v1/kernel/health")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["running"])

        response = self.client.get("/api/v1/kernel/components")
        self.assertEqual(response.status_code, 200)
        components = response.json()["components"]
        self.assertEqual([item["id"] for item in components], ["a"])
        self.assertEqual(components[0]["kind"], "module")

        response = self.client.get("/api/v1/kernel/components/a")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["manifest"]["id"], "a")

    def test_capabilities_operations_and_events(self):
        response = self.client.get("/api/v1/kernel/capabilities")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["capabilities"], {})

        response = self.client.get("/api/v1/kernel/operations")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["operations"], [])

        response = self.client.get("/api/v1/kernel/events")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["pending"], 0)

    def test_missing_component_and_operation(self):
        self.assertEqual(
            self.client.get("/api/v1/kernel/components/missing").status_code,
            404)
        self.assertEqual(
            self.client.get("/api/v1/kernel/operations/missing").status_code,
            404)


if __name__ == "__main__":
    unittest.main()
