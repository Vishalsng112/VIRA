"""Registry of runtime components and their manifests."""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional

from vira.core.component import Component
from vira.core.component_manifest import Manifest, ManifestError


class DuplicateComponent(ValueError):
    pass


class ComponentRegistry:
    def __init__(self) -> None:
        self._components: Dict[str, Component] = {}
        self._manifests: Dict[str, Manifest] = {}

    def register(self, component: Component) -> Manifest:
        manifest = getattr(component, "manifest", None)
        if not isinstance(manifest, Manifest):
            raise ManifestError("component must expose a Manifest")
        manifest.validate()
        if manifest.id in self._components:
            raise DuplicateComponent(f"component '{manifest.id}' is already registered")
        self._components[manifest.id] = component
        self._manifests[manifest.id] = manifest
        return manifest

    def update(self, component: Component) -> Manifest:
        manifest = getattr(component, "manifest", None)
        if not isinstance(manifest, Manifest):
            raise ManifestError("component must expose a Manifest")
        manifest.validate()
        if manifest.id not in self._components:
            raise KeyError(f"component '{manifest.id}' is not registered")
        self._components[manifest.id] = component
        self._manifests[manifest.id] = manifest
        return manifest

    def unregister(self, component_id: str) -> bool:
        existed = component_id in self._components
        self._components.pop(component_id, None)
        self._manifests.pop(component_id, None)
        return existed

    def get(self, component_id: str) -> Optional[Component]:
        return self._components.get(component_id)

    def manifest(self, component_id: str) -> Optional[Manifest]:
        return self._manifests.get(component_id)

    def manifests(self) -> Dict[str, Manifest]:
        return dict(self._manifests)

    def ids(self) -> List[str]:
        return sorted(self._components)

    def all(self) -> Iterable[Component]:
        return list(self._components.values())

    def __len__(self) -> int:
        return len(self._components)
