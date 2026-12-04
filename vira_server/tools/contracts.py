"""Typed tool contract, registry and execution contracts."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from vira_server.core.contracts import StrictModel
from vira_server.identity.contracts import Principal


class ToolContext(StrictModel):
    principal: Principal | None = None
    approval_id: str | None = None
    user_id: int | None = None
    organization_id: str | None = None
    run_id: str | None = None
    workspace: str | None = None
    policy_name: str | None = None


class ToolMetadata(StrictModel):
    name: str
    title: str
    description: str
    when_to_use: str = ""
    actions: tuple[str, ...] = ("read",)
    capabilities: tuple[str, ...] = ()
    permissions: dict[str, str] = {}
    parallel_safe: bool = True


class ToolError(StrictModel):
    code: str
    message: str
    details: dict[str, Any] = {}


class ToolEnvelope(StrictModel):
    ok: bool
    data: Any = None
    error: ToolError | None = None


class ToolCall(StrictModel):
    call_id: str
    name: str
    arguments: dict[str, Any] = {}


class ToolResult(StrictModel):
    call_id: str
    envelope: ToolEnvelope


class ToolDescriptor(StrictModel):
    metadata: ToolMetadata
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]


class ToolSchemaSet(StrictModel):
    provider: str
    tools: list[dict[str, Any]] = []


class ToolBatchRequest(StrictModel):
    calls: list[ToolCall] = []
    parallel: bool = True
    workspace: str | None = None
    organization_id: str | None = None
    run_id: str | None = None


class ToolBatchResult(StrictModel):
    results: list[ToolResult] = []


class ToolPackManifest(StrictModel):
    pack_id: str
    title: str
    version: str = "1.0.0"
    description: str = ""
    tools: tuple[str, ...] = ()
    read_only_tools: tuple[str, ...] = ()


class ToolUsage(StrictModel):
    tool_name: str
    calls: int = 0
    successes: int = 0
    failures: int = 0
    total_ms: float = 0.0
    last_called_at: str = ""


class ToolInvokeRequest(StrictModel):
    arguments: dict[str, Any] = {}
    approval_id: str | None = None
    workspace: str | None = None
    organization_id: str | None = None
    run_id: str | None = None


class ToolEffect(StrictModel):
    effect_id: str
    call_id: str
    run_id: str = ""
    tool_name: str
    action: str = "execute"
    target: str = ""
    user_id: int | None = None
    workspace_id: str = ""
    reversible: bool = False
    status: str = "recorded"
    before_state: dict[str, Any] = {}
    after_state: dict[str, Any] = {}
    undo_detail: str = ""
    created_at: str = ""
    undone_at: str = ""


class ToolEffectUndoResult(StrictModel):
    effect_id: str
    undone: bool = False
    detail: str = ""


class ToolCallRecord(StrictModel):
    call_id: str
    tool_name: str
    user_id: int | None = None
    status: str
    arguments: dict[str, Any] = {}
    result: dict[str, Any] = {}
    error: str = ""
    duration_ms: float = 0.0
    created_at: str = ""


@runtime_checkable
class Tool(Protocol):
    metadata: ToolMetadata

    async def invoke(self, arguments: dict[str, Any], context: ToolContext) -> ToolEnvelope: ...


@runtime_checkable
class ToolRegistry(Protocol):
    def register(self, tool: Tool) -> None: ...

    def resolve(self, name: str) -> Tool | None: ...

    def list_tools(self) -> list[ToolMetadata]: ...


@runtime_checkable
class ToolExecutor(Protocol):
    async def execute(self, call: ToolCall, context: ToolContext) -> ToolResult: ...
