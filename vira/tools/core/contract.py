"""Pydantic-first tool contract for VIRA's domain MCP servers.

Pydantic models are the source of truth.  JSON Schema exposed to LLMs and MCP
clients is generated from those models, so the schema, runtime validation and
typed output stay in sync.
"""
from __future__ import annotations

import asyncio
import json
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import (
    Any,
    ClassVar,
    Generic,
    Optional,
    TypeVar,
    get_args,
    get_origin,
)

from mcp.types import CallToolResult, TextContent, Tool
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from vira.security.context import PermissionContext

InputT = TypeVar("InputT", bound=BaseModel)
OutputT = TypeVar("OutputT", bound=BaseModel)


class StrictModel(BaseModel):
    """Base model for all tool inputs and outputs."""

    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, populate_by_name=True)


class ServerManifest(StrictModel):
    """Domain MCP server manifest."""

    id: str
    title: str
    description: str
    version: str = "1.0.0"
    instructions: str = ""
    category: str = "general"
    tags: list[str] = Field(default_factory=list)


def _iter_annotations(annotation: Any):
    yield annotation
    for arg in get_args(annotation):
        yield from _iter_annotations(arg)


def _annotation_accepts(annotation: Any, kind: str) -> bool:
    """Return whether the annotation can hold a list or dict value."""
    for item in _iter_annotations(annotation):
        origin = get_origin(item)
        target = origin or item
        if kind == "list" and target in (list, tuple, set, frozenset):
            return True
        if kind == "dict" and target is dict:
            return True
    return False


def _field_for_key(model: type[BaseModel], key: str):
    fields = getattr(model, "model_fields", {})
    if key in fields:
        return fields[key]
    for field in fields.values():
        alias = getattr(field, "validation_alias", None)
        choices = getattr(alias, "choices", None) or ()
        if alias == key or key in choices:
            return field
    return None


def _coerce_json_arguments(model: type[BaseModel],
                           arguments: Optional[dict]) -> Optional[dict]:
    """Accept JSON-encoded list/dict strings for matching model fields.

    Small models frequently emit ``"command": "[\\"flutter\\", \\"analyze\\"]"``
    instead of an argv list. Only fields that actually accept a list or dict
    are coerced, so ordinary string arguments keep their literal value.
    """
    if not isinstance(arguments, dict):
        return arguments
    coercions: list[tuple[str, Any]] = []
    for key, value in arguments.items():
        if not isinstance(value, str):
            continue
        stripped = value.strip()
        if not stripped or stripped[0] not in "[{" or stripped[-1] not in "]}":
            continue
        field = _field_for_key(model, key)
        if field is None:
            continue
        try:
            parsed = json.loads(stripped)
        except (TypeError, ValueError):
            continue
        if isinstance(parsed, list) and _annotation_accepts(
                field.annotation, "list"):
            coercions.append((key, parsed))
        elif isinstance(parsed, dict) and _annotation_accepts(
                field.annotation, "dict"):
            coercions.append((key, parsed))
    if not coercions:
        return arguments
    normalized = dict(arguments)
    for key, value in coercions:
        normalized[key] = value
    return normalized


def _type_description(prop: dict) -> str:
    if "type" in prop:
        return str(prop["type"])
    if "anyOf" in prop:
        return "|".join(_type_description(item) for item in prop["anyOf"])
    if "oneOf" in prop:
        return "|".join(_type_description(item) for item in prop["oneOf"])
    if "$ref" in prop:
        return str(prop["$ref"]).rsplit("/", 1)[-1]
    return "value"


def _expected_fields(model: type[BaseModel]) -> str:
    schema = model.model_json_schema()
    properties = schema.get("properties") or {}
    required = set(schema.get("required") or ())
    parts = []
    for name, prop in properties.items():
        suffix = " (required)" if name in required else ""
        parts.append(f"{name}: {_type_description(prop)}{suffix}")
    return "; ".join(parts) if parts else "no arguments"


def _sample_value(name: str, prop: dict) -> Any:
    if "enum" in prop and prop["enum"]:
        return prop["enum"][0]
    if "default" in prop:
        return prop["default"]
    if "anyOf" in prop:
        for item in prop["anyOf"]:
            if item.get("type") != "null":
                return _sample_value(name, item)
    kind = prop.get("type")
    if kind == "array":
        return []
    if kind in ("integer", "number"):
        return 0
    if kind == "boolean":
        return False
    if kind == "object":
        return {}
    return f"<{name}>"


def _example_arguments(model: type[BaseModel]) -> dict:
    schema = model.model_json_schema()
    properties = schema.get("properties") or {}
    required = set(schema.get("required") or ())
    return {
        name: _sample_value(name, prop)
        for name, prop in properties.items()
        if name in required
    }


def _validation_failure(exc: ValidationError,
                        model: type[BaseModel]) -> "ToolFailure":
    errors = exc.errors(include_url=False)
    messages: list[str] = []
    missing: list[str] = []
    unknown: list[str] = []
    for error in errors:
        location = ".".join(
            str(part) for part in error.get("loc", ()) if part != "body")
        kind = error.get("type")
        if kind == "missing":
            missing.append(location)
            messages.append(f"missing required field '{location}'")
        elif kind == "extra_forbidden":
            unknown.append(location)
            messages.append(f"unknown field '{location}'")
        else:
            message = str(error.get("msg") or kind)
            messages.append(f"{location}: {message}" if location else message)
    summary = "; ".join(messages[:6])
    if len(messages) > 6:
        summary += f"; and {len(messages) - 6} more"
    next_steps: list[str] = []
    if missing:
        next_steps.append(
            "Provide the missing field(s): " + ", ".join(missing) + ".")
    if unknown:
        next_steps.append(
            "Remove the unknown field(s): " + ", ".join(unknown) + ".")
    next_steps.append("Expected arguments: " + _expected_fields(model))
    example = _example_arguments(model)
    if example:
        next_steps.append(
            "Example: " + json.dumps(example, ensure_ascii=False, default=str))
    return ToolFailure(
        code="invalid_arguments",
        message="Invalid tool arguments: " + (summary or "validation failed"),
        retryable=True,
        next_steps=next_steps,
        details={
            "errors": errors,
            "expected": _expected_fields(model),
            "example": example,
        },
    )


def text_result(text: str, is_error: bool = False) -> CallToolResult:
    """Small helper for MCP-style callers and tests."""
    return CallToolResult(content=[TextContent(type="text", text=text)], is_error=is_error)


class ToolSideEffects(str, Enum):
    none = "none"
    read = "read"
    network = "network"
    write = "write"
    execute = "execute"


class ToolPermission(StrictModel):
    actions: list[str] = Field(default_factory=lambda: ["read"])


class ToolExample(StrictModel):
    description: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolFailure(StrictModel):
    code: str
    message: str
    retryable: bool = False
    next_steps: list[str] = Field(default_factory=list)
    details: dict[str, Any] | None = None


class ToolError(Exception):
    """Expected, user-facing tool failure."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        next_steps: Optional[list[str]] = None,
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.next_steps = list(next_steps or [])
        self.details = details

    def as_failure(self) -> ToolFailure:
        return ToolFailure(
            code=self.code,
            message=self.message,
            retryable=self.retryable,
            next_steps=self.next_steps,
            details=self.details,
        )


class ToolEnvelope(StrictModel, Generic[OutputT]):
    """Uniform result returned by every tool."""

    ok: bool
    data: Optional[OutputT] = None
    error: Optional[ToolFailure] = None
    truncated: bool = False
    next_cursor: Optional[str] = None


class ToolMetadata(StrictModel):
    qualified_name: str
    namespace: str
    name: str
    title: str
    description: str
    when_to_use: str
    when_not_to_use: str = ""
    category: str
    tags: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    version: str = "1.0.0"
    side_effects: ToolSideEffects = ToolSideEffects.none
    idempotent: bool = True
    timeout_seconds: int = 30
    permissions: ToolPermission = Field(default_factory=ToolPermission)
    examples: list[ToolExample] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    environment: str = "host"
    resource_kind: str = "none"
    risk: str = "low"


@dataclass(frozen=True)
class ToolContext:
    """Caller and run identity passed to a tool explicitly.

    Tools never read ambient globals.  The agent runtime, HTTP caller or MCP
    server adapter is responsible for constructing this context.
    """

    user_id: Optional[int] = None
    agent_id: Optional[str] = None
    organization_id: Optional[str] = None
    conversation_id: Optional[str] = None
    run_id: Optional[str] = None
    request_id: Optional[str] = None
    workspace_root: Optional[str] = None
    permission_context: Optional[PermissionContext] = None

    @classmethod
    def from_env(cls) -> "ToolContext":
        def _int(value: Optional[str]) -> Optional[int]:
            try:
                return int(value) if value else None
            except (TypeError, ValueError):
                return None

        return cls(
            user_id=_int(os.getenv("VIRA_CALLER_USER_ID")),
            agent_id=os.getenv("VIRA_AGENT_ID") or None,
            organization_id=os.getenv("VIRA_ORGANIZATION_ID") or None,
            conversation_id=os.getenv("VIRA_CONVERSATION_ID") or None,
            run_id=os.getenv("VIRA_RUN_ID") or None,
            request_id=os.getenv("VIRA_REQUEST_ID") or None,
            workspace_root=os.getenv("VIRA_WORKSPACE_ROOT") or None,
        )


class BaseTool(ABC, Generic[InputT, OutputT]):
    """Abstract domain tool.

    A concrete tool declares identity/metadata as class attributes, provides
    Pydantic input and output models, and implements :meth:`run`.
    """

    namespace: ClassVar[str] = "local"
    name: ClassVar[str]
    title: ClassVar[str]
    description: ClassVar[str]
    when_to_use: ClassVar[str] = ""
    when_not_to_use: ClassVar[str] = ""
    category: ClassVar[str] = "general"
    tags: ClassVar[tuple[str, ...]] = ()
    aliases: ClassVar[tuple[str, ...]] = ()
    version: ClassVar[str] = "1.0.0"
    side_effects: ClassVar[ToolSideEffects] = ToolSideEffects.none
    idempotent: ClassVar[bool] = True
    timeout_seconds: ClassVar[int] = 30
    permissions: ClassVar[ToolPermission] = ToolPermission(actions=["read"])
    examples: ClassVar[tuple[ToolExample, ...]] = ()
    capabilities: ClassVar[tuple[str, ...]] = ()
    environment: ClassVar[str] = "host"
    resource_kind: ClassVar[str] = "none"
    risk: ClassVar[str] = "low"
    input_model: ClassVar[type[BaseModel]]
    output_model: ClassVar[type[BaseModel]]

    @classmethod
    def qualified_name(cls) -> str:
        return f"{cls.namespace}.{cls.name}" if cls.namespace else cls.name

    @classmethod
    def metadata(cls) -> ToolMetadata:
        return ToolMetadata(
            qualified_name=cls.qualified_name(),
            namespace=cls.namespace,
            name=cls.name,
            title=cls.title,
            description=cls.description,
            when_to_use=cls.when_to_use,
            when_not_to_use=cls.when_not_to_use,
            category=cls.category,
            tags=list(dict.fromkeys(cls.tags)),
            aliases=list(dict.fromkeys(cls.aliases)),
            version=cls.version,
            side_effects=cls.side_effects,
            idempotent=cls.idempotent,
            timeout_seconds=cls.timeout_seconds,
            permissions=cls.permissions,
            examples=list(cls.examples),
            capabilities=list(cls.capabilities),
            environment=cls.environment,
            resource_kind=cls.resource_kind,
            risk=cls.risk,
        )

    @classmethod
    def input_schema(cls) -> dict[str, Any]:
        return cls.input_model.model_json_schema()

    @classmethod
    def output_schema(cls) -> dict[str, Any]:
        return cls.output_model.model_json_schema()

    def get_schema(self) -> dict[str, Any]:
        """Adapter for VIRA's current ToolRegistry/ToolExecutor."""
        return type(self).input_schema()

    @classmethod
    def as_mcp_tool(cls) -> Tool:
        meta = cls.metadata()
        return Tool(
            name=cls.name,
            title=meta.title,
            description=meta.description,
            input_schema=cls.input_schema(),
            output_schema=ToolEnvelope[cls.output_model].model_json_schema(),
        )

    @abstractmethod
    async def run(self, params: InputT, context: ToolContext) -> OutputT:
        """Execute the tool with validated input."""
        raise NotImplementedError

    async def invoke(
        self,
        arguments: dict[str, Any] | None = None,
        context: Optional[ToolContext] = None,
    ) -> ToolEnvelope[OutputT]:
        ctx = context or ToolContext()
        try:
            normalized = _coerce_json_arguments(
                self.input_model, arguments or {})
            params = self.input_model.model_validate(normalized)
        except ValidationError as exc:
            return ToolEnvelope[OutputT](
                ok=False,
                error=_validation_failure(exc, self.input_model),
            )
        try:
            data = await asyncio.wait_for(
                self.run(params, ctx), timeout=float(self.timeout_seconds)
            )
            try:
                if not isinstance(data, self.output_model):
                    data = self.output_model.model_validate(data)
            except ValidationError as exc:
                return ToolEnvelope[OutputT](
                    ok=False,
                    error=ToolFailure(
                        code="invalid_output",
                        message="The tool returned a result that does not match its output model.",
                        details={"errors": exc.errors(include_url=False)},
                    ),
                )
            return ToolEnvelope[OutputT](
                ok=True,
                data=data,
                truncated=bool(getattr(data, "truncated", False)),
                next_cursor=getattr(data, "next_cursor", None),
            )
        except asyncio.TimeoutError:
            return ToolEnvelope[OutputT](
                ok=False,
                error=ToolFailure(
                    code="timeout",
                    message=f"The tool exceeded its {self.timeout_seconds}s timeout.",
                    retryable=True,
                ),
            )
        except ToolError as exc:
            return ToolEnvelope[OutputT](ok=False, error=exc.as_failure())
        except Exception as exc:  # noqa: BLE001 - tool boundary
            return ToolEnvelope[OutputT](
                ok=False,
                error=ToolFailure(
                    code="tool_failed",
                    message=str(exc) or exc.__class__.__name__,
                ),
            )

    async def execute(self, **kwargs: Any) -> CallToolResult:
        """Adapter for VIRA's existing ToolRegistry/ToolExecutor."""
        context_keys = {
            "user_id", "caller_user_id", "agent_id", "organization_id",
            "conversation_id", "run_id", "request_id",
        }
        context = ToolContext(
            user_id=kwargs.get("user_id") or kwargs.get("caller_user_id"),
            agent_id=kwargs.get("agent_id"),
            organization_id=kwargs.get("organization_id"),
            conversation_id=kwargs.get("conversation_id"),
            run_id=kwargs.get("run_id"),
            request_id=kwargs.get("request_id"),
        )
        arguments = {key: value for key, value in kwargs.items() if key not in context_keys}
        envelope = await self.invoke(arguments, context)
        return CallToolResult(
            content=[TextContent(type="text", text=envelope.model_dump_json())],
            structured_content=envelope.model_dump(mode="json"),
            is_error=not envelope.ok,
        )


class EchoInput(StrictModel):
    text: str


class EchoOutput(StrictModel):
    text: str


class EchoTool(BaseTool):
    """Tiny reference tool used by contract tests and documentation."""

    namespace = "example"
    name = "echo"
    title = "Echo"
    description = "Return the supplied text unchanged."
    when_to_use = "Use for wiring tests or a minimal MCP server."
    when_not_to_use = "Do not use for real work."
    category = "utility"
    tags = ("echo", "test", "example")
    input_model = EchoInput
    output_model = EchoOutput

    async def run(self, params: EchoInput, context: ToolContext) -> EchoOutput:
        return EchoOutput(text=params.text)
