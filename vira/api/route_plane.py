"""Composition of modular HTTP route providers."""
from __future__ import annotations

from typing import Any, List

from loguru import logger

from vira.api.deps import build_auth_dependencies
from vira.api.streams import stream_manager


def build_route_plane(kernel: Any, auth_deps=None) -> List[Any]:
    from vira.api.route_provider import route_provider
    from vira.api.routes.core import build_core_router
    from vira.api.routes.access import build_access_router
    from vira.api.routes.account import build_account_router
    from vira.api.routes.admin import build_admin_router
    from vira.api.routes.agent_versions import build_agent_version_router
    from vira.api.routes.approvals import build_approval_router
    from vira.api.routes.architectures import build_architecture_router
    from vira.api.routes.client import build_client_router
    from vira.api.routes.devices import build_device_router
    from vira.api.routes.generated import build_generated_router
    from vira.api.routes.insights import build_insights_router
    from vira.api.routes.knowledge import build_knowledge_router
    from vira.api.routes.mcp import build_mcp_router
    from vira.api.routes.notifications import build_notification_router
    from vira.api.routes.organizations import build_organization_router
    from vira.api.routes.permissions import build_permission_router
    from vira.api.routes.plugins import build_plugin_router
    from vira.api.routes.policy import build_policy_router
    from vira.api.routes.questions import build_question_router
    from vira.api.routes.rag import build_rag_router
    from vira.api.routes.schedules import build_schedule_router
    from vira.api.routes.setup import build_setup_router
    from vira.api.routes.storage import build_storage_router
    from vira.api.routes.updates import build_update_router
    from vira.api.routes.usage import build_usage_router
    from vira.api.routes.workflows import build_workflow_router
    from vira.api.routes.workspaces import build_workspace_router

    deps = auth_deps or build_auth_dependencies(kernel)
    get_user = deps["get_current_user"]
    require_admin = deps["require_admin"]
    get_device = deps["get_device_principal"]

    specs = [
        ("route.core", "/",
         lambda: build_core_router(kernel, deps, stream_manager), "public"),
        ("route.agent_versions", "/api/v1/agents",
         lambda: build_agent_version_router(kernel, require_admin), "admin"),
        ("route.devices", "/api/v1/devices",
         lambda: build_device_router(kernel, deps, stream_manager), "user"),
        ("route.access", "/api/v1/access",
         lambda: build_access_router(kernel, deps), "user"),
        ("route.client", "/api/v1/client",
         lambda: build_client_router(get_user, kernel), "user"),
        ("route.admin", "/api/v1/admin",
         lambda: build_admin_router(kernel, deps, stream_manager), "admin"),
        ("route.account", "/api/v1/account",
         lambda: build_account_router(get_user), "user"),
        ("route.notifications", "/api/v1/notifications",
         lambda: build_notification_router(get_user, get_device), "user"),
        ("route.workflows", "/api/v1/workflows",
         lambda: build_workflow_router(kernel, get_user), "user"),
        ("route.rag", "/api/v1/rag",
         lambda: build_rag_router(get_user), "user"),
        ("route.knowledge", "/api/v1/knowledge",
         lambda: build_knowledge_router(get_user), "user"),
        ("route.workspaces", "/api/v1/workspaces",
         lambda: build_workspace_router(get_user), "user"),
        ("route.plugins", "/api/v1/plugins",
         lambda: build_plugin_router(kernel, require_admin, get_user), "admin"),
        ("route.mcp", "/api/v1/mcp",
         lambda: build_mcp_router(kernel, require_admin, get_user), "admin"),
        ("route.organizations", "/api/v1/organizations",
         lambda: build_organization_router(get_user), "user"),
        ("route.storage", "/api/v1/storage",
         lambda: build_storage_router(get_user), "user"),
        ("route.usage", "/api/v1/usage",
         lambda: build_usage_router(require_admin, get_user), "admin"),
        ("route.updates", "/api/v1/updates",
         lambda: build_update_router(require_admin, get_user), "admin"),
        ("route.approvals", "/api/v1/approvals",
         lambda: build_approval_router(get_user, require_admin, kernel), "user"),
        ("route.permissions", "/api/v1/permissions",
         lambda: build_permission_router(get_user), "user"),
        ("route.questions", "/api/v1/questions",
         lambda: build_question_router(get_user), "user"),
        ("route.policy", "/api/v1/policy",
         lambda: build_policy_router(kernel, require_admin), "admin"),
        ("route.generated", "/api/v1/generated",
         lambda: build_generated_router(kernel, get_user, require_admin), "admin"),
        ("route.insights", "/api/v1/insights",
         lambda: build_insights_router(kernel, get_user), "user"),
        ("route.architectures", "/api/v1/architectures",
         lambda: build_architecture_router(get_user), "user"),
        ("route.setup", "/api/v1/setup",
         lambda: build_setup_router(kernel, get_user), "user"),
        ("route.schedules", "/api/v1",
         lambda: build_schedule_router(get_user, kernel), "user"),
    ]
    providers = []
    for component_id, prefix, factory, auth in specs:
        try:
            providers.append(route_provider(
                component_id, factory, prefix=prefix, auth=auth))
        except Exception as exc:  # never make boot depend on one route module
            logger.error("Failed to build route provider {}: {}", component_id, exc)
    return providers
