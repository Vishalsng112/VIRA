"""Per-task caller identity for tool execution (context-local)."""
from contextvars import ContextVar
from typing import Optional

from vira.security.context import PermissionContext

caller_user_id: ContextVar[Optional[int]] = ContextVar("vira_caller_user_id", default=None)
organization_id: ContextVar[Optional[str]] = ContextVar("vira_organization_id", default=None)
run_id: ContextVar[Optional[str]] = ContextVar("vira_run_id", default=None)
workspace: ContextVar[Optional[str]] = ContextVar("vira_workspace", default=None)
policy_name: ContextVar[Optional[str]] = ContextVar("vira_policy_name", default=None)
permission_context: ContextVar[Optional[PermissionContext]] = ContextVar(
    "vira_permission_context", default=None)
