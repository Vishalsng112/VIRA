"""Account, model, notification and inbox routes for the client application."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from vira_server.agent.service import AgentService
from vira_server.api.account import AccountService
from vira_server.api.dependencies import current_user_dependency
from vira_server.core.contracts import ForbiddenError
from vira_server.client_api.contracts import (
    AccountSummary,
    AppUser,
    InboxMessage,
    ModelCatalog,
    ModelSelect,
    Notification,
    Page,
    PasswordChange,
)
from vira_server.client_api.mapping import app_user
from vira_server.client_api.pagination import paginate
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.integrations.contracts import ModelInfo
from vira_server.integrations.providers import LLMRegistry


def build_account_router(
    identity: IdentityService,
    account: AccountService,
    agents: AgentService,
    providers: LLMRegistry,
    notifications,
    server_version: str,
) -> APIRouter:
    router = APIRouter(prefix="/app/v1")
    current_user = current_user_dependency(identity)

    @router.get("/account", response_model=AccountSummary)
    def get_account(user: UserPrincipal = Depends(current_user)) -> AccountSummary:
        return AccountSummary(
            user=app_user(user, sorted(identity.organization_ids(user))),
            server_version=server_version,
        )

    @router.post("/account/password")
    def change_password(
        body: PasswordChange,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        identity.change_password(user, body.current_password, body.new_password)
        return {"changed": True}

    @router.post("/account/sessions/revoke-all")
    def revoke_all_sessions(
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, int]:
        return {"revoked": identity.revoke_all_sessions(user)}

    @router.get("/account/export")
    def export_account(user: UserPrincipal = Depends(current_user)) -> dict:
        return account.export(user)

    @router.delete("/account")
    def delete_account(user: UserPrincipal = Depends(current_user)) -> dict[str, int]:
        return account.delete(user)

    @router.get("/models", response_model=ModelCatalog)
    def list_models(user: UserPrincipal = Depends(current_user)) -> ModelCatalog:
        return ModelCatalog(
            default_model=providers.default_model(),
            models=providers.models(),
        )

    @router.post("/models/select", response_model=ModelInfo)
    def select_model(
        body: ModelSelect,
        user: UserPrincipal = Depends(current_user),
    ) -> ModelInfo:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")
        selected = providers.select(body.provider, body.model or None)
        for model in providers.models():
            if model.name == selected:
                return model
        return ModelInfo(name=selected, provider=body.provider)

    @router.get("/notifications", response_model=Page[Notification])
    def list_notifications(
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[Notification]:
        items = notifications.list_for_user(user.user_id, limit=1000)
        window, next_cursor = paginate(items, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.post("/notifications/{notification_id}/read")
    def mark_notification_read(
        notification_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"read": notifications.mark_read(notification_id, user.user_id)}

    @router.get("/inbox", response_model=Page[InboxMessage])
    def list_inbox(
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[InboxMessage]:
        messages = agents.list_mail(str(user.user_id))
        items = [
            InboxMessage(
                message_id=message.message_id,
                sender_id=message.sender_id,
                recipient_id=message.recipient_id,
                content=message.content,
                created_at=message.created_at,
            )
            for message in messages
        ]
        window, next_cursor = paginate(items, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    return router
