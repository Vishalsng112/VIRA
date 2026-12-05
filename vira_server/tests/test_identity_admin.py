"""Identity administration, recovery, organizations, family and account tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.identity.contracts import AuthenticateRequest, UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.identity.store import IdentityStore
from vira_server.platform.settings import ServerSettings


class IdentityAdminServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        database = database_from_settings(self.settings)
        self.store = IdentityStore(database, build_ownership_registry())
        self.identity = IdentityService(self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def _admin(self):
        user = self.identity.create_first_admin("admin", "password123")
        return UserPrincipal(
            user_id=user.user_id,
            public_id=user.public_id,
            username=user.username,
            roles=("admin",),
        )

    def test_admin_user_lifecycle(self):
        admin = self._admin()
        user = self.identity.admin_create_user(admin, "member", "password123")
        self.assertEqual(self.identity.get_user(admin, user.public_id).username, "member")
        updated = self.identity.update_user(admin, user.public_id, role="admin", status="disabled")
        self.assertEqual(updated.role, "admin")
        self.assertEqual(updated.status, "disabled")
        self.assertFalse(self.identity.delete_user(admin, "missing"))
        self.assertTrue(self.identity.delete_user(admin, user.public_id))

    def test_recovery_code_and_password_reset(self):
        admin = self._admin()
        user = self.identity.admin_create_user(admin, "member", "password123")
        code = self.identity.issue_recovery_code(admin, user.public_id)
        self.assertTrue(self.identity.reset_password("member", code, "newpassword123"))
        self.identity.authenticate(AuthenticateRequest(username="member", password="newpassword123"))
        with self.assertRaises(Exception):
            self.identity.reset_password("member", "bad-code", "anotherpassword")

    def test_revoke_all_sessions_and_purge(self):
        admin = self._admin()
        result = self.identity.authenticate(AuthenticateRequest(username="admin", password="password123"))
        self.assertIsNotNone(self.identity.resolve_principal(result.session_id))
        self.assertEqual(self.identity.revoke_all_sessions(admin), 1)
        self.assertIsNone(self.identity.resolve_principal(result.session_id))
        self.identity.purge_expired_sessions()

    def test_organizations_family_and_audit(self):
        admin = self._admin()
        member = self.identity.admin_create_user(admin, "member", "password123")
        organization = self.identity.create_organization(admin, "Team", "team")
        self.assertEqual(len(self.identity.list_organizations(admin)), 1)
        self.identity.add_organization_member(admin, organization.organization_id, member.user_id, "member")
        self.assertEqual(len(self.identity.list_organization_members(admin, organization.organization_id)), 2)
        household = self.identity.create_household(admin, "Family")
        self.identity.add_household_member(admin, household.household_id, member.user_id, "adult")
        self.assertEqual(len(self.identity.list_household_members(admin, household.household_id)), 2)
        notebook = self.identity.create_notebook(admin, household.household_id, "Notes")
        self.assertEqual(self.identity.list_notebooks(admin, household.household_id)[0].notebook_id, notebook.notebook_id)
        self.assertTrue(self.identity.list_audit(admin))

    def test_non_admin_is_rejected(self):
        self._admin()
        user = self.identity.create_user("member", "password123")
        principal = UserPrincipal(
            user_id=user.user_id,
            public_id=user.public_id,
            username=user.username,
            roles=("user",),
        )
        with self.assertRaises(Exception):
            self.identity.list_users(principal)

    def test_last_admin_protection(self):
        admin = self._admin()
        with self.assertRaises(Exception):
            self.identity.update_user(admin, admin.public_id, role="user")
        with self.assertRaises(Exception):
            self.identity.update_user(admin, admin.public_id, status="disabled")
        with self.assertRaises(Exception):
            self.identity.delete_user(admin, admin.public_id)

        second = self.identity.admin_create_user(
            admin, "second", "password123", role="admin"
        )
        demoted = self.identity.update_user(admin, admin.public_id, role="user")
        self.assertEqual(demoted.role, "user")
        self.assertEqual(
            self.identity.get_user(admin, second.public_id).role,
            "admin",
        )

    def test_household_and_organization_membership_authorization(self):
        admin = self._admin()
        member = self.identity.admin_create_user(admin, "member", "password123")
        outsider = self.identity.admin_create_user(admin, "outsider", "password123")
        member_principal = UserPrincipal(
            user_id=member.user_id,
            public_id=member.public_id,
            username=member.username,
            roles=("user",),
        )
        outsider_principal = UserPrincipal(
            user_id=outsider.user_id,
            public_id=outsider.public_id,
            username=outsider.username,
            roles=("user",),
        )

        organization = self.identity.create_organization(admin, "Team", "team")
        self.identity.add_organization_member(
            admin, organization.organization_id, member.user_id, "member"
        )
        self.assertEqual(
            len(self.identity.list_organization_members(
                member_principal, organization.organization_id)),
            2,
        )
        with self.assertRaises(Exception):
            self.identity.list_organization_members(
                outsider_principal, organization.organization_id
            )

        household = self.identity.create_household(admin, "Family")
        self.identity.add_household_member(
            admin, household.household_id, member.user_id, "guest"
        )
        with self.assertRaises(Exception):
            self.identity.add_household_member(
                member_principal,
                household.household_id,
                outsider.user_id,
                "admin",
            )
        added = self.identity.add_household_member(
            admin, household.household_id, outsider.user_id, "child"
        )
        self.assertEqual(added.role, "child")


class IdentityAdminApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        self.app = create_app(self.settings)
        self.client_context = TestClient(self.app)
        self.client = self.client_context.__enter__()
        self.client.post("/api/v1/auth/setup", json={
            "username": "admin", "password": "password123",
        })
        self.client.post("/api/v1/auth/login", json={
            "username": "admin", "password": "password123",
        })

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_session_purge_job_is_registered(self):
        operations = self.app.state.host.module("operations")
        self.assertIn("identity.purge_sessions", operations.jobs.handlers)

    def test_admin_user_recovery_and_audit(self):
        created = self.client.post("/api/v1/admin/users", json={
            "username": "member",
            "password": "password123",
            "role": "user",
        })
        self.assertEqual(created.status_code, 200)
        public_id = created.json()["public_id"]
        self.assertEqual(self.client.get("/api/v1/admin/users").status_code, 200)
        updated = self.client.patch(f"/api/v1/admin/users/{public_id}", json={
            "status": "disabled",
        })
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["status"], "disabled")
        code = self.client.post(f"/api/v1/admin/users/{public_id}/recovery-code")
        self.assertEqual(code.status_code, 200)
        reset = self.client.post("/api/v1/auth/password/reset", json={
            "username": "member",
            "recovery_code": code.json()["recovery_code"],
            "new_password": "newpassword123",
        })
        self.assertEqual(reset.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/admin/audit").status_code, 200)

    def test_organizations_family_and_account(self):
        organization = self.client.post("/api/v1/organizations", json={"name": "Team"})
        self.assertEqual(organization.status_code, 200)
        org_id = organization.json()["organization_id"]
        self.assertEqual(self.client.get("/api/v1/organizations").status_code, 200)
        self.assertEqual(self.client.get(f"/api/v1/organizations/{org_id}/members").status_code, 200)
        household = self.client.post("/api/v1/family/households", json={"name": "Family"})
        self.assertEqual(household.status_code, 200)
        household_id = household.json()["household_id"]
        notebook = self.client.post(f"/api/v1/family/households/{household_id}/notebooks", json={
            "title": "Notes",
        })
        self.assertEqual(notebook.status_code, 200)
        self.assertEqual(self.client.get(f"/api/v1/family/households/{household_id}/notebooks").status_code, 200)
        exported = self.client.get("/api/v1/account/export")
        self.assertEqual(exported.status_code, 200)
        self.assertIn("identity", exported.json())
        second_admin = self.client.post("/api/v1/admin/users", json={
            "username": "second-admin",
            "password": "password123",
            "role": "admin",
        })
        self.assertEqual(second_admin.status_code, 200)
        deleted = self.client.delete("/api/v1/account")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 401)

    def test_admin_delete_cascades_and_never_reuses_user_id(self):
        created = self.client.post("/api/v1/admin/users", json={
            "username": "deletable",
            "password": "password123",
            "role": "user",
        })
        self.assertEqual(created.status_code, 200)
        old_user_id = created.json()["user_id"]
        old_public_id = created.json()["public_id"]
        self.client.post("/api/v1/auth/logout")
        self.client.post("/api/v1/auth/login", json={
            "username": "deletable",
            "password": "password123",
        })
        organization = self.client.post("/api/v1/organizations", json={
            "name": "Deletable Org",
            "slug": "deletable-org",
        })
        self.assertEqual(organization.status_code, 200)
        household = self.client.post("/api/v1/family/households", json={
            "name": "Deletable Home",
        })
        self.assertEqual(household.status_code, 200)
        agent = self.client.post("/api/v1/agents", json={
            "name": "deletable-agent",
            "description": "Delete me",
            "prompt": "Private prompt",
            "tools": [],
            "max_steps": 2,
            "strategy": "react",
        })
        self.assertEqual(agent.status_code, 200)
        self.assertEqual(self.client.post(
            "/api/v1/tools/core.echo/invoke",
            json={"arguments": {"text": "delete me"}},
        ).status_code, 200)
        self.assertEqual(self.client.post("/api/v1/approvals", json={
            "action": "execute",
            "capability": "tool.execute",
            "resource": "core.echo",
        }).status_code, 200)

        self.client.post("/api/v1/auth/logout")
        self.client.post("/api/v1/auth/login", json={
            "username": "admin",
            "password": "password123",
        })
        deleted = self.client.delete(f"/api/v1/admin/users/{old_public_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertTrue(deleted.json()["deleted"])

        replacement = self.client.post("/api/v1/admin/users", json={
            "username": "replacement",
            "password": "password123",
            "role": "user",
        })
        self.assertEqual(replacement.status_code, 200)
        self.assertNotEqual(replacement.json()["user_id"], old_user_id)

        database = self.app.state.host.platform.database
        with database.transaction() as connection:
            for table, column, value in (
                ("organizations", "owner_user_id", old_user_id),
                ("agent_definitions", "user_id", old_user_id),
                ("tool_calls", "user_id", old_user_id),
                ("approvals", "principal_id", f"user:{old_user_id}"),
            ):
                row = connection.execute(
                    f"SELECT COUNT(*) AS count FROM {table} WHERE {column} = ?",
                    (value,),
                ).fetchone()
                self.assertEqual(row["count"], 0, table)

    def test_last_admin_cannot_be_deleted_or_demoted(self):
        me = self.client.get("/api/v1/auth/me").json()
        public_id = me["public_id"]
        for payload in ({"role": "user"}, {"status": "disabled"}):
            with self.subTest(payload=payload):
                response = self.client.patch(
                    f"/api/v1/admin/users/{public_id}", json=payload
                )
                self.assertEqual(response.status_code, 403)
        self.assertEqual(
            self.client.delete(f"/api/v1/admin/users/{public_id}").status_code,
            403,
        )
        self.assertEqual(self.client.delete("/api/v1/account").status_code, 403)
        setup = self.client.post("/api/v1/auth/setup", json={
            "username": "attacker",
            "password": "attackerpass123!",
        })
        self.assertEqual(setup.status_code, 409)

    def test_org_and_household_member_authorization(self):
        org = self.client.post("/api/v1/organizations", json={"name": "Team"})
        org_id = org.json()["organization_id"]
        member = self.client.post("/api/v1/admin/users", json={
            "username": "member",
            "password": "password123",
            "role": "user",
        }).json()
        outsider = self.client.post("/api/v1/admin/users", json={
            "username": "outsider",
            "password": "password123",
            "role": "user",
        }).json()
        self.client.post(f"/api/v1/organizations/{org_id}/members", json={
            "user_id": member["user_id"],
            "role": "member",
        })
        household = self.client.post(
            "/api/v1/family/households", json={"name": "Family"}
        ).json()
        household_id = household["household_id"]
        self.client.post(f"/api/v1/family/households/{household_id}/members", json={
            "user_id": member["user_id"],
            "role": "guest",
        })
        self.client.post("/api/v1/auth/logout")
        self.client.post("/api/v1/auth/login", json={
            "username": "member",
            "password": "password123",
        })
        self.assertEqual(
            self.client.get(f"/api/v1/organizations/{org_id}/members").status_code,
            200,
        )
        denied = self.client.post(
            f"/api/v1/family/households/{household_id}/members",
            json={"user_id": outsider["user_id"], "role": "admin"},
        )
        self.assertEqual(denied.status_code, 403)
        self.client.post("/api/v1/auth/logout")
        self.client.post("/api/v1/auth/login", json={
            "username": "outsider",
            "password": "password123",
        })
        self.assertEqual(
            self.client.get(f"/api/v1/organizations/{org_id}/members").status_code,
            403,
        )


if __name__ == "__main__":
    unittest.main()
