"""Canonical policy types shared by every enforcement point."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional, Tuple


class Decision(str, Enum):
    allow = "allow"
    ask = "ask"
    deny = "deny"


@dataclass(frozen=True)
class Principal:
    user_id: Optional[int] = None
    roles: Tuple[str, ...] = ()
    organization_id: Optional[str] = None


@dataclass(frozen=True)
class AgentRef:
    agent_id: Optional[str] = None
    policy: str = "default"


@dataclass(frozen=True)
class ToolRef:
    name: str
    capabilities: Tuple[str, ...] = ()
    actions: Tuple[str, ...] = ()
    environment: str = "host"
    resource_kind: str = "none"
    risk: str = "low"
    server: Optional[str] = None


@dataclass(frozen=True)
class Resource:
    kind: str
    value: str


@dataclass(frozen=True)
class PolicyRequest:
    principal: Principal
    agent: AgentRef
    tool: ToolRef
    action: str
    resource: Resource
    command_class: Optional[str] = None
    workspace_root: Optional[str] = None
    run_id: Optional[str] = None
    arguments: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Obligation:
    kind: str
    reason: str = ""


@dataclass(frozen=True)
class PolicyDecision:
    decision: Decision
    reason: str
    policy_id: str
    obligations: Tuple[Obligation, ...] = ()

    @property
    def allowed(self) -> bool:
        return self.decision is Decision.allow

    @property
    def needs_approval(self) -> bool:
        return self.decision is Decision.ask

    @property
    def denied(self) -> bool:
        return self.decision is Decision.deny


@dataclass(frozen=True)
class Rule:
    id: str
    effect: Decision
    match: Dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PolicySet:
    name: str
    rules: Tuple[Rule, ...] = ()
    default: Decision = Decision.deny
    grants: Tuple[str, ...] = ()
    expose: Tuple[str, ...] = ()
    scope: Tuple[str, ...] = ("*",)


MATCH_FIELDS = {
    "tool", "capability", "action", "environment", "resource",
    "command_class", "risk", "agent", "role",
}
