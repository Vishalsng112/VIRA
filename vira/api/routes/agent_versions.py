"""Admin API for versioned agent definitions and prompt rollback.

Optional feature module: it owns the routes, validation and live reload call.
Remove ``route.agent_versions`` from ``vira/api/route_plane.py`` to disable it.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from loguru import logger
from pydantic import BaseModel, Field

from vira.agent import profiles as agent_profiles, versioning
from vira.identity.auth import database


class AgentProfileWrite(BaseModel):
    name: str
    description: str = ""
    mode: str = "primary"
    policy: str = "chat"
    max_steps: int = 5
    expose: Optional[List[str]] = None
    prompt: str
    model: Optional[str] = None
    temperature: Optional[float] = None
    color: Optional[str] = None
    hidden: bool = False


class AgentDefinitionWrite(BaseModel):
    """Definition payload accepted by the registry."""

    name: str
    version: str = "1.0.0"
    module: str
    class_name: str
    description: str = ""
    capabilities: List[Dict[str, Any]] = Field(default_factory=list)
    subscribed_events: List[str] = Field(default_factory=list)
    config: Dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


def _audit(action: str, actor: Any, agent_id: str,
           details: Optional[str] = None) -> None:
    try:
        database.record_auth_audit(
            "agent", action, True,
            user_id=getattr(actor, "user_id", None),
            resource=f"agent:{agent_id}",
            details=details,
        )
    except Exception as exc:  # audit must never break the request
        logger.warning("Could not record {} audit: {}", action, exc)


async def _apply_live(kernel: Any, agent_id: str) -> bool:
    """Best-effort reload so the restored prompt serves the next run."""
    orchestrator = getattr(kernel, "agent_service", None)
    reload_agent = getattr(orchestrator, "reload_agent", None)
    if not callable(reload_agent):
        return False
    try:
        return bool(await reload_agent(agent_id))
    except Exception as exc:
        logger.warning("Saved agent {} but live reload failed: {}",
                       agent_id, exc)
        return False


def build_agent_version_router(kernel: Any, admin_dep) -> APIRouter:
    router = APIRouter(prefix="/api/v1/agents")

    @router.get("/catalog")
    async def profile_catalog(actor=Depends(admin_dep)):
        return agent_profiles.catalog(kernel)

    @router.post("/profiles")
    async def save_profile(
        body: AgentProfileWrite,
        actor=Depends(admin_dep),
    ):
        try:
            path = agent_profiles.save_profile(
                kernel, body.name,
                description=body.description,
                mode=body.mode,
                policy=body.policy,
                max_steps=body.max_steps,
                expose=body.expose,
                prompt=body.prompt,
                model=body.model,
                temperature=body.temperature,
                color=body.color,
                hidden=body.hidden,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        orchestrator = getattr(kernel, "agent_service", None)
        applied = False
        if orchestrator is not None and hasattr(orchestrator, "reload_profiles"):
            try:
                await orchestrator.reload_profiles()
                applied = True
            except Exception as exc:
                logger.warning("Profile saved but reload failed: {}", exc)
        _audit("agent.profile.save", actor, body.name,
               details=f"path={path} applied={applied}")
        return {"name": body.name, "path": str(path), "applied": applied}

    @router.delete("/profiles/{name:path}", status_code=204)
    async def delete_profile(name: str, actor=Depends(admin_dep)):
        if not agent_profiles.delete_profile(kernel, name):
            raise HTTPException(status_code=404, detail="Profile not found")
        orchestrator = getattr(kernel, "agent_service", None)
        if orchestrator is not None and hasattr(orchestrator, "reload_profiles"):
            try:
                await orchestrator.reload_profiles()
            except Exception as exc:
                logger.warning("Profile deleted but reload failed: {}", exc)
        _audit("agent.profile.delete", actor, name)
        from fastapi import Response
        return Response(status_code=204)

    @router.get("/{agent_id}")
    async def get_definition(agent_id: str, actor=Depends(admin_dep)):
        record = database.get_agent_definition(agent_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Agent definition not found")
        return {"agent": record}

    @router.get("/{agent_id}/versions")
    async def list_versions(
        agent_id: str,
        limit: int = Query(50, ge=1, le=200),
        include_payload: bool = False,
        actor=Depends(admin_dep),
    ):
        return {
            "agent_id": agent_id,
            "versions": versioning.list_versions(
                agent_id, limit=limit, include_payload=include_payload),
        }

    @router.get("/{agent_id}/versions/{revision}")
    async def get_version(
        agent_id: str,
        revision: int,
        actor=Depends(admin_dep),
    ):
        try:
            return {"version": versioning.get_version(agent_id, revision)}
        except versioning.DefinitionNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/{agent_id}/versions/{revision}/activate")
    async def activate_version(
        agent_id: str,
        revision: int,
        actor=Depends(admin_dep),
    ):
        try:
            record = versioning.activate_version(
                agent_id, revision,
                user_id=getattr(actor, "user_id", None))
        except versioning.DefinitionNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        applied = await _apply_live(kernel, agent_id)
        _audit("agent.prompt.activate", actor, agent_id,
               details=f"revision={revision} applied={applied}")
        return {
            "agent_id": agent_id,
            "revision": revision,
            "activated": True,
            "applied": applied,
            "definition": record["payload"],
        }

    @router.put("/{agent_id}")
    async def save_definition(
        agent_id: str,
        body: AgentDefinitionWrite,
        actor=Depends(admin_dep),
    ):
        payload = body.model_dump()
        payload["agent_id"] = agent_id
        try:
            record = versioning.save_definition(
                payload, source="api",
                user_id=getattr(actor, "user_id", None))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        applied = await _apply_live(kernel, agent_id)
        _audit("agent.prompt.save", actor, agent_id,
               details=f"revision={record['revision']} applied={applied}")
        return {
            "agent_id": agent_id,
            "saved": True,
            "applied": applied,
            "version": {
                key: record[key]
                for key in ("revision", "version", "checksum", "source",
                            "created_at")
            },
            "definition": record["payload"],
        }

    return router
