"""Dynamic plugin loading, permissions and lifecycle."""

from __future__ import annotations

import importlib

from vira_server.core.contracts import ForbiddenError, ValidationError
from vira_server.integrations.contracts import PluginRecord
from vira_server.integrations.store import PluginStore


class PluginContext:
    def __init__(self, plugin: PluginRecord, manager: "PluginManager") -> None:
        self.plugin = plugin
        self.manager = manager
        self.registrations = {
            "tools": [],
            "routes": [],
            "sensors": [],
            "agents": [],
        }

    def _require(self, permission: str) -> None:
        if permission not in self.plugin.permissions:
            raise ForbiddenError(
                f"plugin {self.plugin.name} lacks permission {permission}"
            )

    def register_tool(self, tool) -> None:
        self._require("tools.register")
        self.manager.registry.register_or_replace(tool)
        self.registrations["tools"].append(tool.metadata.name)

    def register_router(self, router) -> None:
        self._require("routes.register")
        self.manager.routes.append(router)
        if self.manager.app is not None:
            self.manager.app.include_router(router)
        prefix = getattr(router, "prefix", "") or ""
        self.registrations["routes"].append(prefix or router.__class__.__name__)

    def register_sensor(self, name: str, sensor) -> None:
        self._require("sensors.register")
        self.manager.sensors[name] = sensor
        self.registrations["sensors"].append(name)

    def register_agent(self, name: str, agent) -> None:
        self._require("agents.register")
        self.manager.agents[name] = agent
        self.registrations["agents"].append(name)

    def register_route(self, router) -> None:
        self.register_router(router)

    def register_agent_definition(self, definition) -> None:
        name = str(getattr(definition, "name", "agent"))
        self.register_agent(name, definition)


class PluginManager:
    def __init__(self, store: PluginStore, registry) -> None:
        self.store = store
        self.registry = registry
        self.routes = []
        self.app = None
        self.sensors: dict[str, object] = {}
        self.agents: dict[str, object] = {}
        self.loaded: dict[str, object] = {}
        self.contexts: dict[str, PluginContext] = {}

    def activate_all(self) -> None:
        for plugin in self.store.list_plugins():
            if plugin.enabled:
                self.activate(plugin.plugin_id)

    def activate(self, plugin_id: str) -> PluginRecord | None:
        plugin = self.store.get(plugin_id)
        if plugin is None:
            return None
        if plugin_id in self.loaded:
            return plugin
        try:
            target = self._load_entrypoint(plugin.entrypoint)
            context = PluginContext(plugin, self)
            setup = getattr(target, "setup", None) or getattr(target, "register", None)
            if setup is None:
                raise ValidationError("plugin has no setup or register method")
            result = setup(context)
            if hasattr(result, "__await__"):
                import asyncio

                asyncio.run(result)
            self.loaded[plugin_id] = target
            self.contexts[plugin_id] = context
            self.store.update_state(
                plugin_id,
                "active",
                registrations=context.registrations,
            )
        except Exception as exc:
            self._unload(plugin_id)
            self.store.update_state(plugin_id, "error", str(exc))
        return self.store.get(plugin_id)

    def deactivate(self, plugin_id: str) -> bool:
        plugin = self.store.get(plugin_id)
        if plugin is None:
            return False
        target = self.loaded.get(plugin_id)
        shutdown = getattr(target, "shutdown", None) if target else None
        if shutdown is not None:
            try:
                shutdown()
            except Exception:
                pass
        self._unload(plugin_id)
        return self.store.update_state(plugin_id, "disabled")

    def set_enabled(self, plugin_id: str, enabled: bool) -> bool:
        if not self.store.set_enabled(plugin_id, enabled):
            return False
        if enabled:
            self.activate(plugin_id)
        else:
            self.deactivate(plugin_id)
        return True

    def _unload(self, plugin_id: str) -> None:
        context = self.contexts.pop(plugin_id, None)
        if context is not None:
            for name in context.registrations.get("tools", []):
                self.registry.unregister(name)
        self.loaded.pop(plugin_id, None)

    @staticmethod
    def _load_entrypoint(entrypoint: str):
        if ":" not in entrypoint:
            raise ValidationError("plugin entrypoint must be module:object")
        module_name, attribute = entrypoint.split(":", 1)
        module = importlib.import_module(module_name)
        target = getattr(module, attribute, None)
        if target is None:
            raise ValidationError(f"plugin entrypoint not found: {entrypoint}")
        if isinstance(target, type):
            return target()
        return target
