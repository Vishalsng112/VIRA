"""Paper-aligned agent design patterns.

This module is the stable public facade. The selection rules live in
:mod:`vira.agent.architecture_models`; the execution topologies live in
:mod:`vira.agent.architecture_agents`.
"""
from vira.agent.architecture_agents import (
    AdaptiveAgentSystem,
    ArchitectureAgent,
    CentralizedAgentSystem,
    DecentralizedAgentSystem,
    HybridAgentSystem,
    IndependentAgentSystem,
    SingleAgent,
)
from vira.agent.architecture_models import (
    ARCHITECTURE_PROFILES,
    DEBATE_PROMPT,
    ORCHESTRATOR_PROMPT,
    PLAN_TOOL,
    REVIEW_TOOL,
    SYNTHESIS_PROMPT,
    VALIDATION_PROMPT,
    WORKER_PROMPT,
    Architecture,
    ArchitectureRecommendation,
    TaskProfile,
    recommend_architecture,
)

__all__ = [
    "ARCHITECTURE_PROFILES",
    "AdaptiveAgentSystem",
    "Architecture",
    "ArchitectureAgent",
    "ArchitectureRecommendation",
    "CentralizedAgentSystem",
    "DEBATE_PROMPT",
    "DecentralizedAgentSystem",
    "HybridAgentSystem",
    "IndependentAgentSystem",
    "ORCHESTRATOR_PROMPT",
    "PLAN_TOOL",
    "REVIEW_TOOL",
    "SYNTHESIS_PROMPT",
    "SingleAgent",
    "TaskProfile",
    "VALIDATION_PROMPT",
    "WORKER_PROMPT",
    "recommend_architecture",
]
