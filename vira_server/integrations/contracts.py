"""LLM, notification and generated-artifact contracts."""

from __future__ import annotations

from enum import Enum
from typing import Any, Protocol, runtime_checkable

from vira_server.core.contracts import StrictModel


class LLMRole(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class LLMMessage(StrictModel):
    role: LLMRole
    content: str
    name: str = ""
    tool_call_id: str = ""


class LLMToolSpec(StrictModel):
    name: str
    description: str
    parameters: dict[str, Any]


class LLMRequest(StrictModel):
    model: str
    messages: list[LLMMessage]
    tools: list[LLMToolSpec] = []
    temperature: float | None = None
    max_tokens: int = 4096


class LLMResponse(StrictModel):
    text: str
    model: str
    provider: str = ""
    tool_calls: list[dict[str, Any]] = []
    input_tokens: int = 0
    output_tokens: int = 0


class LLMChatRequest(StrictModel):
    model: str = ""
    provider: str = ""
    messages: list[LLMMessage]
    tools: list[LLMToolSpec] = []
    temperature: float | None = None
    max_tokens: int = 4096
    fallback: bool = True


class LLMStreamEvent(StrictModel):
    event: str = "delta"
    text: str = ""
    model: str = ""
    provider: str = ""
    error: str = ""


class LLMUsage(StrictModel):
    usage_id: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    created_at: str = ""


class LLMUsageSummary(StrictModel):
    provider: str
    model: str
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


class GeneratedArtifact(StrictModel):
    artifact_id: str
    name: str
    kind: str
    status: str = "proposed"
    approved_at: str = ""
    spec: dict[str, Any] = {}


class Notification(StrictModel):
    notification_id: str
    user_id: int
    title: str
    body: str
    read: bool = False
    delivered: bool = False
    delivery_detail: str = ""


class UpdateInfo(StrictModel):
    current_version: str
    latest_version: str
    release_url: str = ""
    update_available: bool = False
    checked_at: str = ""


class ModelInfo(StrictModel):
    name: str
    provider: str
    context_window: int = 0
    available: bool = True
    default: bool = False


class ModelSelectionRequest(StrictModel):
    provider: str
    model: str | None = None


class ProviderConfigRequest(StrictModel):
    name: str
    type: str = "ollama"
    base_url: str = ""
    api_key: str = ""
    models: list[str] = []
    context_window: int = 0
    options: dict[str, Any] = {}
    keep_alive: str | int | None = None
    think: bool | None = None


class ProviderConfigInfo(StrictModel):
    name: str
    type: str
    base_url: str = ""
    models: list[str] = []
    context_window: int = 0
    options: dict[str, Any] = {}
    keep_alive: str | int | None = None
    think: bool | None = None
    has_api_key: bool = False


class PluginRecord(StrictModel):
    plugin_id: str
    name: str
    version: str
    entrypoint: str
    permissions: tuple[str, ...] = ()
    enabled: bool = True
    status: str = "registered"
    last_error: str = ""
    registrations: dict[str, list[str]] = {}


class PluginRegisterRequest(StrictModel):
    name: str
    version: str
    entrypoint: str
    permissions: tuple[str, ...] = ()


class GeneratedArtifactCreate(StrictModel):
    name: str
    kind: str
    spec: dict[str, Any] = {}


class GeneratedArtifactExecuteRequest(StrictModel):
    payload: dict[str, Any] = {}


class GeneratedArtifactExecuteResult(StrictModel):
    artifact_id: str
    status: str
    output: dict[str, Any] = {}


class NotificationCreateRequest(StrictModel):
    title: str
    body: str


@runtime_checkable
class LLMProvider(Protocol):
    async def chat(self, request: LLMRequest) -> LLMResponse: ...


@runtime_checkable
class NotificationService(Protocol):
    def send(self, notification: Notification) -> None: ...

    def list_for_user(self, user_id: int, limit: int = 50) -> list[Notification]: ...


@runtime_checkable
class UpdateService(Protocol):
    def check(self) -> UpdateInfo: ...
