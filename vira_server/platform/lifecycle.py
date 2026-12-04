"""Component lifecycle supervision with ordered start and reverse stop."""

from __future__ import annotations

from typing import Mapping

from vira_server.core.contracts import Component, ComponentContext, Health
from vira_server.platform.journal import LifecycleJournal
from vira_server.platform.registry import ComponentRegistry, DuplicateComponent

__all__ = ["ComponentSupervisor", "DuplicateComponent", "LifecycleError"]


class LifecycleError(RuntimeError):
    """A component could not start or stop cleanly."""


class ComponentSupervisor:
    def __init__(
        self,
        registry: ComponentRegistry | None = None,
        journal: LifecycleJournal | None = None,
    ) -> None:
        self.registry = registry or ComponentRegistry()
        self.journal = journal or LifecycleJournal()
        self._started: list[str] = []

    def register(self, component: Component) -> None:
        self.registry.register(component)

    def get(self, component_id: str) -> Component | None:
        return self.registry.get(component_id)

    def ids(self) -> list[str]:
        return list(self.registry.ids())

    def started_ids(self) -> list[str]:
        return list(self._started)

    async def start_all(
        self,
        contexts: Mapping[str, ComponentContext] | None = None,
    ) -> None:
        supplied = dict(contexts or {})
        try:
            for component in self.registry.all():
                component_id = component.manifest.id
                if component_id in self._started:
                    continue
                context = supplied.get(component_id) or ComponentContext(
                    component_id=component_id
                )
                try:
                    await component.start(context)
                except Exception as exc:
                    self.journal.record(component_id, "start", "failed", str(exc))
                    raise
                self._started.append(component_id)
                self.journal.record(component_id, "start", "ok")
        except Exception as exc:
            await self.stop_all()
            raise LifecycleError(f"failed to start components: {exc}") from exc

    async def stop_all(self) -> None:
        errors: list[str] = []
        while self._started:
            component_id = self._started.pop()
            component = self.registry.require(component_id)
            try:
                await component.stop()
                self.journal.record(component_id, "stop", "ok")
            except Exception as exc:
                self.journal.record(component_id, "stop", "failed", str(exc))
                errors.append(f"{component_id}: {exc}")
        if errors:
            raise LifecycleError("; ".join(errors))

    async def stop(self, component_id: str) -> None:
        if component_id not in self._started:
            return
        component = self.registry.require(component_id)
        try:
            await component.stop()
            self.journal.record(component_id, "stop", "ok")
        except Exception as exc:
            self.journal.record(component_id, "stop", "failed", str(exc))
            raise
        finally:
            self._started.remove(component_id)

    async def start(self, component_id: str, context: ComponentContext | None = None) -> None:
        if component_id in self._started:
            return
        component = self.registry.require(component_id)
        selected = context or ComponentContext(component_id=component_id)
        try:
            await component.start(selected)
            self.journal.record(component_id, "start", "ok")
        except Exception as exc:
            self.journal.record(component_id, "start", "failed", str(exc))
            raise
        self._started.append(component_id)

    def health(self) -> dict[str, Health]:
        return {
            component.manifest.id: component.health()
            for component in self.registry.all()
        }
