"""Shell execution tools backed by sandboxes."""

from __future__ import annotations

from vira_server.core.contracts import StrictModel
from vira_server.execution.contracts import SandboxJob
from vira_server.tools.contracts import ToolContext, ToolMetadata, ToolPackManifest
from vira_server.tools.packs.context import PackServices, require_user, require_workspace
from vira_server.tools.tool import BaseTool


class RunInput(StrictModel):
    command: str


class RunOutput(StrictModel):
    job: SandboxJob


class RunTool(BaseTool[RunInput, RunOutput]):
    metadata = ToolMetadata(
        name="shell.run",
        title="Run shell command",
        description="Run a command in an isolated workspace sandbox.",
        when_to_use="Use for build, test or inspection commands in a workspace.",
        capabilities=("execution.run",),
        actions=("execute",),
        parallel_safe=False,
    )
    input_model = RunInput
    output_model = RunOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: RunInput, context: ToolContext) -> RunOutput:
        user_id = require_user(context)
        workspace_id = require_workspace(context)
        sandbox = self.services.sandboxes.create(workspace_id, user_id)
        try:
            job = await self.services.sandboxes.run(
                sandbox.sandbox_id,
                value.command,
                user_id,
            )
        finally:
            self.services.sandboxes.stop(sandbox.sandbox_id, user_id)
        return RunOutput(job=job)


class JobInput(StrictModel):
    command: str


class JobOutput(StrictModel):
    job: SandboxJob


class JobTool(BaseTool[JobInput, JobOutput]):
    metadata = ToolMetadata(
        name="shell.job",
        title="Start shell job",
        description="Start a background command in an isolated sandbox.",
        when_to_use="Use for long-running commands that should not block.",
        capabilities=("execution.run",),
        actions=("execute",),
        parallel_safe=False,
    )
    input_model = JobInput
    output_model = JobOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: JobInput, context: ToolContext) -> JobOutput:
        user_id = require_user(context)
        workspace_id = require_workspace(context)
        sandbox = self.services.sandboxes.create(workspace_id, user_id)
        job = await self.services.sandboxes.start(
            sandbox.sandbox_id,
            value.command,
            user_id,
        )
        return JobOutput(job=job)


def tools(services: PackServices):
    return (RunTool(services), JobTool(services))


MANIFEST = ToolPackManifest(
    pack_id="shell",
    title="Shell",
    description="Run foreground and background commands in sandboxes.",
    tools=("shell.run", "shell.job"),
)
