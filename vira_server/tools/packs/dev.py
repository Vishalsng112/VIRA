"""Unified workspace development environment tools."""

from __future__ import annotations

from vira_server.core.contracts import NotFoundError, StrictModel
from vira_server.execution.contracts import (
    SandboxJob,
    SandboxRef,
    WorkspaceFileContent,
    WorkspaceFileEntry,
    WorkspaceSnapshot,
)
from vira_server.tools.contracts import (
    ToolContext,
    ToolEffect,
    ToolMetadata,
    ToolPackManifest,
)
from vira_server.tools.packs.context import PackServices, require_user, require_workspace
from vira_server.tools.tool import BaseTool


def workspace_path(path: str) -> str:
    value = (path or "").strip()
    if value in {"/workspace", "workspace"}:
        return ""
    for prefix in ("/workspace/", "workspace/"):
        if value.startswith(prefix):
            return value[len(prefix):]
    if value.startswith("/"):
        raise ValueError("path must be inside /workspace")
    return value


class ExecInput(StrictModel):
    command: str


class ExecOutput(StrictModel):
    job: SandboxJob


class ExecTool(BaseTool[ExecInput, ExecOutput]):
    metadata = ToolMetadata(
        name="dev.exec",
        title="Run a development command",
        description=(
            "Run any Linux command in the workspace's persistent container. "
            "The workspace is mounted at /workspace. Use this for ls, cat, rm, "
            "python, pip, npm, git, builds, tests and other development tasks."
        ),
        when_to_use="Use for any command or development task in the workspace.",
        capabilities=("execution.run",),
        actions=("execute",),
        parallel_safe=False,
    )
    input_model = ExecInput
    output_model = ExecOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: ExecInput, context: ToolContext) -> ExecOutput:
        user_id = require_user(context)
        workspace_id = require_workspace(context)
        environment = self.services.sandboxes.create(workspace_id, user_id)
        job = await self.services.sandboxes.run(
            environment.sandbox_id,
            value.command,
            user_id,
        )
        return ExecOutput(job=job)


class ReadInput(StrictModel):
    path: str
    max_bytes: int = 0


class ReadOutput(StrictModel):
    file: WorkspaceFileContent


class ReadTool(BaseTool[ReadInput, ReadOutput]):
    metadata = ToolMetadata(
        name="dev.read",
        title="Read a workspace file",
        description=(
            "Read a text file from /workspace, the same directory used by dev.exec."
        ),
        when_to_use="Use instead of cat when the file content is needed.",
        capabilities=("workspace.read",),
    )
    input_model = ReadInput
    output_model = ReadOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: ReadInput, context: ToolContext) -> ReadOutput:
        content = self.services.workspaces.read_file(
            require_workspace(context),
            require_user(context),
            workspace_path(value.path),
            value.max_bytes or None,
        )
        return ReadOutput(file=content)


class WriteInput(StrictModel):
    path: str
    content: str


class WriteOutput(StrictModel):
    file: WorkspaceFileContent


class WriteTool(BaseTool[WriteInput, WriteOutput]):
    metadata = ToolMetadata(
        name="dev.write",
        title="Write a workspace file",
        description=(
            "Create or replace a text file in /workspace, the same directory "
            "used by dev.exec."
        ),
        when_to_use="Use instead of shell redirection when writing file content.",
        capabilities=("workspace.write",),
        actions=("write",),
    )
    input_model = WriteInput
    output_model = WriteOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    def effect_target(self, arguments: dict, context: ToolContext) -> str:
        return str(arguments.get("path") or "")

    def effect_snapshot(self, arguments: dict, context: ToolContext) -> dict:
        workspace_id = require_workspace(context)
        user_id = require_user(context)
        path = workspace_path(str(arguments.get("path") or ""))
        try:
            existing = self.services.workspaces.read_file(
                workspace_id, user_id, path)
            return {
                "path": path,
                "workspace_id": workspace_id,
                "exists": True,
                "content": existing.content,
                "reversible": True,
            }
        except NotFoundError:
            return {
                "path": path,
                "workspace_id": workspace_id,
                "exists": False,
                "content": "",
                "reversible": True,
            }

    def effect_undo(self, effect: ToolEffect, context: ToolContext) -> bool:
        before = effect.before_state
        path = str(before.get("path") or effect.target or "")
        if not path:
            return False
        workspace_id = str(
            before.get("workspace_id") or require_workspace(context))
        user_id = require_user(context)
        if before.get("exists"):
            self.services.workspaces.write_file(
                workspace_id, user_id, path,
                str(before.get("content") or ""),
            )
        else:
            self.services.workspaces.delete_file(
                workspace_id, user_id, path)
        return True

    async def execute(self, value: WriteInput, context: ToolContext) -> WriteOutput:
        content = self.services.workspaces.write_file(
            require_workspace(context),
            require_user(context),
            workspace_path(value.path),
            value.content,
        )
        return WriteOutput(file=content)


class ListInput(StrictModel):
    path: str = ""
    limit: int = 500


class ListOutput(StrictModel):
    entries: list[WorkspaceFileEntry]


class ListTool(BaseTool[ListInput, ListOutput]):
    metadata = ToolMetadata(
        name="dev.list",
        title="List workspace files",
        description="List files and directories under /workspace.",
        when_to_use="Use to inspect the workspace before reading or editing.",
        capabilities=("workspace.read",),
    )
    input_model = ListInput
    output_model = ListOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: ListInput, context: ToolContext) -> ListOutput:
        entries = self.services.workspaces.list_files(
            require_workspace(context),
            require_user(context),
            workspace_path(value.path),
            value.limit,
        )
        return ListOutput(entries=entries)


class SnapshotInput(StrictModel):
    label: str = ""


class SnapshotOutput(StrictModel):
    snapshot: WorkspaceSnapshot


class SnapshotTool(BaseTool[SnapshotInput, SnapshotOutput]):
    metadata = ToolMetadata(
        name="dev.snapshot",
        title="Snapshot the workspace",
        description=(
            "Create a restorable snapshot of the current /workspace files."
        ),
        when_to_use="Use before risky changes or destructive commands.",
        capabilities=("workspace.write",),
        actions=("write",),
    )
    input_model = SnapshotInput
    output_model = SnapshotOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: SnapshotInput, context: ToolContext) -> SnapshotOutput:
        return SnapshotOutput(snapshot=self.services.workspaces.snapshot(
            require_workspace(context),
            require_user(context),
            value.label,
        ))


class RestoreInput(StrictModel):
    snapshot_id: str


class RestoreOutput(StrictModel):
    restored: bool


class RestoreTool(BaseTool[RestoreInput, RestoreOutput]):
    metadata = ToolMetadata(
        name="dev.restore",
        title="Restore a workspace snapshot",
        description=(
            "Restore /workspace from a snapshot. A pre-restore snapshot is "
            "created automatically."
        ),
        when_to_use="Use to recover files after a destructive command.",
        capabilities=("execution.manage",),
        actions=("write",),
    )
    input_model = RestoreInput
    output_model = RestoreOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: RestoreInput, context: ToolContext) -> RestoreOutput:
        return RestoreOutput(restored=self.services.workspaces.restore_snapshot(
            value.snapshot_id,
            require_user(context),
        ))


class ResetInput(StrictModel):
    pass


class ResetOutput(StrictModel):
    sandbox: SandboxRef


class ResetTool(BaseTool[ResetInput, ResetOutput]):
    metadata = ToolMetadata(
        name="dev.reset",
        title="Reset the development environment",
        description=(
            "Recreate the workspace container. Files in /workspace are preserved; "
            "installed system packages and container-local state are discarded."
        ),
        when_to_use="Use when the environment is broken or needs a clean runtime.",
        capabilities=("execution.manage",),
        actions=("write",),
    )
    input_model = ResetInput
    output_model = ResetOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: ResetInput, context: ToolContext) -> ResetOutput:
        user_id = require_user(context)
        workspace_id = require_workspace(context)
        existing = self.services.sandboxes.create(workspace_id, user_id)
        return ResetOutput(
            sandbox=self.services.sandboxes.reset(existing.sandbox_id, user_id)
        )


def tools(services: PackServices):
    return (
        ExecTool(services),
        ReadTool(services),
        WriteTool(services),
        ListTool(services),
        SnapshotTool(services),
        RestoreTool(services),
        ResetTool(services),
    )


MANIFEST = ToolPackManifest(
    pack_id="dev",
    title="Development environment",
    description="One persistent workspace-rooted development environment.",
    tools=(
        "dev.exec", "dev.read", "dev.write", "dev.list",
        "dev.snapshot", "dev.restore", "dev.reset",
    ),
    read_only_tools=("dev.read", "dev.list"),
)
