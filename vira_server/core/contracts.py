"""Shared contracts for every VIRA Server module."""

from __future__ import annotations

from enum import Enum
from typing import Any, Generic, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class StrictModel(BaseModel):
    """Base model for module contracts."""

    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        str_strip_whitespace=True,
    )


class ViraError(Exception):
    """Typed application error carried across module boundaries."""

    def __init__(
        self,
        code: str,
        message: str,
        status: int = 400,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.retryable = retryable
        self.details = details or {}

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
            "details": dict(self.details),
        }


def error_payload(
    code: str,
    message: str,
    *,
    retryable: bool = False,
    details: dict[str, Any] | None = None,
    correlation_id: str = "",
) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": message,
            "retryable": retryable,
            "details": dict(details or {}),
            "correlation_id": correlation_id,
        }
    }


class ValidationError(ViraError):
    """Invalid caller or module input."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__("validation.invalid", message, 422, False, details)


class NotFoundError(ViraError):
    """Resource does not exist in the caller's scope."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__("not_found.resource", message, 404, False, details)


class ConflictError(ViraError):
    """State changed or a uniqueness rule failed."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__("conflict.state", message, 409, False, details)


class AuthenticationError(ViraError):
    """Credentials or session are missing or invalid."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__("auth.invalid", message, 401, False, details)


class ForbiddenError(ViraError):
    """Principal is known but not allowed to perform the action."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__("forbidden.action", message, 403, False, details)


class UnavailableError(ViraError):
    """A required backend or capability is not available."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__("execution.unavailable", message, 503, True, details)


class IntegrationError(ViraError):
    """External provider failed."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = True,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__("integration.unavailable", message, 502, retryable, details)


class HealthState(str, Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    FAILED = "failed"
    UNKNOWN = "unknown"


class Health(StrictModel):
    state: HealthState = HealthState.HEALTHY
    detail: str = ""


class Capability(StrictModel):
    name: str
    version: int = 1
    kind: str = "port"
    optional: bool = False


class Requirement(StrictModel):
    name: str
    version: str = "*"
    optional: bool = False


class Manifest(StrictModel):
    id: str
    kind: str
    version: str = "1.0.0"
    provides: list[Capability] = Field(default_factory=list)
    requires: list[Requirement] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)


class ComponentContext(StrictModel):
    component_id: str
    config: dict[str, Any] = Field(default_factory=dict)
    epoch: int = 0


class EventKind(str, Enum):
    DOMAIN = "domain"
    COMMAND = "command"
    SYSTEM = "system"


class EventPriority(int, Enum):
    LOW = 0
    NORMAL = 1
    HIGH = 2
    CRITICAL = 3


class Event(StrictModel):
    event_id: str
    type: str
    schema_version: int = 1
    occurred_at: str
    actor_user_id: int | None = None
    actor_roles: tuple[str, ...] = ()
    correlation_id: str = ""
    causation_id: str | None = None
    source: str = "kernel"
    kind: EventKind = EventKind.DOMAIN
    priority: EventPriority = EventPriority.NORMAL
    payload: dict[str, Any] = Field(default_factory=dict)


class Decision(str, Enum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


class Authorization(StrictModel):
    decision: Decision
    reason: str
    rule_id: str = ""
    obligations: list[str] = Field(default_factory=list)


class PageRequest(StrictModel):
    limit: int = Field(default=50, ge=1, le=200)
    cursor: str | None = None


class Page(StrictModel, Generic[T]):
    items: list[T]
    next_cursor: str | None = None


@runtime_checkable
class EventPublisher(Protocol):
    async def publish(self, event: Event) -> None: ...


@runtime_checkable
class StateStore(Protocol):
    def get(self, key: str, default: Any = None) -> Any: ...

    def set(self, key: str, value: Any) -> None: ...


@runtime_checkable
class Component(Protocol):
    manifest: Manifest

    async def start(self, context: ComponentContext) -> None: ...

    async def stop(self) -> None: ...

    def health(self) -> Health: ...
