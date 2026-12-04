"""Security policy, approval and grant contracts."""

from __future__ import annotations

import enum
from typing import Protocol, runtime_checkable

from vira_server.core.contracts import Authorization, StrictModel
from vira_server.identity.contracts import Principal


class PolicyRequest(StrictModel):
    principal: Principal
    action: str
    capability: str
    resource: str
    context: dict[str, str] = {}


class Approval(StrictModel):
    approval_id: str
    principal_id: str
    action: str
    capability: str = ""
    resource: str
    status: str = "pending"
    expires_at: str = ""


class Grant(StrictModel):
    grant_id: str
    principal_id: str
    capability: str
    resource_pattern: str
    expires_at: str = ""
    delegate: bool = False


class PolicyRule(StrictModel):
    rule_id: str
    effect: str
    capability: str
    resource_pattern: str = "*"


class PolicyCheckRequest(StrictModel):
    action: str
    capability: str
    resource: str
    context: dict[str, str] = {}


class ApprovalCreateRequest(StrictModel):
    action: str
    capability: str
    resource: str


class GrantCreateRequest(StrictModel):
    capability: str
    resource_pattern: str
    ttl_seconds: int = 0
    delegate: bool = False


class CommandRisk(str, enum.Enum):
    SAFE_READ = "safe_read"
    SAFE_WRITE = "safe_write"
    DESTRUCTIVE = "destructive"
    UNKNOWN = "unknown"


class CommandClassification(StrictModel):
    command: str
    risk: CommandRisk
    reason: str = ""


@runtime_checkable
class PolicyService(Protocol):
    def authorize(self, request: PolicyRequest) -> Authorization: ...

    def request_approval(self, request: PolicyRequest) -> Approval: ...

    def list_grants(self, principal_id: str) -> list[Grant]: ...
