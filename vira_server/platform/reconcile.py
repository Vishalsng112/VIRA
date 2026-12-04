"""Desired-state reconciliation for supervised components."""

from __future__ import annotations

from vira_server.core.contracts import StrictModel
from vira_server.platform.lifecycle import ComponentSupervisor


class DesiredState(StrictModel):
    component_ids: tuple[str, ...] = ()


class ReconcileResult(StrictModel):
    started: tuple[str, ...] = ()
    stopped: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()


class Reconciler:
    def __init__(self, supervisor: ComponentSupervisor) -> None:
        self.supervisor = supervisor

    async def reconcile(self, desired: DesiredState) -> ReconcileResult:
        wanted = set(desired.component_ids)
        started: list[str] = []
        stopped: list[str] = []
        errors: list[str] = []
        for component_id in wanted:
            if component_id in self.supervisor.started_ids():
                continue
            try:
                await self.supervisor.start(component_id)
                started.append(component_id)
            except Exception as exc:
                errors.append(f"{component_id}: {exc}")
        for component_id in self.supervisor.started_ids():
            if component_id in wanted:
                continue
            try:
                await self.supervisor.stop(component_id)
                stopped.append(component_id)
            except Exception as exc:
                errors.append(f"{component_id}: {exc}")
        return ReconcileResult(
            started=tuple(started),
            stopped=tuple(stopped),
            errors=tuple(errors),
        )
