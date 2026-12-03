"""Application supervisor core: ordered start, drain, stop and rollback."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Callable, Dict, List, Optional

from loguru import logger

from vira.core.capabilities import CapabilityResolver
from vira.core.component import Component, ComponentContext, Health, default_context
from vira.platform.kernel.component_registry import ComponentRegistry
from vira.platform.kernel.conformance import assert_conformant
from vira.platform.kernel.graph import resolve_order, reverse_order
from vira.platform.kernel.lifecycle import InvalidTransition, State, transition
from vira.platform.kernel.scope import CancellationScope


class SupervisorError(RuntimeError):
    pass


class PartialStartError(SupervisorError):
    def __init__(self, component_id: str, cause: BaseException,
                 rolled_back: List[str], stop_errors: Dict[str, str]) -> None:
        super().__init__(
            f"failed to start '{component_id}': {type(cause).__name__}: {cause}")
        self.component_id = component_id
        self.cause = cause
        self.rolled_back = rolled_back
        self.stop_errors = stop_errors


class StopError(SupervisorError):
    def __init__(self, errors: Dict[str, str]) -> None:
        super().__init__(
            "failed to stop: " + ", ".join(sorted(errors)))
        self.errors = errors


class ComponentSupervisor:
    def __init__(self, registry: Optional[ComponentRegistry] = None,
                 context_factory: Optional[
                     Callable[[str, str], ComponentContext]] = None,
                 policy=None, principal=None,
                 max_tasks_per_component: int = 0,
                 capabilities: Optional[CapabilityResolver] = None) -> None:
        self.registry = registry or ComponentRegistry()
        self._context_factory = context_factory
        self._policy = policy
        self._principal = principal
        self._max_tasks_per_component = max(0, int(max_tasks_per_component))
        self.capabilities = capabilities or CapabilityResolver()
        self._states: Dict[str, State] = {}
        self._start_order: List[str] = []
        self._started: List[str] = []
        self._scopes: Dict[str, CancellationScope] = {}
        self._epochs: Dict[str, int] = {}

    # ------------------------------------------------------------- registry
    def register(self, component: Component) -> str:
        manifest = self.registry.register(component)
        if self._policy is not None:
            self._policy.require_component(
                "load", manifest.id, self._principal)
        self._states[manifest.id] = State.discovered
        return manifest.id

    def state(self, component_id: str) -> State:
        return self._states.get(component_id, State.discovered)

    def states(self) -> Dict[str, str]:
        return {key: value.value for key, value in self._states.items()}

    def _set_state(self, component_id: str, target: State) -> None:
        current = self.state(component_id)
        self._states[component_id] = transition(component_id, current, target)

    def _capability_owners(self) -> Dict[str, str]:
        owners: Dict[str, List[str]] = {}
        for manifest in self.registry.manifests().values():
            for capability in manifest.capability_names():
                owners.setdefault(capability, []).append(manifest.id)
        return {
            name: ids[0] for name, ids in owners.items() if len(ids) == 1
        }

    def _new_scope(self, component_id: str) -> CancellationScope:
        manifest = self.registry.manifest(component_id)
        declared = manifest.quotas.max_tasks if manifest is not None else 0
        limit = declared or self._max_tasks_per_component
        scope = CancellationScope(
            f"component:{component_id}", max_tasks=limit)
        self._scopes[component_id] = scope
        return scope

    def _next_epoch(self, component_id: str) -> int:
        epoch = self._epochs.get(component_id, 0) + 1
        self._epochs[component_id] = epoch
        return epoch

    def epoch(self, component_id: str) -> int:
        return self._epochs.get(component_id, 0)

    def scope(self, component_id: str) -> Optional[CancellationScope]:
        return self._scopes.get(component_id)

    def _context(self, component_id: str) -> ComponentContext:
        if self._context_factory is not None:
            ctx = self._context_factory(
                component_id, self.state(component_id).value)
        else:
            ctx = default_context(component_id)
        scope = self._scopes.get(component_id)
        if scope is not None and getattr(ctx, "scope", None) is None:
            ctx = replace(ctx, scope=scope)
        if getattr(ctx, "services", None) is None:
            manifest = self.registry.manifest(component_id)
            ctx = replace(
                ctx, services=self.capabilities.for_component(manifest))
        if getattr(ctx, "epoch", None) in (None, 0):
            ctx = replace(ctx, epoch=self.epoch(component_id))
        return ctx

    # ---------------------------------------------------------------- start
    async def start_all(self, *, allow_running: bool = False) -> List[str]:
        running = {
            cid for cid in self._states
            if self.state(cid) in {State.running, State.starting}
        }
        if running and not allow_running:
            raise SupervisorError("some components are already running")
        manifests = self.registry.manifests()
        order = resolve_order(manifests, self._capability_owners())
        assert_conformant(manifests)
        self._start_order = order
        self._started = []
        for component_id in list(order):
            if allow_running and self.state(component_id) == State.running:
                continue
            component = self.registry.get(component_id)
            if component is None:
                raise SupervisorError(f"component '{component_id}' disappeared")
            self._new_scope(component_id)
            self._next_epoch(component_id)
            try:
                if self._policy is not None:
                    self._policy.require_component(
                        "start", component_id, self._principal)
                await component.validate()
                self._set_state(component_id, State.validated)
                self._set_state(component_id, State.starting)
                await component.start(self._context(component_id))
            except Exception as exc:
                logger.error("component {} failed to start: {}", component_id, exc)
                self._states[component_id] = State.failed
                rolled_back, errors = await self._rollback(
                    [*self._started, component_id])
                raise PartialStartError(
                    component_id, exc, rolled_back, errors) from exc
            self._states[component_id] = State.running
            self._started.append(component_id)
        return order

    async def _rollback(self, component_ids: List[str]) -> tuple:
        rolled_back: List[str] = []
        errors: Dict[str, str] = {}
        for component_id in reverse_order(dict.fromkeys(component_ids)):
            try:
                await self._stop_component(component_id, drain=True)
                rolled_back.append(component_id)
            except Exception as exc:
                errors[component_id] = f"{type(exc).__name__}: {exc}"
                logger.error("rollback stop failed for {}: {}", component_id, exc)
        self._started = [cid for cid in self._started
                         if self.state(cid) == State.running]
        return rolled_back, errors

    # ----------------------------------------------------------------- stop
    async def stop_all(self, deadline_seconds: float = 5.0) -> None:
        order = self._start_order or resolve_order(
            self.registry.manifests(), self._capability_owners())
        errors: Dict[str, str] = {}
        for component_id in reversed(order):
            if self.state(component_id) not in {
                    State.running, State.draining, State.starting}:
                continue
            try:
                if self._policy is not None:
                    self._policy.require_component(
                        "stop", component_id, self._principal)
                await self._stop_component(component_id, drain=True,
                                           deadline_seconds=deadline_seconds)
            except Exception as exc:
                errors[component_id] = f"{type(exc).__name__}: {exc}"
                logger.error("component {} failed to stop: {}", component_id, exc)
        self._started = []
        if errors:
            raise StopError(errors)

    async def start_component(self, component_id: str) -> None:
        component = self.registry.get(component_id)
        manifest = self.registry.manifest(component_id)
        if component is None or manifest is None:
            raise SupervisorError(f"unknown component '{component_id}'")
        if self.state(component_id) == State.running:
            return
        assert_conformant(self.registry.manifests())
        owners = self._capability_owners()
        for requirement in manifest.requires:
            target = requirement.id
            if self.registry.manifest(target) is None:
                target = owners.get(requirement.capability, "")
            dependency = self.registry.manifest(target) if target else None
            if dependency is None:
                if requirement.optional:
                    continue
                raise SupervisorError(
                    f"{component_id}: missing dependency "
                    f"'{requirement.capability}'")
            if self.state(target) != State.running:
                raise SupervisorError(
                    f"{component_id}: dependency '{target}' is not running")
        if self._policy is not None:
            self._policy.require_component(
                "start", component_id, self._principal)
        self._new_scope(component_id)
        self._next_epoch(component_id)
        try:
            await component.validate()
            self._set_state(component_id, State.validated)
            self._set_state(component_id, State.starting)
            await component.start(self._context(component_id))
        except Exception:
            self._states[component_id] = State.failed
            raise
        self._states[component_id] = State.running
        if component_id not in self._started:
            self._started.append(component_id)
        if component_id not in self._start_order:
            self._start_order.append(component_id)

    async def stop_component(self, component_id: str,
                             deadline_seconds: float = 5.0) -> None:
        if self._policy is not None:
            self._policy.require_component(
                "stop", component_id, self._principal)
        await self._stop_component(
            component_id, drain=True, deadline_seconds=deadline_seconds)
        self._started = [cid for cid in self._started if cid != component_id]

    async def restart_component(self, component_id: str,
                                deadline_seconds: float = 5.0) -> None:
        if self.state(component_id) == State.running:
            await self.stop_component(component_id, deadline_seconds)
        await self.start_component(component_id)

    def update_component(self, component: Component) -> str:
        """Swap the manifest/implementation for a running component.

        The component owns its own drain/swap semantics; the supervisor only
        authorizes and updates the registry.
        """
        manifest = getattr(component, "manifest", None)
        if manifest is None:
            raise SupervisorError("component must expose a Manifest")
        if self._policy is not None:
            self._policy.require_component(
                "update", manifest.id, self._principal)
        self.registry.update(component)
        return manifest.id

    async def unregister_component(self, component_id: str,
                                   deadline_seconds: float = 5.0) -> bool:
        """Stop and remove a component without stopping the host."""
        if self.registry.manifest(component_id) is None:
            return False
        if self._policy is not None:
            self._policy.require_component(
                "unload", component_id, self._principal)
        if self.state(component_id) in {
                State.running, State.draining, State.starting, State.failed}:
            await self._stop_component(
                component_id, drain=True,
                deadline_seconds=deadline_seconds)
        self.registry.unregister(component_id)
        self._states.pop(component_id, None)
        self._started = [cid for cid in self._started
                         if cid != component_id]
        self._start_order = [cid for cid in self._start_order
                             if cid != component_id]
        return True

    async def _stop_component(self, component_id: str, *, drain: bool,
                              deadline_seconds: float = 5.0) -> None:
        component = self.registry.get(component_id)
        if component is None:
            self._states[component_id] = State.stopped
            return
        error: Optional[BaseException] = None
        if drain and self.state(component_id) == State.running:
            self._set_state(component_id, State.draining)
            try:
                await component.drain(max(0.0, float(deadline_seconds)))
            except Exception as exc:
                error = exc
        try:
            await component.stop()
        except Exception as exc:
            if error is None:
                error = exc
        scope = self._scopes.pop(component_id, None)
        if scope is not None:
            await scope.cancel(timeout=max(0.0, float(deadline_seconds)))
        self.capabilities.release_owner(component_id)
        if error is not None:
            self._states[component_id] = State.failed
            raise error
        self._states[component_id] = State.stopped

    # -------------------------------------------------------------- health
    def health(self) -> Dict[str, Dict[str, str]]:
        result: Dict[str, Dict[str, str]] = {}
        for component_id, component in ((cid, self.registry.get(cid))
                                        for cid in self.registry.ids()):
            if component is None:
                continue
            try:
                health: Health = component.health()
                result[component_id] = {
                    "state": self.state(component_id).value,
                    "epoch": self.epoch(component_id),
                    "health": health.state,
                    "detail": health.detail,
                }
            except Exception as exc:
                result[component_id] = {
                    "state": self.state(component_id).value,
                    "epoch": self.epoch(component_id),
                    "health": "unknown",
                    "detail": str(exc),
                }
        return result

    def running(self) -> List[str]:
        return [cid for cid in self._start_order
                if self.state(cid) == State.running]
