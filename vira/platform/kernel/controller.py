"""Desired-state reconciliation, plan/apply/rollback."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from vira.platform.kernel.graph import resolve_order, reverse_order
from vira.platform.kernel.lifecycle import State
from vira.platform.kernel.state import (
    DesiredComponent,
    DesiredState,
    DesiredStateStore,
    Operation,
    OperationJournal,
)
from vira.platform.kernel.supervisor import ComponentSupervisor


class PlanError(ValueError):
    pass


class ApplyError(RuntimeError):
    def __init__(self, operation: Operation) -> None:
        super().__init__(operation.error or "apply failed")
        self.operation = operation


@dataclass(frozen=True)
class PlanAction:
    action: str          # start | stop | restart
    component_id: str
    reason: str = ""

    def as_dict(self) -> Dict[str, str]:
        return {"action": self.action, "component_id": self.component_id,
                "reason": self.reason}


@dataclass
class Plan:
    actions: List[PlanAction] = field(default_factory=list)
    desired_version: int = 0

    @property
    def empty(self) -> bool:
        return not self.actions

    def as_dict(self) -> Dict[str, Any]:
        return {
            "desired_version": self.desired_version,
            "actions": [action.as_dict() for action in self.actions],
        }


class KernelController:
    def __init__(self, supervisor: ComponentSupervisor,
                 store: Optional[DesiredStateStore] = None,
                 journal: Optional[OperationJournal] = None) -> None:
        self.supervisor = supervisor
        self.store = store or DesiredStateStore()
        self.journal = journal or OperationJournal()

    # ------------------------------------------------------------- live add
    def register(self, component, *, desired: bool = True) -> str:
        """Register a component at runtime; optionally record it as desired."""
        component_id = self.supervisor.register(component)
        if desired:
            self.store.set_component(DesiredComponent(component_id))
        return component_id

    async def unregister(self, component_id: str, *,
                         idempotency_key: Optional[str] = None,
                         deadline_seconds: float = 5.0) -> Optional[Operation]:
        """Stop and remove a component at runtime, journaling the operation."""
        if idempotency_key:
            existing = self.journal.by_key(idempotency_key)
            if existing is not None:
                return existing
        if self.supervisor.registry.manifest(component_id) is None:
            return None
        before = self.store.get()
        after = DesiredState.from_dict(before.as_dict())
        after.components.pop(component_id, None)
        operation = self.journal.create(
            "unregister",
            [{"action": "unload", "component_id": component_id,
              "reason": "runtime removal"}],
            before.as_dict(), after.as_dict(), idempotency_key,
        )
        operation.status = "running"
        self.journal.update(operation)
        try:
            removed = await self.supervisor.unregister_component(
                component_id, deadline_seconds=deadline_seconds)
        except Exception as exc:
            operation.status = "failed"
            operation.error = f"{type(exc).__name__}: {exc}"
            self.journal.update(operation)
            raise ApplyError(operation) from exc
        if removed:
            after = self.store.save(after)
            operation.after = after.as_dict()
        operation.status = "succeeded"
        operation.result = {"removed": bool(removed)}
        self.journal.update(operation)
        return operation

    # ---------------------------------------------------------------- plan
    def plan(self, desired: Optional[DesiredState] = None) -> Plan:
        desired = desired or self.store.get()
        manifests = self.supervisor.registry.manifests()
        states = {name: self.supervisor.state(name) for name in manifests}
        order = resolve_order(manifests)
        actions: List[PlanAction] = []

        for component_id in reverse_order(order):
            item = desired.components.get(component_id)
            state = states.get(component_id, State.discovered)
            if (item is None or not item.enabled) and state in {
                    State.running, State.starting, State.draining}:
                actions.append(PlanAction("stop", component_id,
                                          "not desired or disabled"))

        for component_id in order:
            item = desired.components.get(component_id)
            if item is None or not item.enabled:
                continue
            manifest = manifests[component_id]
            state = states.get(component_id, State.discovered)
            if item.version not in ("*", "", manifest.version) and state == State.running:
                actions.append(PlanAction("restart", component_id,
                                          f"version {manifest.version} -> {item.version}"))
            elif state != State.running:
                actions.append(PlanAction("start", component_id,
                                          f"state {state.value}"))
            if item.version not in ("*", "", manifest.version) and state != State.running:
                # Exact version constraints are not installed yet; the registry
                # manifest is the available version. Report drift instead of
                # pretending the requested version is running.
                raise PlanError(
                    f"{component_id}: requested version {item.version}, "
                    f"available {manifest.version}")

        for component_id in desired.components:
            if desired.components[component_id].enabled and component_id not in manifests:
                raise PlanError(f"{component_id}: not registered")
        return Plan(actions=actions, desired_version=desired.version)

    # --------------------------------------------------------------- apply
    async def apply(self, desired: Optional[DesiredState] = None, *,
                    idempotency_key: Optional[str] = None,
                    kind: str = "apply",
                    persist: bool = True) -> Operation:
        if idempotency_key:
            existing = self.journal.by_key(idempotency_key)
            if existing is not None:
                return existing
        desired = desired or self.store.get()
        before = self.store.get().as_dict()
        plan = self.plan(desired)
        operation = self.journal.create(
            kind, [action.as_dict() for action in plan.actions],
            before, desired.as_dict(), idempotency_key,
        )
        operation.status = "running"
        self.journal.update(operation)
        applied: List[PlanAction] = []
        try:
            for action in plan.actions:
                await self._run(action)
                applied.append(action)
        except Exception as exc:
            rollback_errors = await self._rollback_actions(applied)
            operation.status = "failed"
            operation.error = f"{type(exc).__name__}: {exc}"
            operation.result = {"rollback_errors": rollback_errors}
            self.journal.update(operation)
            raise ApplyError(operation) from exc
        if persist and (plan.actions or desired.components):
            self.store.save(desired)
        operation.status = "succeeded"
        operation.result = {"applied": [action.as_dict() for action in applied]}
        self.journal.update(operation)
        return operation

    async def _run(self, action: PlanAction) -> None:
        if action.action == "start":
            await self.supervisor.start_component(action.component_id)
        elif action.action == "stop":
            await self.supervisor.stop_component(action.component_id)
        elif action.action == "restart":
            await self.supervisor.restart_component(action.component_id)
        else:
            raise PlanError(f"unknown action {action.action}")

    async def _rollback_actions(self, actions: List[PlanAction]) -> Dict[str, str]:
        errors: Dict[str, str] = {}
        inverse = {"start": "stop", "stop": "start", "restart": "restart"}
        for action in reversed(actions):
            try:
                await self._run(PlanAction(
                    inverse[action.action], action.component_id, "rollback"))
            except Exception as exc:
                errors[action.component_id] = f"{type(exc).__name__}: {exc}"
        return errors

    async def rollback(self, operation_id: str) -> Operation:
        original = self.journal.get(operation_id)
        if original is None:
            raise PlanError(f"unknown operation {operation_id}")
        before = DesiredState.from_dict(original.before)
        operation = await self.apply(
            before, idempotency_key=f"rollback:{operation_id}", kind="rollback")
        original.status = "rolled_back"
        self.journal.update(original)
        return operation

    # ---------------------------------------------------------------- audit
    def audit(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Return recent operations in newest-first order."""
        return [operation.as_dict()
                for operation in self.journal.list(limit=limit)]

    def review(self, operation_id: str) -> Dict[str, Any]:
        """Summarise one operation for an operator or audit review."""
        operation = self.journal.get(operation_id)
        if operation is None:
            raise PlanError(f"unknown operation {operation_id}")
        return {
            "id": operation.id,
            "kind": operation.kind,
            "status": operation.status,
            "actions": list(operation.actions),
            "error": operation.error,
            "result": dict(operation.result),
            "before": dict(operation.before),
            "after": dict(operation.after),
            "can_rollback": operation.status == "succeeded"
            and operation.before != operation.after,
            "updated_at": operation.updated_at,
        }

    def recover_interrupted(self) -> List[str]:
        """Mark operations left running by a previous process as failed."""
        recovered: List[str] = []
        for operation in self.journal.list(limit=500):
            if operation.status in {"planned", "running"}:
                operation.status = "failed"
                operation.error = "interrupted before completion"
                self.journal.update(operation)
                recovered.append(operation.id)
        return recovered

    # ------------------------------------------------------------ reconcile
    async def reconcile(self) -> Optional[Operation]:
        desired = self.store.get()
        if not desired.components:
            return None
        plan = self.plan(desired)
        if plan.empty:
            return None
        return await self.apply(desired, kind="reconcile", persist=False)

    # --------------------------------------------------------------- health
    def health(self) -> Dict[str, Any]:
        components = self.supervisor.health()
        desired = self.store.get()
        drift = []
        for component_id, item in desired.components.items():
            if not item.enabled:
                continue
            state = self.supervisor.states().get(component_id)
            if state != "running":
                drift.append(component_id)
            manifest = self.supervisor.registry.manifest(component_id)
            if (manifest is not None and item.version not in ("*", "")
                    and item.version != manifest.version):
                drift.append(component_id)
        bad = [name for name, item in components.items()
               if item["health"] == "failed"]
        status = "healthy"
        if bad or drift:
            status = "degraded"
        return {
            "status": status,
            "desired_version": desired.version,
            "components": components,
            "drift": sorted(set(drift)),
            "failed": bad,
        }
