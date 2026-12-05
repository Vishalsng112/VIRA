"""Approval and grant persistence."""

from __future__ import annotations

import uuid
from fnmatch import fnmatch

from vira_server.platform.clock import iso_after, iso_now, is_expired
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope
from vira_server.security.contracts import Approval, Grant, PolicyRequest

MODULE = "security"
TABLES = ("approvals", "grants", "policy_rules")


def principal_id(value) -> str:
    for attribute in ("user_id", "device_id", "service_id"):
        identifier = getattr(value, attribute, None)
        if identifier is not None:
            kind = getattr(value, "kind", "principal")
            kind_value = getattr(kind, "value", kind)
            return f"{kind_value}:{identifier}"
    return "principal:unknown"


class ApprovalStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def create(self, request: PolicyRequest, ttl_seconds: int = 1800) -> Approval:
        approval = Approval(
            approval_id=str(uuid.uuid4()),
            principal_id=principal_id(request.principal),
            action=request.action,
            capability=request.capability,
            resource=request.resource,
            status="pending",
            expires_at=iso_after(ttl_seconds),
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO approvals
                    (approval_id, principal_id, action, capability, resource,
                     status, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    approval.approval_id,
                    approval.principal_id,
                    approval.action,
                    approval.capability,
                    approval.resource,
                    approval.status,
                    iso_now(),
                    approval.expires_at,
                ),
            )
        return approval

    def get(self, approval_id: str) -> Approval | None:
        row = self.scope.fetchone(
            "SELECT * FROM approvals WHERE approval_id = ?",
            (approval_id,),
        )
        return self._row(row) if row else None

    def list_for_principal(self, owner_id: str) -> list[Approval]:
        rows = self.scope.fetchall(
            "SELECT * FROM approvals WHERE principal_id = ? ORDER BY created_at DESC",
            (owner_id,),
        )
        return [self._row(row) for row in rows]

    def delete_for_principal(self, principal_id: str) -> int:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM approvals WHERE principal_id = ?",
                (principal_id,),
            )
            return cursor.rowcount

    def approve(self, approval_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE approvals
                SET status = 'approved'
                WHERE approval_id = ?
                  AND status IN ('pending', 'approved')
                  AND (expires_at = '' OR expires_at > ?)
                """,
                (approval_id, iso_now()),
            )
            return cursor.rowcount == 1

    def deny(self, approval_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE approvals
                SET status = 'denied'
                WHERE approval_id = ?
                  AND status IN ('pending', 'approved')
                """,
                (approval_id,),
            )
            return cursor.rowcount == 1

    def consume(self, approval_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE approvals
                SET status = 'consumed'
                WHERE approval_id = ?
                  AND status = 'approved'
                  AND (expires_at = '' OR expires_at > ?)
                """,
                (approval_id, iso_now()),
            )
            return cursor.rowcount == 1

    @staticmethod
    def _row(row) -> Approval:
        return Approval(
            approval_id=row["approval_id"],
            principal_id=row["principal_id"],
            action=row["action"],
            capability=row["capability"] if "capability" in row.keys() else "",
            resource=row["resource"],
            status=row["status"],
            expires_at=row["expires_at"],
        )


class PolicyRuleStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def upsert(self, rule) -> None:
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO policy_rules
                    (rule_id, effect, capability, resource_pattern)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (rule_id) DO UPDATE SET
                    effect = excluded.effect,
                    capability = excluded.capability,
                    resource_pattern = excluded.resource_pattern
                """,
                (rule.rule_id, rule.effect, rule.capability, rule.resource_pattern),
            )

    def list_rules(self):
        from vira_server.security.contracts import PolicyRule

        rows = self.scope.fetchall("SELECT * FROM policy_rules ORDER BY rule_id")
        return [
            PolicyRule(
                rule_id=row["rule_id"],
                effect=row["effect"],
                capability=row["capability"],
                resource_pattern=row["resource_pattern"],
            )
            for row in rows
        ]

    def delete(self, rule_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM policy_rules WHERE rule_id = ?",
                (rule_id,),
            )
            return cursor.rowcount == 1


class GrantStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def create(
        self,
        owner_id: str,
        capability: str,
        resource_pattern: str,
        *,
        ttl_seconds: int = 0,
        delegate: bool = False,
    ) -> Grant:
        grant = Grant(
            grant_id=str(uuid.uuid4()),
            principal_id=owner_id,
            capability=capability,
            resource_pattern=resource_pattern,
            expires_at=iso_after(ttl_seconds) if ttl_seconds else "",
            delegate=delegate,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO grants
                    (grant_id, principal_id, capability, resource_pattern,
                     expires_at, delegate)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    grant.grant_id,
                    grant.principal_id,
                    grant.capability,
                    grant.resource_pattern,
                    grant.expires_at,
                    int(grant.delegate),
                ),
            )
        return grant

    def revoke(self, grant_id: str, owner_id: str | None = None) -> bool:
        if owner_id is None:
            clause = "grant_id = ?"
            params = (grant_id,)
        else:
            clause = "grant_id = ? AND principal_id = ?"
            params = (grant_id, owner_id)
        with self.scope.transaction() as connection:
            cursor = connection.execute(f"DELETE FROM grants WHERE {clause}", params)
            return cursor.rowcount == 1

    def delete_for_principal(self, principal_id: str) -> int:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM grants WHERE principal_id = ?",
                (principal_id,),
            )
            return cursor.rowcount

    def list_for_principal(self, owner_id: str) -> list[Grant]:
        rows = self.scope.fetchall(
            "SELECT * FROM grants WHERE principal_id = ? ORDER BY capability",
            (owner_id,),
        )
        return [
            Grant(
                grant_id=row["grant_id"],
                principal_id=row["principal_id"],
                capability=row["capability"],
                resource_pattern=row["resource_pattern"],
                expires_at=row["expires_at"],
                delegate=bool(row["delegate"]),
            )
            for row in rows
        ]

    def allows(self, owner_id: str, capability: str, resource: str) -> bool:
        for grant in self.list_for_principal(owner_id):
            if grant.capability != capability:
                continue
            if grant.expires_at and is_expired(grant.expires_at):
                continue
            if fnmatch(resource, grant.resource_pattern):
                return True
        return False
