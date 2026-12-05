"""Compatibility routes used by the bundled web console."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from vira_server.agent.contracts import AgentDefinitionCreate, AgentDefinitionUpdate, TaskRequest
from vira_server.api.dependencies import current_user_dependency
from vira_server.core.contracts import ForbiddenError
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.knowledge.contracts import (
    KnowledgeCreateRequest,
    KnowledgeEvent,
    KnowledgeQuery,
    KnowledgeScope,
)
from vira_server.platform.clock import iso_now
from vira_server.platform.conformance import ConformanceError, assert_registry


def _knowledge_item(item) -> dict:
    data = item.model_dump(mode="json")
    data["id"] = data.get("item_id", "")
    return data


def _knowledge_event_message(event: KnowledgeEvent) -> str:
    data: dict[str, object] = event.model_dump(mode="json")
    data["type"] = data["event_type"]
    return f"data: {json.dumps(data)}\n\n"


def build_web_compat_router(
    identity: IdentityService,
    host,
    knowledge,
    devices,
    agents,
    tools,
    operations,
    security,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    current_user = current_user_dependency(identity)

    def admin(user: UserPrincipal) -> None:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")

    @router.get("/chat/agents")
    def chat_agents(user: UserPrincipal = Depends(current_user)) -> dict:
        items = [
            {
                "agent_id": definition.name,
                "id": definition.name,
                "name": definition.name,
                "description": definition.description,
                "mode": definition.mode.value,
                "policy": definition.policy,
                "strategy": definition.strategy,
            }
            for definition in agents.list_definitions(user.user_id, is_admin=user.is_admin)
        ]
        return {"agents": items, "default": "chat"}

    @router.get("/agents/catalog")
    def agent_catalog(user: UserPrincipal = Depends(current_user)) -> dict:
        items = []
        for definition in agents.list_definitions(user.user_id, is_admin=user.is_admin):
            items.append({
                "name": definition.name,
                "description": definition.description,
                "mode": definition.mode.value,
                "policy": definition.policy,
                "max_steps": definition.max_steps,
                "strategy": definition.strategy,
                "expose": list(definition.tools),
                "prompt": definition.prompt,
                "model": definition.model,
                "temperature": None,
                "color": None,
                "hidden": definition.hidden,
                "editable": True,
            })
        return {"profiles_dir": "", "items": items}

    @router.post("/agents/profiles")
    def save_agent_profile(
        body: dict,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        name = str(body.get("name") or "custom")
        name = name.replace("custom/", "custom_").replace("/", "-").lower()
        tools = body.get("expose") or ()
        if isinstance(tools, str):
            tools = tuple(item.strip() for item in tools.split(",") if item.strip())
        current = agents.store.get_definition(name)
        if current is None:
            agents.create_agent(AgentDefinitionCreate(
                name=name,
                description=str(body.get("description") or ""),
                prompt=str(body.get("prompt") or ""),
                mode=str(body.get("mode") or "subagent"),
                policy=str(body.get("policy") or "chat"),
                max_steps=int(body.get("max_steps") or 5),
                model=body.get("model") or None,
                tools=tuple(tools),
                hidden=bool(body.get("hidden") or False),
                strategy=str(body.get("strategy") or "react"),
            ), user.user_id)
        else:
            agents.update_agent(name, AgentDefinitionUpdate(
                description=str(body.get("description") or current.description),
                prompt=str(body.get("prompt") or current.prompt),
                mode=str(body.get("mode") or current.mode.value),
                policy=str(body.get("policy") or current.policy),
                max_steps=int(body.get("max_steps") or current.max_steps),
                model=body.get("model") or None,
                tools=tuple(tools),
                hidden=bool(body.get("hidden") or False),
                strategy=str(body.get("strategy") or current.strategy),
            ), user.user_id, is_admin=user.is_admin)
        return {"applied": True, "name": name}

    @router.delete("/agents/profiles/{name:path}")
    def delete_agent_profile(
        name: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        normalized = name.replace("custom/", "custom_").replace("/", "-").lower()
        return {"deleted": agents.delete_agent(normalized, user.user_id, is_admin=user.is_admin)}

    @router.get("/agents/{agent_id}/versions")
    def agent_versions(
        agent_id: str,
        include_payload: bool = Query(default=False),
        limit: int = Query(default=50, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        versions = agents.prompt_history(
            agent_id,
            user.user_id,
            is_admin=user.is_admin,
        )[-limit:]
        return {"versions": [
            {
                "version": item.version,
                "revision": item.version,
                "payload": {"prompt": item.prompt} if include_payload else {},
                "created_at": item.created_at,
            }
            for item in versions
        ]}

    @router.post("/agents/{agent_id}/versions/{version}/activate")
    def activate_agent_version(
        agent_id: str,
        version: int,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        history = agents.prompt_history(
            agent_id,
            user.user_id,
            is_admin=user.is_admin,
        )
        target = next((item for item in history if item.version == version), None)
        if target is None:
            return {"activated": False}
        agents.update_agent(agent_id, AgentDefinitionUpdate(prompt=target.prompt), user.user_id, is_admin=user.is_admin)
        return {"activated": True}

    @router.get("/agents/{agent_id}")
    def agent_detail(
        agent_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        definition = agents.definition_for_user(
            agent_id,
            user.user_id,
            is_admin=user.is_admin,
        )
        return {"agent": {
            "agent_id": definition.name,
            "id": definition.name,
            "name": definition.name,
            "description": definition.description,
            "mode": definition.mode.value,
            "policy": definition.policy,
            "max_steps": definition.max_steps,
            "expose": list(definition.tools),
            "config": {"system_prompt": definition.prompt},
            "prompt": definition.prompt,
            "model": definition.model,
            "hidden": definition.hidden,
        }}

    @router.post("/agent-schedules")
    def create_legacy_schedule(
        body: dict,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        kind = str(body.get("schedule_type") or "daily")
        time_value = str(body.get("time_of_day") or "08:00")
        hour, minute = (time_value.split(":") + ["0"])[:2]
        if kind == "weekly":
            weekday = int(body.get("weekday") or 0)
            cron = f"{int(minute)} {int(hour)} * * {weekday}"
        elif kind == "interval":
            minutes = max(1, int(body.get("interval_minutes") or 60))
            cron = f"*/{minutes} * * * *"
        else:
            cron = f"{int(minute)} {int(hour)} * * *"
        schedule = agents.create_schedule(
            user.user_id,
            str(body.get("agent_id") or "assistant"),
            cron,
            {
                "message": str(body.get("message") or "Scheduled task"),
                "user_id": user.user_id,
                "name": body.get("name") or "",
            },
            bool(body.get("enabled", True)),
        )
        return {"schedule": schedule.model_dump(mode="json"), "id": schedule.schedule_id}

    @router.patch("/agent-schedules/{schedule_id}")
    def patch_schedule(
        schedule_id: str,
        body: dict,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        return {"updated": agents.set_schedule_enabled(
            schedule_id, user.user_id, bool(body.get("enabled", True))
        )}

    @router.delete("/agent-schedules/{schedule_id}")
    def delete_schedule(
        schedule_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        return {"deleted": agents.delete_schedule(schedule_id, user.user_id)}

    @router.get("/agent-schedules")
    def legacy_schedules(user: UserPrincipal = Depends(current_user)) -> dict:
        return {"schedules": [
            {
                "id": item.schedule_id,
                "schedule_id": item.schedule_id,
                "agent_id": item.agent_id,
                "name": item.input.get("name", "Scheduled task"),
                "schedule_type": "cron",
                "cron": item.cron,
                "message": item.input.get("message", ""),
                "time_of_day": item.cron.split(" ")[1] + ":" + item.cron.split(" ")[0].zfill(2) if ":" not in item.cron else "",
                "timezone": "UTC",
                "enabled": item.enabled,
                "next_run_at": item.next_run_at,
                "last_run_at": item.last_run_at,
            }
            for item in agents.list_schedules(user.user_id)
        ]}

    @router.post("/agent-schedules/{schedule_id}/run")
    async def run_schedule(
        schedule_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        run = await agents.run_schedule(schedule_id, user.user_id)
        return {"run": run.model_dump(mode="json") if run else None}

    @router.post("/agent-schedules/{schedule_id}/pause")
    def pause_schedule(
        schedule_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        return {"paused": agents.set_schedule_enabled(schedule_id, user.user_id, False)}

    @router.post("/agent-schedules/{schedule_id}/resume")
    def resume_schedule(
        schedule_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        return {"resumed": agents.set_schedule_enabled(schedule_id, user.user_id, True)}

    @router.get("/admin/jobs")
    def admin_jobs(
        limit: int = Query(default=100, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        admin(user)
        jobs = operations.jobs.list(limit)
        counts = operations.jobs.store.count_by_status()
        return {
            "jobs": [
                {
                    "id": job.job_id,
                    "job_id": job.job_id,
                    "kind": job.type,
                    "type": job.type,
                    "status": {
                        "queued": "pending",
                        "succeeded": "done",
                        "dead_letter": "dead",
                    }.get(job.status.value, job.status.value),
                    "attempts": job.attempts,
                    "max_attempts": job.max_attempts,
                    "last_error": job.error,
                    "created_at": job.created_at,
                    "updated_at": job.created_at,
                }
                for job in jobs
            ],
            "stats": {
                "pending": counts.get("queued", 0),
                "running": counts.get("running", 0),
                "done": counts.get("succeeded", 0),
                "dead": counts.get("dead_letter", 0),
                "failed": counts.get("failed", 0),
            },
        }

    @router.get("/kernel/components")
    def kernel_components(user: UserPrincipal = Depends(current_user)) -> dict:
        return {"components": [
            {
                "component_id": component_id,
                "state": health.state.value,
                "detail": health.detail,
            }
            for component_id, health in host.health().items()
        ]}

    @router.get("/kernel/conformance")
    def kernel_conformance(user: UserPrincipal = Depends(current_user)) -> dict:
        report = host.health_report()
        try:
            assert_registry(host.supervisor.registry)
            conformant = True
            detail = ""
        except ConformanceError as exc:
            conformant = False
            detail = str(exc)
        return {
            "ok": (
                conformant
                and bool(report.components)
                and report.state.value == "healthy"
            ),
            "state": report.state.value,
            "components": report.components,
            "component_count": len(report.components),
            "detail": detail,
        }

    @router.get("/runs/{run_id}/metrics")
    def run_metrics(
        run_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        if agents.get_run(run_id, user.user_id) is None:
            return {"metrics": {
                "run_id": run_id,
                "status": "unknown",
            }}
        return {"metrics": agents.run_metrics(run_id)}

    @router.get("/permissions")
    def permissions(
        include_revoked: bool = Query(default=False),
        all: bool = Query(default=False),
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        owner = "all" if all and user.is_admin else f"user:{user.user_id}"
        grants = security.list_grants(owner) if owner != "all" else []
        return {"grants": [
            {
                "id": grant.grant_id,
                "grant_id": grant.grant_id,
                "capability": grant.capability,
                "resource_pattern": grant.resource_pattern,
                "principal_id": grant.principal_id,
                "expires_at": grant.expires_at,
                "scope_id": None,
                "temporal_scope": "persistent",
            }
            for grant in grants
        ]}

    @router.delete("/permissions/{grant_id}")
    def revoke_permission(
        grant_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        owner = f"user:{user.user_id}"
        return {"revoked": security.revoke_grant(grant_id, owner)}

    @router.get("/ops/alerts")
    def legacy_alerts(
        limit: int = Query(default=100, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        admin(user)
        return {"alerts": [
            item.model_dump(mode="json")
            for item in operations.alerts.list(limit)
        ]}

    @router.get("/system/orchestration")
    def orchestration(user: UserPrincipal = Depends(current_user)) -> dict:
        metadata = tools.catalog.list()
        return {
            "tools": {
                "names": [item.name for item in metadata],
                "metadata": [
                    {
                        **item.model_dump(mode="json"),
                        "permissions": [
                            f"{key}:{value}"
                            for key, value in item.permissions.items()
                        ],
                    }
                    for item in metadata
                ],
            },
            "agents": [
                definition.model_dump(mode="json")
                for definition in agents.list_definitions(user.user_id, is_admin=user.is_admin)
            ],
        }

    @router.get("/events/stream")
    async def event_stream(user: UserPrincipal = Depends(current_user)) -> StreamingResponse:
        async def events():
            yield f"event: ready\ndata: {json.dumps({'type': 'ready'})}\n\n"
            seen: set[str] = {
                event.event_id for event in knowledge.recent_events(100)
            }
            idle_seconds = 0
            while True:
                for event in reversed(knowledge.recent_events(100)):
                    if event.event_id in seen:
                        continue
                    seen.add(event.event_id)
                    if not user.is_admin and event.actor_user_id != user.user_id:
                        continue
                    yield _knowledge_event_message(event)
                await asyncio.sleep(1)
                idle_seconds += 1
                if idle_seconds >= 15:
                    idle_seconds = 0
                    yield ": keepalive\n\n"

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"cache-control": "no-cache", "x-accel-buffering": "no"},
        )

    @router.get("/knowledge/admin/overview")
    def knowledge_overview(
        limit: int = Query(default=500, ge=1, le=2000),
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        health = knowledge.health()
        stats = health.get("knowledge", {})
        return {
            **health,
            "knowledge": {
                "total": stats.get("total", 0),
                "by_scope": {"personal": stats.get("total", 0)},
                "top_used": [],
                "contradictions": [],
            },
            "memory": {
                "total": health.get("memories", 0),
                "by_type": {},
                "expired": 0,
            },
            "mailbox": {"messages": 0, "by_status": {}},
            "recent_knowledge_events": [],
        }

    @router.get("/knowledge/admin/retrieval-health")
    def retrieval_health(user: UserPrincipal = Depends(current_user)) -> dict:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        health = knowledge.retrieval_health(is_admin=True)
        return {
            **health,
            "ok": health["healthy"],
            "fallback": False,
            "detail": health.get("error") or "retrieval is available",
        }

    @router.post("/knowledge/admin/reindex-embeddings")
    def reindex_embeddings(user: UserPrincipal = Depends(current_user)) -> dict:
        return knowledge.reindex_all(is_admin=user.is_admin)

    @router.get("/knowledge/search")
    def knowledge_search_get(
        q: str = Query(default=""),
        limit: int = Query(default=30, ge=1, le=200),
        organization_id: str = Query(default=""),
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        identity.require_organization_membership(user, organization_id or None)
        results = knowledge.search(KnowledgeQuery(
            text=q,
            scopes=(KnowledgeScope.PERSONAL, KnowledgeScope.ORGANIZATION),
            user_id=user.user_id,
            organization_id=organization_id or None,
            is_admin=user.is_admin,
            limit=limit,
        ))
        return {"results": [item.model_dump(mode="json") for item in results]}

    @router.post("/knowledge/items")
    def knowledge_create_legacy(
        body: dict,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        organization_id = body.get("organization_id") or None
        if (
            organization_id
            and not user.is_admin
            and organization_id not in identity.organization_ids(user)
        ):
            raise ForbiddenError("organization membership required")
        item = knowledge.write(
            KnowledgeCreateRequest(
                content=str(body.get("content") or ""),
                scope=body.get("scope") or "personal",
                kind=body.get("kind") or "note",
                organization_id=organization_id,
            ),
            user.user_id,
            organization_id,
            is_admin=user.is_admin,
        )
        return {"item": _knowledge_item(item)}

    @router.delete("/memories/{memory_id}")
    def delete_memory(
        memory_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        return {"deleted": knowledge.delete_memory(memory_id, user.user_id)}

    @router.get("/insights/v2/summary")
    def insight_summary(
        device_id: str = Query(...),
        days: int = Query(default=7, ge=1, le=365),
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        insights = devices.list_insights(user.user_id, device_id, days)
        trend = devices.trend(user.user_id, device_id, days)
        return {
            "device_id": device_id,
            "days": days,
            "insights": [item.model_dump(mode="json") for item in insights],
            "trend": [item.model_dump(mode="json") for item in trend],
            "totals": {
                "focus_minutes": sum(item.focus_minutes for item in insights),
                "screen_minutes": sum(item.screen_minutes for item in insights),
                "events": sum(item.event_count for item in insights),
            },
        }

    @router.get("/workflows")
    def list_workflows(
        limit: int = Query(default=100, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        return {"workflows": [
            {
                "id": item.workflow_id,
                "workflow_id": item.workflow_id,
                "status": item.status,
                "created_at": item.created_at,
                "updated_at": item.updated_at,
                "steps": [step.model_dump(mode="json") for step in item.steps],
            }
            for item in agents.list_workflows(user.user_id, limit)
        ]}

    @router.post("/workflows/{workflow_id}/resume")
    def resume_workflow(
        workflow_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        workflow = agents.advance_workflow(workflow_id, user.user_id)
        return {"workflow": workflow.model_dump(mode="json") if workflow else None}

    @router.post("/workflows/{workflow_id}/cancel")
    def cancel_workflow(
        workflow_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict:
        workflow = agents.set_workflow_status(workflow_id, user.user_id, "cancelled")
        return {"workflow": workflow.model_dump(mode="json") if workflow else None}

    return router
