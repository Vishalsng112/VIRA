"""Agent architecture strategy selection."""

from __future__ import annotations

from vira_server.agent.contracts import AgentDefinition

STRATEGIES = ("direct", "react", "plan_execute", "review")


def normalize(definition: AgentDefinition) -> str:
    strategy = (definition.strategy or "react").strip().lower()
    if strategy == "auto":
        strategy = "plan_execute" if definition.max_steps > 5 else "react"
    if strategy not in STRATEGIES:
        return "react"
    return strategy


def build_plan(message: str, tools: tuple[str, ...] = ()) -> list[str]:
    plan = ["Understand the request"]
    if tools:
        plan.append("Select relevant tools")
    plan.append("Produce and verify the answer")
    if len(message) > 400:
        plan.insert(1, "Break the request into smaller steps")
    return plan
