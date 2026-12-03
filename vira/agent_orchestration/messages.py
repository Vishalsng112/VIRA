"""Message envelope shared by the in-process bus and the durable mailbox."""
from __future__ import annotations

import uuid
from typing import Any, List, Optional

from pydantic import BaseModel, Field


class AgentMessage(BaseModel):
    message_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    type: str                     # event type (matches kernel Event)
    data: Any
    sender_agent_id: Optional[str] = None   # None means external/kernel event
    target_agent_ids: Optional[List[str]] = None
    exclude_sender: bool = True
    reply_to: Optional[str] = None
    created_at: Optional[str] = None
    # Delivery state is present on inbox reads; live bus messages omit it.
    status: Optional[str] = None
    attempts: int = 0
    last_error: Optional[str] = None
    # Provenance copied from the kernel event so agents can keep per-device /
    # per-user state apart (multi-device design 7.5). Server-resolved values.
    event_id: Optional[str] = None
    correlation_id: Optional[str] = None
    device_id: Optional[str] = None
    actor_user_id: Optional[int] = None
    source_component: Optional[str] = None
