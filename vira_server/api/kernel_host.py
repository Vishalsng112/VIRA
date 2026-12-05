"""Composition root for the new server runtime."""

from __future__ import annotations

from typing import Any, Iterable

from vira_server.api.composition import DEFAULT_MODULES
from vira_server.api.persistence import apply_migrations, build_ownership_registry
from vira_server.core.contracts import Component, Health
from vira_server.platform.container import DependencyContainer
from vira_server.platform.health import HealthReport
from vira_server.platform.modules import (
    ModuleComponent,
    ModuleDescriptor,
    ordered_modules,
)
from vira_server.platform.runtime import PlatformRuntime
from vira_server.platform.settings import ServerSettings
from vira_server.security.events import SecurityEventAuthorizer


class KernelHost:
    def __init__(
        self,
        settings: ServerSettings,
        modules: Iterable[ModuleDescriptor] = DEFAULT_MODULES,
    ) -> None:
        self.settings = settings
        self.platform = PlatformRuntime(settings)
        self.container = DependencyContainer()
        self.supervisor = self.platform.components
        self.modules = ordered_modules(modules)
        self._built = False
        self._started = False
        self._module_values: dict[str, object] = {}

    def build(self) -> "KernelHost":
        if self._built:
            return self
        try:
            self.container.register_value("settings", self.settings)
            self.container.register_value("platform", self.platform)
            self.container.register_value("database", self.platform.database)
            self.container.register_value("ownership", build_ownership_registry())
            self.container.register_value("modules", self.modules)
            for module in self.modules:
                if module.factory is None:
                    continue
                value = module.factory(self.container)
                self.container.register_value(f"module.{module.name}", value)
                self._module_values[module.name] = value
                if module.component:
                    component = (
                        value
                        if isinstance(value, Component)
                        else ModuleComponent(module.name, value)
                    )
                    self.supervisor.register(component)
            security = self._module_values.get("security")
            if security is not None and hasattr(security, "service"):
                self.platform.events.authorizer = SecurityEventAuthorizer(security.service)
            self._built = True
            return self
        except Exception:
            self.container.clear()
            self.platform = PlatformRuntime(self.settings)
            self.supervisor = self.platform.components
            self._module_values.clear()
            raise

    async def boot(self) -> None:
        self.build()
        if self._started:
            return
        apply_migrations(self.settings)
        try:
            await self.platform.start()
        except Exception:
            self.platform.scheduler.close()
            raise
        self._started = True

    async def shutdown(self) -> None:
        if not self._started:
            return
        await self.platform.stop()
        self._started = False

    def resolve(self, key: str) -> Any:
        return self.container.resolve(key)

    def module(self, name: str) -> object | None:
        return self._module_values.get(name)

    def health(self) -> dict[str, Health]:
        return self.supervisor.health()

    def health_report(self) -> HealthReport:
        return self.platform.health()

    def is_started(self) -> bool:
        return self._started
