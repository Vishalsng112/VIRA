"""FastAPI application with kernel integration"""
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Dict, Any, List, Optional
import asyncio
import json
import secrets
import time
import uuid
from asyncio import Future, TimeoutError as AsyncTimeoutError


from vira.kernel import KernelHost, Event, EventPriority
from vira.kernel import EventKind
from vira.auth import database as auth_database

from fastapi import FastAPI, HTTPException, Depends, Request, Response, status
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, RedirectResponse, JSONResponse

# Let's use starlette's middleware:
from starlette.middleware.sessions import SessionMiddleware
from starlette.middleware.cors import CORSMiddleware
from pathlib import Path
from loguru import logger

from vira.auth import auth, models, database
from vira import errors
from vira.api.deps import (
    build_auth_dependencies,
    correlation_id_of,
    install_error_handling,
)
from vira.api.core_helpers import (
    _SECRET_MARKERS,
    _chat_http_error,
    _error_text,
    _preserve_redacted_values,
    _redact,
)
from vira.api.core_models import (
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
    ModuleLoadRequest,
    PasswordChangeRequest,
)
from vira.api.streams import stream_manager
from vira.ratelimit import RateLimitMiddleware
from vira.agent.progress import hub as progress_hub
from vira.llm import catalog as model_catalog
from vira.llm import guidance as model_guidance
from vira.security.redaction import redact as redact_secrets
from vira.security.auth_secret import is_weak_secret
from vira.security.http import OriginProtectionMiddleware, SecurityHeadersMiddleware
from vira.api.routes_account import build_account_router
from vira.api.routes_admin import build_admin_router
from vira.api.routes_notifications import build_notification_router
from vira.api.routes_workflows import build_workflow_router
from vira.api.routes_rag import build_rag_router
from vira.api.routes_knowledge import build_knowledge_router
from vira.api.routes_workspaces import build_workspace_router
from vira.api.routes_plugins import build_plugin_router
from vira.api.routes_mcp import build_mcp_router
from vira.api.routes_organizations import build_organization_router
from vira.api.routes_storage import build_storage_router
from vira.api.routes_usage import build_usage_router
from vira.api.routes_updates import build_update_router
from vira.api.routes_approvals import build_approval_router
from vira.api.routes_questions import build_question_router
from vira.api.routes_policy import build_policy_router
from vira.api.routes_generated import build_generated_router
from vira.api.routes_devices import build_device_router
from vira.api.routes_access import build_access_router
from vira.api.routes_client import build_client_router
from vira.family import store as family_store

# logger = logging.getLogger(__name__)

# Global kernel instance
_kernel: Optional[KernelHost] = None


def set_kernel(kernel: KernelHost):
    global _kernel
    _kernel = kernel


def get_kernel() -> KernelHost:
    if _kernel is None:
        raise RuntimeError("Kernel not initialized")
    return _kernel


def _agent_service(kernel):
    return getattr(kernel, "agent_service", None)




def create_app(kernel: KernelHost) -> FastAPI:
    set_kernel(kernel)

    docs_enabled = bool(kernel.config_manager.get("api.docs_enabled", False))
    app = FastAPI(
        title="VIRA Server API",
        version="0.4.0",
        docs_url="/docs" if docs_enabled else None,
        redoc_url=None,
    )
    install_error_handling(app)

    @app.middleware("http")
    async def request_observability(request: Request, call_next):
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            try:
                kernel.metrics_manager.record_error("http_500", request.url.path)
            except Exception:
                pass
            raise
        duration = time.perf_counter() - started
        route = request.scope.get("route")
        path = getattr(route, "path", request.url.path)
        try:
            labels = {"method": request.method, "path": path, "status": str(response.status_code)}
            kernel.metrics_manager.increment_counter("http_requests_total", labels=labels)
            kernel.metrics_manager.observe_histogram("http_request_duration_seconds", duration, labels=labels)
        except Exception:
            pass
        response.headers["X-Response-Time-ms"] = f"{duration * 1000:.1f}"
        return response

    # --- Session Middleware ---
    secret_key = kernel.config_manager.get("auth.secret_key", "")
    if is_weak_secret(secret_key):
        secret_key = secrets.token_urlsafe(48)
        logger.warning(
            "Using an ephemeral session secret. Start through run.py or set "
            "VIRA_AUTH_SECRET to keep sessions across restarts."
        )
    app.add_middleware(
        SessionMiddleware,
        secret_key=secret_key,
        session_cookie="vira_session",
        max_age=kernel.config_manager.get("auth.session_max_age", 86400),
        same_site="lax",
        https_only=bool(kernel.config_manager.get("auth.https_only", True)),
    )
    if not bool(kernel.config_manager.get("auth.https_only", True)):
        app.add_middleware(
            CORSMiddleware,
            allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    rate_config = kernel.config_manager.get("rate_limits", {}) or {}
    app.add_middleware(
        RateLimitMiddleware,
        enabled=bool(rate_config.get("enabled", True)),
    )
    security_config = kernel.config_manager.get("security", {}) or {}
    access_config = kernel.config_manager.get("access", {}) or {}
    allowed_origins = [
        access_config.get("public_url"),
        (access_config.get("cloudflare") or {}).get("public_url"),
        (access_config.get("cloudflare") or {}).get("hostname"),
        (access_config.get("lan") or {}).get("address"),
        *(security_config.get("allowed_origins") or []),
    ]
    app.add_middleware(
        OriginProtectionMiddleware,
        session_cookie="vira_session",
        allowed_origins=tuple(item for item in allowed_origins if item),
    )
    app.add_middleware(SecurityHeadersMiddleware)

    # --- Static files ---
    static_dir = Path(__file__).parent.parent / "web" / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    # --- Database init ---
    database.init_db()
    interrupted = database.mark_interrupted_runs()
    if interrupted:
        logger.warning("Marked {} interrupted agent run(s) as failed and resumable", interrupted)
    family_store.ensure_schema()

    # --- Subscribe to kernel events for SSE immediately ---
    async def event_forwarder(event: Event):
        await stream_manager.broadcast(event)

    kernel.event_bus.subscribe_all(event_forwarder)
    logger.info("✅ API event forwarder registered")

    # --- Typed principals: user session, device credential, admin gate ---
    session_max_age = kernel.config_manager.get("auth.session_max_age", 86400)
    auth_deps = build_auth_dependencies(kernel)
    get_current_user = auth_deps["get_current_user"]
    require_admin = auth_deps["require_admin"]

    # --- Device, admin and operations routers ---
    if getattr(kernel, "route_plane", None):
        for provider in kernel.route_plane:
            try:
                app.include_router(provider.router())
            except Exception:
                logger.exception("Failed to include route provider {}", provider.manifest.id)
    else:
        from .routes_core import build_core_router
        app.include_router(build_core_router(kernel, auth_deps, stream_manager))
        app.include_router(build_device_router(kernel, auth_deps, stream_manager))
        app.include_router(build_access_router(kernel, auth_deps))
        app.include_router(build_client_router(get_current_user, kernel))
        app.include_router(build_admin_router(kernel, auth_deps, stream_manager))
        app.include_router(build_account_router(get_current_user))
        app.include_router(build_notification_router(get_current_user, auth_deps['get_device_principal']))
        app.include_router(build_workflow_router(kernel, get_current_user))
        app.include_router(build_rag_router(get_current_user))
        app.include_router(build_knowledge_router(get_current_user))
        app.include_router(build_workspace_router(get_current_user))
        app.include_router(build_plugin_router(kernel, auth_deps["require_admin"], get_current_user))
        app.include_router(build_mcp_router(kernel, auth_deps["require_admin"], get_current_user))
        app.include_router(build_organization_router(get_current_user))
        app.include_router(build_storage_router(get_current_user))
        app.include_router(build_usage_router(auth_deps["require_admin"], get_current_user))
        app.include_router(build_update_router(auth_deps["require_admin"], get_current_user))
        app.include_router(build_approval_router(get_current_user, auth_deps["require_admin"]))
        app.include_router(build_question_router(get_current_user))
        app.include_router(build_policy_router(kernel, auth_deps["require_admin"]))
        app.include_router(build_generated_router(kernel, get_current_user, auth_deps["require_admin"]))
        from .routes_insights import build_insights_router
        app.include_router(build_insights_router(kernel, get_current_user))
        from .routes_architectures import build_architecture_router
        app.include_router(build_architecture_router(get_current_user))
        from .routes_setup import build_setup_router
        app.include_router(build_setup_router(kernel, get_current_user))
        from .routes_schedules import build_schedule_router
        app.include_router(build_schedule_router(get_current_user, kernel))
    plugin_manager = getattr(kernel, "plugin_manager", None)
    for plugin_id, plugin_router in (plugin_manager.collect_routers() if plugin_manager else []):
        app.include_router(plugin_router, prefix=f"/api/v1/ext/{plugin_id}")
    from .routes_kernel import build_kernel_router
    app.include_router(build_kernel_router(kernel, auth_deps["require_admin"]))
    return app
