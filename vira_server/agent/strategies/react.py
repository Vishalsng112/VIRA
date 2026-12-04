"""ReAct-style tool loop."""

from __future__ import annotations

from vira_server.agent.strategies.strategy import ToolLoopStrategy


class ReactStrategy(ToolLoopStrategy):
    name = "react"
