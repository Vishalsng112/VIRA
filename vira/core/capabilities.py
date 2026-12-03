"""Capability bindings for the SDK service/port model."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


class CapabilityMissing(KeyError):
    def __init__(self, name: str, version: Optional[int] = None) -> None:
        label = f"{name}@{version}" if version else name
        super().__init__(f"capability {label!r} is not available")
        self.name = name
        self.version = version


class CapabilityNotDeclared(PermissionError):
    def __init__(self, component_id: str, name: str) -> None:
        super().__init__(
            f"{component_id} did not declare capability {name!r} in its manifest")
        self.component_id = component_id
        self.name = name


@dataclass(frozen=True)
class CapabilityBinding:
    name: str
    version: int
    port: Any
    owner: str = ""


class CapabilityResolver:
    """Typed capability lookup; not a generic service locator.

    Components may only resolve capabilities they declared in their manifest.
    The supervisor enforces the declaration before handing out the resolver.
    """

    def __init__(self) -> None:
        self._bindings: Dict[Tuple[str, int], CapabilityBinding] = {}

    def provide(self, name: str, port: Any, *, version: int = 1,
                owner: str = "") -> CapabilityBinding:
        key = (name, int(version))
        existing = self._bindings.get(key)
        if existing is not None and owner and existing.owner not in {"", owner}:
            raise ValueError(
                f"capability {name}@{version} is already provided by "
                f"{existing.owner!r}")
        binding = CapabilityBinding(name, int(version), port, owner)
        self._bindings[key] = binding
        return binding

    def release_owner(self, owner: str) -> int:
        names = [key for key, value in self._bindings.items()
                 if value.owner == owner]
        for key in names:
            self._bindings.pop(key, None)
        return len(names)

    def require(self, name: str, version: Optional[int] = None) -> Any:
        binding = self._find(name, version)
        if binding is None:
            raise CapabilityMissing(name, version)
        return binding.port

    def optional(self, name: str, version: Optional[int] = None) -> Any:
        binding = self._find(name, version)
        return binding.port if binding is not None else None

    def has(self, name: str, version: Optional[int] = None) -> bool:
        return self._find(name, version) is not None

    def _find(self, name: str,
              version: Optional[int]) -> Optional[CapabilityBinding]:
        if version is not None:
            return self._bindings.get((name, int(version)))
        candidates = [
            binding for (cap_name, _), binding in self._bindings.items()
            if cap_name == name
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda item: item.version)

    def for_component(self, manifest) -> "ScopedCapabilities":
        return ScopedCapabilities(self, manifest)

    def bindings(self) -> List[CapabilityBinding]:
        return sorted(self._bindings.values(),
                      key=lambda item: (item.name, item.version))

    def as_dict(self) -> Dict[str, List[Dict[str, Any]]]:
        result: Dict[str, List[Dict[str, Any]]] = {}
        for binding in self.bindings():
            result.setdefault(binding.name, []).append({
                "version": binding.version,
                "owner": binding.owner,
            })
        return result


class ScopedCapabilities:
    """Per-component view that only permits declared capabilities."""

    def __init__(self, resolver: CapabilityResolver, manifest) -> None:
        self._resolver = resolver
        self._manifest = manifest
        self._provided = set(manifest.capability_names())
        self._required = {item.capability for item in manifest.requires}

    def provide(self, name: str, port: Any, *, version: int = 1,
                owner: str = "") -> CapabilityBinding:
        if name not in self._provided:
            raise CapabilityNotDeclared(self._manifest.id, name)
        return self._resolver.provide(
            name, port, version=version, owner=owner or self._manifest.id)

    def require(self, name: str, version: Optional[int] = None) -> Any:
        if name not in self._required:
            raise CapabilityNotDeclared(self._manifest.id, name)
        return self._resolver.require(name, version)

    def optional(self, name: str, version: Optional[int] = None) -> Any:
        if name not in self._required:
            raise CapabilityNotDeclared(self._manifest.id, name)
        return self._resolver.optional(name, version)

    def has(self, name: str, version: Optional[int] = None) -> bool:
        return self._resolver.has(name, version)
