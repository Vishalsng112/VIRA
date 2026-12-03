"""Narrow sandbox tool surface.

Each tool exposes one sandbox verb. The former ``workspace.sandbox`` tool
selected the verb with an ``operation`` field; these tools make the verb the
tool name instead.
"""
from __future__ import annotations

from typing import Any, ClassVar, Dict, List, Optional

from pydantic import Field

from vira.tools.packs.outputs import JsonOutput
from vira.tools.core.contract import (
    BaseTool,
    StrictModel,
    ToolContext,
    ToolError,
    ToolPermission,
    ToolSideEffects,
)
from vira.tools.packs.sandbox.manager import sandbox_manager
from vira.tools.packs.workspace.sandbox import SandboxTool


def _error_code(exc: BaseException) -> str:
    if isinstance(exc, FileNotFoundError):
        return "not_found"
    if isinstance(exc, PermissionError):
        return "permission_denied"
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, ValueError):
        return "invalid_arguments"
    return "sandbox_failed"


class SandboxRefInput(StrictModel):
    sandbox_id: Optional[str] = Field(
        default=None,
        description="Sandbox to reuse; omitting it reuses or creates the current one.",
    )


class SandboxPathInput(SandboxRefInput):
    path: str = Field(min_length=1)


class SandboxReadInput(SandboxPathInput):
    offset: int = Field(default=0, ge=0)
    limit: Optional[int] = Field(default=None, ge=1)


class SandboxWriteInput(SandboxPathInput):
    content: str = ""
    append: bool = False


class SandboxWriteManyInput(SandboxRefInput):
    files: Dict[str, str] = Field(min_length=1)


class SandboxListInput(SandboxRefInput):
    path: str = ""
    recursive: bool = True
    max_results: int = Field(default=500, ge=1, le=5_000)


class SandboxSearchInput(SandboxRefInput):
    pattern: str = Field(min_length=1)
    path: str = ""
    glob: str = "*"
    case_sensitive: bool = False
    max_results: int = Field(default=100, ge=1, le=1_000)


class SandboxDeleteInput(SandboxPathInput):
    recursive: bool = False


class SandboxMoveInput(SandboxRefInput):
    source: str = Field(min_length=1)
    destination: str = Field(min_length=1)
    overwrite: bool = False


class SandboxCopyInput(SandboxMoveInput):
    pass


class SandboxInstallInput(SandboxRefInput):
    packages: List[str] = Field(min_length=1)
    package_manager: str = "auto"


class SandboxCreateInput(StrictModel):
    name: Optional[str] = None
    workspace: Optional[str] = None
    policy: Optional[Dict[str, Any]] = None


class SandboxUpdateInput(SandboxRefInput):
    policy: Dict[str, Any] = Field(min_length=1)


class SandboxArchiveInput(SandboxRefInput):
    include_dependencies: bool = False


class SandboxRestoreInput(StrictModel):
    archive_path: str = Field(min_length=1)
    policy: Optional[Dict[str, Any]] = None
    name: Optional[str] = None


class SandboxJobKillInput(StrictModel):
    job_id: str = Field(min_length=1)


class SandboxEmptyInput(StrictModel):
    pass


class _SandboxTool(BaseTool):
    namespace = "sandbox"
    category = "sandbox"
    tags = ("sandbox", "workspace", "files")
    output_model = JsonOutput
    environment = "sandbox"
    resource_kind = "path"
    timeout_seconds = 120
    operation: ClassVar[str] = ""

    def __init__(self, manager=None) -> None:
        self.manager = manager

    async def run(self, params: StrictModel,
                  context: ToolContext) -> JsonOutput:
        helper = SandboxTool(self.manager or sandbox_manager())
        kwargs = params.model_dump(exclude_none=True)
        kwargs.update({
            "user_id": context.user_id,
            "workspace": context.workspace_root,
            "run_id": context.run_id,
        })
        if self.operation == "delete" and not kwargs.get("sandbox_id"):
            kwargs["sandbox_id"] = await helper._sandbox_id(
                context.agent_id or "agent", kwargs)
        try:
            result = await helper._dispatch(
                self.operation, context.agent_id or "agent", kwargs)
        except (ValueError, PermissionError, FileNotFoundError, TimeoutError,
                RuntimeError, OSError) as exc:
            raise ToolError(
                _error_code(exc), str(exc),
                retryable=isinstance(exc, TimeoutError),
            ) from exc
        payload = result.payload
        if result.is_error:
            raise ToolError(
                str(payload.get("error_code") or "sandbox_failed"),
                str(payload.get("error") or "Sandbox operation failed."),
                details=payload,
            )
        return JsonOutput(payload=payload)


class SandboxReadTool(_SandboxTool):
    name = "read"
    title = "Read a sandbox file"
    description = "Read a text file inside the sandbox workspace."
    when_to_use = "Use before editing when the existing sandbox content matters."
    when_not_to_use = "Do not use for host workspace files; use workspace.read_file."
    tags = ("sandbox", "read", "file")
    aliases = ("read_file", "cat")
    side_effects = ToolSideEffects.read
    permissions = ToolPermission(actions=["read"])
    capabilities = ("filesystem.read",)
    risk = "low"
    idempotent = True
    operation = "read"
    input_model = SandboxReadInput


class SandboxWriteTool(_SandboxTool):
    name = "write"
    title = "Write a sandbox file"
    description = "Create or replace one text file in the sandbox workspace."
    when_to_use = "Use to create or overwrite sandbox files; parents are created."
    when_not_to_use = "Prefer sandbox.edit for a focused change to an existing file."
    tags = ("sandbox", "write", "file")
    aliases = ("write_file",)
    side_effects = ToolSideEffects.write
    permissions = ToolPermission(actions=["write"])
    capabilities = ("filesystem.write",)
    risk = "medium"
    idempotent = False
    operation = "write"
    input_model = SandboxWriteInput


class SandboxWriteManyTool(_SandboxTool):
    name = "write_many"
    title = "Write many sandbox files"
    description = "Create or replace several sandbox files in one call."
    when_to_use = "Use to create a small project or several related files at once."
    when_not_to_use = "Do not use for a single file; use sandbox.write."
    tags = ("sandbox", "write", "files")
    aliases = ("write_files",)
    side_effects = ToolSideEffects.write
    permissions = ToolPermission(actions=["write"])
    capabilities = ("filesystem.write",)
    risk = "medium"
    idempotent = False
    operation = "write_many"
    input_model = SandboxWriteManyInput


class SandboxListTool(_SandboxTool):
    name = "list"
    title = "List sandbox files"
    description = "List files and directories inside the sandbox workspace."
    when_to_use = "Use to inspect the sandbox tree before reading or writing."
    when_not_to_use = "Do not use for host files; use workspace.list_directory."
    tags = ("sandbox", "list", "directory")
    aliases = ("list_directory", "ls")
    side_effects = ToolSideEffects.read
    permissions = ToolPermission(actions=["read"])
    capabilities = ("filesystem.read",)
    risk = "low"
    idempotent = True
    operation = "list"
    input_model = SandboxListInput


class SandboxSearchTool(_SandboxTool):
    name = "search"
    title = "Search sandbox files"
    description = "Search file contents inside the sandbox workspace."
    when_to_use = "Use to find text or symbols without reading every file."
    when_not_to_use = "Do not use for host files; use workspace.search_files."
    tags = ("sandbox", "search", "grep")
    aliases = ("search_files", "grep")
    side_effects = ToolSideEffects.read
    permissions = ToolPermission(actions=["read"])
    capabilities = ("filesystem.read",)
    risk = "low"
    idempotent = True
    operation = "search"
    input_model = SandboxSearchInput


class SandboxStatTool(_SandboxTool):
    name = "stat"
    title = "Stat a sandbox path"
    description = "Return metadata for one path in the sandbox workspace."
    when_to_use = "Use when size, type or timestamps matter."
    when_not_to_use = "Do not use to read content; use sandbox.read."
    tags = ("sandbox", "stat", "metadata")
    side_effects = ToolSideEffects.read
    permissions = ToolPermission(actions=["read"])
    capabilities = ("filesystem.read",)
    risk = "low"
    idempotent = True
    operation = "stat"
    input_model = SandboxPathInput


class SandboxDeleteTool(_SandboxTool):
    name = "delete"
    title = "Delete a sandbox path"
    description = "Delete one file or directory inside the sandbox workspace."
    when_to_use = "Use to remove a sandbox file or directory."
    when_not_to_use = "Do not use for host files; use the host workspace tools."
    tags = ("sandbox", "delete", "remove")
    aliases = ("delete_file", "rm")
    side_effects = ToolSideEffects.write
    permissions = ToolPermission(actions=["write"])
    capabilities = ("filesystem.write",)
    risk = "high"
    idempotent = False
    operation = "delete_file"
    input_model = SandboxDeleteInput


class SandboxMoveTool(_SandboxTool):
    name = "move"
    title = "Move a sandbox path"
    description = "Move or rename one path inside the sandbox workspace."
    when_to_use = "Use to rename or relocate sandbox files."
    when_not_to_use = "Do not use for host files."
    tags = ("sandbox", "move", "rename")
    aliases = ("rename",)
    side_effects = ToolSideEffects.write
    permissions = ToolPermission(actions=["write"])
    capabilities = ("filesystem.write",)
    risk = "medium"
    idempotent = False
    operation = "move"
    input_model = SandboxMoveInput


class SandboxCopyTool(_SandboxTool):
    name = "copy"
    title = "Copy a sandbox path"
    description = "Copy one path inside the sandbox workspace."
    when_to_use = "Use to duplicate sandbox files."
    when_not_to_use = "Do not use for host files."
    tags = ("sandbox", "copy", "duplicate")
    side_effects = ToolSideEffects.write
    permissions = ToolPermission(actions=["write"])
    capabilities = ("filesystem.write",)
    risk = "medium"
    idempotent = False
    operation = "copy"
    input_model = SandboxCopyInput


class SandboxInstallTool(_SandboxTool):
    name = "install"
    title = "Install sandbox packages"
    description = "Install packages into the sandbox environment."
    when_to_use = "Use when a command needs a package that is not installed."
    when_not_to_use = "Do not use for host package installation."
    tags = ("sandbox", "install", "package")
    side_effects = ToolSideEffects.execute
    permissions = ToolPermission(actions=["execute"])
    capabilities = ("process.execute", "network.fetch")
    environment = "sandbox"
    resource_kind = "command"
    risk = "high"
    idempotent = False
    operation = "install"
    input_model = SandboxInstallInput


class SandboxCreateTool(_SandboxTool):
    name = "create"
    title = "Create a sandbox"
    description = "Create or reuse a sandbox attached to the current workspace."
    when_to_use = "Use when the current sandbox needs to be replaced."
    when_not_to_use = "Do not use before a normal read or write; it creates one automatically."
    tags = ("sandbox", "create", "lifecycle")
    side_effects = ToolSideEffects.write
    permissions = ToolPermission(actions=["write"])
    capabilities = ("filesystem.write",)
    risk = "medium"
    idempotent = False
    operation = "create"
    input_model = SandboxCreateInput


class SandboxInfoTool(_SandboxTool):
    name = "info"
    title = "Inspect a sandbox"
    description = "Return sandbox metadata, policy and usage."
    when_to_use = "Use to check limits or the current sandbox id."
    when_not_to_use = "Do not use for file content."
    tags = ("sandbox", "info", "status")
    side_effects = ToolSideEffects.read
    permissions = ToolPermission(actions=["read"])
    capabilities = ("filesystem.read",)
    risk = "low"
    idempotent = True
    operation = "info"
    input_model = SandboxRefInput


class SandboxUsageTool(_SandboxTool):
    name = "usage"
    title = "Read sandbox usage"
    description = "Return workspace usage for the current sandbox."
    when_to_use = "Use when quota or disk usage matters."
    when_not_to_use = "Do not use for general project statistics."
    tags = ("sandbox", "usage", "quota")
    side_effects = ToolSideEffects.read
    permissions = ToolPermission(actions=["read"])
    capabilities = ("filesystem.read",)
    risk = "low"
    idempotent = True
    operation = "usage"
    input_model = SandboxRefInput


class SandboxDestroyTool(_SandboxTool):
    name = "destroy"
    title = "Destroy a sandbox"
    description = "Delete a sandbox and its workspace data."
    when_to_use = "Use only when the sandbox is no longer needed."
    when_not_to_use = "Do not use to delete a file; use sandbox.delete."
    tags = ("sandbox", "destroy", "lifecycle")
    aliases = ("remove_sandbox", "delete_sandbox")
    side_effects = ToolSideEffects.write
    permissions = ToolPermission(actions=["write"])
    capabilities = ("filesystem.write",)
    risk = "high"
    idempotent = False
    operation = "delete"
    input_model = SandboxRefInput


class SandboxConfigureTool(_SandboxTool):
    name = "configure"
    title = "Configure sandbox policy"
    description = "Raise limits or enable capabilities for the current sandbox."
    when_to_use = "Use when a task legitimately needs a higher sandbox limit."
    when_not_to_use = "Do not use to bypass a policy refusal."
    tags = ("sandbox", "policy", "limits")
    aliases = ("update", "set_policy")
    side_effects = ToolSideEffects.write
    permissions = ToolPermission(actions=["write"])
    capabilities = ("filesystem.write",)
    risk = "high"
    idempotent = False
    operation = "update"
    input_model = SandboxUpdateInput


class SandboxArchiveTool(_SandboxTool):
    name = "archive"
    title = "Archive a sandbox"
    description = "Archive the sandbox workspace for later restore."
    when_to_use = "Use before destroying a sandbox that may be needed again."
    when_not_to_use = "Do not use for normal file backups."
    tags = ("sandbox", "archive", "backup")
    side_effects = ToolSideEffects.write
    permissions = ToolPermission(actions=["write"])
    capabilities = ("filesystem.write",)
    risk = "medium"
    idempotent = False
    operation = "archive"
    input_model = SandboxArchiveInput


class SandboxRestoreTool(_SandboxTool):
    name = "restore"
    title = "Restore a sandbox"
    description = "Restore a sandbox from an archive."
    when_to_use = "Use to recover a previously archived sandbox."
    when_not_to_use = "Do not use for normal file writes."
    tags = ("sandbox", "restore", "backup")
    side_effects = ToolSideEffects.write
    permissions = ToolPermission(actions=["write"])
    capabilities = ("filesystem.write",)
    risk = "high"
    idempotent = False
    operation = "restore"
    input_model = SandboxRestoreInput


class SandboxJobsTool(_SandboxTool):
    name = "jobs"
    title = "List sandbox jobs"
    description = "List background jobs for the current sandbox."
    when_to_use = "Use to find a job id returned by shell.run."
    when_not_to_use = "Do not use for foreground command output."
    tags = ("sandbox", "jobs", "background")
    side_effects = ToolSideEffects.read
    permissions = ToolPermission(actions=["read"])
    capabilities = ("filesystem.read",)
    risk = "low"
    idempotent = True
    operation = "jobs"
    input_model = SandboxRefInput


class SandboxJobKillTool(_SandboxTool):
    name = "job_kill"
    title = "Kill a sandbox job"
    description = "Stop a background job running in the sandbox."
    when_to_use = "Use to stop a job that is no longer needed."
    when_not_to_use = "Do not use for foreground commands."
    tags = ("sandbox", "jobs", "kill")
    side_effects = ToolSideEffects.write
    permissions = ToolPermission(actions=["write"])
    capabilities = ("filesystem.write",)
    risk = "high"
    idempotent = False
    operation = "job_kill"
    input_model = SandboxJobKillInput


class SandboxListAllTool(_SandboxTool):
    name = "sandboxes"
    title = "List sandboxes"
    description = "List sandboxes owned by the current user and agent."
    when_to_use = "Use to discover an existing sandbox id."
    when_not_to_use = "Do not use to list files; use sandbox.list."
    tags = ("sandbox", "list", "lifecycle")
    aliases = ("list_sandboxes",)
    side_effects = ToolSideEffects.read
    permissions = ToolPermission(actions=["read"])
    capabilities = ("filesystem.read",)
    risk = "low"
    idempotent = True
    operation = "sandboxes"
    input_model = SandboxEmptyInput


TOOLS = [
    SandboxReadTool,
    SandboxWriteTool,
    SandboxWriteManyTool,
    SandboxListTool,
    SandboxSearchTool,
    SandboxStatTool,
    SandboxDeleteTool,
    SandboxMoveTool,
    SandboxCopyTool,
    SandboxInstallTool,
    SandboxCreateTool,
    SandboxInfoTool,
    SandboxUsageTool,
    SandboxDestroyTool,
    SandboxConfigureTool,
    SandboxArchiveTool,
    SandboxRestoreTool,
    SandboxJobsTool,
    SandboxJobKillTool,
    SandboxListAllTool,
]
