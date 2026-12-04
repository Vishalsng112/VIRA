"""Component registry used by the lifecycle supervisor."""

from __future__ import annotations

from vira_server.core.contracts import Component


class DuplicateComponent(ValueError):
    """A component with the same manifest id is already registered."""


class ComponentRegistry:
    def __init__(self) -> None:
        self._components: dict[str, Component] = {}

    def register(self, component: Component) -> None:
        component_id = component.manifest.id
        if component_id in self._components:
            raise DuplicateComponent(component_id)
        self._components[component_id] = component

    def get(self, component_id: str) -> Component | None:
        return self._components.get(component_id)

    def require(self, component_id: str) -> Component:
        component = self.get(component_id)
        if component is None:
            raise KeyError(component_id)
        return component

    def all(self) -> tuple[Component, ...]:
        return tuple(self._components.values())

    def ids(self) -> tuple[str, ...]:
        return tuple(self._components)

    def __len__(self) -> int:
        return len(self._components)
