"""Deterministic subagent routing."""

from __future__ import annotations

import re
from dataclasses import dataclass

from vira_server.agent.contracts import AgentDefinition, AgentMode
from vira_server.tools.contracts import ToolMetadata

_TOKEN = re.compile(r"[a-z0-9]{3,}")
_STOP = {
    "the", "and", "for", "with", "this", "that", "from", "into",
    "your", "you", "are", "can", "will", "please", "about",
}


@dataclass(frozen=True)
class Candidate:
    definition: AgentDefinition
    score: int
    reason: str


def _tokens(value: str) -> set[str]:
    return {
        token for token in _TOKEN.findall((value or "").lower())
        if token not in _STOP
    }


def select(
    current: AgentDefinition,
    request: str,
    definitions: list[AgentDefinition],
    tools: tuple[ToolMetadata, ...] = (),
    limit: int = 4,
) -> list[Candidate]:
    query = _tokens(request)
    if not query:
        return []
    tool_terms: dict[str, set[str]] = {
        tool.name: _tokens(tool.name + " " + tool.description)
        for tool in tools
    }
    candidates = []
    for definition in definitions:
        if definition.name == current.name:
            continue
        if definition.mode not in (AgentMode.SUBAGENT, AgentMode.ALL):
            continue
        if definition.hidden or definition.strategy == "supervisor":
            continue
        corpus = _tokens(
            " ".join((
                definition.name,
                definition.description,
                definition.prompt,
                " ".join(definition.tools),
            ))
        )
        for tool in definition.tools:
            corpus |= tool_terms.get(tool, set())
        matches = sorted(query & corpus)
        name_hit = definition.name.lower() in request.lower()
        score = len(matches) + (4 if name_hit else 0)
        if score <= 0:
            continue
        reason = "name" if name_hit else ", ".join(matches[:5])
        candidates.append(Candidate(definition, score, reason))
    candidates.sort(key=lambda item: (-item.score, item.definition.name))
    return candidates[:max(1, limit)]
