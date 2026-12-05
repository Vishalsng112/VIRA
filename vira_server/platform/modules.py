"""Module descriptors and dependency ordering for composition."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable

from vira_server.core.contracts import (
    ComponentContext,
    Health,
    HealthState,
    Manifest,
)
from vira_server.platform.container import DependencyContainer


class ModuleGraphError(ValueError):
    """Module dependency graph is invalid."""


@dataclass(frozen=True)
class ModuleDescriptor:
    name: str
    dependencies: tuple[str, ...] = ()
    factory: Callable[[DependencyContainer], object] | None = None
    component: bool = False
    tags: tuple[str, ...] = field(default_factory=tuple)


class ModuleComponent:
    def __init__(self, name: str, value: object) -> None:
        self.value = value
        self.manifest = Manifest(id=name, kind="module", version="1.0.0")

    async def start(self, context: ComponentContext) -> None:
        return None

    async def stop(self) -> None:
        return None

    def health(self) -> Health:
        check = getattr(self.value, "health", None)
        if not callable(check):
            return Health(
                state=HealthState.UNKNOWN,
                detail="component has no health contract",
            )
        try:
            result = check()
        except Exception as exc:
            return Health(state=HealthState.FAILED, detail=str(exc))
        if isinstance(result, Health):
            return result
        return Health(
            state=HealthState.UNKNOWN,
            detail="component returned an invalid health value",
        )


def ordered_modules(modules: Iterable[ModuleDescriptor]) -> list[ModuleDescriptor]:
    by_name: dict[str, ModuleDescriptor] = {}
    for module in modules:
        if module.name in by_name:
            raise ModuleGraphError(f"duplicate module {module.name}")
        by_name[module.name] = module

    ordered: list[ModuleDescriptor] = []
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(name: str) -> None:
        if name in visited:
            return
        if name in visiting:
            raise ModuleGraphError(f"module cycle at {name}")
        if name not in by_name:
            raise ModuleGraphError(f"unknown module dependency {name}")
        visiting.add(name)
        for dependency in by_name[name].dependencies:
            visit(dependency)
        visiting.remove(name)
        visited.add(name)
        ordered.append(by_name[name])

    for name in by_name:
        visit(name)
    return ordered
