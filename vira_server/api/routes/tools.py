"""Tool catalog, invocation and audit HTTP routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query

from vira_server.api.dependencies import current_user_dependency
from vira_server.core.contracts import ValidationError
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.tools.contracts import (
    ToolBatchRequest,
    ToolBatchResult,
    ToolCall,
    ToolCallRecord,
    ToolContext,
    ToolDescriptor,
    ToolEffect,
    ToolEffectUndoResult,
    ToolEnvelope,
    ToolInvokeRequest,
    ToolMetadata,
    ToolResult,
    ToolSchemaSet,
    ToolUsage,
)
from vira_server.tools.executor import ToolExecutor
from vira_server.tools.registry import ToolCatalog
from vira_server.tools.schemas import describe_tools, provider_schemas


def build_tool_router(
    identity: IdentityService,
    catalog: ToolCatalog,
    executor: ToolExecutor,
    audit,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    current_user = current_user_dependency(identity)

    @router.get("/tools", response_model=list[ToolMetadata])
    def list_tools(
        q: str = Query(default=""),
        limit: int = Query(default=50, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[ToolMetadata]:
        if q:
            return catalog.search(q, limit)
        return catalog.list()[:limit]

    @router.get("/tools/search", response_model=list[ToolDescriptor])
    def search_tools(
        q: str = Query(default=""),
        limit: int = Query(default=8, ge=1, le=50),
        user: UserPrincipal = Depends(current_user),
    ) -> list[ToolDescriptor]:
        tools = [
            executor.registry.require(metadata.name)
            for metadata in catalog.search(q, limit)
        ]
        return describe_tools(tools)

    @router.get("/tools/schemas", response_model=ToolSchemaSet)
    def tool_schemas(
        provider: str = Query(default="openai"),
        limit: int = Query(default=100, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> ToolSchemaSet:
        tools = [
            executor.registry.require(metadata.name)
            for metadata in catalog.list()[:limit]
        ]
        try:
            return ToolSchemaSet(
                provider=provider,
                tools=provider_schemas(provider, describe_tools(tools)),
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc

    @router.get("/tools/usage", response_model=list[ToolUsage])
    def tool_usage(
        limit: int = Query(default=100, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[ToolUsage]:
        return audit.usage(limit)

    @router.post("/tools/batch", response_model=ToolBatchResult)
    async def invoke_batch(
        body: ToolBatchRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> ToolBatchResult:
        identity.require_organization_membership(user, body.organization_id)
        return await executor.execute_many(
            body.calls,
            ToolContext(
                principal=user,
                user_id=user.user_id,
                workspace=body.workspace,
                organization_id=body.organization_id,
                run_id=body.run_id,
            ),
            parallel=body.parallel,
        )

    @router.post("/tools/{tool_name}/invoke", response_model=ToolEnvelope)
    async def invoke(
        tool_name: str,
        body: ToolInvokeRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> ToolEnvelope:
        identity.require_organization_membership(user, body.organization_id)
        result: ToolResult = await executor.execute(
            ToolCall(
                call_id=str(uuid.uuid4()),
                name=tool_name,
                arguments=body.arguments,
            ),
            ToolContext(
                principal=user,
                user_id=user.user_id,
                approval_id=body.approval_id,
                workspace=body.workspace,
                organization_id=body.organization_id,
                run_id=body.run_id,
            ),
        )
        return result.envelope

    @router.get("/tools/calls", response_model=list[ToolCallRecord])
    def list_calls(
        limit: int = Query(default=100, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[ToolCallRecord]:
        scope_user_id: int | None = None if user.is_admin else user.user_id
        return audit.list_calls(scope_user_id, limit)

    @router.get("/tools/effects", response_model=list[ToolEffect])
    def list_effects(
        run_id: str = Query(default=""),
        limit: int = Query(default=100, ge=1, le=500),
        user: UserPrincipal = Depends(current_user),
    ) -> list[ToolEffect]:
        if executor.effects is None:
            return []
        return executor.effects.list(
            run_id=run_id,
            user_id=None if user.is_admin else user.user_id,
            limit=limit,
        )

    @router.post(
        "/tools/effects/{effect_id}/undo",
        response_model=ToolEffectUndoResult,
    )
    def undo_effect(
        effect_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> ToolEffectUndoResult:
        return executor.undo_effect(
            effect_id,
            ToolContext(
                principal=user,
                user_id=user.user_id,
            ),
        )

    @router.get("/tools/{tool_name}", response_model=ToolDescriptor)
    def describe_tool(
        tool_name: str,
        user: UserPrincipal = Depends(current_user),
    ) -> ToolDescriptor:
        try:
            return executor.registry.require(tool_name).describe()
        except Exception as exc:
            raise ValidationError(str(exc)) from exc

    return router
