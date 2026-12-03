"""Shared permission context passed across runtime components.

The context is descriptive, not an authorization decision. Policy still decides
`allow` / `ask` / `deny`; the context tells every component which principal,
agent, run and resource scope a decision belongs to.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Optional, Tuple


@dataclass(frozen=True)
class PermissionContext:
    """One tool call's identity and scope."""

    principal_id: Optional[int] = None
    organization_id: Optional[str] = None
    device_id: Optional[str] = None
    agent_id: Optional[str] = None
    agent_role: Optional[str] = None
    session_id: Optional[str] = None
    conversation_id: Optional[str] = None
    run_id: Optional[str] = None
    parent_run_id: Optional[str] = None
    project_id: Optional[str] = None
    workspace_id: Optional[str] = None
    sandbox_id: Optional[str] = None
    delegation_chain: Tuple[str, ...] = field(default_factory=tuple)
    schedule_id: Optional[str] = None
    workflow_id: Optional[str] = None
    workflow_step_id: Optional[str] = None
    proactive: bool = False
    trace_id: Optional[str] = None

    @property
    def delegated(self) -> bool:
        return bool(self.parent_run_id or self.delegation_chain)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["delegation_chain"] = list(self.delegation_chain)
        return data

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "PermissionContext":
        if not data:
            return cls()
        payload = dict(data)
        payload["delegation_chain"] = tuple(
            payload.get("delegation_chain") or ())
        return cls(**{key: payload.get(key) for key in cls.__dataclass_fields__})
