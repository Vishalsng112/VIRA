"""Human-readable policy decisions for CLI, API and audit."""
from __future__ import annotations

from typing import List

from .types import PolicyDecision, PolicyRequest


def explain(decision: PolicyDecision, request: PolicyRequest) -> str:
    lines = [
        f"Decision: {decision.decision.value}",
        f"Reason: {decision.reason}",
        f"Rule: {decision.policy_id}",
        f"Agent: {request.agent.agent_id or '-'} (policy {request.agent.policy})",
        f"Tool: {request.tool.name}",
        f"Action: {request.action}",
        f"Environment: {request.tool.environment}",
        f"Resource: {request.resource.value}",
    ]
    if request.command_class:
        lines.append(f"Command class: {request.command_class}")
    if decision.obligations:
        lines.append("Obligations: " + ", ".join(
            item.kind for item in decision.obligations))
    return "\n".join(lines)


def explain_lines(decision: PolicyDecision, request: PolicyRequest) -> List[str]:
    return explain(decision, request).splitlines()
