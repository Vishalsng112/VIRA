"""Workspace file tools."""

from __future__ import annotations

from fnmatch import fnmatch

from vira_server.core.contracts import NotFoundError, StrictModel
from vira_server.execution.contracts import (
    WorkspaceFileContent,
    WorkspaceFileEntry,
    WorkspaceSearchResult,
)
from vira_server.tools.contracts import (
    ToolContext,
    ToolEffect,
    ToolMetadata,
    ToolPackManifest,
)
from vira_server.tools.packs.context import PackServices, require_user, require_workspace
from vira_server.tools.tool import BaseTool


class ListInput(StrictModel):
    path: str = ""
    limit: int = 500


class ListOutput(StrictModel):
    entries: list[WorkspaceFileEntry]


class ListTool(BaseTool[ListInput, ListOutput]):
    metadata = ToolMetadata(
        name="workspace.list",
        title="List workspace files",
        description="List files and directories in a workspace.",
        when_to_use="Use to inspect a workspace before reading or editing.",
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
            value.path,
            value.limit,
        )
        return ListOutput(entries=entries)


class ReadInput(StrictModel):
    path: str
    max_bytes: int = 0


class ReadOutput(StrictModel):
    file: WorkspaceFileContent


class ReadTool(BaseTool[ReadInput, ReadOutput]):
    metadata = ToolMetadata(
        name="workspace.read",
        title="Read workspace file",
        description="Read a text file from a workspace.",
        when_to_use="Use when the content of a workspace file is needed.",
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
            value.path,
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
        name="workspace.write",
        title="Write workspace file",
        description="Create or replace a text file in a workspace.",
        when_to_use="Use when a file must be created or updated.",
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
        path = str(arguments.get("path") or "")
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
                workspace_id,
                user_id,
                path,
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
            value.path,
            value.content,
        )
        return WriteOutput(file=content)


class SearchInput(StrictModel):
    query: str
    limit: int = 50


class SearchOutput(StrictModel):
    results: list[WorkspaceSearchResult]


class SearchTool(BaseTool[SearchInput, SearchOutput]):
    metadata = ToolMetadata(
        name="workspace.search",
        title="Search workspace",
        description="Search file names and contents in a workspace.",
        when_to_use="Use to locate relevant files or text in a workspace.",
        capabilities=("workspace.read",),
    )
    input_model = SearchInput
    output_model = SearchOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: SearchInput, context: ToolContext) -> SearchOutput:
        results = self.services.workspaces.search(
            require_workspace(context),
            require_user(context),
            value.query,
            value.limit,
        )
        return SearchOutput(results=results)


class GlobInput(StrictModel):
    pattern: str
    limit: int = 500


class GlobOutput(StrictModel):
    entries: list[WorkspaceFileEntry]


class GlobTool(BaseTool[GlobInput, GlobOutput]):
    metadata = ToolMetadata(
        name="workspace.glob",
        title="Glob workspace files",
        description="Match workspace paths against a glob pattern.",
        when_to_use="Use when files must be selected by extension or path pattern.",
        capabilities=("workspace.read",),
    )
    input_model = GlobInput
    output_model = GlobOutput

    def __init__(self, services: PackServices) -> None:
        self.services = services

    async def execute(self, value: GlobInput, context: ToolContext) -> GlobOutput:
        entries = self.services.workspaces.list_files(
            require_workspace(context),
            require_user(context),
            "",
            5000,
        )
        matched = [
            entry for entry in entries
            if fnmatch(entry.path, value.pattern)
        ]
        return GlobOutput(entries=matched[: value.limit])


def tools(services: PackServices):
    return (
        ListTool(services),
        ReadTool(services),
        WriteTool(services),
        SearchTool(services),
        GlobTool(services),
    )


MANIFEST = ToolPackManifest(
    pack_id="workspace",
    title="Workspace",
    description="Read, write, list, search and glob workspace files.",
    tools=(
        "workspace.list",
        "workspace.read",
        "workspace.write",
        "workspace.search",
        "workspace.glob",
    ),
    read_only_tools=(
        "workspace.list",
        "workspace.read",
        "workspace.search",
        "workspace.glob",
    ),
)
