"""Request models used by the core HTTP routes."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from vira.platform.kernel import EventKind
from vira.core.memory_types import MemoryType


# Pydantic models
class EventPublishRequest(BaseModel):
    type: str
    data: Any = None
    source: str = "api"
    priority: str = "NORMAL"
    kind: EventKind = EventKind.DOMAIN
    durable: bool = False


class ModuleLoadRequest(BaseModel):
    module_path: str


class ContextUpdateRequest(BaseModel):
    updates: Dict[str, Any]


class ConfigUpdateRequest(BaseModel):
    key: str
    value: Any


class ConfigReplaceRequest(BaseModel):
    config: Dict[str, Any]


class ChatRequest(BaseModel):
    message: str
    conversation_id: Optional[str] = None
    agent_id: Optional[str] = None
    # Shared workspace name or absolute path; sticky for every tool call in the run.
    workspace: Optional[str] = None
    metadata: Dict[str, Any] = {}
    # Optional device context: validated against the caller's device grants.
    device_id: Optional[str] = None
    # Retry an existing run without duplicating the user's message.
    retry_run_id: Optional[str] = None


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str


class ConversationCreateRequest(BaseModel):
    title: str = "New conversation"
    incognito: bool = False


class ConversationUpdateRequest(BaseModel):
    title: Optional[str] = None
    archived: Optional[bool] = None


class MemoryFeedbackRequest(BaseModel):
    useful: bool = True
    note: Optional[str] = None
    muted: Optional[bool] = None


class MemoryCreateRequest(BaseModel):
    content: str
    agent_id: Optional[str] = None
    conversation_id: Optional[str] = None
    memory_type: MemoryType = MemoryType.LONG_TERM
    metadata: Dict[str, Any] = {}
    importance: float = 0.0
    expires_at: Optional[str] = None


class AgentStateRequest(BaseModel):
    enabled: bool


class ModelSelectRequest(BaseModel):
    model: str


class DiagnosticReportRequest(BaseModel):
    app: Optional[str] = None
    app_version: Optional[str] = None
    protocol_version: Optional[int] = None
    platform: Optional[str] = None
    device_type: Optional[str] = None
    os_version: Optional[str] = None
    generated_at: Optional[str] = None
    capture_enabled: Optional[bool] = None
    auto_sync: Optional[bool] = None
    pending_events: Optional[int] = None
    sync_state: Optional[str] = None
    last_sync_error: Optional[str] = None
    collectors: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []


