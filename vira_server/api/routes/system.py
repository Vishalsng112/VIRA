"""Kernel and system status routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from vira_server.api.dependencies import current_user_dependency
from vira_server.api.kernel_host import KernelHost
from vira_server.core.contracts import ForbiddenError
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.platform.logging import recent_logs
from vira_server.platform.settings import settings_diagnostics


def build_system_router(identity: IdentityService, host: KernelHost) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    current_user = current_user_dependency(identity)

    def admin(user: UserPrincipal) -> None:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")

    @router.get("/system/info")
    def system_info(user: UserPrincipal = Depends(current_user)) -> dict:
        return {
            "version": host.settings.server_version,
            "environment": host.settings.environment,
            "started": host.is_started(),
            "modules": [module.name for module in host.modules],
            "diagnostics": settings_diagnostics(host.settings),
        }

    @router.get("/system/config")
    def system_config(user: UserPrincipal = Depends(current_user)) -> dict:
        admin(user)
        return settings_diagnostics(host.settings)

    @router.get("/system/logs")
    def system_logs(
        limit: int = 100,
        user: UserPrincipal = Depends(current_user),
    ) -> list[dict]:
        admin(user)
        return recent_logs(limit)

    @router.get("/system/components")
    def system_components(user: UserPrincipal = Depends(current_user)) -> dict:
        return {
            component_id: health.model_dump(mode="json")
            for component_id, health in host.health().items()
        }

    @router.get("/kernel/status")
    def kernel_status(user: UserPrincipal = Depends(current_user)) -> dict:
        report = host.health_report()
        return {
            "started": host.is_started(),
            "health": report.model_dump(mode="json"),
            "components": host.supervisor.started_ids(),
            "scheduler_pending": len(host.platform.scheduler.pending()),
        }

    @router.post("/kernel/reconcile")
    async def kernel_reconcile(user: UserPrincipal = Depends(current_user)) -> dict:
        admin(user)
        await host.supervisor.start_all()
        return {
            "started": host.supervisor.started_ids(),
            "health": host.health_report().model_dump(mode="json"),
        }

    return router
