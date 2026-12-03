"""Policy adapter for kernel lifecycle and event authorization."""
from __future__ import annotations

from typing import Any, Dict, Iterable, Optional, Sequence

from vira.platform.events import Event
from vira.security.policy import (
    AgentRef,
    Decision,
    PolicyDecision,
    PolicyEngine,
    PolicyRequest,
    Principal,
    Resource,
    ToolRef,
    load_policy,
)


class KernelPolicyError(PermissionError):
    def __init__(self, capability: str, decision: PolicyDecision) -> None:
        super().__init__(f"{capability}: {decision.reason}")
        self.capability = capability
        self.decision = decision


class KernelPolicy:
    """Small adapter over the shared PolicyEngine.

    It does not duplicate decisions. It maps kernel/event capabilities into the
    same request shape used for tools.
    """

    def __init__(self, policy_config: Optional[Dict[str, Any]] = None,
                 default_policy: str = "kernel",
                 default_roles: Sequence[str] = ("system",),
                 engine: Optional[PolicyEngine] = None) -> None:
        self.engine = engine or load_policy(policy_config or {})
        self.default_policy = default_policy
        self.default_roles = tuple(default_roles)

    def decide(self, capability: str, *, resource_kind: str = "kernel",
               resource_value: Optional[str] = None,
               principal: Optional[Principal] = None,
               policy: Optional[str] = None) -> PolicyDecision:
        principal = principal or Principal(roles=self.default_roles)
        request = PolicyRequest(
            principal=principal,
            agent=AgentRef(agent_id="kernel", policy=policy or self.default_policy),
            tool=ToolRef(
                name=capability,
                capabilities=(capability,),
                actions=("execute",),
                environment="kernel",
                resource_kind=resource_kind,
                risk="low",
            ),
            action="execute",
            resource=Resource(resource_kind, resource_value or f"{resource_kind}:{capability}"),
        )
        return self.engine.decide(request)

    def require(self, capability: str, *, resource_kind: str = "kernel",
                resource_value: Optional[str] = None,
                principal: Optional[Principal] = None,
                policy: Optional[str] = None) -> PolicyDecision:
        decision = self.decide(
            capability, resource_kind=resource_kind,
            resource_value=resource_value, principal=principal, policy=policy)
        if not decision.allowed:
            raise KernelPolicyError(capability, decision)
        return decision

    # ------------------------------------------------------------ lifecycle
    def component_decision(self, action: str, component_id: str,
                           principal: Optional[Principal] = None) -> PolicyDecision:
        return self.decide(
            f"kernel.component.{action}",
            resource_value=f"kernel:{component_id}",
            principal=principal,
        )

    def require_component(self, action: str, component_id: str,
                          principal: Optional[Principal] = None) -> None:
        decision = self.component_decision(action, component_id, principal)
        if not decision.allowed:
            raise KernelPolicyError(
                f"kernel.component.{action}", decision)

    # ---------------------------------------------------------------- events
    def authorize_publish(self, event: Event) -> PolicyDecision:
        roles = tuple(getattr(event, "actor_roles", ()) or self.default_roles)
        return self.decide(
            f"event.publish.{event.type}",
            resource_kind="event",
            resource_value=f"event:{event.type}",
            principal=Principal(roles=roles or self.default_roles,
                                user_id=event.actor_user_id),
        )

    def authorize_subscribe(self, event_type: str,
                            component_id: str) -> PolicyDecision:
        return self.decide(
            f"event.subscribe.{event_type}",
            resource_kind="event",
            resource_value=f"event:{event_type}",
        )


class AllowAllEventAuthorizer:
    def authorize_publish(self, event: Event) -> PolicyDecision:
        return PolicyDecision(Decision.allow, "allowed", "test/allow")

    def authorize_subscribe(self, event_type: str,
                            component_id: str) -> PolicyDecision:
        return PolicyDecision(Decision.allow, "allowed", "test/allow")


class DenyAllEventAuthorizer:
    def authorize_publish(self, event: Event) -> PolicyDecision:
        return PolicyDecision(Decision.deny, "event publishing is disabled",
                              "test/deny")

    def authorize_subscribe(self, event_type: str,
                            component_id: str) -> PolicyDecision:
        return PolicyDecision(Decision.deny, "event subscription is disabled",
                              "test/deny")
