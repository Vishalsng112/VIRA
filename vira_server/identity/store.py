"""SQLite/PostgreSQL persistence for identity-owned tables."""

from __future__ import annotations

import json
import uuid

from vira_server.identity.contracts import (
    AuditEntry,
    Household,
    HouseholdMember,
    Notebook,
    Organization,
    OrganizationMember,
    Session,
    User,
)
from vira_server.identity.migrations import MODULE, TABLES
from vira_server.platform.clock import iso_now
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope


class IdentityStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def count_users(self) -> int:
        row = self.scope.fetchone("SELECT COUNT(*) AS count FROM users")
        return int(row["count"])

    def count_active_admins(self) -> int:
        row = self.scope.fetchone(
            "SELECT COUNT(*) AS count FROM users "
            "WHERE role = 'admin' AND status = 'active'"
        )
        return int(row["count"])

    def load_login_attempts(self, key: str) -> tuple[list[float], float]:
        row = self.scope.fetchone(
            "SELECT failures, locked_until FROM login_attempts "
            "WHERE attempt_key = ?",
            (key,),
        )
        if row is None:
            return [], 0.0
        try:
            loaded = json.loads(row["failures"] or "[]")
        except (TypeError, json.JSONDecodeError):
            loaded = []
        failures: list[float] = []
        if isinstance(loaded, list):
            for item in loaded:
                if isinstance(item, (int, float)) and not isinstance(item, bool):
                    failures.append(float(item))
        return failures, float(row["locked_until"] or 0.0)

    def save_login_attempts(
        self,
        key: str,
        failures: list[float],
        locked_until: float,
    ) -> None:
        now = iso_now()
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO login_attempts
                    (attempt_key, failures, locked_until, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (attempt_key) DO UPDATE SET
                    failures = excluded.failures,
                    locked_until = excluded.locked_until,
                    updated_at = excluded.updated_at
                """,
                (key, json.dumps(failures), locked_until, now),
            )

    def clear_login_attempts(self, key: str) -> None:
        with self.scope.transaction() as connection:
            connection.execute(
                "DELETE FROM login_attempts WHERE attempt_key = ?",
                (key,),
            )

    def get_user_by_username(self, username: str) -> dict | None:
        row = self.scope.fetchone(
            "SELECT * FROM users WHERE username = ?",
            (username,),
        )
        return dict(row) if row else None

    def get_user_by_id(self, user_id: int) -> dict | None:
        row = self.scope.fetchone(
            "SELECT * FROM users WHERE id = ?",
            (user_id,),
        )
        return dict(row) if row else None

    def get_user_by_public_id(self, public_id: str) -> dict | None:
        row = self.scope.fetchone(
            "SELECT * FROM users WHERE public_id = ?",
            (public_id,),
        )
        return dict(row) if row else None

    def list_users(self, limit: int = 100) -> list[User]:
        rows = self.scope.fetchall(
            "SELECT * FROM users ORDER BY created_at LIMIT ?",
            (limit,),
        )
        return [self._user(row) for row in rows]

    def create_user(
        self,
        username: str,
        password_hash: str,
        *,
        role: str = "user",
        recovery_code_hash: str = "",
    ) -> User:
        now = iso_now()
        public_id = str(uuid.uuid4())
        values = (
            public_id,
            username,
            password_hash,
            role,
            recovery_code_hash,
            now,
            now,
        )
        with self.scope.transaction() as connection:
            if self.scope.database.backend() == "postgresql":
                row = connection.execute(
                    """
                    INSERT INTO users
                        (public_id, username, password_hash, role, status,
                         recovery_code_hash, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 'active', ?, ?, ?)
                    RETURNING id
                    """,
                    values,
                ).fetchone()
                user_id = int(row["id"])
            else:
                cursor = connection.execute(
                    """
                    INSERT INTO users
                        (public_id, username, password_hash, role, status,
                         recovery_code_hash, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 'active', ?, ?, ?)
                    """,
                    values,
                )
                user_id = int(cursor.lastrowid)
        return User(
            user_id=user_id,
            public_id=public_id,
            username=username,
            role=role,
            status="active",
        )

    def set_user_status(self, user_id: int, status: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE users SET status = ?, updated_at = ? WHERE id = ?",
                (status, iso_now(), user_id),
            )
            return cursor.rowcount == 1

    def update_user(self, user_id: int, role: str | None = None, status: str | None = None) -> bool:
        fields = []
        params = []
        if role is not None:
            fields.append("role = ?")
            params.append(role)
        if status is not None:
            fields.append("status = ?")
            params.append(status)
        if not fields:
            return False
        fields.append("updated_at = ?")
        params.extend([iso_now(), user_id])
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                f"UPDATE users SET {', '.join(fields)} WHERE id = ?",
                tuple(params),
            )
            return cursor.rowcount == 1

    def delete_user(self, user_id: int) -> bool:
        with self.scope.transaction() as connection:
            connection.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            cursor = connection.execute("DELETE FROM users WHERE id = ?", (user_id,))
            return cursor.rowcount == 1

    def set_recovery_code_hash(self, user_id: int, code_hash: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE users SET recovery_code_hash = ?, updated_at = ? WHERE id = ?",
                (code_hash, iso_now(), user_id),
            )
            return cursor.rowcount == 1

    def get_recovery_code_hash(self, username: str) -> str | None:
        row = self.scope.fetchone(
            "SELECT recovery_code_hash FROM users WHERE username = ?",
            (username,),
        )
        return row["recovery_code_hash"] if row else None

    def set_password_hash(self, user_id: int, password_hash: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                (password_hash, iso_now(), user_id),
            )
            return cursor.rowcount == 1

    def create_session(self, session_id_hash: str, user_id: int, expires_at: str) -> Session:
        created_at = iso_now()
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO sessions
                    (session_id_hash, user_id, created_at, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (session_id_hash, user_id, created_at, expires_at),
            )
        return Session(
            session_id=session_id_hash,
            user_id=user_id,
            expires_at=expires_at,
        )

    def get_session(self, session_id_hash: str) -> dict | None:
        row = self.scope.fetchone(
            "SELECT * FROM sessions WHERE session_id_hash = ?",
            (session_id_hash,),
        )
        return dict(row) if row else None

    def revoke_session(self, session_id_hash: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM sessions WHERE session_id_hash = ?",
                (session_id_hash,),
            )
            return cursor.rowcount == 1

    def revoke_user_sessions(self, user_id: int) -> int:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM sessions WHERE user_id = ?",
                (user_id,),
            )
            return cursor.rowcount

    def purge_expired_sessions(self, now: str) -> int:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM sessions WHERE expires_at <= ?",
                (now,),
            )
            return cursor.rowcount

    def record_audit(self, user_id: int | None, event_type: str, detail: str = "") -> None:
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO auth_audit
                    (audit_id, user_id, event_type, detail, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), user_id, event_type, detail, iso_now()),
            )

    def list_audit(self, limit: int = 100) -> list[AuditEntry]:
        rows = self.scope.fetchall(
            "SELECT * FROM auth_audit ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 1000)),),
        )
        return [
            AuditEntry(
                audit_id=row["audit_id"],
                user_id=row["user_id"],
                event_type=row["event_type"],
                detail=row["detail"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def create_organization(self, owner_user_id: int, name: str, slug: str) -> Organization:
        organization_id = str(uuid.uuid4())
        now = iso_now()
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO organizations
                    (organization_id, name, slug, owner_user_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (organization_id, name, slug, owner_user_id, now, now),
            )
            connection.execute(
                """
                INSERT INTO organization_members
                    (organization_id, user_id, role, created_at)
                VALUES (?, ?, 'owner', ?)
                """,
                (organization_id, owner_user_id, now),
            )
        return Organization(
            organization_id=organization_id,
            name=name,
            slug=slug,
            owner_user_id=owner_user_id,
        )

    def list_organizations(self, user_id: int) -> list[Organization]:
        rows = self.scope.fetchall(
            """
            SELECT o.* FROM organizations o
            JOIN organization_members m ON m.organization_id = o.organization_id
            WHERE m.user_id = ?
            ORDER BY o.created_at
            """,
            (user_id,),
        )
        return [
            Organization(
                organization_id=row["organization_id"],
                name=row["name"],
                slug=row["slug"],
                owner_user_id=int(row["owner_user_id"]),
            )
            for row in rows
        ]

    def get_organization(self, organization_id: str) -> Organization | None:
        row = self.scope.fetchone(
            "SELECT * FROM organizations WHERE organization_id = ?",
            (organization_id,),
        )
        return self._organization(row) if row else None

    def add_organization_member(self, organization_id: str, user_id: int, role: str) -> OrganizationMember:
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO organization_members
                    (organization_id, user_id, role, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (organization_id, user_id)
                DO UPDATE SET role = excluded.role
                """,
                (organization_id, user_id, role, iso_now()),
            )
        return OrganizationMember(organization_id=organization_id, user_id=user_id, role=role)

    def list_organization_members(self, organization_id: str) -> list[OrganizationMember]:
        rows = self.scope.fetchall(
            "SELECT * FROM organization_members WHERE organization_id = ? ORDER BY created_at",
            (organization_id,),
        )
        return [
            OrganizationMember(
                organization_id=row["organization_id"],
                user_id=int(row["user_id"]),
                role=row["role"],
            )
            for row in rows
        ]

    def remove_organization_member(self, organization_id: str, user_id: int) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM organization_members WHERE organization_id = ? AND user_id = ?",
                (organization_id, user_id),
            )
            return cursor.rowcount == 1

    def create_household(self, user_id: int, name: str) -> Household:
        household_id = str(uuid.uuid4())
        now = iso_now()
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO households (household_id, name, created_at)
                VALUES (?, ?, ?)
                """,
                (household_id, name, now),
            )
            connection.execute(
                """
                INSERT INTO household_members
                    (household_id, user_id, role, created_at)
                VALUES (?, ?, 'admin', ?)
                """,
                (household_id, user_id, now),
            )
        return Household(household_id=household_id, name=name)

    def list_households(self, user_id: int) -> list[Household]:
        rows = self.scope.fetchall(
            """
            SELECT h.* FROM households h
            JOIN household_members m ON m.household_id = h.household_id
            WHERE m.user_id = ?
            ORDER BY h.created_at
            """,
            (user_id,),
        )
        return [
            Household(household_id=row["household_id"], name=row["name"])
            for row in rows
        ]

    def add_household_member(self, household_id: str, user_id: int, role: str) -> HouseholdMember:
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO household_members
                    (household_id, user_id, role, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (household_id, user_id)
                DO UPDATE SET role = excluded.role
                """,
                (household_id, user_id, role, iso_now()),
            )
        return HouseholdMember(household_id=household_id, user_id=user_id, role=role)

    def list_household_members(self, household_id: str) -> list[HouseholdMember]:
        rows = self.scope.fetchall(
            "SELECT * FROM household_members WHERE household_id = ? ORDER BY created_at",
            (household_id,),
        )
        return [
            HouseholdMember(
                household_id=row["household_id"],
                user_id=int(row["user_id"]),
                role=row["role"],
            )
            for row in rows
        ]

    def create_notebook(self, household_id: str, owner_user_id: int, title: str) -> Notebook:
        notebook = Notebook(
            notebook_id=str(uuid.uuid4()),
            household_id=household_id,
            owner_user_id=owner_user_id,
            title=title,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO notebooks
                    (notebook_id, household_id, owner_user_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (notebook.notebook_id, household_id, owner_user_id, title, iso_now(), iso_now()),
            )
        return notebook

    def list_notebooks(self, household_id: str) -> list[Notebook]:
        rows = self.scope.fetchall(
            "SELECT * FROM notebooks WHERE household_id = ? ORDER BY created_at",
            (household_id,),
        )
        return [
            Notebook(
                notebook_id=row["notebook_id"],
                household_id=row["household_id"],
                owner_user_id=int(row["owner_user_id"]),
                title=row["title"],
            )
            for row in rows
        ]

    def delete_identity_data(self, user_id: int) -> dict[str, int]:
        counts: dict[str, int] = {}
        with self.scope.transaction() as connection:
            user_row = connection.execute(
                "SELECT username FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if user_row is not None:
                counts["login_attempts"] = connection.execute(
                    "DELETE FROM login_attempts WHERE attempt_key = ?",
                    (str(user_row["username"]).lower(),),
                ).rowcount

            owned_organizations = [
                row["organization_id"]
                for row in connection.execute(
                    "SELECT organization_id FROM organizations "
                    "WHERE owner_user_id = ?",
                    (user_id,),
                ).fetchall()
            ]
            for organization_id in owned_organizations:
                connection.execute(
                    "DELETE FROM organization_members "
                    "WHERE organization_id = ?",
                    (organization_id,),
                )
            counts["organizations"] = connection.execute(
                "DELETE FROM organizations WHERE owner_user_id = ?",
                (user_id,),
            ).rowcount

            administered_households = [
                row["household_id"]
                for row in connection.execute(
                    "SELECT household_id FROM household_members "
                    "WHERE user_id = ? AND role = 'admin'",
                    (user_id,),
                ).fetchall()
            ]
            counts["households"] = 0
            for household_id in administered_households:
                other_admin = connection.execute(
                    "SELECT 1 FROM household_members "
                    "WHERE household_id = ? AND role = 'admin' "
                    "AND user_id != ? LIMIT 1",
                    (household_id, user_id),
                ).fetchone()
                if other_admin is not None:
                    continue
                connection.execute(
                    "DELETE FROM household_members WHERE household_id = ?",
                    (household_id,),
                )
                connection.execute(
                    "DELETE FROM notebooks WHERE household_id = ?",
                    (household_id,),
                )
                counts["households"] += connection.execute(
                    "DELETE FROM households WHERE household_id = ?",
                    (household_id,),
                ).rowcount

            counts["sessions"] = connection.execute(
                "DELETE FROM sessions WHERE user_id = ?", (user_id,)
            ).rowcount
            counts["organization_members"] = connection.execute(
                "DELETE FROM organization_members WHERE user_id = ?", (user_id,)
            ).rowcount
            counts["household_members"] = connection.execute(
                "DELETE FROM household_members WHERE user_id = ?", (user_id,)
            ).rowcount
            counts["notebooks"] = connection.execute(
                "DELETE FROM notebooks WHERE owner_user_id = ?", (user_id,)
            ).rowcount
            counts["audit"] = connection.execute(
                "DELETE FROM auth_audit WHERE user_id = ?", (user_id,)
            ).rowcount
        return counts

    def _organization(self, row) -> Organization:
        return Organization(
            organization_id=row["organization_id"],
            name=row["name"],
            slug=row["slug"],
            owner_user_id=int(row["owner_user_id"]),
        )

    def _user(self, row) -> User:
        return User(
            user_id=int(row["id"]),
            public_id=row["public_id"],
            username=row["username"],
            role=row["role"],
            status=row["status"],
        )
