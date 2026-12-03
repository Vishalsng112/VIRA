"""FastAPI application with kernel integration."""
import secrets
import time
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from loguru import logger
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from vira.identity.auth import database
from vira.api.deps import build_auth_dependencies, install_error_handling
from vira.api.streams import stream_manager
from vira.platform.kernel import Event
from vira.api.kernel_host import KernelHost
from vira.platform.ratelimit import RateLimitMiddleware
from vira.security.auth_secret import is_weak_secret
from vira.security.http import OriginProtectionMiddleware, SecurityHeadersMiddleware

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

    # --- Modular HTTP edge: one route plane, no parallel route list. ---
    from vira.api.route_plane import build_route_plane
    providers = getattr(kernel, "route_plane", None) or build_route_plane(
        kernel, auth_deps)
    for provider in providers:
        try:
            app.include_router(provider.router())
        except Exception:
            logger.exception("Failed to include route provider {}",
                             provider.manifest.id)
    plugin_manager = getattr(kernel, "plugin_manager", None)
    for plugin_id, plugin_router in (plugin_manager.collect_routers() if plugin_manager else []):
        app.include_router(plugin_router, prefix=f"/api/v1/ext/{plugin_id}")
    from vira.api.routes.kernel import build_kernel_router
    app.include_router(build_kernel_router(kernel, auth_deps["require_admin"]))
    return app
