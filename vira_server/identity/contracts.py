"""Identity, session and membership contracts."""

from __future__ import annotations

from enum import Enum
from typing import Protocol, runtime_checkable

from vira_server.core.contracts import StrictModel


class PrincipalKind(str, Enum):
    USER = "user"
    DEVICE = "device"
    SERVICE = "service"


class UserPrincipal(StrictModel):
    kind: PrincipalKind = PrincipalKind.USER
    user_id: int
    public_id: str
    username: str
    roles: tuple[str, ...] = ("user",)
    session_id: str = ""

    @property
    def is_admin(self) -> bool:
        return "admin" in self.roles


class DevicePrincipal(StrictModel):
    kind: PrincipalKind = PrincipalKind.DEVICE
    device_id: str
    credential_id: str
    scopes: tuple[str, ...] = ()
    device_status: str = "active"
    is_server_local: bool = False


class ServicePrincipal(StrictModel):
    kind: PrincipalKind = PrincipalKind.SERVICE
    service_id: str
    permissions: tuple[str, ...] = ()


Principal = UserPrincipal | DevicePrincipal | ServicePrincipal


class SetupRequest(StrictModel):
    username: str
    password: str


class AuthenticateRequest(StrictModel):
    username: str
    password: str


class ChangePasswordRequest(StrictModel):
    current_password: str
    new_password: str


class AuthenticateResponse(StrictModel):
    session_id: str
    user: UserPrincipal


class User(StrictModel):
    user_id: int
    public_id: str
    username: str
    role: str = "user"
    status: str = "active"


class Session(StrictModel):
    session_id: str
    user_id: int
    expires_at: str


class Organization(StrictModel):
    organization_id: str
    name: str
    slug: str
    owner_user_id: int


class OrganizationMember(StrictModel):
    organization_id: str
    user_id: int
    role: str


class Household(StrictModel):
    household_id: str
    name: str


class HouseholdMember(StrictModel):
    household_id: str
    user_id: int
    role: str


class Notebook(StrictModel):
    notebook_id: str
    household_id: str
    owner_user_id: int
    title: str


class AuditEntry(StrictModel):
    audit_id: str
    user_id: int | None = None
    event_type: str
    detail: str = ""
    created_at: str = ""


class UserCreateRequest(StrictModel):
    username: str
    password: str
    role: str = "user"


class UserUpdateRequest(StrictModel):
    role: str | None = None
    status: str | None = None


class RecoveryCodeRequest(StrictModel):
    pass


class RecoveryCodeResponse(StrictModel):
    recovery_code: str


class PasswordResetRequest(StrictModel):
    username: str
    recovery_code: str
    new_password: str


class OrganizationCreateRequest(StrictModel):
    name: str
    slug: str = ""


class OrganizationMemberRequest(StrictModel):
    user_id: int
    role: str = "member"


class HouseholdCreateRequest(StrictModel):
    name: str


class HouseholdMemberRequest(StrictModel):
    user_id: int
    role: str = "adult"


class NotebookCreateRequest(StrictModel):
    title: str


@runtime_checkable
class IdentityService(Protocol):
    async def authenticate(self, request: AuthenticateRequest) -> AuthenticateResponse: ...

    def resolve_principal(self, session_id: str | None) -> Principal | None: ...

    def revoke_session(self, session_id: str) -> None: ...

    def list_users(self, actor: UserPrincipal) -> list[User]: ...
