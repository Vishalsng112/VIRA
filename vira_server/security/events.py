"""Security adapter for event publish and subscribe decisions."""

from __future__ import annotations

from vira_server.core.contracts import Authorization, Event
from vira_server.identity.contracts import ServicePrincipal, UserPrincipal
from vira_server.security.contracts import PolicyRequest
from vira_server.security.service import SecurityService


class SecurityEventAuthorizer:
    def __init__(self, security: SecurityService) -> None:
        self.security = security

    def authorize_publish(self, event: Event) -> Authorization:
        if event.actor_user_id is not None:
            principal = UserPrincipal(
                user_id=event.actor_user_id,
                public_id="",
                username="event-actor",
                roles=event.actor_roles or ("user",),
            )
        else:
            principal = ServicePrincipal(
                service_id=event.source or "event-source",
                permissions=event.actor_roles or ("event.publish",),
            )
        return self.security.authorize(PolicyRequest(
            principal=principal,
            action="publish",
            capability="event.publish",
            resource=f"event:{event.type}",
            context={"event_type": event.type, "kind": event.kind.value},
        ))

    def authorize_subscribe(self, event_type: str, component_id: str) -> Authorization:
        principal = ServicePrincipal(
            service_id=component_id,
            permissions=("event.subscribe",),
        )
        return self.security.authorize(PolicyRequest(
            principal=principal,
            action="subscribe",
            capability="event.subscribe",
            resource=f"event:{event_type}",
            context={"event_type": event_type, "component_id": component_id},
        ))
