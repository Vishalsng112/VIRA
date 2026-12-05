"""Security application service for policy, approvals and grants."""

from __future__ import annotations

from vira_server.core.contracts import Authorization, Decision
from vira_server.security.contracts import Approval, Grant, PolicyRequest
from vira_server.security.policy import PolicyEngine
from vira_server.security.store import (
    ApprovalStore,
    GrantStore,
    PolicyRuleStore,
    principal_id,
)


class SecurityService:
    def __init__(
        self,
        engine: PolicyEngine,
        approvals: ApprovalStore,
        grants: GrantStore,
        rules: PolicyRuleStore | None = None,
        approval_ttl_seconds: int = 1800,
    ) -> None:
        self.engine = engine
        self.approvals = approvals
        self.grants = grants
        self.rules = rules
        self.approval_ttl_seconds = approval_ttl_seconds

    def engine_rules(self):
        stored = self.rules.list_rules() if self.rules is not None else ()
        return self.engine.rules + tuple(stored)

    def authorize(self, request: PolicyRequest) -> Authorization:
        engine = self.engine
        if self.rules is not None:
            from vira_server.security.policy import PolicyEngine

            engine = PolicyEngine(self.engine_rules(), self.engine.default)
        decision = engine.authorize(request)
        if decision.decision is Decision.ASK:
            owner = principal_id(request.principal)
            if self.grants.allows(owner, request.capability, request.resource):
                return Authorization(
                    decision=Decision.ALLOW,
                    reason="covered by active grant",
                    rule_id=decision.rule_id,
                )
        return decision

    def request_approval(self, request: PolicyRequest) -> Approval:
        return self.approvals.create(
            request,
            ttl_seconds=self.approval_ttl_seconds,
        )

    def approve(self, approval_id: str) -> bool:
        return self.approvals.approve(approval_id)

    def deny(self, approval_id: str) -> bool:
        return self.approvals.deny(approval_id)

    def get_approval(self, approval_id: str) -> Approval | None:
        return self.approvals.get(approval_id)

    def consume(self, approval_id: str) -> bool:
        return self.approvals.consume(approval_id)

    def consume_approval(self, approval_id: str, request: PolicyRequest) -> bool:
        approval = self.approvals.get(approval_id)
        if approval is None or approval.status != "approved":
            return False
        if approval.principal_id != principal_id(request.principal):
            return False
        if approval.action != request.action or approval.resource != request.resource:
            return False
        if approval.capability and approval.capability != request.capability:
            return False
        return self.approvals.consume(approval_id)

    def list_approvals(self, owner: str) -> list[Approval]:
        return self.approvals.list_for_principal(owner)

    def delete_user_data(self, user_id: int) -> dict[str, int]:
        owner = f"user:{user_id}"
        return {
            "approvals": self.approvals.delete_for_principal(owner),
            "grants": self.grants.delete_for_principal(owner),
        }

    def list_grants(self, owner: str) -> list[Grant]:
        return self.grants.list_for_principal(owner)

    def revoke_grant(self, grant_id: str, owner: str | None = None) -> bool:
        return self.grants.revoke(grant_id, owner)

    def add_rule(self, rule) -> None:
        if self.rules is not None:
            self.rules.upsert(rule)

    def list_rules(self):
        return self.rules.list_rules() if self.rules is not None else []

    def delete_rule(self, rule_id: str) -> bool:
        return self.rules.delete(rule_id) if self.rules is not None else False

    def add_grant(
        self,
        owner: str,
        capability: str,
        resource_pattern: str,
        *,
        ttl_seconds: int = 0,
        delegate: bool = False,
    ) -> Grant:
        return self.grants.create(
            owner,
            capability,
            resource_pattern,
            ttl_seconds=ttl_seconds,
            delegate=delegate,
        )
