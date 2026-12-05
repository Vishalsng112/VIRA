"""Identity, password and session application service."""

from __future__ import annotations

import hashlib
import secrets

from vira_server.core.contracts import (
    AuthenticationError,
    ConflictError,
    ForbiddenError,
    ValidationError,
)
from vira_server.identity.contracts import (
    AuditEntry,
    AuthenticateRequest,
    AuthenticateResponse,
    Household,
    HouseholdMember,
    Notebook,
    Organization,
    OrganizationMember,
    Principal,
    User,
    UserPrincipal,
)
from vira_server.identity.passwords import PasswordHasher
from vira_server.identity.throttle import LoginThrottle
from vira_server.identity.store import IdentityStore
from vira_server.platform.clock import iso_after, iso_now, is_expired


class IdentityService:
    def __init__(
        self,
        store: IdentityStore,
        hasher: PasswordHasher | None = None,
        session_ttl_seconds: int = 86400,
        throttle: LoginThrottle | None = None,
        cookie_secure: bool = False,
        cookie_samesite: str = "lax",
    ) -> None:
        self.store = store
        self.hasher = hasher or PasswordHasher()
        self.session_ttl_seconds = session_ttl_seconds
        self.throttle = throttle or LoginThrottle(state=store)
        self.cookie_secure = cookie_secure
        self.cookie_samesite = cookie_samesite

    def create_first_admin(self, username: str, password: str) -> User:
        if self.store.count_users() > 0:
            raise ConflictError("administrator already exists")
        return self.create_user(username, password, role="admin")

    def create_user(self, username: str, password: str, *, role: str = "user") -> User:
        name = username.strip()
        if len(name) < 3:
            raise ValidationError("username must have at least 3 characters")
        if len(password) < 8:
            raise ValidationError("password must have at least 8 characters")
        user = self.store.create_user(
            name,
            self.hasher.hash(password),
            role=role,
        )
        self.store.record_audit(user.user_id, "user.created", role)
        return user

    def authenticate(self, request: AuthenticateRequest) -> AuthenticateResponse:
        key = request.username.strip().lower()
        if self.throttle.locked(key):
            raise AuthenticationError("account temporarily locked")
        record = self.store.get_user_by_username(request.username.strip())
        if record is None or not self.hasher.verify(request.password, record["password_hash"]):
            self.throttle.record_failure(key)
            raise AuthenticationError("invalid username or password")
        if record["status"] != "active":
            raise ForbiddenError("user is not active")
        self.throttle.record_success(key)
        token = secrets.token_urlsafe(32)
        expires_at = iso_after(self.session_ttl_seconds)
        self.store.create_session(self.session_hash(token), int(record["id"]), expires_at)
        principal = UserPrincipal(
            user_id=int(record["id"]),
            public_id=record["public_id"],
            username=record["username"],
            roles=(record["role"],),
            session_id=token,
        )
        self.store.record_audit(int(record["id"]), "session.created")
        return AuthenticateResponse(session_id=token, user=principal)

    def resolve_principal(self, session_id: str | None) -> Principal | None:
        if not session_id:
            return None
        record = self.store.get_session(self.session_hash(session_id))
        if record is None:
            return None
        if is_expired(record["expires_at"]):
            self.store.revoke_session(record["session_id_hash"])
            return None
        user = self.store.get_user_by_id(int(record["user_id"]))
        if user is None or user["status"] != "active":
            return None
        return UserPrincipal(
            user_id=int(user["id"]),
            public_id=user["public_id"],
            username=user["username"],
            roles=(user["role"],),
            session_id=session_id,
        )

    def revoke_session(self, session_id: str) -> bool:
        return self.store.revoke_session(self.session_hash(session_id))

    def session_expiry(self, session_id: str | None) -> str:
        if not session_id:
            return ""
        record = self.store.get_session(self.session_hash(session_id))
        return str(record["expires_at"]) if record else ""

    def list_users(self, actor: UserPrincipal) -> list[User]:
        self._admin(actor)
        return self.store.list_users()

    def admin_create_user(
        self,
        actor: UserPrincipal,
        username: str,
        password: str,
        role: str = "user",
    ) -> User:
        self._admin(actor)
        if role not in {"admin", "user"}:
            raise ValidationError("role must be admin or user")
        return self.create_user(username, password, role=role)

    def get_user(self, actor: UserPrincipal, public_id: str) -> User:
        self._admin(actor)
        record = self.store.get_user_by_public_id(public_id)
        if record is None:
            from vira_server.core.contracts import NotFoundError

            raise NotFoundError("user not found")
        return self.store._user(record)

    def update_user(
        self,
        actor: UserPrincipal,
        public_id: str,
        role: str | None = None,
        status: str | None = None,
    ) -> User:
        self._admin(actor)
        record = self.store.get_user_by_public_id(public_id)
        if record is None:
            from vira_server.core.contracts import NotFoundError

            raise NotFoundError("user not found")
        if role is not None and role not in {"admin", "user"}:
            raise ValidationError("role must be admin or user")
        if status is not None and status not in {"active", "disabled", "deleted"}:
            raise ValidationError("status must be active, disabled or deleted")
        self._ensure_not_last_admin(int(record["id"]), role, status)
        self.store.update_user(int(record["id"]), role, status)
        if status in {"disabled", "deleted"}:
            self.store.revoke_user_sessions(int(record["id"]))
        self.store.record_audit(int(record["id"]), "user.updated", f"role={role} status={status}")
        return self.store._user(self.store.get_user_by_id(int(record["id"])))

    def authorize_user_deletion(
        self,
        actor: UserPrincipal,
        public_id: str,
    ) -> dict[str, object] | None:
        self._admin(actor)
        record = self.store.get_user_by_public_id(public_id)
        if record is None:
            return None
        self._ensure_not_last_admin(int(record["id"]), status="deleted")
        return record

    def delete_user(self, actor: UserPrincipal, public_id: str) -> bool:
        record = self.authorize_user_deletion(actor, public_id)
        if record is None:
            return False
        user_id = int(record["id"])
        self.store.revoke_user_sessions(user_id)
        self.store.delete_identity_data(user_id)
        deleted = self.store.delete_user(user_id)
        if deleted:
            self.store.record_audit(actor.user_id, "user.deleted", public_id)
        return deleted

    def issue_recovery_code(self, actor: UserPrincipal, public_id: str) -> str:
        self._admin(actor)
        record = self.store.get_user_by_public_id(public_id)
        if record is None:
            from vira_server.core.contracts import NotFoundError

            raise NotFoundError("user not found")
        code = secrets.token_urlsafe(24)
        self.store.set_recovery_code_hash(int(record["id"]), self.hasher.hash(code))
        self.store.record_audit(int(record["id"]), "recovery.issued")
        return code

    def reset_password(self, username: str, recovery_code: str, new_password: str) -> bool:
        record = self.store.get_user_by_username(username)
        if record is None:
            raise AuthenticationError("invalid recovery code")
        code_hash = self.store.get_recovery_code_hash(username) or ""
        if not code_hash or not self.hasher.verify(recovery_code, code_hash):
            raise AuthenticationError("invalid recovery code")
        if len(new_password) < 8:
            raise ValidationError("password must have at least 8 characters")
        self.store.set_password_hash(int(record["id"]), self.hasher.hash(new_password))
        self.store.revoke_user_sessions(int(record["id"]))
        self.store.record_audit(int(record["id"]), "password.reset")
        return True

    def revoke_all_sessions(self, actor: UserPrincipal) -> int:
        count = self.store.revoke_user_sessions(actor.user_id)
        self.store.record_audit(actor.user_id, "sessions.revoked_all", str(count))
        return count

    def purge_expired_sessions(self) -> int:
        count = self.store.purge_expired_sessions(iso_now())
        return count

    def list_audit(self, actor: UserPrincipal, limit: int = 100) -> list[AuditEntry]:
        self._admin(actor)
        return self.store.list_audit(limit)

    def create_organization(self, actor: UserPrincipal, name: str, slug: str) -> Organization:
        return self.store.create_organization(actor.user_id, name, slug)

    def list_organizations(self, actor: UserPrincipal) -> list[Organization]:
        return self.store.list_organizations(actor.user_id)

    def organization_ids(self, actor: UserPrincipal) -> set[str]:
        return {item.organization_id for item in self.list_organizations(actor)}

    def require_organization_membership(
        self,
        actor: UserPrincipal,
        organization_id: str | None,
    ) -> None:
        if not organization_id or actor.is_admin:
            return
        if organization_id not in self.organization_ids(actor):
            raise ForbiddenError("organization membership required")

    def add_organization_member(
        self,
        actor: UserPrincipal,
        organization_id: str,
        user_id: int,
        role: str,
    ) -> OrganizationMember:
        organization = self.store.get_organization(organization_id)
        if organization is None:
            from vira_server.core.contracts import NotFoundError

            raise NotFoundError("organization not found")
        if actor.user_id != organization.owner_user_id and not actor.is_admin:
            raise ForbiddenError("organization owner required")
        if role not in {"owner", "admin", "member"}:
            raise ValidationError("invalid organization role")
        return self.store.add_organization_member(organization_id, user_id, role)

    def list_organization_members(self, actor: UserPrincipal, organization_id: str) -> list[OrganizationMember]:
        organization = self.store.get_organization(organization_id)
        if organization is None:
            from vira_server.core.contracts import NotFoundError

            raise NotFoundError("organization not found")
        members: list[OrganizationMember] = self.store.list_organization_members(
            organization_id
        )
        if not actor.is_admin and not any(
            member.user_id == actor.user_id for member in members
        ):
            raise ForbiddenError("organization membership required")
        return members

    def remove_organization_member(
        self,
        actor: UserPrincipal,
        organization_id: str,
        user_id: int,
    ) -> bool:
        organization = self.store.get_organization(organization_id)
        if organization is None:
            from vira_server.core.contracts import NotFoundError

            raise NotFoundError("organization not found")
        if actor.user_id != organization.owner_user_id and not actor.is_admin:
            raise ForbiddenError("organization owner required")
        if user_id == organization.owner_user_id:
            raise ValidationError("organization owner cannot be removed")
        return self.store.remove_organization_member(organization_id, user_id)

    def create_household(self, actor: UserPrincipal, name: str) -> Household:
        return self.store.create_household(actor.user_id, name)

    def list_households(self, actor: UserPrincipal) -> list[Household]:
        return self.store.list_households(actor.user_id)

    def add_household_member(self, actor: UserPrincipal, household_id: str, user_id: int, role: str) -> HouseholdMember:
        household = self.store.list_households(actor.user_id)
        if not any(item.household_id == household_id for item in household) and not actor.is_admin:
            raise ForbiddenError("household membership required")
        if not actor.is_admin:
            members: list[HouseholdMember] = self.store.list_household_members(
                household_id
            )
            actor_role = next(
                (
                    member.role
                    for member in members
                    if member.user_id == actor.user_id
                ),
                "",
            )
            if actor_role != "admin":
                raise ForbiddenError("household admin required")
        if role not in {"admin", "adult", "child", "guest"}:
            raise ValidationError("invalid household role")
        return self.store.add_household_member(household_id, user_id, role)

    def list_household_members(self, actor: UserPrincipal, household_id: str) -> list[HouseholdMember]:
        household = self.store.list_households(actor.user_id)
        if not any(item.household_id == household_id for item in household) and not actor.is_admin:
            raise ForbiddenError("household membership required")
        return self.store.list_household_members(household_id)

    def create_notebook(self, actor: UserPrincipal, household_id: str, title: str) -> Notebook:
        household = self.store.list_households(actor.user_id)
        if not any(item.household_id == household_id for item in household) and not actor.is_admin:
            raise ForbiddenError("household membership required")
        return self.store.create_notebook(household_id, actor.user_id, title)

    def list_notebooks(self, actor: UserPrincipal, household_id: str) -> list[Notebook]:
        household = self.store.list_households(actor.user_id)
        if not any(item.household_id == household_id for item in household) and not actor.is_admin:
            raise ForbiddenError("household membership required")
        return self.store.list_notebooks(household_id)

    def change_password(self, actor: UserPrincipal, current: str, new: str) -> None:
        record = self.store.get_user_by_id(actor.user_id)
        if record is None:
            raise AuthenticationError("user not found")
        if not self.hasher.verify(current, record["password_hash"]):
            raise AuthenticationError("current password is invalid")
        if len(new) < 8:
            raise ValidationError("password must have at least 8 characters")
        self.store.set_password_hash(actor.user_id, self.hasher.hash(new))
        self.store.revoke_user_sessions(actor.user_id)
        self.store.record_audit(actor.user_id, "password.changed", iso_now())

    def export_identity_data(self, user_id: int) -> dict:
        user = self.store.get_user_by_id(user_id)
        return {
            "user": {key: user[key] for key in ("public_id", "username", "role", "status", "created_at")}
            if user
            else None,
            "organizations": [
                item.model_dump() for item in self.store.list_organizations(user_id)
            ],
            "households": [item.model_dump() for item in self.store.list_households(user_id)],
        }

    def delete_identity_data(self, user_id: int) -> dict[str, int]:
        return self.store.delete_identity_data(user_id)

    def purge_account(self, user_id: int) -> dict[str, int]:
        counts = self.store.delete_identity_data(user_id)
        counts["user"] = 1 if self.store.delete_user(user_id) else 0
        return counts

    def _ensure_not_last_admin(
        self,
        user_id: int,
        role: str | None = None,
        status: str | None = None,
    ) -> None:
        record: dict[str, object] | None = self.store.get_user_by_id(user_id)
        if record is None:
            return
        if str(record["role"]) != "admin" or str(record["status"]) != "active":
            return
        keeps_active_admin = (
            (role is None or role == "admin")
            and (status is None or status == "active")
        )
        if keeps_active_admin:
            return
        if self.store.count_active_admins() <= 1:
            raise ForbiddenError("cannot remove the last active administrator")

    def ensure_account_deletion_allowed(self, user: UserPrincipal) -> None:
        self._ensure_not_last_admin(user.user_id, status="deleted")

    @staticmethod
    def _admin(actor: UserPrincipal) -> None:
        if not actor.is_admin:
            raise ForbiddenError("administrator role required")

    @staticmethod
    def session_hash(session_id: str) -> str:
        return hashlib.sha256(session_id.encode("utf-8")).hexdigest()
