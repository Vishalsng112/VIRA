"""Core HTTP routes: auth, chat, conversations, runs, memories and operations."""
from __future__ import annotations

import asyncio
import json
import secrets
import time
import uuid
from asyncio import Future, TimeoutError as AsyncTimeoutError
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
    status,
)
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    RedirectResponse,
    StreamingResponse,
)
from loguru import logger
from pydantic import BaseModel

from vira.core import errors
from vira.agent.progress import hub as progress_hub
from vira.api.http_helpers import (
    _chat_http_error,
    _error_text,
    _preserve_redacted_values,
    _redact,
)
from vira.api.models import (
    AgentStateRequest,
    ChatRequest,
    ConfigReplaceRequest,
    ConfigUpdateRequest,
    ContextUpdateRequest,
    ConversationCreateRequest,
    ConversationUpdateRequest,
    DiagnosticReportRequest,
    EventPublishRequest,
    MemoryCreateRequest,
    MemoryFeedbackRequest,
    ModelSelectRequest,
    PasswordChangeRequest,
)
from vira.api.deps import correlation_id_of
from vira.identity.auth import auth, database, models
from vira.identity.auth import database as auth_database
from vira.integrations.llm import catalog as model_catalog
from vira.platform.kernel import Event, EventPriority
from vira.integrations.llm import guidance as model_guidance
from vira.security.redaction import redact as redact_secrets


def _agent_service(kernel):
    return getattr(kernel, "agent_service", None)


def build_core_router(kernel, auth_deps, stream_manager):
    router = APIRouter()
    get_current_user = auth_deps["get_current_user"]
    require_admin = auth_deps["require_admin"]
    security_config = kernel.config_manager.get("security", {}) or {}
    session_max_age = kernel.config_manager.get("auth.session_max_age", 86400)
    static_dir = Path(__file__).resolve().parents[2] / "web" / "static"
    active_runs = {}
    # --- Public endpoints (no auth) ---

    @router.get("/")
    async def root(request: Request):
        principal = auth.resolve_principal(request.session.get("session_id"))
        if principal:
            return RedirectResponse(url="/app", status_code=302)
        return RedirectResponse(
            url="/setup" if not auth.admin_exists() else "/login",
            status_code=302,
        )

    def _app_index() -> FileResponse:
        return FileResponse(
            str(static_dir / "app" / "index.html"),
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )

    @router.get("/login")
    async def login_page(request: Request):
        principal = auth.resolve_principal(request.session.get("session_id"))
        if principal:
            return RedirectResponse(url="/app", status_code=302)
        if not auth.admin_exists():
            return RedirectResponse(url="/setup", status_code=302)
        return _app_index()

    @router.get("/setup")
    async def setup_page(request: Request):
        if auth.admin_exists():
            return RedirectResponse(url="/login", status_code=302)
        return _app_index()

    @router.get("/dashboard")
    async def dashboard_page(request: Request):
        principal = auth.resolve_principal(request.session.get("session_id"))
        if not principal:
            return RedirectResponse(url="/login", status_code=302)
        if not principal.is_admin:
            return RedirectResponse(url="/app/chat", status_code=302)
        return RedirectResponse(url="/app/operations", status_code=302)

    @router.get("/chat")
    async def chat_page(request: Request):
        if not auth.resolve_principal(request.session.get("session_id")):
            return RedirectResponse(url="/login", status_code=302)
        return RedirectResponse(url="/app/chat", status_code=302)

    @router.get("/forgot")
    async def forgot_page():
        return _app_index()

    @router.get("/app")
    @router.get("/app/{path:path}")
    async def app_page(request: Request, path: str = ""):
        if not auth.resolve_principal(request.session.get("session_id")):
            return RedirectResponse(url="/login", status_code=302)
        return _app_index()

    # --- Auth API endpoints ---

    @router.post("/api/v1/auth/setup")
    async def setup_admin(data: models.SetupRequest):
        if auth.admin_exists():
            raise HTTPException(status_code=400, detail="Admin already exists")
        if data.password != data.confirm_password:
            raise HTTPException(status_code=400, detail="Passwords do not match")
        if len(data.password) < 6:
            raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
        try:
            recovery_code = auth.create_admin(data.username, data.password)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        database.record_auth_audit("setup", "user.create_admin", True)
        if kernel.local_device:
            kernel.local_device.sync_access()  # the new admin owns the server device
        # Return recovery code to be shown to user (they should save it)
        return {"status": "success", "message": "Admin created", "recovery_code": recovery_code}

    @router.post("/api/v1/auth/login")
    async def login(request: Request, data: models.LoginRequest):
        user = auth.authenticate_user_record(data.username, data.password)
        if not user:
            database.record_auth_audit("login", "session.create", False, resource=data.username)
            raise HTTPException(status_code=401, detail="Invalid credentials")
        session_id = auth.create_authenticated_session(user, session_max_age)
        request.session.clear()
        request.session["session_id"] = session_id
        database.record_auth_audit("login", "session.create", True, user_id=int(user["id"]), session_id=session_id)
        return {
            "status": "success",
            "principal": {
                "user_id": int(user["id"]),
                "username": user["username"],
                "roles": [user["role"]],
                "session_id": session_id,
            },
        }

    @router.post("/api/v1/auth/logout")
    async def logout(request: Request):
        session_id = request.session.get("session_id")
        principal = auth.resolve_principal(session_id)
        if session_id:
            auth.revoke_session(session_id, principal.user_id if principal else None)
        request.session.clear()
        return {"status": "success"}

    @router.post("/api/v1/auth/password/reset")
    async def forgot_password(data: models.ForgotRequest):
        if data.new_password != data.confirm_password:
            raise HTTPException(status_code=400, detail="Passwords do not match")
        if len(data.new_password) < 6:
            raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
        success = auth.reset_password(data.username, data.recovery_code, data.new_password)
        if not success:
            raise HTTPException(status_code=400, detail="Invalid username or recovery code")
        return {"status": "success", "message": "Password reset successfully"}

    @router.get("/api/v1/auth/me")
    async def current_principal(principal: auth.Principal = Depends(get_current_user)):
        return {
            "user_id": principal.user_id,
            "user_public_id": principal.public_id,
            "username": principal.username,
            "roles": list(principal.roles),
            "session_id": principal.session_id,
        }

    @router.post("/api/v1/diagnostics")
    async def submit_client_diagnostics(
        report: DiagnosticReportRequest,
        principal: auth.Principal = Depends(get_current_user),
    ):
        """Store an opt-in, already-redacted client diagnostic report."""
        payload = redact_secrets(report.model_dump())
        database.record_auth_audit(
            "client_diagnostic",
            "diagnostics.submit",
            True,
            user_id=principal.user_id,
            resource=payload.get("platform"),
            details=json.dumps(payload, default=str)[:8000],
            target=str(payload.get("app_version") or "")[:100],
        )
        return {"status": "recorded"}

    router.add_api_route("/api/v1/auth/bootstrap", setup_admin, methods=["POST"])

    @router.post("/api/v1/auth/password/change")
    async def change_password(data: PasswordChangeRequest, request: Request,
                              principal: auth.Principal = Depends(get_current_user)):
        if len(data.new_password) < 8:
            raise errors.ValidationFailed("Password must be at least 8 characters")
        if not auth.change_password(principal.user_id, data.current_password, data.new_password):
            raise errors.Forbidden("Current password is incorrect", code="invalid_credentials")
        request.session.clear()  # every session, including this one, was revoked
        return {"status": "success"}

    @router.post("/api/v1/auth/sessions/revoke-all")
    async def revoke_all_sessions(request: Request,
                                  principal: auth.Principal = Depends(get_current_user)):
        database.revoke_user_sessions(principal.user_id)
        database.record_auth_audit("logout", "session.revoke_all", True, user_id=principal.user_id)
        request.session.clear()
        return {"status": "success"}

    # Compatibility aliases for the current local UI.

    # --- Protected API endpoints (require authentication) ---

    # @router.post("/api/v1/events/publish")
    # async def publish_event(request: EventPublishRequest, user: str = Depends(get_current_user)):
    #     # ... existing logic ...
    #     try:
    #         priority = getattr(EventPriority, request.priority.upper(), EventPriority.NORMAL)
    #     except AttributeError:
    #         priority = EventPriority.NORMAL
    #     event = Event(type=request.type, data=request.data, source=request.source, priority=priority)
    #     kernel.metrics_manager.increment_counter("events_published", labels={"type": request.type})
    #     return {"status": "published", "correlation_id": event.correlation_id}

    @router.post("/api/v1/events/publish")
    async def publish_event(request: EventPublishRequest, http_request: Request,
                            user: auth.Principal = Depends(require_admin)):
        """Legacy administrator tool.

        ``source`` is only a descriptive label (it is not authentication).  The
        human actor comes from the authenticated session; the event carries no
        device identity, so it is visible on streams to administrators and the
        acting user only.  Endpoint devices must use /api/v1/devices/{id}/events:batch.
        """
        try:
            priority = getattr(EventPriority, request.priority.upper(), EventPriority.NORMAL)
        except AttributeError:
            priority = EventPriority.NORMAL

        event = Event(
            type=request.type,
            data=request.data,
            source=f"api:{request.source}"[:64],
            priority=priority,
            kind=request.kind,
            durable=request.durable,
            actor_user_id=user.user_id,
            source_component="admin-api",
            correlation_id=correlation_id_of(http_request),
        )
        try:
            count = await kernel.dispatcher.publish(event)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        database.record_auth_audit(
            "admin", "event.publish", True, user_id=user.user_id, resource=f"event:{request.type}",
            correlation_id=event.correlation_id,
        )
        return {
            "status": "published",
            "correlation_id": event.correlation_id,
            "subscribers": count,
        }

    async def _stream(request: Request, user: auth.Principal):
        sub = stream_manager.connect(user.user_id, user.is_admin, user.session_id)

        async def event_generator():
            try:
                idle = 0
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        data = await asyncio.wait_for(sub.queue.get(), timeout=15)
                        idle = 0
                        yield data
                    except asyncio.TimeoutError:
                        # Keep-alive; also re-validate the session so a revoked or
                        # disabled user's stream ends promptly.
                        if not auth.resolve_principal(user.session_id):
                            break
                        yield ": ping\n\n"
            except asyncio.CancelledError:
                raise
            finally:
                stream_manager.disconnect(sub)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )

    @router.get("/api/v1/events/stream")
    async def stream_events(request: Request, user: auth.Principal = Depends(get_current_user)):
        return await _stream(request, user)


    @router.get("/api/v1/system/context")
    async def get_context(user: auth.Principal = Depends(require_admin)):
        return await kernel.context_manager.get_current_context()

    @router.post("/api/v1/system/context")
    async def update_context(request: ContextUpdateRequest, user: auth.Principal = Depends(require_admin)):
        new_context = await kernel.context_manager.update_context(request.updates)
        return {"status": "updated", "context": new_context}

    @router.get("/api/v1/system/config")
    async def get_config(user: auth.Principal = Depends(require_admin)):
        return _redact(kernel.config_manager.get_all())

    @router.post("/api/v1/system/config")
    async def update_config(request: ConfigUpdateRequest, user: auth.Principal = Depends(require_admin)):
        kernel.config_manager.set(request.key, request.value)
        return {"status": "updated", "key": request.key, "value": request.value}

    @router.put("/api/v1/system/config")
    async def replace_config(request: ConfigReplaceRequest, user: auth.Principal = Depends(require_admin)):
        current = kernel.config_manager.get_all()
        updated = _preserve_redacted_values(request.config, current)
        kernel.config_manager.save(updated)
        await kernel.reload()
        return {"status": "reloaded", "config": _redact(kernel.config_manager.get_all())}

    @router.get("/api/v1/system/metrics")
    async def get_metrics(user: auth.Principal = Depends(require_admin)):
        return kernel.metrics_manager.get_metrics()

    @router.get("/livez")
    async def livez():
        """Unauthenticated liveness probe for containers and load balancers."""
        return {"status": "ok", "service": "vira-server"}

    @router.get("/api/v1/system/health")
    async def health(request: Request):
        """Liveness plus detailed health for administrators.

        Unauthenticated or stale clients receive only the public status so a
        cached dashboard tab cannot spam 401s. The detailed payload is returned
        only for a valid admin session or bearer token.
        """
        token = None
        authorization = request.headers.get("Authorization", "")
        if authorization.startswith("Bearer "):
            candidate = authorization[7:].strip()
            if candidate and not candidate.startswith("vdc_"):
                token = candidate
        token = token or request.session.get("session_id")
        principal = auth.resolve_principal(token) if token else None
        overall = "healthy" if kernel.is_running() else "unhealthy"
        if not principal or not principal.is_admin:
            return {"status": overall, "service": "vira-server"}
        health_status = await kernel.health_check()
        return {
            "status": overall,
            **health_status
        }

    @router.get("/api/v1/system/sensors")
    async def sensor_status(user: auth.Principal = Depends(require_admin)):
        return {"sensors": [sensor.health() for sensor in kernel._sensors]}

    @router.get("/api/v1/system/events/lag")
    async def event_lag(user: auth.Principal = Depends(require_admin)):
        pending = kernel.event_bus.pending_events()
        capacity = kernel.event_bus.max_queue_size
        return {
            "pending_events": pending,
            "capacity": capacity,
            "utilization": pending / capacity if capacity else 0.0,
            "outbox": auth_database.outbox_counts(),
        }

    @router.get("/api/v1/system/events/failed")
    async def failed_events(user: auth.Principal = Depends(require_admin)):
        counts = auth_database.outbox_counts()
        return {
            "dead_letter": counts.get("dead_letter", 0),
            "processing": counts.get("processing", 0),
            "pending": counts.get("pending", 0),
        }

    @router.get("/api/v1/system/orchestration")
    async def orchestration_status(user: auth.Principal = Depends(require_admin)):
        """Return the current agent orchestration runtime state."""
        orchestrator = _agent_service(kernel)
        if orchestrator is None:
            return {
                "available": False,
                "running": False,
                "agents": [],
                "router": {"running": False, "subscribed": False},
                "scheduler": {
                    "max_concurrent": 0,
                    "running_tasks": 0,
                    "pending_tasks": 0,
                },
                "runtime": {
                    "memory_manager": "not_available",
                    "llm_manager": "not_available",
                },
                "tools": {"total": 0, "names": [], "metadata": [], "mcp_connections": 0},
            }

        registry = getattr(orchestrator, "registry", None)
        agents = []
        if registry is not None:
            for metadata in await registry.list_agents():
                capabilities = [
                    capability.dict() if hasattr(capability, "dict") else capability
                    for capability in (metadata.capabilities or [])
                ]
                agents.append({
                    "id": metadata.agent_id,
                    "name": metadata.name,
                    "version": metadata.version,
                    "description": metadata.description,
                    "state": metadata.state.value,
                    "enabled": metadata.enabled,
                    "capabilities": capabilities,
                    "subscribed_events": metadata.subscribed_events,
                    "chat_capable": (
                        "user.message" in (metadata.subscribed_events or [])
                        or "*" in (metadata.subscribed_events or [])
                    ),
                    "interval_seconds": metadata.interval_seconds,
                    "created_at": metadata.created_at,
                    "updated_at": metadata.updated_at,
                })

        scheduler = getattr(orchestrator, "runtime_scheduler", None)
        running_tasks = getattr(scheduler, "_running_tasks", {}) if scheduler else {}
        router_instance = getattr(orchestrator, "router", None)
        tool_registry = getattr(orchestrator, "tool_registry", None)
        tool_names = tool_registry.list() if tool_registry else []
        tool_metadata = tool_registry.metadata() if tool_registry else []
        runtime = getattr(orchestrator, "runtime", None)

        return {
            "available": True,
            "running": bool(getattr(orchestrator, "_running", False)),
            "agents": agents,
            "router": {
                "running": bool(getattr(router_instance, "_running", False)),
                "subscribed": bool(getattr(router_instance, "_subscription_id", None)),
            },
            "scheduler": {
                "max_concurrent": getattr(scheduler, "_max_concurrent", 0) if scheduler else 0,
                "running_tasks": len(running_tasks),
                "pending_tasks": 0,
            },
            "runtime": {
                "memory_manager": "initialized" if runtime and getattr(runtime, "_memory", None) else "not_available",
                "llm_manager": "initialized" if runtime and getattr(runtime, "_llm", None) else "not_available",
            },
            "tools": {
                "total": len(tool_names),
                "names": tool_names,
                "metadata": tool_metadata,
                "mcp_connections": len(getattr(orchestrator, "_mcp_connections", [])),
            },
        }

    # --- Model discovery and switching (first-run recovery) -------------
    def _ollama_runtime():
        config = kernel.config_manager.get_all()
        base_url = model_catalog.configured_ollama_url(config)
        default_model = model_catalog.configured_model(config)
        orchestrator = _agent_service(kernel)
        runtime = getattr(orchestrator, "runtime", None)
        llm = getattr(runtime, "_llm", None) if runtime else None
        current = default_model
        if llm is not None:
            for provider in getattr(llm, "_providers", {}).values():
                if provider.__class__.__name__ == "OllamaProvider":
                    current = getattr(provider, "model", None) or current
                    break
        return config, base_url, default_model, current, llm

    @router.get("/api/v1/models")
    async def list_models(user: auth.Principal = Depends(get_current_user)):
        """Installed Ollama models plus the configured and active model."""
        config, base_url, default_model, current_model, _llm = _ollama_runtime()
        reachable = True
        error = None
        try:
            installed = await asyncio.to_thread(model_catalog.list_ollama_models, base_url, 3.0)
        except Exception as exc:  # noqa: BLE001 - surface a helpful state, not a 500
            installed = []
            reachable = False
            error = str(exc)
        names = {item["name"] for item in installed}
        if default_model and default_model not in names:
            installed.append({
                "name": default_model,
                "size": None,
                "parameter_size": None,
                "quantization": None,
                "family": None,
                "modified_at": None,
                "installed": False,
            })
            names.add(default_model)
        for item in installed:
            item.setdefault("installed", reachable)
            item["current"] = item["name"] == current_model
            item["configured"] = item["name"] == default_model
        ram = model_guidance.hardware_ram_gb()
        return {
            "provider": "ollama",
            "ollama_url": base_url,
            "reachable": reachable,
            "error": error,
            "default_model": default_model,
            "current_model": current_model,
            "num_ctx": model_catalog.configured_context(config),
            "models": installed,
            "can_select": bool(getattr(user, "is_admin", False)),
            "guidance": model_guidance.recommend(ram),
            "cloud_fallback": model_guidance.cloud_fallback(),
        }

    @router.get("/api/v1/models/openai")
    async def openai_compatible_models():
        """OpenAI-compatible model discovery for local chat clients.

        VIRA's own web UI uses ``/api/v1/models``. Some local clients probe the
        standard OpenAI path; return installed Ollama models in that shape rather
        than a confusing 404.
        """
        _config, base_url, default_model, _current, _llm = _ollama_runtime()
        try:
            installed = await asyncio.to_thread(model_catalog.list_ollama_models, base_url, 3.0)
        except Exception:  # noqa: BLE001 - discovery must not fail hard
            installed = []
        names = [item.get("name") for item in installed if item.get("name")]
        if default_model and default_model not in names:
            names.append(default_model)
        return {
            "object": "list",
            "data": [
                {
                    "id": name,
                    "object": "model",
                    "created": 0,
                    "owned_by": "vira",
                }
                for name in names
            ],
        }

    @router.post("/api/v1/models/select")
    async def select_model(request: ModelSelectRequest,
                            user: auth.Principal = Depends(require_admin)):
        """Switch the active Ollama model without restarting the server."""
        chosen = (request.model or "").strip()
        if not chosen:
            raise HTTPException(status_code=400, detail="model is required")
        config, base_url, default_model, current_model, llm = _ollama_runtime()
        try:
            installed = await asyncio.to_thread(model_catalog.list_ollama_models, base_url, 3.0)
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "model_unreachable",
                    "message": f"Ollama is not reachable at {base_url}: {exc}",
                    "next_steps": [
                        "Start Ollama (`ollama serve`) or fix VIRA_OLLAMA_URL.",
                        "Run `python -m vira doctor` to re-check the endpoint.",
                    ],
                },
            ) from exc
        names = {item["name"] for item in installed}
        if chosen not in names:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "model_not_installed",
                    "message": f"'{chosen}' is not installed in Ollama.",
                    "available": sorted(names),
                    "next_steps": [f"Run `ollama pull {chosen}`, then retry."],
                },
            )

        llm_config = config.setdefault("llm", {})
        llm_config["default_model"] = chosen
        for entry in llm_config.get("models", []) or []:
            if entry.get("provider") == "ollama":
                entry["model"] = chosen
        kernel.config_manager.save(config)

        if llm is not None:
            for provider_name, provider in getattr(llm, "_providers", {}).items():
                if provider.__class__.__name__ == "OllamaProvider":
                    provider.model = chosen
                    routing = llm._routing_config.setdefault(chosen, [])
                    if provider_name not in routing:
                        routing.append(provider_name)
        registry = getattr(_agent_service(kernel), "registry", None)
        for agent in getattr(registry, "_agent_instances", {}).values():
            if getattr(agent, "model", None) is not None:
                agent.model = chosen
        logger.info("Active chat model switched from {} to {}", current_model, chosen)
        return {
            "status": "updated",
            "model": chosen,
            "previous_model": current_model,
            "default_model": default_model,
        }

    @router.get("/api/v1/agents")
    async def list_agents(user: auth.Principal = Depends(require_admin)):
        orchestrator = _agent_service(kernel)
        loaded = []
        registry = getattr(orchestrator, "registry", None) if orchestrator else None
        if registry:
            loaded = [
                metadata.dict() if hasattr(metadata, "dict") else metadata
                for metadata in await registry.list_agents()
            ]
        persisted = auth_database.list_agent_definitions()
        return {"agents": persisted, "loaded": loaded}

    @router.patch("/api/v1/agents/{agent_id}")
    async def set_agent_state(
        agent_id: str,
        request: AgentStateRequest,
        user: auth.Principal = Depends(require_admin),
    ):
        orchestrator = _agent_service(kernel)
        registry = getattr(orchestrator, "registry", None) if orchestrator else None
        if not registry or not await registry.set_enabled(agent_id, request.enabled):
            raise HTTPException(status_code=404, detail="Agent not found")
        if not auth_database.set_agent_definition_enabled(agent_id, request.enabled):
            raise HTTPException(status_code=404, detail="Agent definition not found")
        return {"agent_id": agent_id, "enabled": request.enabled}

    @router.delete("/api/v1/agents/{agent_id}")
    async def unregister_agent(agent_id: str, user: auth.Principal = Depends(require_admin)):
        orchestrator = _agent_service(kernel)
        registry = getattr(orchestrator, "registry", None) if orchestrator else None
        if not registry or not await registry.unregister(agent_id):
            raise HTTPException(status_code=404, detail="Agent not found")
        auth_database.delete_agent_definition(agent_id)
        return {"status": "unregistered", "agent_id": agent_id}

    @router.get("/api/v1/tools/calls")
    async def list_tool_calls(user: auth.Principal = Depends(require_admin)):
        return {"tool_calls": auth_database.list_tool_calls()}

    @router.post("/api/v1/conversations")
    async def create_conversation(
        request: ConversationCreateRequest,
        user: auth.Principal = Depends(get_current_user),
    ):
        conversation_id = auth_database.create_conversation(
            user.user_id, request.title, incognito=request.incognito
        )
        return auth_database.get_conversation(conversation_id, user.user_id)

    @router.get("/api/v1/conversations")
    async def list_conversations(
        limit: int = 50,
        offset: int = 0,
        user: auth.Principal = Depends(get_current_user),
    ):
        return {"conversations": auth_database.list_conversations(user.user_id, limit, offset)}

    @router.get("/api/v1/conversations/{conversation_id}")
    async def get_conversation(conversation_id: str, user: auth.Principal = Depends(get_current_user)):
        conversation = auth_database.get_conversation(conversation_id, user.user_id)
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return conversation

    @router.patch("/api/v1/conversations/{conversation_id}")
    async def update_conversation(
        conversation_id: str,
        request: ConversationUpdateRequest,
        user: auth.Principal = Depends(get_current_user),
    ):
        if not auth_database.update_conversation(
            conversation_id, user.user_id, request.title, request.archived
        ):
            raise HTTPException(status_code=404, detail="Conversation not found")
        return auth_database.get_conversation(conversation_id, user.user_id)

    @router.delete("/api/v1/conversations/{conversation_id}")
    async def delete_conversation(conversation_id: str, user: auth.Principal = Depends(get_current_user)):
        if not auth_database.delete_conversation(conversation_id, user.user_id):
            raise HTTPException(status_code=404, detail="Conversation not found")
        return {"status": "deleted", "conversation_id": conversation_id}

    @router.delete("/api/v1/conversations")
    async def delete_all_conversations(user: auth.Principal = Depends(get_current_user)):
        count = auth_database.delete_all_conversations(user.user_id)
        return {"status": "deleted", "count": count}

    @router.get("/api/v1/conversations/{conversation_id}/messages")
    async def list_messages(
        conversation_id: str,
        limit: int = 50,
        offset: int = 0,
        user: auth.Principal = Depends(get_current_user),
    ):
        if not auth_database.get_conversation(conversation_id, user.user_id):
            raise HTTPException(status_code=404, detail="Conversation not found")
        return {"messages": auth_database.list_messages(conversation_id, user.user_id, limit, offset)}

    @router.get("/api/v1/runs")
    async def list_runs(status: Optional[str] = None, limit: int = 50,
                        user: auth.Principal = Depends(get_current_user)):
        return {"runs": auth_database.list_runs(user.user_id, status, limit)}

    @router.get("/api/v1/runs/{run_id}")
    async def get_run(run_id: str, user: auth.Principal = Depends(get_current_user)):
        run = auth_database.get_run(run_id, user.user_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        return run

    @router.post("/api/v1/runs/{run_id}/resume")
    async def resume_run(run_id: str, http_request: Request,
                         user: auth.Principal = Depends(get_current_user)):
        """Resume a failed/interrupted run with its original user message."""
        run = auth_database.get_run(run_id, user.user_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        if run.get("status") not in ("failed", "queued"):
            raise HTTPException(
                status_code=409,
                detail=f"Only failed or queued runs can be resumed (current: {run.get('status')})",
            )
        if not run.get("input_message_id"):
            raise HTTPException(status_code=409, detail="Run has no original message")
        request = ChatRequest(
            message="",
            conversation_id=run["conversation_id"],
            retry_run_id=run_id,
        )
        result = await _submit_chat(
            request, http_request, user,
            conversation_id=run["conversation_id"],
            idempotency_key_override=str(uuid.uuid4()),
        )
        return {**result, "resumed_from": run_id}

    @router.post("/api/v1/runs/{run_id}/cancel")
    async def cancel_run(run_id: str,
                         user: auth.Principal = Depends(get_current_user)):
        run = auth_database.get_run(run_id, user.user_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        if run.get("status") in ("succeeded", "failed", "cancelled"):
            raise HTTPException(
                status_code=409,
                detail=f"Run is already {run.get('status')}",
            )
        from vira.agent.runtime import cancellation
        cancellation.request(run_id)
        active = active_runs.get(run_id)
        if active and not active["future"].done():
            active["future"].set_result(
                {"stopped": "cancelled", "response": ""})
        status = "cancelled" if run.get("status") == "queued" else "cancelling"
        auth_database.update_run(run_id, status)
        progress_hub.emit(run_id, {
            "type": "cancelling", "run_id": run_id, "ts": time.time(),
        })
        return {"run_id": run_id, "status": status}

    @router.get("/api/v1/runs/{run_id}/events")
    async def get_run_events(run_id: str, after: int = 0, limit: int = 500,
                             user: auth.Principal = Depends(get_current_user)):
        if not auth_database.get_run(run_id, user.user_id):
            raise HTTPException(status_code=404, detail="Run not found")
        from vira.agent.runtime.run_store import list_events
        return {"events": list_events(run_id, after, limit)}

    router.add_api_route(
        "/api/v1/chat/runs/{run_id}/events", get_run_events, methods=["GET"])
    router.add_api_route(
        "/api/v1/chat/runs/{run_id}/cancel", cancel_run, methods=["POST"])

    @router.get("/api/v1/runs/{run_id}/timeline")
    async def get_run_timeline(run_id: str, user: auth.Principal = Depends(get_current_user)):
        run = auth_database.get_run(run_id, user.user_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        from vira.agent.runtime.run_store import timeline
        return {
            "run": {
                "id": run.get("id"),
                "status": run.get("status"),
                "error": run.get("error"),
                "created_at": run.get("created_at"),
                "updated_at": run.get("updated_at"),
            },
            "timeline": timeline(run_id),
        }

    @router.get("/api/v1/runs/{run_id}/metrics")
    async def get_run_metrics(run_id: str,
                              user: auth.Principal = Depends(get_current_user)):
        run = auth_database.get_run(run_id, user.user_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        from vira.agent.runtime.metrics import summarize
        return {"run": {
            "id": run.get("id"),
            "status": run.get("status"),
            "agent_id": run.get("agent_id"),
        }, "metrics": summarize(run_id)}

    @router.post("/api/v1/memories")
    async def create_memory(
        request: MemoryCreateRequest,
        user: auth.Principal = Depends(get_current_user),
    ):
        if request.conversation_id:
            conversation = auth_database.get_conversation(request.conversation_id, user.user_id)
            if conversation and conversation.get("incognito"):
                raise HTTPException(status_code=400, detail="Memories cannot be stored for incognito chats")
        memory_id = auth_database.store_memory(
            user_id=user.user_id,
            content=request.content,
            agent_id=request.agent_id,
            conversation_id=request.conversation_id,
            memory_type=request.memory_type,
            metadata=request.metadata,
            importance=request.importance,
            expires_at=request.expires_at,
        )
        return {"id": memory_id, "status": "stored"}

    @router.get("/api/v1/memories")
    async def search_memories(
        query: str = "",
        limit: int = 10,
        agent_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
        memory_type: Optional[str] = None,
        user: auth.Principal = Depends(get_current_user),
    ):
        return {
            "memories": auth_database.search_memories(
                user.user_id, query, limit, agent_id, conversation_id, memory_type
            )
        }

    @router.post("/api/v1/memories/{memory_id}/feedback")
    async def memory_feedback(memory_id: str, request: MemoryFeedbackRequest,
                              user: auth.Principal = Depends(get_current_user)):
        if request.muted is not None:
            updated = auth_database.set_memory_muted(
                memory_id, user.user_id, request.muted)
        else:
            updated = auth_database.record_memory_feedback(
                memory_id, user.user_id, request.useful, request.note)
        if not updated:
            raise HTTPException(status_code=404, detail="Memory not found")
        return {
            "status": "updated",
            "memory_id": memory_id,
            "muted": request.muted,
            "useful": request.useful if request.muted is None else None,
        }

    @router.delete("/api/v1/memories/{memory_id}")
    async def delete_memory(memory_id: str, user: auth.Principal = Depends(get_current_user)):
        if not auth_database.delete_memory(memory_id, user.user_id):
            raise HTTPException(status_code=404, detail="Memory not found")
        return {"status": "deleted", "memory_id": memory_id}

    @router.get("/api/v1/system/security")
    async def security_status(user: auth.Principal = Depends(require_admin)):
        """Return safe, read-only security and trust information for the dashboard."""
        security_manager = getattr(kernel, "security_manager", None)
        dispatcher = getattr(kernel, "dispatcher", None)
        config_manager = getattr(kernel, "config_manager", None)
        orchestrator = _agent_service(kernel)
        tool_registry = getattr(orchestrator, "tool_registry", None) if orchestrator else None

        config = config_manager.get_all() if config_manager else {}
        auth_config = config.get("auth", {}) if isinstance(config, dict) else {}
        security_config = config.get("security", {}) if isinstance(config, dict) else {}
        session_max_age = auth_config.get("session_max_age", 86400)

        tool_policies = []
        if tool_registry:
            for name, tool in getattr(tool_registry, "_tools", {}).items():
                permissions = getattr(tool, "permissions", None)
                tool_policies.append({
                    "name": name,
                    "actions": list(getattr(permissions, "actions", []) or []),
                })

        return {
            "posture": {
                "authentication": "bcrypt password verification",
                "session": "signed cookie session",
                "authorization": "central permission manager",
                "event_policy": "event publish/subscribe is authorized at the event plane",
                "dashboard_access": "authenticated users only",
            },
            "authentication": {
                "admin_configured": bool(auth.admin_exists()),
                "password_hashing": "bcrypt",
                "recovery_codes": "bcrypt-hashed and never displayed",
                "session_cookie": "vira_session",
                "session_max_age_seconds": session_max_age,
                "https_only": bool(kernel.config_manager.get("auth.https_only", True)),
                "same_site": "lax",
            },
            "authorization": {
                "granted_permissions": sorted(security_manager.list_permissions()) if security_manager else [],
                "policy_default": (security_config.get("policy") or {}).get("default", "deny"),
                "deny_rules_configured": len(getattr(security_manager, "_deny_rules", set())) if security_manager else 0,
            },
            "event_dispatch": {
                "security_enabled": bool(dispatcher and getattr(dispatcher, "_security", None)),
                "pipeline_enabled": bool(dispatcher and getattr(dispatcher, "_pipeline", None)),
                "unauthorized_event_behavior": "deny publication and return an error",
            },
            "agent_runtime": {
                "llm_calls_require_permission": True,
                "tool_calls_require_permission": True,
                "memory_operations_require_permission": True,
            },
            "tools": {
                "registered": tool_policies,
                "mcp_connections": len(getattr(orchestrator, "_mcp_connections", [])) if orchestrator else 0,
            },
            "visibility_limits": [
                "Persistent authentication decisions are recorded in the auth_audit table.",
                "Session revocation is currently performed by logout and password reset.",
                "HTTPS is enforced for authentication cookies; terminate TLS at the configured reverse proxy.",
            ],
        }

    async def _submit_chat(
        request: ChatRequest,
        http_request: Request,
        user: auth.Principal,
        conversation_id: Optional[str] = None,
        progress_queue: Optional[asyncio.Queue] = None,
        idempotency_key_override: Optional[str] = None,
        on_prepared=None,
    ):
        orchestrator = _agent_service(kernel)
        registry = getattr(orchestrator, "registry", None) if orchestrator else None
        if not registry or not await registry.find_by_event("user.message"):
            raise _chat_http_error(
                503,
                "No chat agent is available. Enable the Chatbot agent and restart VIRA.",
                stage="agent",
                user_message=request.message,
                next_steps=[
                    "Run `python -m vira doctor` and fix the Chatbot check.",
                    "Set agents[].enabled: true for the Chatbot in config.yaml.",
                    "Restart VIRA after changing config.yaml.",
                ],
            )
        if request.agent_id:
            known = await registry.list_agents()
            match = next(
                (meta for meta in known
                 if request.agent_id in (meta.agent_id, meta.name)), None)
            if match is None:
                raise _chat_http_error(
                    400, f"Unknown agent_id '{request.agent_id}'", stage="request",
                    user_message=request.message, recoverable=False,
                    next_steps=[
                        "Use an agent_id or name from /api/v1/agents.",
                        "Use 'chatbot' for the general assistant.",
                    ],
                )
            subscribed = match.subscribed_events or []
            if "user.message" not in subscribed and "*" not in subscribed:
                raise _chat_http_error(
                    400,
                    f"Agent '{match.name}' handles scheduled tasks, not interactive chat.",
                    stage="request", user_message=request.message,
                    recoverable=False,
                    next_steps=[
                        "Use 'chatbot' for interactive chat.",
                        "Create an agent schedule for this agent instead.",
                    ],
                )
            from vira.agent.profiles.loader import load_definitions
            workspace = (
                kernel.config_manager.get("tools.workspace_root")
                or kernel.config_manager.get("workspace.root")
                or "."
            )
            definitions = load_definitions(workspace=str(workspace))
            definition = next(
                (item for item in definitions.values()
                 if request.agent_id in (item.name, f"profile:{item.name}")),
                None,
            )
            if definition is not None and (
                    definition.hidden or definition.mode == "subagent"):
                raise _chat_http_error(
                    400,
                    f"Agent '{definition.name}' is a specialist and cannot be selected for chat.",
                    stage="request", user_message=request.message,
                    recoverable=False,
                    next_steps=[
                        "Choose a primary profile from /api/v1/chat/agents.",
                        "Keep specialist profiles for subagent delegation.",
                    ],
                )
        correlation_id = correlation_id_of(http_request)
        idempotency_key = idempotency_key_override or http_request.headers.get("Idempotency-Key")
        if not idempotency_key and not request.retry_run_id:
            raise _chat_http_error(
                400, "Idempotency-Key header is required", stage="request",
                user_message=request.message, recoverable=False,
            )
        # Optional device context: accepted only for a device the caller may use.
        device_id = None
        if request.device_id:
            device_id = kernel.device_service.validate_user_device(user, request.device_id)
        conversation_id = conversation_id or request.conversation_id
        if conversation_id is None:
            conversation_id = auth_database.create_conversation(user.user_id)
        conversation = auth_database.get_conversation(conversation_id, user.user_id)
        if not conversation:
            raise _chat_http_error(
                404, "Conversation not found", stage="request",
                conversation_id=conversation_id, user_message=request.message,
                recoverable=False,
            )

        retry_run = None
        if request.retry_run_id:
            retry_run = auth_database.get_run(request.retry_run_id, user.user_id)
            if not retry_run or retry_run.get("conversation_id") != conversation_id:
                raise _chat_http_error(
                    404, "Run not found in this conversation", stage="request",
                    conversation_id=conversation_id, user_message=request.message,
                    recoverable=False,
                )
            original = auth_database.get_message(retry_run["input_message_id"], user.user_id)
            if not original:
                raise _chat_http_error(
                    404, "The original message for this run no longer exists",
                    stage="request", conversation_id=conversation_id,
                    run_id=request.retry_run_id, user_message=request.message,
                    recoverable=False,
                )
            user_message = original
            message_text = str(original["content"])
            idempotency_key = None
        else:
            existing = auth_database.get_message_by_idempotency(user.user_id, idempotency_key)
            if existing:
                return {
                    "conversation_id": existing["conversation_id"],
                    "message_id": existing["id"],
                    "run_id": existing["run_id"],
                    "status": "queued",
                    "correlation_id": existing["correlation_id"],
                }
            message_text = request.message
            user_message = auth_database.append_message(
                conversation_id,
                user.user_id,
                "user",
                message_text,
                correlation_id=correlation_id,
                idempotency_key=idempotency_key,
                metadata=request.metadata,
                created_by_device_id=device_id,
            )
        history_rows = auth_database.list_messages(conversation_id, user.user_id, limit=20)
        history = [{"role": row["role"], "content": row["content"]} for row in history_rows]
        run_id = auth_database.create_run(
            conversation_id, user.user_id, user_message["id"],
            request.agent_id or (retry_run.get("agent_id") if retry_run else None),
            correlation_id,
        )

        response_future = Future()
        if on_prepared is not None:
            on_prepared({
                "run_id": run_id,
                "conversation_id": conversation_id,
                "message_id": user_message["id"],
                "correlation_id": correlation_id,
                "response_future": response_future,
            })
        progress_hub.begin(run_id, progress_queue)
        progress_hub.emit(run_id, {
            "type": "started", "run_id": run_id, "ts": time.time(),
        })
        trace: List[Dict[str, Any]] = []
        timed_out = False
        chat_timeout = float(kernel.config_manager.get(
            "api.chat_timeout_seconds", 600))

        async def on_response(event: Event):
            data = event.data if isinstance(event.data, dict) else {}
            if (event.type == "agent.response" and
                data.get("conversation_id") == conversation_id and
                data.get("run_id") in (None, run_id) and
                not response_future.done()):
                response_future.set_result(data)

        response_subscription = kernel.event_bus.subscribe_all(on_response)

        try:
            # A user action: identity comes from the authenticated session, and the
            # optional device only after the access check above.  The event has no
            # device_id so it is streamed to this user alone.
            event = Event(
                type="user.message",
                data={
                    "message": message_text,
                    "conversation_id": conversation_id,
                    "history": history,
                    "run_id": run_id,
                    "user_id": user.user_id,
                    "device_id": device_id,
                    # Explicit routing: only the named agent answers. Without it
                    # the default ChatAgent handles the turn.
                    "agent_id": request.agent_id,
                    # Sticky workspace for every sandbox tool call in the run.
                    "workspace": request.workspace or request.metadata.get("workspace"),
                },
                source="api",
                correlation_id=correlation_id,
                actor_user_id=user.user_id,
                source_component="chat-api",
            )
            auth_database.update_run(run_id, "running")
            await kernel.dispatcher.publish(event)

            result = await asyncio.wait_for(
                response_future, timeout=chat_timeout)
            trace = progress_hub.end(run_id)
            from vira.agent.runtime import cancellation
            cancelled = (result.get("stopped") == "cancelled"
                         or cancellation.is_cancelled(run_id))
            assistant_message = auth_database.append_message(
                conversation_id,
                user.user_id,
                "assistant",
                result.get("response", ""),
                correlation_id=correlation_id,
                run_id=run_id,
                metadata={"trace": trace, "cancelled": True} if (trace and cancelled)
                else ({"trace": trace} if trace else None),
                created_by_device_id=None,
            )
            truncated = result.get("stopped") == "max_tokens"
            unverified = result.get("stopped") == "unverified"
            repeated = result.get("stopped") == "repeat"
            status = ("cancelled" if cancelled else
                      "failed" if (truncated or unverified or repeated)
                      else "succeeded")
            error = ("cancelled by user" if cancelled else
                     "model output limit reached before completion"
                     if truncated else
                     "required verification was not completed"
                     if unverified else
                     "repeated identical tool calls made no progress"
                     if repeated else None)
            auth_database.update_run(
                run_id, status,
                result_message_id=assistant_message["id"],
                error=error,
            )
            return {
                "conversation_id": conversation_id,
                "message_id": user_message["id"],
                "run_id": run_id,
                "response": result.get("response"),
                "status": status,
                "error": error,
                "verification": result.get("verification") or {},
                "correlation_id": correlation_id,
            }
        except AsyncTimeoutError:
            timed_out = True
            from vira.agent.runtime import cancellation
            cancellation.request(run_id)
            auth_database.update_run(
                run_id, "failed",
                error="Agent did not respond before the API timeout")
            raise _chat_http_error(
                504,
                "The model did not answer in time. The local model may still be loading.",
                stage="model_timeout",
                run_id=run_id,
                conversation_id=conversation_id,
                user_message=message_text,
                next_steps=[
                    "Retry after the model has finished loading.",
                    "Run `python -m vira doctor` to check the model and its context size.",
                    "Switch to a smaller local model or a cloud provider if this repeats.",
                ],
            )
        except HTTPException:
            raise
        except Exception as exc:
            auth_database.update_run(run_id, "failed", error=str(exc))
            logger.exception("chat run failed")
            raise _chat_http_error(
                500,
                f"The agent failed: {type(exc).__name__}. Your message was saved.",
                stage="model",
                run_id=run_id,
                conversation_id=conversation_id,
                user_message=message_text,
                next_steps=[
                    "Retry the message; the conversation and run are preserved.",
                    "Run `python -m vira doctor` to check Ollama, the model and the database.",
                    "Switch models from the recovery panel, or use a cloud provider.",
                ],
            )
        finally:
            active_runs.pop(run_id, None)
            progress_hub.end(run_id)  # no-op if already collected
            if not timed_out:
                from vira.agent.runtime import cancellation
                cancellation.clear(run_id)
            await kernel.event_bus.unsubscribe(response_subscription)

    @router.post("/api/v1/chat/runs", status_code=202)
    async def submit_chat_run(
        request: ChatRequest,
        http_request: Request,
        user: auth.Principal = Depends(get_current_user),
    ):
        loop = asyncio.get_running_loop()
        prepared_future = loop.create_future()

        def _on_prepared(prepared):
            if not prepared_future.done():
                prepared_future.set_result(prepared)

        task = asyncio.create_task(_submit_chat(
            request, http_request, user, on_prepared=_on_prepared))

        def _finished(done):
            if prepared_future.done():
                # A prepared run continues in the background; consume errors.
                if done.exception() is not None:
                    logger.error("background chat run failed: {}", done.exception())
                return
            if done.cancelled():
                prepared_future.set_exception(RuntimeError("chat run cancelled"))
            elif done.exception() is not None:
                prepared_future.set_exception(done.exception())
            else:
                prepared_future.set_result(done.result())

        task.add_done_callback(_finished)
        prepared = await prepared_future
        if "run_id" not in prepared:
            return prepared
        active_runs[prepared["run_id"]] = {
            "task": task, "future": prepared["response_future"],
        }
        return {
            **{key: value for key, value in prepared.items()
               if key != "response_future"},
            "status": "queued",
            "status_url": f"/api/v1/chat/runs/{prepared['run_id']}",
            "events_url": f"/api/v1/chat/runs/{prepared['run_id']}/events",
        }

    @router.get("/api/v1/chat/runs/{run_id}")
    async def get_chat_run(
        run_id: str,
        user: auth.Principal = Depends(get_current_user),
    ):
        run = auth_database.get_run(run_id, user.user_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        response = None
        if run.get("result_message_id"):
            message = auth_database.get_message(
                run["result_message_id"], user.user_id)
            response = message.get("content") if message else None
        return {
            "run_id": run["id"],
            "conversation_id": run["conversation_id"],
            "status": run["status"],
            "response": response,
            "error": run.get("error"),
            "created_at": run.get("created_at"),
            "updated_at": run.get("updated_at"),
        }

    _stream_tasks: set = set()

    @router.post("/api/v1/chat/stream")
    async def chat_stream_endpoint(request: ChatRequest, http_request: Request,
                                   user: auth.Principal = Depends(get_current_user)):
        """Same as /chat, but streams the agent's activity as NDJSON lines.

        Lines: {"type": "status|thought|tool_start|tool_end|check", ...} while the
        agent works, then one {"type": "done", ...result} or {"type": "error", ...}.
        """
        queue: asyncio.Queue = asyncio.Queue()

        async def runner():
            try:
                result = await _submit_chat(request, http_request, user, progress_queue=queue)
                await queue.put({"type": "done", **result})
            except HTTPException as exc:
                payload = {
                    "type": "error",
                    "status": exc.status_code,
                    "detail": _error_text(exc.detail),
                    "code": (exc.detail.get("code") if isinstance(exc.detail, dict) else None),
                    **getattr(exc, "chat_context", {}),
                }
                if isinstance(exc.detail, dict):
                    payload["available"] = exc.detail.get("available")
                await queue.put(payload)
            except Exception as exc:
                logger.exception("chat stream failed")
                await queue.put({
                    "type": "error",
                    "status": 500,
                    "detail": str(exc) or "Chat failed",
                    "stage": "unknown",
                    "recoverable": True,
                    "user_message": request.message,
                    "next_steps": ["Retry the message.", "Run `python -m vira doctor`."],
                })
            finally:
                await queue.put(None)

        # Keep a reference and let the run finish (and be saved) even if the tab closes.
        task = asyncio.create_task(runner())
        _stream_tasks.add(task)
        task.add_done_callback(_stream_tasks.discard)

        async def lines():
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield json.dumps(item, default=str) + "\n"

        return StreamingResponse(
            lines(), media_type="application/x-ndjson",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )


    return router
