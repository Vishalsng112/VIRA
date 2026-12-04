"""Platform lifecycle, event and configuration contracts."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from vira_server.core.contracts import Authorization, Component, Event, StrictModel


class EventSubscription(StrictModel):
    subscription_id: str
    event_type: str
    component_id: str


class ConfigurationSection(StrictModel):
    name: str
    values: dict[str, Any]


@runtime_checkable
class EventAuthorizer(Protocol):
    def authorize_publish(self, event: Event) -> Authorization: ...

    def authorize_subscribe(self, event_type: str, component_id: str) -> Authorization: ...


@runtime_checkable
class EventBus(Protocol):
    async def publish(self, event: Event) -> None: ...

    def subscribe(self, event_type: str, component_id: str) -> EventSubscription: ...


@runtime_checkable
class Lifecycle(Protocol):
    async def start(self, component: Component) -> None: ...

    async def stop(self, component_id: str) -> None: ...

    def health(self) -> dict[str, Any]: ...


@runtime_checkable
class Scheduler(Protocol):
    def schedule(self, job_id: str, run_at: str, payload: dict[str, Any]) -> None: ...

    def cancel(self, job_id: str) -> bool: ...
