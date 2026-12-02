"""Shared agent metadata and lifecycle types."""
from __future__ import annotations

import time
import uuid
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class AgentState(str, Enum):
    INITIALIZED = "initialized"
    READY = "ready"
    RUNNING = "running"
    WAITING = "waiting"
    FAILED = "failed"
    TERMINATED = "terminated"


class AgentCapability(BaseModel):
    name: str
    description: str
    input_schema: Optional[Dict] = None
    output_schema: Optional[Dict] = None


class AgentMetadata(BaseModel):
    agent_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    version: str = "1.0.0"
    description: str = ""
    architecture: str = "single"
    capabilities: List[AgentCapability] = []
    subscribed_events: List[str] = []
    interval_seconds: Optional[float] = None
    state: AgentState = AgentState.INITIALIZED
    enabled: bool = True
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
