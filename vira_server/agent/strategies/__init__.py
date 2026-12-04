"""Agent strategy registry and selection."""

from __future__ import annotations

from vira_server.agent.contracts import AgentDefinition
from vira_server.agent.strategies.strategy import Strategy, ToolLoopStrategy
from vira_server.agent.strategies.direct import DirectStrategy
from vira_server.agent.strategies.plan_execute import PlanExecuteStrategy
from vira_server.agent.strategies.planning import build_plan
from vira_server.agent.strategies.react import ReactStrategy
from vira_server.agent.strategies.reflexion import ReflexionStrategy
from vira_server.agent.strategies.review import ReviewStrategy
from vira_server.agent.strategies.supervisor import SupervisorStrategy

STRATEGIES = ("direct", "react", "plan_execute", "review", "reflexion", "supervisor")

_REGISTRY: dict[str, type[Strategy]] = {
    "direct": DirectStrategy,
    "react": ReactStrategy,
    "plan_execute": PlanExecuteStrategy,
    "review": ReviewStrategy,
    "reflexion": ReflexionStrategy,
    "supervisor": SupervisorStrategy,
}


def normalize(definition: AgentDefinition) -> str:
    strategy = (definition.strategy or "react").strip().lower()
    if strategy == "auto":
        strategy = "plan_execute" if definition.max_steps > 5 else "react"
    if strategy not in _REGISTRY:
        return "react"
    return strategy


def resolve_name(name: str) -> Strategy:
    return _REGISTRY[name if name in _REGISTRY else "react"]()


def resolve(definition: AgentDefinition) -> Strategy:
    return _REGISTRY[normalize(definition)]()


__all__ = [
    "STRATEGIES",
    "DirectStrategy",
    "PlanExecuteStrategy",
    "ReactStrategy",
    "ReflexionStrategy",
    "ReviewStrategy",
    "Strategy",
    "SupervisorStrategy",
    "ToolLoopStrategy",
    "build_plan",
    "normalize",
    "resolve",
    "resolve_name",
]
