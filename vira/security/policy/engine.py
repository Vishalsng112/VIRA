"""Ordered policy rule evaluation."""
from __future__ import annotations

from fnmatch import fnmatch
from typing import Dict, Iterable, Optional, Tuple

from .types import (
    AgentRef,
    Decision,
    Obligation,
    PolicyDecision,
    PolicyRequest,
    PolicySet,
    Rule,
)


def _matches(pattern: str, value: Optional[str]) -> bool:
    if pattern == "*":
        return True
    return bool(value) and fnmatch(str(value), pattern)


def _rule_matches(rule: Rule, request: PolicyRequest) -> bool:
    for field, pattern in rule.match.items():
        if field == "tool":
            if not (_matches(pattern, request.tool.name)
                    or _matches(pattern, request.tool.name.split(".")[-1])):
                return False
        elif field == "capability":
            if not any(_matches(pattern, item) for item in request.tool.capabilities):
                return False
        elif field == "action":
            if not _matches(pattern, request.action):
                return False
        elif field == "environment":
            if not _matches(pattern, request.tool.environment):
                return False
        elif field == "resource":
            if not (_matches(pattern, request.resource.value)
                    or _matches(pattern, request.resource.kind)):
                return False
        elif field == "command_class":
            if not _matches(pattern, request.command_class):
                return False
        elif field == "risk":
            if not _matches(pattern, request.tool.risk):
                return False
        elif field == "agent":
            if not (_matches(pattern, request.agent.agent_id)
                    or _matches(pattern, request.agent.policy)):
                return False
        elif field == "role":
            if not any(_matches(pattern, role) for role in request.principal.roles):
                return False
        else:
            return False
    return True


class PolicyEngine:
    """Evaluate requests with last-match-wins rules and a default decision."""

    def __init__(self, policies: Dict[str, PolicySet],
                 default_policy: str = "default",
                 roles: Optional[Dict[str, Tuple[str, ...]]] = None) -> None:
        self._policies = dict(policies)
        self.default_policy = default_policy
        self._roles = dict(roles or {})

    @property
    def policies(self) -> Dict[str, PolicySet]:
        return dict(self._policies)

    def policy(self, name: Optional[str]) -> Optional[PolicySet]:
        return self._policies.get(name or self.default_policy)

    def role_grants(self, roles: Iterable[str]) -> Tuple[str, ...]:
        grants = []
        for role in roles:
            grants.extend(self._roles.get(role, ()))
        return tuple(dict.fromkeys(grants))

    def visible(self, policy_name: Optional[str],
                names: Iterable[str]) -> list[str]:
        policy = self.policy(policy_name)
        patterns = policy.expose if policy and policy.expose else ("*",)
        return [
            name for name in names
            if any(_matches(pattern, name) for pattern in patterns)
        ]

    def _granted(self, policy: PolicySet, roles: Iterable[str],
                 capabilities: Tuple[str, ...]) -> bool:
        needed = capabilities or ("tool",)
        role_grants = self.role_grants(roles)
        policy_grants = policy.grants
        role_ok = any(_matches(pattern, cap)
                      for pattern in role_grants for cap in needed)
        policy_ok = any(_matches(pattern, cap)
                        for pattern in policy_grants for cap in needed)
        return role_ok and policy_ok

    def decide(self, request: PolicyRequest) -> PolicyDecision:
        policy = self.policy(request.agent.policy) or self.policy(None)
        if policy is None:
            return PolicyDecision(
                Decision.deny,
                f"No policy is configured for agent '{request.agent.policy}'.",
                "policy/missing",
            )
        if not self._granted(policy, request.principal.roles,
                             request.tool.capabilities):
            return PolicyDecision(
                Decision.deny,
                f"Role or agent grant missing for "
                f"{', '.join(request.tool.capabilities) or request.tool.name}.",
                f"{policy.name}/grant",
            )
        if not any(_matches(pattern, request.resource.value)
                   or _matches(pattern, request.resource.kind)
                   for pattern in (policy.scope or ("*",))):
            return PolicyDecision(
                Decision.deny,
                f"Resource '{request.resource.value}' is outside the policy scope.",
                f"{policy.name}/scope",
            )
        decision = policy.default
        rule_id = f"{policy.name}/default"
        reason = ""
        for rule in policy.rules:
            if _rule_matches(rule, request):
                decision = rule.effect
                rule_id = f"{policy.name}/{rule.id}"
                reason = _reason(rule, request)
        if decision is Decision.ask:
            return PolicyDecision(
                decision, reason or "This call requires approval.",
                rule_id, (Obligation("single_use_approval", reason),))
        return PolicyDecision(decision, reason or _default_reason(decision), rule_id)


def _reason(rule: Rule, request: PolicyRequest) -> str:
    target = request.tool.name
    if request.tool.capabilities:
        target = f"{target} ({', '.join(request.tool.capabilities)})"
    return f"{target} matched policy rule '{rule.id}'."


def _default_reason(decision: Decision) -> str:
    if decision is Decision.allow:
        return "Allowed by policy."
    if decision is Decision.ask:
        return "This call requires approval."
    return "Denied by policy."
