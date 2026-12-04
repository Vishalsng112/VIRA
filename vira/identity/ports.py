"""Stable identity contracts shared by API, agent and device layers.

The concrete implementations live in :mod:`vira.identity.auth`,
:mod:`vira.identity.organizations` and :mod:`vira.identity.family`. Account
export and deletion are composed by :mod:`vira.api.account_export`. Callers
outside the identity cluster should import principal types from here instead
of reaching into ``auth.principals``.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Protocol, runtime_checkable

from .auth.principals import (
    ROLE_ADMIN,
    ROLE_USER,
    VALID_ROLES,
    DevicePrincipal,
    ServicePrincipal,
    UserPrincipal,
    local_device_principal,
)

Principal = UserPrincipal | DevicePrincipal | ServicePrincipal


@runtime_checkable
class AuthPort(Protocol):
    """Human and device authentication plus session resolution."""

    def authenticate_user(self, username: str, password: str) -> bool: ...

    def resolve_principal(self, session_id: Optional[str]) -> Optional[Principal]: ...

    def revoke_session(self, session_id: str,
                       user_id: Optional[int] = None) -> None: ...


@runtime_checkable
class AccountPort(Protocol):
    """Per-user export and deletion across identity-owned stores."""

    def export_user(self, user: UserPrincipal) -> Dict[str, Any]: ...

    def delete_user_data(self, user: UserPrincipal,
                         delete_devices: bool = True) -> Dict[str, int]: ...


@runtime_checkable
class OrganizationPort(Protocol):
    """Organizations, membership and role checks."""

    def create(self, owner_user_id: int, name: str) -> Dict[str, Any]: ...

    def get(self, org_id: str) -> Optional[Dict[str, Any]]: ...

    def list_for_user(self, user_id: int) -> List[Dict[str, Any]]: ...

    def role_of(self, org_id: str, user_id: int) -> Optional[str]: ...


@runtime_checkable
class FamilyPort(Protocol):
    """Family households and membership."""

    def ensure_household(self, user_id: int,
                         name: str = "My VIRA family") -> Dict[str, Any]: ...

    def list_households(self, user_id: int) -> List[Dict[str, Any]]: ...

    def add_member(self, actor_id: int, household_id: str, user_id: int,
                   role: str = "adult") -> None: ...


__all__ = [
    "AccountPort",
    "AuthPort",
    "DevicePrincipal",
    "FamilyPort",
    "OrganizationPort",
    "Principal",
    "ROLE_ADMIN",
    "ROLE_USER",
    "ServicePrincipal",
    "UserPrincipal",
    "VALID_ROLES",
    "local_device_principal",
]
