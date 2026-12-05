"""Model, plugin, generated artifact and notification HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from vira_server.api.dependencies import current_user_dependency
from vira_server.core.contracts import ForbiddenError
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.integrations.contracts import (
    GeneratedArtifact,
    GeneratedArtifactCreate,
    GeneratedArtifactExecuteRequest,
    GeneratedArtifactExecuteResult,
    LLMChatRequest,
    LLMRequest,
    LLMResponse,
    LLMStreamEvent,
    LLMUsageSummary,
    ModelInfo,
    ModelSelectionRequest,
    Notification,
    NotificationCreateRequest,
    PluginRecord,
    PluginRegisterRequest,
    ProviderConfigInfo,
    ProviderConfigRequest,
    UpdateInfo,
)
from vira_server.integrations.plugins import PluginManager
from vira_server.integrations.service import (
    GeneratedArtifactService,
    NotificationService,
    UpdateService,
)
from vira_server.integrations.store import LLMUsageStore
from vira_server.tools.contracts import ToolContext
from vira_server.integrations.providers import LLMRegistry
from vira_server.integrations.store import (
    GeneratedArtifactStore,
    NotificationStore,
    PluginStore,
)


def build_integration_router(
    identity: IdentityService,
    providers: LLMRegistry,
    provider_config,
    plugins: PluginStore,
    plugin_manager: PluginManager,
    generated: GeneratedArtifactStore,
    generated_service: GeneratedArtifactService,
    notifications: NotificationStore,
    notification_service: NotificationService,
    updates: UpdateService,
    usage: LLMUsageStore,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    current_user = current_user_dependency(identity)

    @router.get("/models", response_model=list[ModelInfo])
    def list_models(user: UserPrincipal = Depends(current_user)) -> list[ModelInfo]:
        return providers.refresh_models()

    @router.post("/models/select", response_model=list[ModelInfo])
    def select_model(
        body: ModelSelectionRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> list[ModelInfo]:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        providers.select(body.provider, body.model)
        return providers.models()

    @router.get("/models/providers", response_model=list[ProviderConfigInfo])
    def list_providers(
        user: UserPrincipal = Depends(current_user),
    ) -> list[ProviderConfigInfo]:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        return provider_config.list()

    @router.post("/models/providers", response_model=ProviderConfigInfo)
    def save_provider(
        body: ProviderConfigRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> ProviderConfigInfo:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        return provider_config.upsert(body)

    @router.get("/llm/usage", response_model=list[LLMUsageSummary])
    def llm_usage(user: UserPrincipal = Depends(current_user)) -> list[LLMUsageSummary]:
        return usage.summary()

    @router.post("/llm/chat", response_model=LLMResponse)
    async def llm_chat(
        body: LLMChatRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> LLMResponse:
        return await providers.chat(
            LLMRequest(
                model=body.model or providers.default_model(),
                messages=body.messages,
                tools=body.tools,
                temperature=body.temperature,
                max_tokens=body.max_tokens,
            ),
            provider_name=body.provider or None,
            fallback=body.fallback,
        )

    @router.post("/llm/chat/stream")
    async def llm_chat_stream(
        body: LLMChatRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> StreamingResponse:
        async def events():
            try:
                async for chunk in providers.stream(
                    LLMRequest(
                        model=body.model or providers.default_model(),
                        messages=body.messages,
                        tools=body.tools,
                        temperature=body.temperature,
                        max_tokens=body.max_tokens,
                    ),
                    provider_name=body.provider or None,
                ):
                    yield f"data: {LLMStreamEvent(event='delta', text=chunk).model_dump_json()}\n\n"
                yield f"data: {LLMStreamEvent(event='done').model_dump_json()}\n\n"
            except Exception as exc:
                yield f"data: {LLMStreamEvent(event='error', error=str(exc)).model_dump_json()}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    @router.get("/plugins", response_model=list[PluginRecord])
    def list_plugins(user: UserPrincipal = Depends(current_user)) -> list[PluginRecord]:
        return plugins.list_plugins()

    @router.post("/plugins", response_model=PluginRecord)
    def register_plugin(
        body: PluginRegisterRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> PluginRecord:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        plugin = plugins.register(body)
        plugin_manager.activate(plugin.plugin_id)
        return plugins.get(plugin.plugin_id) or plugin

    @router.post("/plugins/{plugin_id}/enable")
    def set_plugin_enabled(
        plugin_id: str,
        enabled: bool = Query(default=True),
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        return {"enabled": plugin_manager.set_enabled(plugin_id, enabled)}

    @router.get("/plugins/{plugin_id}", response_model=PluginRecord)
    def get_plugin(
        plugin_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> PluginRecord:
        plugin = plugins.get(plugin_id)
        if plugin is None:
            raise ForbiddenError("plugin not found")
        return plugin

    @router.get("/generated", response_model=list[GeneratedArtifact])
    def list_generated(user: UserPrincipal = Depends(current_user)) -> list[GeneratedArtifact]:
        return generated.list_artifacts()

    @router.post("/generated", response_model=GeneratedArtifact)
    def create_generated(
        body: GeneratedArtifactCreate,
        user: UserPrincipal = Depends(current_user),
    ) -> GeneratedArtifact:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        return generated.create(body)

    @router.post("/generated/{artifact_id}/approve")
    def approve_generated(
        artifact_id: str,
        enable: bool = Query(default=False),
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        return {"approved": generated.approve(artifact_id, enable)}

    @router.post("/generated/{artifact_id}/execute", response_model=GeneratedArtifactExecuteResult)
    async def execute_generated(
        artifact_id: str,
        body: GeneratedArtifactExecuteRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> GeneratedArtifactExecuteResult:
        return await generated_service.execute(
            artifact_id,
            body.payload,
            ToolContext(principal=user, user_id=user.user_id),
        )

    @router.get("/updates", response_model=UpdateInfo)
    def latest_update(user: UserPrincipal = Depends(current_user)) -> UpdateInfo:
        return updates.latest()

    @router.post("/updates/check", response_model=UpdateInfo)
    async def check_updates(user: UserPrincipal = Depends(current_user)) -> UpdateInfo:
        return await updates.check()

    @router.get("/notifications", response_model=list[Notification])
    def list_notifications(
        limit: int = Query(default=50, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[Notification]:
        return notifications.list_for_user(user.user_id, limit)

    @router.post("/notifications", response_model=Notification)
    async def create_notification(
        body: NotificationCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Notification:
        return await notification_service.create(user.user_id, body)

    @router.post("/notifications/{notification_id}/read")
    def mark_notification_read(
        notification_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"read": notifications.mark_read(notification_id, user.user_id)}

    return router
