"""Deterministic strategy selection for the ``auto`` mode."""

from __future__ import annotations

import re
from typing import Any, Sequence

from vira_server.agent.contracts import AgentDefinition, TaskRequest
from vira_server.core.contracts import StrictModel
from vira_server.tools.contracts import ToolMetadata

_TOKEN = re.compile(r"[a-z0-9_]{3,}")
_ATTACHMENT_MARKER = "[Attached file:"

_STOP = {
    "the", "and", "for", "with", "this", "that", "from", "into",
    "your", "you", "are", "can", "will", "please", "about", "then",
    "also", "have", "has", "was", "were", "how", "what", "when",
    "where", "which", "who", "why", "use", "using", "make",
}

_ACTION_VERBS = {
    "search", "find", "read", "write", "run", "execute", "query",
    "open", "fetch", "browse", "calculate", "compute", "schedule",
    "send", "email", "upload", "download", "list", "check", "lookup",
    "remind", "create", "update", "delete", "install", "deploy",
    "export", "import", "backup", "restore", "inspect", "analyze",
}

_HIGH_RISK = (
    "delete", "destroy", "drop", "rm -rf", "deploy", "publish",
    "production", "credential", "password", "secret", "sudo",
    "systemctl", "migrate", "restore", "overwrite", "truncate",
    "execute", "shell command",
)
_MEDIUM_RISK = (
    "write", "create", "update", "modify", "edit", "remove", "send",
    "email", "upload", "download", "schedule", "install", "backup",
    "database", "sql", "approval", "permission",
)


class SelectionSignals(StrictModel):
    """Inputs that drove an automatic strategy decision."""

    tool_need: bool = False
    complexity: str = "low"
    complexity_score: int = 0
    risk: str = "low"
    risk_score: int = 0
    domains: int = 0
    attachments: int = 0
    previous_failure: bool = False
    remaining_budget: int = 0
    matched_tools: tuple[str, ...] = ()


class SelectionDecision(StrictModel):
    """Resolved strategy and the reason for it."""

    strategy: str
    source: str = "auto"
    reason: str = ""
    signals: SelectionSignals


def _tokens(value: str) -> set[str]:
    return {
        token for token in _TOKEN.findall((value or "").lower())
        if token not in _STOP
    }


def _tool_matches(
    message: str,
    tools: Sequence[ToolMetadata],
) -> tuple[list[str], set[str]]:
    query = _tokens(message)
    matched: list[str] = []
    domains: set[str] = set()
    for tool in tools:
        corpus = _tokens(" ".join((
            tool.name,
            tool.title,
            tool.description,
            tool.when_to_use,
        )))
        if not query & corpus:
            continue
        matched.append(tool.name)
        domains.add(tool.name.split(".", 1)[0])
    return matched, domains


def _complexity(message: str) -> tuple[str, int]:
    text = message or ""
    score = 0
    if len(text) > 220:
        score += 1
    if len(text) > 600:
        score += 1
    if text.count("\n") >= 3:
        score += 1
    if len(re.findall(r"(?im)^\s*[-*]\s+", text)) >= 3:
        score += 1
    conjunctions = len(re.findall(
        r"\b(?:then|after|before|while|also|and then|followed by)\b",
        text.lower(),
    ))
    if conjunctions >= 2:
        score += 1
    if text.count("?") >= 2:
        score += 1
    if score >= 3:
        return "high", score
    if score >= 1:
        return "medium", score
    return "low", score


def _risk(message: str) -> tuple[str, int]:
    text = (message or "").lower()
    high = sum(1 for term in _HIGH_RISK if term in text)
    if high:
        return "high", high + 1
    medium = sum(1 for term in _MEDIUM_RISK if term in text)
    if medium:
        return "medium", medium
    return "low", 0


def _attachments(request: TaskRequest, message: str) -> int:
    metadata = request.metadata or {}
    value: Any = metadata.get("attachments", 0)
    if isinstance(value, (list, tuple, set)):
        count = len(value)
    elif isinstance(value, bool):
        count = int(value)
    elif isinstance(value, (int, float)):
        count = max(0, int(value))
    else:
        count = 1 if value else 0
    if _ATTACHMENT_MARKER in message:
        count = max(count, message.count(_ATTACHMENT_MARKER))
    return count


def _remaining_budget(definition: AgentDefinition, request: TaskRequest) -> int:
    value = (request.metadata or {}).get(
        "remaining_budget", definition.max_steps
    )
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return max(0, definition.max_steps)


def _previous_failure(request: TaskRequest, explicit: bool | None) -> bool:
    if explicit is not None:
        return explicit
    value = (request.metadata or {}).get("previous_failure", False)
    if isinstance(value, str):
        return value.lower() in {"1", "true", "yes", "failed"}
    return bool(value)


def select_strategy(
    definition: AgentDefinition,
    request: TaskRequest,
    tools: Sequence[ToolMetadata] = (),
    *,
    supervisor_available: bool = False,
    previous_failure: bool | None = None,
    remaining_budget: int | None = None,
) -> SelectionDecision:
    """Choose an explicit strategy or evaluate the ``auto`` signals."""

    message = request.message or ""
    matched, domains = _tool_matches(message, tools)
    tool_need = bool(matched) or bool(_tokens(message) & _ACTION_VERBS)
    complexity, complexity_score = _complexity(message)
    risk, risk_score = _risk(message)
    budget = (
        max(0, int(remaining_budget))
        if remaining_budget is not None
        else _remaining_budget(definition, request)
    )
    signals = SelectionSignals(
        tool_need=tool_need,
        complexity=complexity,
        complexity_score=complexity_score,
        risk=risk,
        risk_score=risk_score,
        domains=len(domains),
        attachments=_attachments(request, message),
        previous_failure=_previous_failure(request, previous_failure),
        remaining_budget=budget,
        matched_tools=tuple(matched[:8]),
    )

    requested = (definition.strategy or "react").strip().lower()
    if requested != "auto":
        return SelectionDecision(
            strategy=requested if requested else "react",
            source="explicit",
            reason=f"agent requested {requested}",
            signals=signals,
        )

    if budget <= 1:
        strategy = "react" if signals.tool_need else "direct"
        reason = "budget allows one model step"
    elif signals.previous_failure and budget >= 2:
        strategy = "reflexion"
        reason = "previous run failed"
    elif signals.attachments and budget >= 2:
        strategy = "review"
        reason = "attachments require verification"
    elif signals.risk == "high" and budget >= 2:
        strategy = "review"
        reason = "high-risk request requires verification"
    elif (
        supervisor_available
        and signals.domains >= 2
        and signals.complexity in {"medium", "high"}
        and budget >= 3
    ):
        strategy = "supervisor"
        reason = "multiple tool domains span specialist agents"
    elif signals.complexity == "high" or signals.domains >= 2:
        strategy = "plan_execute" if budget >= 3 else "react"
        reason = "complex or multi-domain task"
    elif signals.tool_need or signals.complexity == "medium":
        strategy = "react"
        reason = "tools or medium complexity require the tool loop"
    else:
        strategy = "direct"
        reason = "simple request without tool need"

    return SelectionDecision(
        strategy=strategy,
        source="auto",
        reason=reason,
        signals=signals,
    )
