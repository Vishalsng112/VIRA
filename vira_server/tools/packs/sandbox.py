"""Sandbox lifecycle and file tools."""

from __future__ import annotations

from vira_server.core.contracts import StrictModel
from vira_server.execution.contracts import (
    SandboxRef,
    WorkspaceFileContent,
    WorkspaceFileEntry,
)
from vira_server.tools.contracts import ToolContext, ToolMetadata, ToolPackManifest
from vira_server.tools.packs.context import PackServices, require_user, require_workspace
from vira_server.tools.tool import BaseTool


class CreateInput(StrictModel):
    pass


class CreateOutput(StrictModel):
    sandbox: SandboxRef


class CreateTool(BaseTool[CreateInput, CreateOutput]):
    metadata = ToolMetadata(
        name="sandbox.create",
        title="Create sandbox",
        description="Create an isolated sandbox for the current workspace.",
        when_to_use="Use before a sequence of sandbox file or command operations.",
        capabilities=("execution.manage",),
        actions=("write",),
    )
    input_model = CreateInput
    output_model = CreateOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: CreateInput, context: ToolContext) -> CreateOutput:
        sandbox = self.services.sandboxes.create(
            require_workspace(context),
            require_user(context),
        )
        return CreateOutput(sandbox=sandbox)


class StopInput(StrictModel):
    sandbox_id: str


class StopOutput(StrictModel):
    stopped: bool


class StopTool(BaseTool[StopInput, StopOutput]):
    metadata = ToolMetadata(
        name="sandbox.stop",
        title="Stop sandbox",
        description="Stop a sandbox created for a workspace.",
        when_to_use="Use when a sandbox is no longer needed.",
        capabilities=("execution.manage",),
        actions=("write",),
    )
    input_model = StopInput
    output_model = StopOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: StopInput, context: ToolContext) -> StopOutput:
        return StopOutput(stopped=self.services.sandboxes.stop(
            value.sandbox_id,
            require_user(context),
        ))


class ListInput(StrictModel):
    sandbox_id: str
    path: str = ""
    limit: int = 500


class ListOutput(StrictModel):
    entries: list[WorkspaceFileEntry]


class ListTool(BaseTool[ListInput, ListOutput]):
    metadata = ToolMetadata(
        name="sandbox.list",
        title="List sandbox files",
        description="List files in a sandbox.",
        when_to_use="Use to inspect sandbox contents.",
        capabilities=("execution.read",),
    )
    input_model = ListInput
    output_model = ListOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: ListInput, context: ToolContext) -> ListOutput:
        return ListOutput(entries=self.services.sandboxes.list_files(
            value.sandbox_id,
            require_user(context),
            value.path,
            value.limit,
        ))


class ReadInput(StrictModel):
    sandbox_id: str
    path: str
    max_bytes: int = 0


class ReadOutput(StrictModel):
    file: WorkspaceFileContent


class ReadTool(BaseTool[ReadInput, ReadOutput]):
    metadata = ToolMetadata(
        name="sandbox.read",
        title="Read sandbox file",
        description="Read a text file from a sandbox.",
        when_to_use="Use when the content of a sandbox file is needed.",
        capabilities=("execution.read",),
    )
    input_model = ReadInput
    output_model = ReadOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: ReadInput, context: ToolContext) -> ReadOutput:
        return ReadOutput(file=self.services.sandboxes.read_file(
            value.sandbox_id,
            require_user(context),
            value.path,
            value.max_bytes or None,
        ))


class WriteInput(StrictModel):
    sandbox_id: str
    path: str
    content: str


class WriteOutput(StrictModel):
    file: WorkspaceFileContent


class WriteTool(BaseTool[WriteInput, WriteOutput]):
    metadata = ToolMetadata(
        name="sandbox.write",
        title="Write sandbox file",
        description="Create or replace a text file in a sandbox.",
        when_to_use="Use when a sandbox file must be created or updated.",
        capabilities=("execution.write",),
        actions=("write",),
    )
    input_model = WriteInput
    output_model = WriteOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: WriteInput, context: ToolContext) -> WriteOutput:
        return WriteOutput(file=self.services.sandboxes.write_file(
            value.sandbox_id,
            require_user(context),
            value.path,
            value.content,
        ))


def tools(services: PackServices):
    return (
        CreateTool(services),
        StopTool(services),
        ListTool(services),
        ReadTool(services),
        WriteTool(services),
    )


MANIFEST = ToolPackManifest(
    pack_id="sandbox",
    title="Sandbox",
    description="Sandbox lifecycle and file tools.",
    tools=(
        "sandbox.create",
        "sandbox.stop",
        "sandbox.list",
        "sandbox.read",
        "sandbox.write",
    ),
    read_only_tools=("sandbox.list", "sandbox.read"),
)
