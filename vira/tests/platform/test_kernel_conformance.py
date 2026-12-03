"""Kernel control-plane conformance: graph rules, epochs and quotas."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vira.api.routes.kernel import build_kernel_router
from vira.core.component import Health
from vira.platform.kernel.conformance import (
    ConformanceError,
    validate_manifests,
    version_satisfies,
)
from vira.core.component_manifest import Capability, Manifest, QuotaSpec, Requirement, RouteContract
from vira.platform.kernel.supervisor import ComponentSupervisor


class _Component:
    def __init__(self, manifest, fail=False):
        self.manifest = manifest
        self.fail = fail
        self.contexts = []
        self.started = 0

    async def validate(self):
        return None

    async def start(self, ctx):
        if self.fail:
            raise RuntimeError("boom")
        self.contexts.append(ctx)
        self.started += 1

    async def drain(self, deadline_seconds):
        return None

    async def stop(self):
        return None

    def health(self):
        return Health.healthy()


class VersionExpressionTests(unittest.TestCase):
    def test_supported_ranges(self):
        self.assertTrue(version_satisfies(1, "*"))
        self.assertTrue(version_satisfies(1, ">=1,<2"))
        self.assertTrue(version_satisfies(2, ">=2"))
        self.assertFalse(version_satisfies(2, ">=1,<2"))
        self.assertFalse(version_satisfies(1, ">1"))
        self.assertFalse(version_satisfies(1, "not-a-version"))


class ConformanceTests(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_capability_blocks_start(self):
        supervisor = ComponentSupervisor()
        one = _Component(Manifest(
            id="service.one", kind="service",
            provides=(Capability("shared.port"),)))
        two = _Component(Manifest(
            id="service.two", kind="service",
            provides=(Capability("shared.port"),)))
        supervisor.register(one)
        supervisor.register(two)
        with self.assertRaises(ConformanceError) as caught:
            await supervisor.start_all()
        self.assertEqual(caught.exception.findings[0].code,
                         "duplicate_capability")
        self.assertEqual(one.started, 0)
        self.assertEqual(two.started, 0)

    async def test_route_prefix_collision_blocks_start(self):
        supervisor = ComponentSupervisor()
        one = _Component(Manifest(
            id="route.one", kind="route_provider",
            provides=(Capability("route.one", kind="route"),),
            routes=(RouteContract("/api/v1/same"),)))
        two = _Component(Manifest(
            id="route.two", kind="route_provider",
            provides=(Capability("route.two", kind="route"),),
            routes=(RouteContract("/api/v1/same"),)))
        supervisor.register(one)
        supervisor.register(two)
        with self.assertRaises(ConformanceError) as caught:
            await supervisor.start_all()
        self.assertEqual(caught.exception.findings[0].code, "route_collision")

    async def test_version_mismatch_blocks_start(self):
        supervisor = ComponentSupervisor()
        provider = _Component(Manifest(
            id="service.provider", kind="service",
            provides=(Capability("data.read", version=2),)))
        consumer = _Component(Manifest(
            id="service.consumer", kind="service",
            requires=(Requirement("data.read", ">=1,<2"),)))
        supervisor.register(provider)
        supervisor.register(consumer)
        with self.assertRaises(ConformanceError) as caught:
            await supervisor.start_all()
        self.assertEqual(caught.exception.findings[0].code, "version_mismatch")

    async def test_valid_graph_starts_and_records_epochs(self):
        supervisor = ComponentSupervisor()
        component = _Component(Manifest(
            id="service.one", kind="service",
            quotas=QuotaSpec(max_tasks=2)))
        supervisor.register(component)
        await supervisor.start_all()
        self.assertEqual(component.contexts[-1].epoch, 1)
        self.assertEqual(supervisor.epoch("service.one"), 1)
        self.assertEqual(supervisor.scope("service.one").max_tasks, 2)
        self.assertEqual(supervisor.health()["service.one"]["epoch"], 1)

        await supervisor.stop_component("service.one")
        await supervisor.start_component("service.one")
        self.assertEqual(component.contexts[-1].epoch, 2)
        self.assertEqual(supervisor.health()["service.one"]["epoch"], 2)

    async def test_conformance_endpoint_reports_findings(self):
        supervisor = ComponentSupervisor()
        supervisor.register(_Component(Manifest(
            id="service.one", kind="service",
            provides=(Capability("shared.port"),))))
        supervisor.register(_Component(Manifest(
            id="service.two", kind="service",
            provides=(Capability("shared.port"),))))
        kernel = SimpleNamespace(supervisor=supervisor)
        admin = SimpleNamespace(user_id=1, roles=("admin",))
        app = FastAPI()
        app.include_router(build_kernel_router(kernel, lambda: admin))
        client = TestClient(app)
        response = client.get("/api/v1/kernel/conformance")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["findings"][0]["code"], "duplicate_capability")
        self.assertEqual(validate_manifests(supervisor.registry.manifests())[0].code,
                         "duplicate_capability")


if __name__ == "__main__":
    unittest.main()
