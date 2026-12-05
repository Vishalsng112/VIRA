"""Bootstrap payload for the client application."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from vira_server.agent.service import AgentService
from vira_server.api.dependencies import current_user_dependency
from vira_server.client_api.contracts import (
    BootstrapResponse,
    Capabilities,
    ModelCatalog,
    OrganizationSummary,
    ServerInfo,
)
from vira_server.client_api.mapping import app_user, workspace_summary
from vira_server.execution.service import SandboxService, WorkspaceService
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.integrations.providers import LLMRegistry
from vira_server.platform.settings import ServerSettings


def build_bootstrap_router(
    identity: IdentityService,
    agents: AgentService,
    workspaces: WorkspaceService,
    sandboxes: SandboxService,
    providers: LLMRegistry,
    settings: ServerSettings,
) -> APIRouter:
    router = APIRouter(prefix="/app/v1")
    current_user = current_user_dependency(identity)

    @router.get("/bootstrap", response_model=BootstrapResponse)
    def bootstrap(user: UserPrincipal = Depends(current_user)) -> BootstrapResponse:
        organization_ids = sorted(identity.organization_ids(user))
        organization = (
            OrganizationSummary(organization_id=organization_ids[0])
            if organization_ids
            else None
        )
        definitions = agents.list_definitions(user.user_id, is_admin=user.is_admin)
        workspace_refs = workspaces.list_for_user(user.user_id)
        return BootstrapResponse(
            server=ServerInfo(),
            user=app_user(user, organization_ids),
            organization=organization,
            agents=definitions,
            workspaces=[
                workspace_summary(item, workspaces, sandboxes, settings)
                for item in workspace_refs
            ],
            models=ModelCatalog(
                default_model=providers.default_model(),
                models=providers.models(),
            ),
            capabilities=Capabilities(admin=user.is_admin),
        )

    return router
