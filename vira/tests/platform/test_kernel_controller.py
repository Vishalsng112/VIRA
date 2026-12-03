"""Phase 4: desired state, operation journal, controller and reconcile."""
import json
import tempfile
import unittest
from pathlib import Path

from vira.platform.kernel.controller import ApplyError, KernelController, PlanError
from vira.platform.kernel.lifecycle import State
from vira.platform.kernel.state import (
    DesiredComponent,
    DesiredState,
    DesiredStateStore,
    OperationJournal,
    StateError,
)
from vira.platform.kernel.supervisor import ComponentSupervisor
from vira.tests.platform.test_kernel_supervisor import Dummy


class DesiredStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "desired.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_round_trip_and_version_increment(self):
        store = DesiredStateStore(str(self.path))
        saved = store.set_component(DesiredComponent("a", config={"x": 1}))
        self.assertEqual(saved.version, 1)
        self.assertEqual(saved.components["a"].config, {"x": 1})

        reloaded = DesiredStateStore(str(self.path)).get()
        self.assertEqual(reloaded.version, 1)
        self.assertEqual(reloaded.components["a"].id, "a")

        second = store.set_component(DesiredComponent("b"))
        self.assertEqual(second.version, 2)
        self.assertEqual(set(second.components), {"a", "b"})

    def test_remove_and_corrupt_file(self):
        store = DesiredStateStore(str(self.path))
        store.set_component(DesiredComponent("a"))
        store.remove_component("a")
        self.assertEqual(store.get().components, {})
        self.path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(StateError):
            DesiredStateStore(str(self.path))


class OperationJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "journal.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_create_update_and_idempotency(self):
        journal = OperationJournal(str(self.path))
        first = journal.create("apply", [], {"version": 0}, {"version": 1},
                               idempotency_key="once")
        second = journal.create("apply", [], {}, {}, idempotency_key="once")
        self.assertEqual(first.id, second.id)
        self.assertEqual(journal.by_key("once").id, first.id)

        first.status = "succeeded"
        journal.update(first)
        reloaded = OperationJournal(str(self.path))
        self.assertEqual(reloaded.get(first.id).status, "succeeded")
        self.assertEqual(len(reloaded.list()), 1)

    def test_journal_is_json(self):
        journal = OperationJournal(str(self.path))
        operation = journal.create("apply", [{"action": "start"}], {}, {})
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(payload["operations"][0]["id"], operation.id)


class ControllerTests(unittest.IsolatedAsyncioTestCase):
    def supervisor_with(self, *components):
        supervisor = ComponentSupervisor()
        for component in components:
            supervisor.register(component)
        return supervisor

    def test_plan_start_and_stop_order(self):
        a = Dummy("a")
        b = Dummy("b", requires=("a",))
        controller = KernelController(self.supervisor_with(a, b))

        plan = controller.plan(DesiredState.from_dict({
            "components": {"a": {"enabled": True}, "b": {"enabled": True}},
        }))
        self.assertEqual([action.action for action in plan.actions],
                         ["start", "start"])
        self.assertEqual([action.component_id for action in plan.actions],
                         ["a", "b"])

        plan = controller.plan(DesiredState.from_dict({
            "components": {"a": {"enabled": False}, "b": {"enabled": False}},
        }))
        self.assertTrue(plan.empty)

    def test_plan_rejects_unknown_and_version_drift(self):
        controller = KernelController(self.supervisor_with(Dummy("a")))
        with self.assertRaises(PlanError):
            controller.plan(DesiredState.from_dict({
                "components": {"missing": {"enabled": True}},
            }))
        with self.assertRaises(PlanError):
            controller.plan(DesiredState.from_dict({
                "components": {"a": {"enabled": True, "version": "9.9.9"}},
            }))

    async def test_apply_starts_components_and_journals(self):
        a = Dummy("a")
        b = Dummy("b", requires=("a",))
        supervisor = self.supervisor_with(a, b)
        controller = KernelController(supervisor)
        desired = DesiredState.from_dict({
            "components": {"a": {"enabled": True}, "b": {"enabled": True}},
        })

        operation = await controller.apply(desired)
        self.assertEqual(operation.status, "succeeded")
        self.assertEqual(supervisor.states(), {"a": "running", "b": "running"})
        self.assertEqual(controller.store.get().version, 1)
        self.assertEqual(controller.journal.get(operation.id).status,
                         "succeeded")

    async def test_stop_plan_reverses_dependency_order(self):
        a = Dummy("a")
        b = Dummy("b", requires=("a",))
        supervisor = self.supervisor_with(a, b)
        await supervisor.start_all()
        controller = KernelController(supervisor)

        operation = await controller.apply(DesiredState())
        self.assertEqual(operation.status, "succeeded")
        self.assertEqual([item["component_id"] for item in operation.actions],
                         ["b", "a"])
        self.assertEqual(supervisor.states(), {"a": "stopped", "b": "stopped"})

    async def test_failed_start_rolls_back_applied_actions(self):
        a = Dummy("a")
        b = Dummy("b", requires=("a",), fail=True)
        supervisor = self.supervisor_with(a, b)
        controller = KernelController(supervisor)

        with self.assertRaises(ApplyError) as caught:
            await controller.apply(DesiredState.from_dict({
                "components": {"a": {"enabled": True}, "b": {"enabled": True}},
            }))
        self.assertEqual(caught.exception.operation.status, "failed")
        self.assertEqual(supervisor.state("a"), State.stopped)
        self.assertEqual(supervisor.state("b"), State.failed)

    async def test_idempotency_key_returns_same_operation(self):
        controller = KernelController(self.supervisor_with(Dummy("a")))
        desired = DesiredState.from_dict({
            "components": {"a": {"enabled": True}},
        })
        first = await controller.apply(desired, idempotency_key="once")
        second = await controller.apply(desired, idempotency_key="once")
        self.assertEqual(first.id, second.id)

    async def test_rollback_operation_restores_before_state(self):
        supervisor = self.supervisor_with(Dummy("a"))
        controller = KernelController(supervisor)
        operation = await controller.apply(DesiredState.from_dict({
            "components": {"a": {"enabled": True}},
        }))
        self.assertEqual(supervisor.state("a"), State.running)

        original = await controller.rollback(operation.id)
        self.assertEqual(original.status, "succeeded")
        self.assertEqual(controller.store.get().components, {})
        self.assertEqual(controller.journal.get(operation.id).status,
                         "rolled_back")

    async def test_reconcile_starts_desired_after_restart(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        store = DesiredStateStore(str(root / "desired.json"))
        store.set_component(DesiredComponent("a"))

        supervisor = self.supervisor_with(Dummy("a"))
        controller = KernelController(
            supervisor, store=DesiredStateStore(str(root / "desired.json")),
            journal=OperationJournal(str(root / "journal.json")))
        operation = await controller.reconcile()
        self.assertIsNotNone(operation)
        self.assertEqual(operation.kind, "reconcile")
        self.assertEqual(supervisor.state("a"), State.running)
        self.assertIsNone(await controller.reconcile())

    async def test_reconcile_restores_a_stopped_component(self):
        a = Dummy("a")
        supervisor = self.supervisor_with(a)
        store = DesiredStateStore()
        store.set_component(DesiredComponent("a"))
        controller = KernelController(supervisor, store=store)
        await controller.apply(store.get())
        await supervisor.stop_component("a")
        self.assertEqual(supervisor.state("a"), State.stopped)

        plan = controller.plan()
        self.assertEqual([action.action for action in plan.actions], ["start"])
        operation = await controller.reconcile()
        self.assertIsNotNone(operation)
        self.assertEqual(supervisor.state("a"), State.running)

    async def test_health_reports_drift_and_failures(self):
        a = Dummy("a")
        supervisor = self.supervisor_with(a)
        store = DesiredStateStore()
        store.set_component(DesiredComponent("a"))
        controller = KernelController(supervisor, store=store)

        health = controller.health()
        self.assertEqual(health["status"], "degraded")
        self.assertEqual(health["drift"], ["a"])

        await supervisor.start_all()
        self.assertEqual(controller.health()["status"], "healthy")


if __name__ == "__main__":
    unittest.main()
