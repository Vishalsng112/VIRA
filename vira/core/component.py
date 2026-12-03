"""Frozen component protocol and narrow component context."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional, Protocol, runtime_checkable

from vira.core.component_manifest import Manifest


class HealthState(str):
    healthy = "healthy"
    degraded = "degraded"
    failed = "failed"
    unknown = "unknown"


@dataclass(frozen=True)
class Health:
    state: str = "healthy"
    detail: str = ""

    @classmethod
    def healthy(cls) -> "Health":
        return cls("healthy")

    @classmethod
    def degraded(cls, detail: str) -> "Health":
        return cls("degraded", detail)

    @classmethod
    def failed(cls, detail: str) -> "Health":
        return cls("failed", detail)

    @classmethod
    def unknown(cls, detail: str = "") -> "Health":
        return cls("unknown", detail)


class EventPort(Protocol):
    async def publish(self, event_type: str, data: Any = None) -> None: ...


class PolicyPort(Protocol):
    def allows(self, capability: str, resource: str = "*") -> bool: ...


class StatePort(Protocol):
    def get(self, key: str, default: Any = None) -> Any: ...
    def set(self, key: str, value: Any) -> None: ...


@dataclass(frozen=True)
class ComponentContext:
    """Everything a component may use. Deliberately narrow."""

    component_id: str
    config: Mapping[str, Any] = field(default_factory=dict)
    events: EventPort = None  # type: ignore[assignment]
    policy: PolicyPort = None  # type: ignore[assignment]
    state: StatePort = None  # type: ignore[assignment]
    logger: logging.Logger = field(default_factory=lambda: logging.getLogger("vira.component"))
    scope: Any = None
    services: Any = None
    epoch: int = 0

    def event_bus(self) -> EventPort:
        return self.events

    def policy_port(self) -> PolicyPort:
        return self.policy

    def state_port(self) -> StatePort:
        return self.state


class NullEventPort:
    async def publish(self, event_type: str, data: Any = None) -> None:
        return None


class AllowAllPolicy:
    def allows(self, capability: str, resource: str = "*") -> bool:
        return True


class MemoryStatePort:
    def __init__(self) -> None:
        self._values: Dict[str, Any] = {}

    def get(self, key: str, default: Any = None) -> Any:
        return self._values.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._values[key] = value


def default_context(component_id: str, config: Optional[Mapping[str, Any]] = None) -> ComponentContext:
    return ComponentContext(
        component_id=component_id,
        config=dict(config or {}),
        events=NullEventPort(),
        policy=AllowAllPolicy(),
        state=MemoryStatePort(),
        logger=logging.getLogger(f"vira.component.{component_id}"),
    )


@runtime_checkable
class Component(Protocol):
    manifest: Manifest

    async def validate(self) -> None: ...

    async def start(self, ctx: ComponentContext) -> None: ...

    async def drain(self, deadline_seconds: float) -> None: ...

    async def stop(self) -> None: ...

    def health(self) -> Health: ...
