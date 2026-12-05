"""Global command-palette search across user-visible entities."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from vira_server.api.dependencies import current_user_dependency
from vira_server.core.contracts import StrictModel
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.knowledge.contracts import KnowledgeQuery, KnowledgeScope


class SearchResult(StrictModel):
    type: str
    id: str
    title: str
    subtitle: str = ""
    url: str


class SearchGroup(StrictModel):
    type: str
    label: str
    items: list[SearchResult] = []


class SearchResponse(StrictModel):
    query: str
    total: int = 0
    groups: list[SearchGroup] = []


def _match(value: str, query: str) -> bool:
    return query in (value or "").lower()


def build_search_router(
    identity: IdentityService,
    agents,
    knowledge,
    devices,
    workspaces,
    tools,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    current_user = current_user_dependency(identity)

    @router.get("/search", response_model=SearchResponse)
    def global_search(
        q: str = Query(default="", max_length=200),
        organization_id: str = Query(default=""),
        limit: int = Query(default=5, ge=1, le=20),
        user: UserPrincipal = Depends(current_user),
    ) -> SearchResponse:
        query = q.strip().lower()
        if not query:
            return SearchResponse(query=q, groups=[])
        groups: list[SearchGroup] = []

        agent_results = [
            SearchResult(
                type="agent",
                id=definition.name,
                title=definition.name,
                subtitle=definition.description,
                url="/app/agents",
            )
            for definition in agents.list_definitions(user.user_id, is_admin=user.is_admin)
            if _match(definition.name, query) or _match(definition.description, query)
        ][:limit]
        groups.append(SearchGroup(type="agents", label="Agents", items=agent_results))

        tool_results = [
            SearchResult(
                type="tool",
                id=item.name,
                title=item.name,
                subtitle=item.description,
                url="/app/tools",
            )
            for item in tools.catalog.search(query, limit=limit)
        ]
        groups.append(SearchGroup(type="tools", label="Tools", items=tool_results))

        identity.require_organization_membership(user, organization_id or None)
        knowledge_results = knowledge.search(KnowledgeQuery(
            text=q,
            scopes=(KnowledgeScope.PERSONAL, KnowledgeScope.ORGANIZATION),
            user_id=user.user_id,
            organization_id=organization_id or None,
            is_admin=user.is_admin,
            limit=limit,
        ))
        groups.append(SearchGroup(type="knowledge", label="Knowledge", items=[
            SearchResult(
                type="knowledge",
                id=item.item.item_id,
                title=item.item.title or item.item.content[:80],
                subtitle=item.excerpt,
                url="/app/knowledge",
            )
            for item in knowledge_results
        ]))

        device_results = [
            SearchResult(
                type="device",
                id=device.device_id,
                title=device.name,
                subtitle=f"{device.platform} · {device.status}",
                url="/app/devices",
            )
            for device in devices.list_devices(user.user_id)
            if _match(device.name, query) or _match(device.platform, query)
        ][:limit]
        groups.append(SearchGroup(type="devices", label="Devices", items=device_results))

        conversation_results = [
            SearchResult(
                type="conversation",
                id=conversation.conversation_id,
                title=conversation.title or "Untitled conversation",
                subtitle=conversation.updated_at,
                url=f"/app/chat/{conversation.conversation_id}",
            )
            for conversation in agents.list_conversations(user.user_id, limit=50)
            if _match(conversation.title, query)
        ][:limit]
        groups.append(SearchGroup(
            type="conversations",
            label="Conversations",
            items=conversation_results,
        ))

        workspace_results = [
            SearchResult(
                type="workspace",
                id=workspace.workspace_id,
                title=workspace.name,
                subtitle=workspace.root,
                url="/app/workspaces",
            )
            for workspace in workspaces.list_for_user(user.user_id)
            if _match(workspace.name, query)
        ][:limit]
        groups.append(SearchGroup(
            type="workspaces",
            label="Workspaces",
            items=workspace_results,
        ))

        run_results = [
            SearchResult(
                type="run",
                id=run.run_id,
                title=run.agent_id,
                subtitle=run.result or run.error or run.status.value,
                url="/app/runs",
            )
            for run in agents.list_runs(user.user_id, limit=50)
            if _match(run.agent_id, query) or _match(run.result, query)
        ][:limit]
        groups.append(SearchGroup(type="runs", label="Runs", items=run_results))

        workflow_results = [
            SearchResult(
                type="workflow",
                id=workflow.workflow_id,
                title=f"Workflow {workflow.workflow_id[:8]}",
                subtitle=workflow.status,
                url="/app/automations",
            )
            for workflow in agents.list_workflows(user.user_id, limit=50)
            if _match(workflow.workflow_id, query) or _match(workflow.status, query)
        ][:limit]
        groups.append(SearchGroup(
            type="workflows",
            label="Workflows",
            items=workflow_results,
        ))

        groups = [group for group in groups if group.items]
        return SearchResponse(
            query=q,
            total=sum(len(group.items) for group in groups),
            groups=groups,
        )

    return router
