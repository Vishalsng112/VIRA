"""Human approval queue for destructive tool calls."""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from vira.identity.auth import database
from vira.identity.ports import UserPrincipal
from vira.security import approvals, grants


class ApprovalDecision(BaseModel):
    approved: bool
    note: Optional[str] = None
    scope: str = "run"
    resource_scope: str = "folder"
    delegate: bool = False


def _grant_settings(kernel) -> Dict[str, Any]:
    config = getattr(kernel, "config_manager", None)
    defaults = {
        "conversation_days": 7,
        "project_days": 30,
        "persistent_days": 90,
        "persistent_enabled": True,
        "persistent_requires_admin": False,
    }
    if config is None:
        return defaults
    for key in list(defaults):
        defaults[key] = config.get(f"security.grants.{key}", defaults[key])
    return defaults


def _expiry(days: Any) -> str:
    return (datetime.now(timezone.utc)
            + timedelta(days=max(1, int(days or 1)))).isoformat()


def _scope_id(scope: str, current: Dict[str, Any],
              context: Dict[str, Any]) -> Optional[str]:
    if scope == "run":
        return current.get("run_id")
    if scope == "conversation":
        return context.get("conversation_id")
    if scope == "project":
        return context.get("project_id") or context.get("workspace_id")
    return None


def build_approval_router(user_dep, admin_dep, kernel=None) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/approvals")
    async def list_approvals(status: str = "pending", run_id: Optional[str] = None,
                             all: bool = False, limit: int = 100,
                             user: UserPrincipal = Depends(user_dep)):
        """Pending approvals for the caller. Administrators may pass ``all=true``."""
        show_all = bool(all and user.is_admin)
        return {
            "approvals": approvals.list_requests(
                None if show_all else user.user_id,
                status=status or None,
                run_id=run_id,
                limit=limit,
            )
        }

    @router.get("/admin/approvals")
    async def list_all_approvals(status: str = "pending", limit: int = 200,
                                 user: UserPrincipal = Depends(admin_dep)):
        return {"approvals": approvals.list_requests(
            None, status=status or None, limit=limit)}

    @router.post("/approvals/{approval_id}")
    async def decide_approval(approval_id: str, body: ApprovalDecision,
                              user: UserPrincipal = Depends(user_dep)):
        current = approvals.get_request(approval_id)
        if current is None:
            raise HTTPException(status_code=404, detail="Approval not found")
        if not user.is_admin and current.get("user_id") != user.user_id:
            raise HTTPException(status_code=404, detail="Approval not found")
        if current.get("status") != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"Approval is already {current.get('status')}",
            )
        if body.scope not in (
                "call", "run", "conversation", "project", "persistent"):
            raise HTTPException(
                status_code=422,
                detail=("scope must be call, run, conversation, project "
                        "or persistent"),
            )
        if body.resource_scope not in ("exact", "folder"):
            raise HTTPException(
                status_code=422,
                detail="resource_scope must be 'exact' or 'folder'",
            )
        settings = _grant_settings(kernel)
        if body.scope == "persistent":
            if not settings["persistent_enabled"]:
                raise HTTPException(
                    status_code=403,
                    detail="Persistent grants are disabled",
                )
            if (settings["persistent_requires_admin"]
                    and not user.is_admin):
                raise HTTPException(
                    status_code=403,
                    detail="Persistent grants require an administrator",
                )

        grant = None
        proposal = current.get("proposal") or {}
        context = current.get("context") or {}
        if body.approved and body.scope != "call":
            scope_id = _scope_id(body.scope, current, context)
            if body.scope in ("run", "conversation", "project") and not scope_id:
                raise HTTPException(
                    status_code=422,
                    detail=f"No {body.scope} scope is available for this call",
                )
            if (current.get("user_id") is not None
                    and proposal.get("exact")):
                pattern = proposal.get("exact")
                if body.resource_scope == "folder":
                    pattern = proposal.get("folder") or pattern
                expires_at = current.get("expires_at")
                if body.scope == "conversation":
                    expires_at = _expiry(settings["conversation_days"])
                elif body.scope == "project":
                    expires_at = _expiry(settings["project_days"])
                elif body.scope == "persistent":
                    expires_at = _expiry(settings["persistent_days"])
                grant = grants.create_grant(
                    principal_id=current["user_id"],
                    organization_id=context.get("organization_id"),
                    agent_scope=current.get("agent_id") or "*",
                    capability=proposal.get("capability") or "unknown.tool",
                    action=current.get("action") or "execute",
                    resource_kind=proposal.get("resource_kind") or "path",
                    resource_pattern=pattern,
                    environment=proposal.get("environment") or "host_workspace",
                    temporal_scope=body.scope,
                    scope_id=scope_id,
                    parent_grant_id=None,
                    source_approval_id=approval_id,
                    created_by=user.user_id,
                    expires_at=expires_at,
                    delegate=body.delegate,
                    constraints={
                        "resource_scope": body.resource_scope,
                        "proposal": proposal,
                        "context": context,
                    },
                )

        updated = approvals.decide(
            approval_id, body.approved, user.user_id, body.note)
        if updated is None:
            if grant:
                grants.revoke_grant(grant["id"])
            raise HTTPException(
                status_code=409,
                detail="Approval expired or was decided by another request",
            )
        if grant:
            approvals.set_grant_id(approval_id, grant["id"])
            updated["grant_id"] = grant["id"]
        database.record_auth_audit(
            "approval",
            "tool.approve" if body.approved else "tool.deny",
            bool(body.approved),
            user_id=user.user_id,
            resource=updated.get("tool_name"),
            details=(
                f"approval={approval_id} status={updated.get('status')} "
                f"scope={body.scope} resource_scope={body.resource_scope} "
                f"grant={grant.get('id') if grant else None}"
            ),
            target=updated.get("run_id"),
        )
        return {"approval": updated, "grant": grant}

    return router
