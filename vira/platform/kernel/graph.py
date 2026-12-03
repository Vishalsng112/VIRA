"""Dependency graph resolution for components."""
from __future__ import annotations

from typing import Dict, Iterable, List, Mapping, Optional, Set

from vira.core.component_manifest import Manifest


class DependencyError(ValueError):
    pass


class MissingDependency(DependencyError):
    def __init__(self, component_id: str, dependency: str) -> None:
        super().__init__(f"{component_id}: missing required component '{dependency}'")
        self.component_id = component_id
        self.dependency = dependency


class DependencyCycle(DependencyError):
    def __init__(self, path: List[str]) -> None:
        super().__init__("dependency cycle: " + " -> ".join(path))
        self.path = path


def dependencies(manifest: Manifest,
                 available: Mapping[str, Manifest],
                 capability_owners: Optional[Mapping[str, str]] = None
                 ) -> List[str]:
    result: List[str] = []
    owners = capability_owners or {}
    for requirement in manifest.requires:
        target = None
        if requirement.id in available:
            target = requirement.id
        elif requirement.capability in owners:
            target = owners[requirement.capability]
        if target is not None:
            result.append(target)
        elif not requirement.optional:
            raise MissingDependency(manifest.id, requirement.id)
    return sorted(dict.fromkeys(result))


def resolve_order(manifests: Mapping[str, Manifest],
                  capability_owners: Optional[Mapping[str, str]] = None
                  ) -> List[str]:
    """Return start order (dependencies first), deterministically."""
    ordered: List[str] = []
    visited: Set[str] = set()
    visiting: List[str] = []

    def visit(component_id: str) -> None:
        if component_id in visited:
            return
        if component_id in visiting:
            start = visiting.index(component_id)
            raise DependencyCycle(visiting[start:] + [component_id])
        visiting.append(component_id)
        for dependency in dependencies(
                manifests[component_id], manifests, capability_owners):
            visit(dependency)
        visiting.pop()
        visited.add(component_id)
        ordered.append(component_id)

    for component_id in sorted(manifests):
        visit(component_id)
    return ordered


def reverse_order(order: Iterable[str]) -> List[str]:
    return list(reversed(list(order)))
