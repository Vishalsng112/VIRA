"""Policy rule matching and authorization decisions."""

from __future__ import annotations

from fnmatch import fnmatch

from vira_server.core.contracts import Authorization, Decision
from vira_server.security.contracts import PolicyRequest, PolicyRule


class PolicyEngine:
    def __init__(
        self,
        rules: tuple[PolicyRule, ...] = (),
        default: Decision = Decision.DENY,
    ) -> None:
        self.rules = tuple(rules)
        self.default = default

    def authorize(self, request: PolicyRequest) -> Authorization:
        matches = [
            rule
            for rule in self.rules
            if rule.capability in (request.capability, "*")
            and fnmatch(request.resource, rule.resource_pattern)
        ]
        if not matches:
            return Authorization(
                decision=self.default,
                reason="no matching policy rule",
                rule_id="policy/default",
            )
        for rule in matches:
            if rule.effect == Decision.DENY.value:
                return Authorization(
                    decision=Decision.DENY,
                    reason=f"denied by {rule.rule_id}",
                    rule_id=rule.rule_id,
                )
        for rule in matches:
            if rule.effect == Decision.ASK.value:
                return Authorization(
                    decision=Decision.ASK,
                    reason=f"approval required by {rule.rule_id}",
                    rule_id=rule.rule_id,
                    obligations=["single_use_approval"],
                )
        return Authorization(
            decision=Decision.ALLOW,
            reason="allowed by policy",
            rule_id=matches[0].rule_id,
        )
