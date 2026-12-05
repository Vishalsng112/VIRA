"""Composition of the public ``/app/v1`` and ``/admin/v1`` client API."""

from __future__ import annotations

from fastapi import APIRouter

from vira_server.agent.service import AgentService
from vira_server.api.account import AccountService
from vira_server.client_api.account import build_account_router
from vira_server.client_api.admin import build_admin_router
from vira_server.client_api.auth import build_auth_router
from vira_server.client_api.bootstrap import build_bootstrap_router
from vira_server.client_api.chat import RunLauncher, build_chat_router
from vira_server.client_api.devices import build_device_router
from vira_server.client_api.knowledge import build_knowledge_router
from vira_server.client_api.workspaces import build_workspace_router
from vira_server.devices.service import DeviceService
from vira_server.execution.service import SandboxService, WorkspaceService
from vira_server.identity.service import IdentityService
from vira_server.integrations.providers import LLMRegistry
from vira_server.knowledge.service import KnowledgeService
from vira_server.operations.service import JobService
from vira_server.platform.settings import ServerSettings
from vira_server.security.service import SecurityService
from vira_server.platform.version import SERVER_VERSION


def build_client_api_routers(
    identity: IdentityService,
    agents: AgentService,
    workspaces: WorkspaceService,
    sandboxes: SandboxService,
    knowledge: KnowledgeService,
    devices: DeviceService,
    security: SecurityService,
    providers: LLMRegistry,
    notifications,
    account: AccountService,
    jobs: JobService,
    settings: ServerSettings,
    health_report,
    launcher: RunLauncher | None = None,
) -> list[APIRouter]:
    selected = launcher or RunLauncher()
    return [
        build_auth_router(identity),
        build_bootstrap_router(
            identity, agents, workspaces, sandboxes, providers, settings),
        build_chat_router(identity, agents, security, selected),
        build_workspace_router(identity, workspaces, sandboxes, settings),
        build_knowledge_router(identity, knowledge),
        build_device_router(identity, devices),
        build_account_router(
            identity,
            account,
            agents,
            providers,
            notifications,
            SERVER_VERSION,
        ),
        build_admin_router(identity, knowledge, jobs, health_report),
    ]


__all__ = ["RunLauncher", "SERVER_VERSION", "build_client_api_routers"]
