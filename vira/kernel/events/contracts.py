"""Versioned event contracts for the new event plane."""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple


class ContractError(ValueError):
    pass


@dataclass(frozen=True)
class EventContract:
    event_type: str
    version: int = 1
    required_fields: Tuple[str, ...] = ()
    description: str = ""

    def validate_definition(self) -> None:
        if not self.event_type or "." not in self.event_type:
            raise ContractError(
                f"event type must be qualified: {self.event_type!r}")
        if not isinstance(self.version, int) or self.version < 1:
            raise ContractError(
                f"{self.event_type}: version must be a positive integer")


class EventPriority(Enum):
    LOW = 0
    NORMAL = 1
    HIGH = 2
    CRITICAL = 3


class EventKind(str, Enum):
    DOMAIN = "domain"
    COMMAND = "command"
    SYSTEM = "system"


@dataclass
class Event:
    type: str
    data: Any = None
    source: str = "kernel"
    kind: EventKind = EventKind.DOMAIN
    priority: EventPriority = EventPriority.NORMAL
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    correlation_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    causation_id: Optional[str] = None
    timestamp: float = field(default_factory=time.time)
    schema_version: int = 1
    epoch: int = 0
    verified: bool = False
    durable: bool = False
    actor_user_id: Optional[int] = None
    actor_roles: Tuple[str, ...] = ()
    device_id: Optional[str] = None
    source_component: Optional[str] = None
    source_instance_id: Optional[str] = None
    device_sequence: Optional[int] = None
    occurred_at: Optional[str] = None
    received_at: Optional[str] = None

    def dict(self) -> Dict[str, Any]:
        return {
            "type": self.type,
            "data": self.data,
            "source": self.source,
            "kind": self.kind.value,
            "priority": self.priority.name,
            "event_id": self.event_id,
            "correlation_id": self.correlation_id,
            "causation_id": self.causation_id,
            "timestamp": self.timestamp,
            "schema_version": self.schema_version,
            "epoch": self.epoch,
            "verified": self.verified,
            "durable": self.durable,
            "actor_user_id": self.actor_user_id,
            "actor_roles": list(self.actor_roles),
            "device_id": self.device_id,
            "source_component": self.source_component,
            "source_instance_id": self.source_instance_id,
            "device_sequence": self.device_sequence,
            "occurred_at": self.occurred_at,
            "received_at": self.received_at,
        }

    @classmethod
    def from_dict(cls, payload: Dict[str, Any],
                  durable: Optional[bool] = None) -> "Event":
        return cls(
            type=payload["type"],
            data=payload.get("data"),
            source=payload.get("source", "kernel"),
            kind=EventKind(payload.get("kind", EventKind.DOMAIN.value)),
            priority=EventPriority[
                payload.get("priority", EventPriority.NORMAL.name)],
            event_id=payload["event_id"],
            correlation_id=payload["correlation_id"],
            causation_id=payload.get("causation_id"),
            timestamp=payload.get("timestamp") or time.time(),
            schema_version=payload.get("schema_version", 1),
            epoch=payload.get("epoch", 0),
            verified=payload.get("verified", False),
            durable=payload.get("durable", False) if durable is None else durable,
            actor_user_id=payload.get("actor_user_id"),
            actor_roles=tuple(payload.get("actor_roles") or ()),
            device_id=payload.get("device_id"),
            source_component=payload.get("source_component"),
            source_instance_id=payload.get("source_instance_id"),
            device_sequence=payload.get("device_sequence"),
            occurred_at=payload.get("occurred_at"),
            received_at=payload.get("received_at"),
        )

    def payload(self) -> Dict[str, Any]:
        result = {
            "type": self.type,
            "source": self.source,
            "event_id": self.event_id,
            "correlation_id": self.correlation_id,
            "timestamp": self.timestamp,
            "schema_version": self.schema_version,
            "epoch": self.epoch,
            "verified": self.verified,
            "durable": self.durable,
            "actor_user_id": self.actor_user_id,
            "actor_roles": list(self.actor_roles),
            "device_id": self.device_id,
        }
        if isinstance(self.data, dict):
            result.update(self.data)
        else:
            result["data"] = self.data
        return result


class ContractRegistry:
    """Registered event types and versions; checked at the bus boundary."""

    def __init__(self, require_contracts: bool = True) -> None:
        self.require_contracts = require_contracts
        self._contracts: Dict[str, Dict[int, EventContract]] = {}

    def register(self, contract: EventContract) -> None:
        contract.validate_definition()
        versions = self._contracts.setdefault(contract.event_type, {})
        if contract.version in versions:
            raise ContractError(
                f"{contract.event_type} v{contract.version} is already registered")
        versions[contract.version] = contract

    def versions(self, event_type: str) -> List[int]:
        return sorted(self._contracts.get(event_type, {}))

    def supports(self, event_type: str, version: int) -> bool:
        return version in self._contracts.get(event_type, {})

    def validate(self, event: Event) -> None:
        versions = self._contracts.get(event.type)
        if versions is None:
            if self.require_contracts:
                raise ContractError(f"no contract registered for '{event.type}'")
            return
        contract = versions.get(event.schema_version)
        if contract is None:
            raise ContractError(
                f"{event.type} v{event.schema_version} is not registered "
                f"(known: {sorted(versions)})")
        if isinstance(event.data, dict):
            missing = [name for name in contract.required_fields
                       if name not in event.data]
            if missing:
                raise ContractError(
                    f"{event.type} v{event.schema_version} missing fields: "
                    + ", ".join(missing))

    def as_dict(self) -> Dict[str, Any]:
        return {
            event_type: {
                version: {
                    "required_fields": list(contract.required_fields),
                    "description": contract.description,
                }
                for version, contract in versions.items()
            }
            for event_type, versions in self._contracts.items()
        }
