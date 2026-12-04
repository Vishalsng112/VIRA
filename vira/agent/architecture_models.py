"""Architecture profiles, task profiles and recommendation rules."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence


class Architecture(str, Enum):
    SINGLE = "single"
    INDEPENDENT = "independent"
    CENTRALIZED = "centralized"
    DECENTRALIZED = "decentralized"
    HYBRID = "hybrid"


#: Coordination characteristics measured in the paper (Table 2/Table 5).
#: ``overhead_pct`` is relative to a matched single-agent token budget and
#: ``error_amplification`` is the observed error factor versus single-agent.
ARCHITECTURE_PROFILES: Dict[Architecture, Dict[str, Any]] = {
    Architecture.SINGLE: {
        "label": "Single agent",
        "topology": "one reasoning locus",
        "coordination": "sequential",
        "llm_calls": "O(k)",
        "parallelism": 1,
        "overhead_pct": 0,
        "error_amplification": 1.0,
        "efficiency": 0.466,
        "summary": "Lowest overhead and no coordination tax; the safe default.",
    },
    Architecture.INDEPENDENT: {
        "label": "Independent agents",
        "topology": "parallel workers, synthesis only",
        "coordination": "synthesis",
        "llm_calls": "O(nk) + synthesis",
        "parallelism": "n",
        "overhead_pct": 58,
        "error_amplification": 17.2,
        "efficiency": 0.234,
        "summary": "Cheap parallelism, but mistakes propagate unchecked.",
    },
    Architecture.CENTRALIZED: {
        "label": "Centralized agents",
        "topology": "orchestrator + isolated workers",
        "coordination": "hierarchical",
        "llm_calls": "O(rnk) + orchestration",
        "parallelism": "n",
        "overhead_pct": 285,
        "error_amplification": 4.4,
        "summary": "Validation bottleneck contains errors; good for decomposable analysis.",
    },
    Architecture.DECENTRALIZED: {
        "label": "Decentralized agents",
        "topology": "peer-to-peer debate",
        "coordination": "consensus",
        "llm_calls": "O(dnk) + synthesis",
        "parallelism": "n",
        "overhead_pct": 263,
        "error_amplification": 7.8,
        "summary": "Parallel exploration and redundancy; useful for dynamic search.",
    },
    Architecture.HYBRID: {
        "label": "Hybrid agents",
        "topology": "orchestrator + peer review",
        "coordination": "hierarchical + lateral",
        "llm_calls": "O(rnk) + peer rounds",
        "parallelism": "n",
        "overhead_pct": 515,
        "error_amplification": 5.1,
        "efficiency": 0.074,
        "summary": "Most flexible and most expensive; reserve for high-value tasks.",
    },
}


@dataclass(frozen=True)
class TaskProfile:
    """Measurable task properties used by the architecture selector.

    Values are intentionally simple and caller-supplied. ``decomposability``
    and ``sequential_dependencies`` are in ``[0, 1]``; ``single_agent_baseline``
    is the expected single-agent accuracy in ``[0, 1]`` if known.
    """

    decomposability: float = 0.5
    sequential_dependencies: float = 0.5
    tool_count: int = 0
    single_agent_baseline: Optional[float] = None
    dynamic_environment: bool = False
    needs_peer_review: bool = False

    @classmethod
    def from_mapping(cls, value: Optional[Dict[str, Any]]) -> "TaskProfile":
        value = value or {}
        return cls(
            decomposability=_to_float(value.get("decomposability"), 0.5),
            sequential_dependencies=_to_float(
                value.get("sequential_dependencies"), 0.5),
            tool_count=max(0, _clamp_int(value.get("tool_count"), 0, 10000, 0)),
            single_agent_baseline=(
                _to_float(value["single_agent_baseline"], 0.0)
                if value.get("single_agent_baseline") is not None else None),
            dynamic_environment=bool(value.get("dynamic_environment", False)),
            needs_peer_review=bool(value.get("needs_peer_review", False)),
        )

    def normalized(self) -> "TaskProfile":
        clamp = lambda value: max(0.0, min(1.0, float(value)))
        baseline = self.single_agent_baseline
        return TaskProfile(
            decomposability=clamp(self.decomposability),
            sequential_dependencies=clamp(self.sequential_dependencies),
            tool_count=max(0, int(self.tool_count)),
            single_agent_baseline=(clamp(baseline) if baseline is not None else None),
            dynamic_environment=bool(self.dynamic_environment),
            needs_peer_review=bool(self.needs_peer_review),
        )


@dataclass(frozen=True)
class ArchitectureRecommendation:
    architecture: Architecture
    confidence: str
    reasons: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    profile: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "architecture": self.architecture.value,
            "confidence": self.confidence,
            "reasons": list(self.reasons),
            "warnings": list(self.warnings),
            "profile": dict(self.profile),
            "coordination": dict(ARCHITECTURE_PROFILES[self.architecture]),
        }


def recommend_architecture(task: TaskProfile) -> ArchitectureRecommendation:
    """Choose an architecture using the paper's quantitative rules.

    The order matters: sequential/non-decomposable tasks always select a single
    agent, and tool-heavy tasks may favour decentralized coordination even when
    the single-agent baseline is high (the paper's T=16 example).
    """
    task = task.normalized()
    profile = {
        "decomposability": task.decomposability,
        "sequential_dependencies": task.sequential_dependencies,
        "tool_count": task.tool_count,
        "single_agent_baseline": task.single_agent_baseline,
        "dynamic_environment": task.dynamic_environment,
        "needs_peer_review": task.needs_peer_review,
    }

    if task.sequential_dependencies >= 0.6 or task.decomposability <= 0.35:
        return ArchitectureRecommendation(
            Architecture.SINGLE, "strong",
            reasons=[
                "Sequential or non-decomposable tasks degrade under all tested "
                "multi-agent topologies (−39% to −70%).",
                "A single reasoning locus keeps the full task state in one context.",
            ],
            profile=profile,
        )

    if task.tool_count >= 12:
        return ArchitectureRecommendation(
            Architecture.DECENTRALIZED, "moderate",
            reasons=[
                "Tool-heavy tasks (T≥12) favour parallel exploration and redundancy.",
                "The paper's T=16 example selects decentralized coordination.",
            ],
            warnings=[
                "Coordination overhead is ~263% of a matched single-agent budget.",
            ],
            profile=profile,
        )

    if (task.single_agent_baseline is not None
            and task.single_agent_baseline >= 0.45):
        return ArchitectureRecommendation(
            Architecture.SINGLE, "strong",
            reasons=[
                "Single-agent accuracy is at or above the ~45% capability "
                "ceiling where coordination returns turn negative.",
                "Extra agents mostly add overhead at this baseline.",
            ],
            profile=profile,
        )

    if task.dynamic_environment and task.decomposability >= 0.5:
        return ArchitectureRecommendation(
            Architecture.DECENTRALIZED, "moderate",
            reasons=[
                "Dynamic environments reward parallel exploration and peer exchange.",
                "Decentralized coordination gained +9.2% on web navigation while "
                "centralized was roughly flat.",
            ],
            warnings=["Peer debate is iterative; bound rounds and total tokens."],
            profile=profile,
        )

    if task.needs_peer_review and task.decomposability >= 0.5:
        return ArchitectureRecommendation(
            Architecture.HYBRID, "moderate",
            reasons=[
                "The task needs orchestrated decomposition plus lateral review.",
                "Hybrid combines a validation bottleneck with peer exchange.",
            ],
            warnings=["Hybrid coordination is the most expensive tested topology (~515%)."],
            profile=profile,
        )

    if task.decomposability >= 0.55:
        return ArchitectureRecommendation(
            Architecture.CENTRALIZED, "moderate",
            reasons=[
                "Decomposable analysis benefits from an orchestrator that validates "
                "worker outputs before aggregation.",
                "Centralized coordination improved financial reasoning by +80.9%.",
            ],
            warnings=["Budget roughly 3× the single-agent token cost."],
            profile=profile,
        )

    return ArchitectureRecommendation(
        Architecture.SINGLE, "fallback",
        reasons=[
            "The profile does not show a clear multi-agent win.",
            "The paper's default is a single agent unless task structure justifies coordination.",
        ],
        profile=profile,
    )


WORKER_PROMPT = (
    "You are a focused worker in a {architecture} agent system. You do not see "
    "the other workers' reasoning. Produce a complete, self-contained answer for "
    "the task below. State assumptions and keep the answer concise.\n\n"
    "TASK:\n{task}"
)

ORCHESTRATOR_PROMPT = (
    "You are the orchestrator. Break the task into at most {max_subtasks} "
    "independent, non-overlapping subtasks that can be executed in parallel. "
    "If the task is inherently sequential, submit one subtask instead of forcing "
    "a split. Use the submit_plan tool.\n\nTASK:\n{task}"
)

VALIDATION_PROMPT = (
    "You are the orchestrator validating one worker result. Check relevance, "
    "completeness and obvious factual or logical errors. Use the submit_review "
    "tool. Set ok to false and put a corrected answer in revised only when the "
    "result is wrong or incomplete.\n\nTASK:\n{task}\n\nWORKER RESULT:\n{output}"
)

PLAN_TOOL = {
    "type": "function",
    "function": {
        "name": "submit_plan",
        "description": "Submit the ordered subtasks for the workers.",
        "parameters": {
            "type": "object",
            "properties": {
                "subtasks": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Independent subtasks; one item if the task is sequential.",
                }
            },
            "required": ["subtasks"],
        },
    },
}

REVIEW_TOOL = {
    "type": "function",
    "function": {
        "name": "submit_review",
        "description": "Submit the validation result for one worker answer.",
        "parameters": {
            "type": "object",
            "properties": {
                "ok": {"type": "boolean"},
                "issue": {"type": "string"},
                "revised": {"type": "string"},
            },
            "required": ["ok"],
        },
    },
}

DEBATE_PROMPT = (
    "You are peer {peer} of {total} in a decentralized debate (round {round}). "
    "Review the other peers' answers, correct mistakes, and merge useful "
    "evidence. Return your revised answer only.\n\nTASK:\n{task}\n\n"
    "PEER ANSWERS:\n{answers}"
)

SYNTHESIS_PROMPT = (
    "You are the final synthesizer for a {architecture} agent system. Merge the "
    "worker results into one accurate answer. Prefer claims supported by more "
    "than one worker, and briefly note unresolved disagreements. Do not add "
    "facts that are not supported by the results.\n\nTASK:\n{task}\n\n"
    "RESULTS:\n{results}"
)


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def _to_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _format_results(results: Sequence[Dict[str, Any]]) -> str:
    lines = []
    for item in results:
        label = item.get("role") or f"worker {item.get('index', '?')}"
        if item.get("error"):
            lines.append(f"[{label}] ERROR: {item['error']}")
        else:
            lines.append(f"[{label}]\n{item.get('output', '').strip()}")
    return "\n\n".join(lines) or "(no results)"
