"""Phase 1: component contract and supervisor behavior."""
import unittest

from vira.core.component import Health
from vira.platform.kernel.graph import DependencyCycle, MissingDependency
from vira.platform.kernel.lifecycle import InvalidTransition, State, transition
from vira.core.component_manifest import Manifest, ManifestError, Requirement
from vira.platform.kernel.supervisor import (
    ComponentSupervisor,
    PartialStartError,
    StopError,
    SupervisorError,
)


class Dummy:
    def __init__(self, component_id, requires=(), fail=False,
                 fail_drain=False):
        self.manifest = Manifest(
            id=component_id,
            kind="module",
            requires=tuple(Requirement(item) for item in requires),
        )
        self.fail = fail
        self.fail_drain = fail_drain
        self.events = []

    async def validate(self):
        self.events.append("validate")

    async def start(self, ctx):
        self.ctx = ctx
        if self.fail:
            raise RuntimeError("boom")
        self.events.append("start")

    async def drain(self, deadline_seconds):
        self.events.append(("drain", deadline_seconds))
        if self.fail_drain:
            raise RuntimeError("drain failed")

    async def stop(self):
        self.events.append("stop")

    def health(self):
        return Health.healthy()


class ManifestTests(unittest.TestCase):
    def test_valid_manifest(self):
        Manifest(id="core.events", kind="module").validate()

    def test_invalid_kind_and_id(self):
        with self.assertRaises(ManifestError):
            Manifest(id="Bad ID", kind="module").validate()
        with self.assertRaises(ManifestError):
            Manifest(id="ok", kind="nonsense").validate()

    def test_invalid_version_and_api(self):
        with self.assertRaises(ManifestError):
            Manifest(id="ok", kind="module", version="x").validate()
        with self.assertRaises(ManifestError):
            Manifest(id="ok", kind="module", api_version=0).validate()


class LifecycleTests(unittest.TestCase):
    def test_transitions(self):
        self.assertEqual(
            transition("a", State.discovered, State.validated), State.validated)
        with self.assertRaises(InvalidTransition):
            transition("a", State.discovered, State.running)


class SupervisorTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_order_and_reverse_stop(self):
        supervisor = ComponentSupervisor()
        a = Dummy("a")
        b = Dummy("b", requires=("a",))
        c = Dummy("c", requires=("b",))
        for item in (c, a, b):
            supervisor.register(item)
        order = await supervisor.start_all()
        self.assertEqual(order, ["a", "b", "c"])
        self.assertEqual(a.events, ["validate", "start"])
        self.assertEqual(supervisor.running(), ["a", "b", "c"])
        await supervisor.stop_all(deadline_seconds=2)
        self.assertEqual(c.events[-2], ("drain", 2.0))
        self.assertEqual(c.events[-1], "stop")
        self.assertEqual([a.events[-1], b.events[-1], c.events[-1]],
                         ["stop", "stop", "stop"])
        self.assertEqual(supervisor.running(), [])

    async def test_missing_dependency_prevents_start(self):
        supervisor = ComponentSupervisor()
        supervisor.register(Dummy("b", requires=("a",)))
        with self.assertRaises(MissingDependency):
            await supervisor.start_all()
        self.assertEqual(supervisor.state("b"), State.discovered)

    async def test_cycle_is_reported_without_starting(self):
        supervisor = ComponentSupervisor()
        a = Dummy("a", requires=("b",))
        b = Dummy("b", requires=("a",))
        supervisor.register(a)
        supervisor.register(b)
        with self.assertRaises(DependencyCycle):
            await supervisor.start_all()
        self.assertEqual(a.events, [])
        self.assertEqual(b.events, [])

    async def test_optional_missing_dependency_is_allowed(self):
        supervisor = ComponentSupervisor()
        item = Dummy("b")
        item.manifest = Manifest(
            id="b", kind="module",
            requires=(Requirement("missing", optional=True),))
        supervisor.register(item)
        await supervisor.start_all()
        self.assertEqual(supervisor.state("b"), State.running)

    async def test_partial_start_rolls_back_started_components(self):
        supervisor = ComponentSupervisor()
        a = Dummy("a")
        b = Dummy("b", requires=("a",), fail=True)
        c = Dummy("c", requires=("b",))
        for item in (a, b, c):
            supervisor.register(item)
        with self.assertRaises(PartialStartError) as caught:
            await supervisor.start_all()
        self.assertEqual(caught.exception.component_id, "b")
        self.assertIn("stop", a.events)
        self.assertIn("stop", b.events)
        self.assertEqual(supervisor.state("a"), State.stopped)
        self.assertEqual(supervisor.state("b"), State.stopped)
        self.assertEqual(supervisor.state("c"), State.discovered)
        self.assertEqual(a.ctx.component_id, "a")

    async def test_duplicate_registration_is_rejected(self):
        supervisor = ComponentSupervisor()
        supervisor.register(Dummy("a"))
        with self.assertRaises(ValueError):
            supervisor.register(Dummy("a"))

    async def test_starting_twice_is_rejected(self):
        supervisor = ComponentSupervisor()
        supervisor.register(Dummy("a"))
        await supervisor.start_all()
        with self.assertRaises(SupervisorError):
            await supervisor.start_all()

    async def test_drain_failure_still_stops_and_marks_failed(self):
        supervisor = ComponentSupervisor()
        item = Dummy("a", fail_drain=True)
        supervisor.register(item)
        await supervisor.start_all()
        with self.assertRaises(StopError):
            await supervisor.stop_all()
        self.assertIn("stop", item.events)
        self.assertEqual(supervisor.state("a"), State.failed)

    async def test_health_reports_state(self):
        supervisor = ComponentSupervisor()
        supervisor.register(Dummy("a"))
        await supervisor.start_all()
        health = supervisor.health()["a"]
        self.assertEqual(health["state"], "running")
        self.assertEqual(health["health"], "healthy")


if __name__ == "__main__":
    unittest.main()
