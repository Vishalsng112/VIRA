"""Knowledge visibility and access rules."""

from __future__ import annotations

from dataclasses import dataclass

from vira_server.knowledge.contracts import KnowledgeItem, KnowledgeScope

_OWNED_SCOPES = (
    KnowledgeScope.PERSONAL,
    KnowledgeScope.AGENT,
    KnowledgeScope.CONVERSATION,
)
_SHARED_SCOPES = (KnowledgeScope.GLOBAL, KnowledgeScope.SYSTEM)


@dataclass(frozen=True)
class KnowledgeAccess:
    user_id: int | None = None
    organization_id: str | None = None
    is_admin: bool = False


def scope_filters(
    scopes: tuple[KnowledgeScope, ...],
    access: KnowledgeAccess,
) -> list[tuple[str, tuple]]:
    filters: list[tuple[str, tuple]] = []
    for scope in scopes:
        if scope in _OWNED_SCOPES:
            if access.user_id is not None:
                filters.append((
                    "scope = ? AND user_id = ?",
                    (scope.value, access.user_id),
                ))
        elif scope is KnowledgeScope.ORGANIZATION:
            if access.organization_id:
                filters.append((
                    "scope = ? AND organization_id = ?",
                    (scope.value, access.organization_id),
                ))
        elif scope is KnowledgeScope.GLOBAL:
            filters.append(("scope = ?", (scope.value,)))
        elif scope is KnowledgeScope.SYSTEM and access.is_admin:
            filters.append(("scope = ?", (scope.value,)))
    return filters


def can_read(item: KnowledgeItem, access: KnowledgeAccess) -> bool:
    if item.scope in _OWNED_SCOPES:
        return access.user_id is not None and item.user_id == access.user_id
    if item.scope is KnowledgeScope.ORGANIZATION:
        owned = access.user_id is not None and item.user_id == access.user_id
        shared = bool(access.organization_id) and item.organization_id == access.organization_id
        return shared or owned
    if item.scope is KnowledgeScope.GLOBAL:
        return True
    if item.scope is KnowledgeScope.SYSTEM:
        return access.is_admin
    return False


def can_write(
    access: KnowledgeAccess,
    scope: KnowledgeScope,
    organization_id: str | None = None,
) -> bool:
    if scope in _OWNED_SCOPES:
        return access.user_id is not None
    if scope is KnowledgeScope.ORGANIZATION:
        return (
            access.user_id is not None
            and bool(organization_id)
            and organization_id == access.organization_id
        )
    if scope in _SHARED_SCOPES:
        return access.is_admin
    return False


def can_mutate(item: KnowledgeItem, access: KnowledgeAccess) -> bool:
    if item.scope in _OWNED_SCOPES:
        return access.user_id is not None and item.user_id == access.user_id
    if item.scope is KnowledgeScope.ORGANIZATION:
        return (
            (access.user_id is not None and item.user_id == access.user_id)
            or access.is_admin
        )
    if item.scope in _SHARED_SCOPES:
        return access.is_admin
    return False


def can_promote(
    item: KnowledgeItem,
    access: KnowledgeAccess,
    target_scope: KnowledgeScope,
    target_organization_id: str | None = None,
) -> bool:
    if access.is_admin:
        return True
    if target_scope in _SHARED_SCOPES:
        return False
    if item.user_id != access.user_id:
        return False
    if target_scope is KnowledgeScope.ORGANIZATION:
        return (
            bool(target_organization_id)
            and target_organization_id == access.organization_id
        )
    return target_scope in _OWNED_SCOPES

