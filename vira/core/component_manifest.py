"""Component manifest contract for the supervisor."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Tuple

KINDS = {
    "module", "service", "agent", "sensor", "tool_provider", "workflow",
    "policy", "device", "knowledge", "memory", "route_provider",
}

CAPABILITY_KINDS = {"port", "tool", "event", "route", "agent", "service"}

_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
_VERSION = re.compile(r"^\d+(?:\.\d+){1,3}(?:[-+][A-Za-z0-9.-]+)?$")


class ManifestError(ValueError):
    """A component manifest violates the contract."""


@dataclass(frozen=True)
class Capability:
    """A typed, versioned capability exposed by a component."""

    name: str
    version: int = 1
    kind: str = "port"
    optional: bool = False

    def validate(self) -> None:
        if not _ID.match(self.name or ""):
            raise ManifestError(f"invalid capability name: {self.name!r}")
        if not isinstance(self.version, int) or self.version < 1:
            raise ManifestError(
                f"{self.name}: capability version must be a positive integer")
        if self.kind not in CAPABILITY_KINDS:
            raise ManifestError(
                f"{self.name}: capability kind must be one of "
                f"{', '.join(sorted(CAPABILITY_KINDS))}")

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "kind": self.kind,
            "optional": self.optional,
        }


@dataclass(frozen=True)
class Requirement:
    id: str
    version: str = "*"
    optional: bool = False

    @property
    def capability(self) -> str:
        return self.id

    def validate(self) -> None:
        if not _ID.match(self.id or ""):
            raise ManifestError(f"invalid requirement id: {self.id!r}")


@dataclass(frozen=True)
class QuotaSpec:
    max_tasks: int = 0
    max_queue: int = 0
    max_concurrent_calls: int = 0
    max_event_rate: float = 0.0
    max_memory_mb: int = 0

    def validate(self) -> None:
        for name in ("max_tasks", "max_queue", "max_concurrent_calls",
                     "max_memory_mb"):
            value = getattr(self, name)
            if not isinstance(value, int) or value < 0:
                raise ManifestError(f"{name} must be a non-negative integer")
        if self.max_event_rate < 0:
            raise ManifestError("max_event_rate must be non-negative")

    def as_dict(self) -> Dict[str, Any]:
        return {
            "max_tasks": self.max_tasks,
            "max_queue": self.max_queue,
            "max_concurrent_calls": self.max_concurrent_calls,
            "max_event_rate": self.max_event_rate,
            "max_memory_mb": self.max_memory_mb,
        }


@dataclass(frozen=True)
class RouteContract:
    prefix: str
    version: int = 1
    auth: str = "user"
    methods: Tuple[str, ...] = ()
    description: str = ""

    def validate(self) -> None:
        if not self.prefix.startswith("/"):
            raise ManifestError(f"route prefix must start with /: {self.prefix!r}")
        if not isinstance(self.version, int) or self.version < 1:
            raise ManifestError("route version must be a positive integer")
        if self.auth not in {"public", "user", "admin", "device"}:
            raise ManifestError(f"invalid route auth: {self.auth!r}")

    def as_dict(self) -> Dict[str, Any]:
        return {
            "prefix": self.prefix,
            "version": self.version,
            "auth": self.auth,
            "methods": list(self.methods),
            "description": self.description,
        }


@dataclass(frozen=True)
class Manifest:
    id: str
    kind: str
    version: str = "1.0.0"
    api_version: int = 1
    provides: Tuple[Any, ...] = ()
    requires: Tuple[Requirement, ...] = ()
    permissions: Tuple[str, ...] = ()
    state_version: int = 1
    config_schema: Mapping[str, Any] = field(default_factory=dict)
    produces_events: Tuple[str, ...] = ()
    consumes_events: Tuple[str, ...] = ()
    trust: str = ""
    quotas: QuotaSpec = field(default_factory=QuotaSpec)
    routes: Tuple[RouteContract, ...] = ()

    def capabilities(self) -> Tuple[Capability, ...]:
        result = []
        for item in self.provides:
            if isinstance(item, Capability):
                result.append(item)
            else:
                result.append(Capability(str(item)))
        return tuple(result)

    def capability_names(self) -> Tuple[str, ...]:
        return tuple(item.name for item in self.capabilities())

    def validate(self) -> None:
        if not _ID.match(self.id or ""):
            raise ManifestError(f"invalid component id: {self.id!r}")
        if self.kind not in KINDS:
            raise ManifestError(
                f"{self.id}: kind must be one of {', '.join(sorted(KINDS))}")
        if not _VERSION.match(self.version or ""):
            raise ManifestError(f"{self.id}: invalid version {self.version!r}")
        if not isinstance(self.api_version, int) or self.api_version < 1:
            raise ManifestError(f"{self.id}: api_version must be a positive integer")
        if not isinstance(self.state_version, int) or self.state_version < 0:
            raise ManifestError(f"{self.id}: state_version must be non-negative")
        for requirement in self.requires:
            requirement.validate()
        for item in self.provides:
            if isinstance(item, Capability):
                item.validate()
            elif not isinstance(item, str) or not _ID.match(item):
                raise ManifestError(f"{self.id}: invalid capability {item!r}")
        for name in ("provides", "permissions", "produces_events",
                     "consumes_events", "routes"):
            values = getattr(self, name)
            if not isinstance(values, tuple):
                raise ManifestError(f"{self.id}: {name} must be a tuple")
        if not isinstance(self.quotas, QuotaSpec):
            raise ManifestError(f"{self.id}: quotas must be a QuotaSpec")
        self.quotas.validate()
        for route in self.routes:
            if not isinstance(route, RouteContract):
                raise ManifestError(f"{self.id}: routes must be RouteContract objects")
            route.validate()

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "version": self.version,
            "api_version": self.api_version,
            "provides": [
                item.as_dict() if isinstance(item, Capability) else item
                for item in self.provides
            ],
            "requires": [
                {"id": item.id, "capability": item.capability,
                 "version": item.version, "optional": item.optional}
                for item in self.requires
            ],
            "permissions": list(self.permissions),
            "state_version": self.state_version,
            "config_schema": dict(self.config_schema),
            "produces_events": list(self.produces_events),
            "consumes_events": list(self.consumes_events),
            "trust": self.trust,
            "quotas": self.quotas.as_dict(),
            "routes": [route.as_dict() for route in self.routes],
        }
