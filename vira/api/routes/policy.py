"""Admin view of an agent's effective policy."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from vira.security.policy import load_policy


def build_policy_router(kernel, admin_dep) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/agents/{agent_id:path}/policy")
    async def effective_policy(agent_id: str, user=Depends(admin_dep)):
        orchestrator = getattr(kernel, "agent_service", None)
        registry = getattr(orchestrator, "registry", None) if orchestrator else None
        if registry is None:
            raise HTTPException(status_code=503, detail="Agent runtime is not available")
        instance = await registry.get_instance(agent_id)
        metadata = await registry.get_metadata(agent_id)
        if instance is None and metadata is not None:
            instance = await registry.get_instance(metadata.agent_id)
        if instance is None:
            raise HTTPException(status_code=404, detail="Agent not found")
        policy_name = str(getattr(instance, "policy_name", None) or "chat")
        config = kernel.config_manager.get("security.policy", {}) or {}
        engine = load_policy(config)
        policy = engine.policy(policy_name)
        if policy is None:
            raise HTTPException(status_code=404,
                                detail=f"Policy '{policy_name}' not found")
        return {
            "agent_id": agent_id,
            "policy": policy_name,
            "default": policy.default.value,
            "grants": list(policy.grants),
            "expose": list(policy.expose),
            "scope": list(policy.scope),
            "rules": [
                {"id": rule.id, "effect": rule.effect.value,
                 "match": dict(rule.match)}
                for rule in policy.rules
            ],
        }

    return router
