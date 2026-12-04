"""Module descriptors and dependency ordering for composition."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable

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
