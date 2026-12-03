"""Workflow service component."""
from __future__ import annotations

from typing import Any

from vira.core.component import ComponentContext
from vira.core.component_manifest import Requirement
from vira.sdk import Capability, Manifest, ServiceComponent


class WorkflowService(ServiceComponent):
    manifest = Manifest(
        id="service.workflow",
        kind="workflow",
        version="1.0.0",
        provides=(Capability("workflow", version=1, kind="port"),),
        requires=(Requirement("agent.runtime", ">=1"),),
        permissions=("workflow.read", "workflow.write", "workflow.run"),
    )

    def __init__(self, agent_service) -> None:
        self.agent_service = agent_service
        self.engine = None

    async def start(self, ctx: ComponentContext) -> None:
        self.engine = self.agent_service.workflow_engine
        if self.engine is None:
            raise RuntimeError("agent workflow engine is not available")
        await super().start(ctx)
        ctx.services.provide("workflow", self, owner=ctx.component_id)

    async def create(self, workflow, user_id=None):
        return await self.engine.create(workflow, user_id)

    async def start_workflow(self, workflow_id: str):
        return await self.engine.start(workflow_id)

    async def resume(self, workflow_id: str, retry_failed: bool = False):
        return await self.engine.resume(workflow_id, retry_failed)

    async def resume_all(self) -> int:
        return await self.engine.resume_all()

    async def cancel(self, workflow_id: str) -> bool:
        return await self.engine.cancel(workflow_id)


def workflow_component(agent_service) -> WorkflowService:
    return WorkflowService(agent_service)
