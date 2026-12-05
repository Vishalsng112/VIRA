"""FastAPI application for the new server implementation."""

from __future__ import annotations

import asyncio
import logging
import sqlite3

from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from vira_server.api.account import AccountService
from vira_server.api.factories import (
    AgentModule,
    DeviceModule,
    ExecutionModule,
    IdentityModule,
    IntegrationModule,
    KnowledgeModule,
    OperationsModule,
    SecurityModule,
    ToolModule,
)
from vira_server.api.kernel_host import KernelHost
from vira_server.api.console_shape import WebConsoleShapeMiddleware
from vira_server.api.middleware import (
    OriginProtectionMiddleware,
    RateLimitMiddleware,
    SECURITY_HEADERS,
    SecurityHeadersMiddleware,
    TrustedProxyMiddleware,
)
from vira_server.api.routes.agents import build_agent_router, build_chat_router
from vira_server.api.routes.devices import build_device_router
from vira_server.api.routes.execution import build_execution_router
from vira_server.api.routes.identity import build_identity_router
from vira_server.api.routes.identity_admin import build_identity_admin_router
from vira_server.api.routes.integrations import build_integration_router
from vira_server.api.routes.operations import build_operations_router
from vira_server.api.routes.knowledge import build_knowledge_router
from vira_server.api.routes.mcp import build_mcp_router
from vira_server.api.routes.search import build_search_router
from vira_server.api.routes.security import build_security_router
from vira_server.api.routes.system import build_system_router
from vira_server.api.routes.web_compat import build_web_compat_router
from vira_server.api.routes.tools import build_tool_router
from vira_server.client_api import build_client_api_routers
from vira_server.core.contracts import ViraError, error_payload
from vira_server.platform.settings import ServerSettings
from vira_server.platform.tracing import correlation_scope, current_correlation_id
from vira_server.core.redaction import redact
from vira_server.integrations.contracts import LLMMessage, LLMRequest, LLMRole

_LOGGER = logging.getLogger(__name__)


def _error_response(
    status_code: int,
    code: str,
    message: str,
    *,
    retryable: bool = False,
    details: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    correlation_id = current_correlation_id() or ""
    merged_headers = dict(SECURITY_HEADERS)
    merged_headers["x-correlation-id"] = correlation_id
    if headers:
        merged_headers.update(headers)
    return JSONResponse(
        status_code=status_code,
        headers=merged_headers,
        content=error_payload(
            code,
            message,
            retryable=retryable,
            details=details,
            correlation_id=correlation_id,
        ),
    )


def create_app(settings: ServerSettings | None = None) -> FastAPI:
    resolved = settings or ServerSettings()
    host = KernelHost(resolved)
    host.build()
    identity_module = host.module("identity")
    agent_module = host.module("agent")
    device_module = host.module("devices")
    execution_module = host.module("execution")
    integration_module = host.module("integrations")
    knowledge_module = host.module("knowledge")
    operations_module = host.module("operations")
    security_module = host.module("security")
    tool_module = host.module("tools")
    if not isinstance(identity_module, IdentityModule):
        raise RuntimeError("identity module is not constructed")
    if not isinstance(agent_module, AgentModule):
        raise RuntimeError("agent module is not constructed")
    if not isinstance(device_module, DeviceModule):
        raise RuntimeError("device module is not constructed")
    if not isinstance(execution_module, ExecutionModule):
        raise RuntimeError("execution module is not constructed")
    if not isinstance(integration_module, IntegrationModule):
        raise RuntimeError("integration module is not constructed")
    if not isinstance(knowledge_module, KnowledgeModule):
        raise RuntimeError("knowledge module is not constructed")
    if not isinstance(operations_module, OperationsModule):
        raise RuntimeError("operations module is not constructed")
    if not isinstance(security_module, SecurityModule):
        raise RuntimeError("security module is not constructed")
    if not isinstance(tool_module, ToolModule):
        raise RuntimeError("tool module is not constructed")
    knowledge_module.service.attach_jobs(
        operations_module.jobs,
        operations_module.outbox,
    )
    async def memory_summary(system: str, content: str) -> str:
        model = (
            resolved.knowledge.memory_summary_model
            or integration_module.providers.default_model()
        )
        response = await integration_module.providers.chat(LLMRequest(
            model=model,
            messages=[
                LLMMessage(role=LLMRole.SYSTEM, content=system),
                LLMMessage(role=LLMRole.USER, content=content),
            ],
            max_tokens=512,
        ))
        return response.text

    knowledge_module.service.attach_summarizer(memory_summary)
    knowledge_module.service.attach_metrics(host.platform.metrics)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await host.boot()
        integration_module.plugin_manager.activate_all()
        await tool_module.mcp.activate_all()

        async def schedule_loop() -> None:
            while True:
                try:
                    await agent_module.service.run_due_schedules()
                except Exception:
                    pass
                await asyncio.sleep(resolved.agent_schedule_tick_seconds)

        schedule_task = asyncio.create_task(schedule_loop())
        try:
            yield
        finally:
            schedule_task.cancel()
            try:
                await schedule_task
            except asyncio.CancelledError:
                pass
            await tool_module.mcp.close_all()
            await host.shutdown()

    docs_url = "/docs" if resolved.api_docs_enabled else None
    redoc_url = "/redoc" if resolved.api_docs_enabled else None
    app = FastAPI(
        title="VIRA Server",
        version=resolved.server_version,
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    app.state.host = host
    integration_module.plugin_manager.app = app
    app.add_middleware(WebConsoleShapeMiddleware)
    app.add_middleware(RateLimitMiddleware, limit=resolved.api_rate_limit_per_minute)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        OriginProtectionMiddleware,
        allowed_origins=resolved.allowed_origins,
    )
    app.add_middleware(
        TrustedProxyMiddleware,
        trusted_proxies=resolved.trusted_proxies,
    )
    account = AccountService(
        identity=identity_module.service,
        knowledge=knowledge_module.service,
        devices=device_module.service,
        agents=agent_module.service,
        notifications=integration_module.notifications,
        execution=execution_module.store,
        security=security_module.service,
        tool_calls=tool_module.audit,
    )

    @app.middleware("http")
    async def observability(request: Request, call_next):
        correlation = request.headers.get("x-correlation-id") or None
        with correlation_scope(correlation) as selected:
            response = await call_next(request)
            response.headers["x-correlation-id"] = selected
            host.platform.metrics.record_request(
                request.method,
                request.url.path,
                response.status_code,
            )
            return response
    app.include_router(build_system_router(identity_module.service, host))
    app.include_router(build_identity_router(identity_module.service))
    app.include_router(build_identity_admin_router(identity_module.service, account))
    app.include_router(build_agent_router(
        identity_module.service,
        agent_module.service,
        execution_module.workspaces,
    ))
    app.include_router(build_chat_router(
        identity_module.service,
        agent_module.service,
        execution_module.workspaces,
    ))
    app.include_router(build_device_router(identity_module.service, device_module.service))
    app.include_router(build_execution_router(
        identity_module.service,
        execution_module.workspaces,
        execution_module.sandboxes,
        execution_module.storage,
    ))
    app.include_router(
        build_knowledge_router(identity_module.service, knowledge_module.service)
    )
    app.include_router(build_integration_router(
        identity_module.service,
        integration_module.providers,
        integration_module.provider_config,
        integration_module.plugins,
        integration_module.plugin_manager,
        integration_module.generated,
        integration_module.generated_service,
        integration_module.notifications,
        integration_module.notification_service,
        integration_module.updates,
        integration_module.usage,
    ))
    app.include_router(build_operations_router(
        identity_module.service,
        operations_module.jobs,
        operations_module.outbox,
        operations_module.outbox_store,
        operations_module.backups,
        operations_module.alerts,
        operations_module.maintenance,
        operations_module.broker,
    ))
    app.include_router(
        build_security_router(identity_module.service, security_module.service)
    )
    app.include_router(build_mcp_router(
        identity_module.service,
        tool_module.mcp,
    ))
    app.include_router(build_search_router(
        identity_module.service,
        agent_module.service,
        knowledge_module.service,
        device_module.service,
        execution_module.workspaces,
        tool_module,
    ))
    app.include_router(build_tool_router(
        identity_module.service,
        tool_module.catalog,
        tool_module.executor,
        tool_module.audit,
    ))
    app.include_router(build_web_compat_router(
        identity_module.service,
        host,
        knowledge_module.service,
        device_module.service,
        agent_module.service,
        tool_module,
        operations_module,
        security_module.service,
    ))
    client_api_launcher = build_client_api_routers(
        identity_module.service,
        agent_module.service,
        execution_module.workspaces,
        execution_module.sandboxes,
        knowledge_module.service,
        device_module.service,
        security_module.service,
        integration_module.providers,
        integration_module.notifications,
        account,
        operations_module.jobs,
        resolved,
        host.health_report,
    )
    for client_router in client_api_launcher:
        app.include_router(client_router)

    @app.exception_handler(ViraError)
    async def vira_error_handler(request: Request, exc: ViraError):
        return _error_response(
            exc.status,
            exc.code,
            exc.message,
            retryable=exc.retryable,
            details=exc.details,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request,
        exc: RequestValidationError,
    ):
        errors = [
            {
                "type": str(error.get("type", "validation_error")),
                "loc": list(error.get("loc", ())),
                "msg": str(error.get("msg", "invalid value")),
            }
            for error in exc.errors()
        ]
        return _error_response(
            422,
            "validation.invalid",
            "request validation failed",
            details={"errors": errors},
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(
        request: Request,
        exc: StarletteHTTPException,
    ):
        message = exc.detail if isinstance(exc.detail, str) else "request failed"
        return _error_response(
            exc.status_code,
            f"http.{exc.status_code}",
            message,
            headers=dict(exc.headers or {}),
        )

    @app.exception_handler(sqlite3.IntegrityError)
    async def integrity_error_handler(
        request: Request,
        exc: sqlite3.IntegrityError,
    ):
        _LOGGER.warning("database integrity error: %s", exc)
        return _error_response(
            409,
            "conflict.state",
            "database constraint violation",
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception):
        _LOGGER.error(
            "unhandled request error",
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        return _error_response(
            500,
            "internal.error",
            "internal server error",
        )

    web_root = Path(__file__).resolve().parents[1] / "web" / "static"
    if (web_root / "app").is_dir():
        index_file = web_root / "app" / "index.html"

        @app.get("/app")
        @app.get("/app/{path:path}")
        def app_console(path: str = "") -> FileResponse:
            return FileResponse(index_file)

        app.mount(
            "/branding",
            StaticFiles(directory=web_root / "branding"),
            name="branding",
        )
        app.mount(
            "/static",
            StaticFiles(directory=web_root),
            name="static",
        )

    @app.get("/")
    def root() -> RedirectResponse:
        return RedirectResponse("/app/index.html")

    @app.get("/livez")
    def livez() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health")
    def health_alias() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/v1/system/metrics")
    def system_metrics() -> dict:
        return {
            **host.platform.metrics.snapshot(),
            "events": asdict(host.platform.events.metrics()),
            "scheduler_pending": len(host.platform.scheduler.pending()),
        }

    @app.get("/api/v1/system/events/metrics")
    def event_metrics() -> dict:
        return asdict(host.platform.events.metrics())

    @app.get("/api/v1/system/health")
    def health() -> dict:
        return host.health_report().model_dump(mode="json")

    return app
