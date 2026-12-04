"""Background knowledge/memory steward.

The curator is intentionally deterministic: it runs the consolidation pipeline
(contradiction resolution, expiration and promotion) instead of asking an LLM to
decide what becomes global knowledge. It can be scheduled like any other agent.
"""
from __future__ import annotations

from vira.agent.base_agent import BaseAgent, TaskRequest
from vira.knowledge import consolidation


class CuratorAgent(BaseAgent):
    name = "Curator"
    description = "Resolve contradictions and promote durable knowledge."
    role = "curator"

    def __init__(self, runtime=None, **config):
        super().__init__(
            self.name,
            description=self.description,
            runtime=runtime,
            agent_id=config.pop("agent_id", None),
            **config,
        )

    async def execute(self, request: TaskRequest):
        message = (request.message or "global").strip().lower()
        target_scope = message if message in {"global", "system"} else "global"
        summary = await consolidation.consolidate({
            "target_scope": target_scope,
            "promote": True,
            "resolve_contradictions": True,
        })
        response = (
            "Consolidation complete: "
            f"candidates={summary['candidates']} "
            f"promoted={summary['promoted']} "
            f"contradictions={summary['contradictions']} "
            f"expired={summary['expired']}"
        )
        return {"response": response, "consolidation": summary}
