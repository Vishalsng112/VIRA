"""Shared result types for agent loops."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class Step:
    kind: str                        # tool | unknown_tool | repeat | cancelled
    tool: str
    params: Dict[str, Any]
    observation: str
    ok: bool = True
    structured: Dict[str, Any] = field(default_factory=dict)
    mutates: bool = False
    verification: Optional[Dict[str, Any]] = None


@dataclass
class LoopResult:
    text: str
    steps: List[Step] = field(default_factory=list)
    stopped: str = "final"           # final | max_steps | budget | cancelled | error
    verification: Dict[str, Any] = field(default_factory=dict)

    @property
    def tool_calls(self) -> int:
        return sum(1 for s in self.steps if s.kind == "tool")


def tool_result_text(result: Any) -> str:
    content = getattr(result, "content", None)
    if content:
        return " ".join(getattr(item, "text", str(item)) for item in content)
    return str(result)
