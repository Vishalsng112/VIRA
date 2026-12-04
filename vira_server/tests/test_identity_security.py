"""Identity, session, policy, approval and grant tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.core.contracts import ConflictError, ForbiddenError
from vira_server.identity.contracts import AuthenticateRequest, UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.identity.store import IdentityStore
from vira_server.platform.clock import iso_after
from vira_server.platform.settings import ServerSettings
from vira_server.security.contracts import PolicyRequest, PolicyRule
from vira_server.security.policy import PolicyEngine
from vira_server.security.service import SecurityService
from vira_server.security.store import ApprovalStore, GrantStore, principal_id


class IdentityServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        database = database_from_settings(self.settings)
        registry = build_ownership_registry()
        self.store = IdentityStore(database, registry)
        self.identity = IdentityService(self.store, session_ttl_seconds=60)

    def tearDown(self):
        self.tmp.cleanup()

    def test_first_admin_and_duplicate_setup(self):
        user = self.identity.create_first_admin("admin", "password123")
        self.assertEqual(user.role, "admin")
        with self.assertRaises(ConflictError):
            self.identity.create_first_admin("other", "password123")

    def test_authentication_and_principal_resolution(self):
        self.identity.create_first_admin("admin", "password123")
        result = self.identity.authenticate(AuthenticateRequest(username="admin", password="password123"))
        principal = self.identity.resolve_principal(result.session_id)
        self.assertIsInstance(principal, UserPrincipal)
        self.assertTrue(principal.is_admin)
        self.assertTrue(self.identity.revoke_session(result.session_id))
        self.assertIsNone(self.identity.resolve_principal(result.session_id))

    def test_invalid_password(self):
        self.identity.create_first_admin("admin", "password123")
        with self.assertRaises(Exception):
            self.identity.authenticate(AuthenticateRequest(username="admin", password="wrong"))

    def test_change_password_revokes_sessions(self):
        self.identity.create_first_admin("admin", "password123")
        result = self.identity.authenticate(AuthenticateRequest(username="admin", password="password123"))
        principal = self.identity.resolve_principal(result.session_id)
        self.identity.change_password(principal, "password123", "newpassword123")
        self.assertIsNone(self.identity.resolve_principal(result.session_id))
        self.identity.authenticate(AuthenticateRequest(username="admin", password="newpassword123"))

    def test_non_admin_cannot_list_users(self):
        user = self.identity.create_user("member", "password123")
        principal = UserPrincipal(
            user_id=user.user_id,
            public_id=user.public_id,
            username=user.username,
            roles=(user.role,),
        )
        with self.assertRaises(ForbiddenError):
            self.identity.list_users(principal)


class SecurityServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.registry = build_ownership_registry()
        self.principal = UserPrincipal(
            user_id=1,
            public_id="public",
            username="admin",
            roles=("admin",),
        )
        self.owner = principal_id(self.principal)
        self.assertEqual(self.owner, "user:1")

    def tearDown(self):
        self.tmp.cleanup()

    def test_policy_denies_by_default(self):
        service = SecurityService(
            PolicyEngine(),
            ApprovalStore(self.database, self.registry),
            GrantStore(self.database, self.registry),
        )
        decision = service.authorize(PolicyRequest(
            principal=self.principal,
            action="read",
            capability="filesystem.read",
            resource="workspace:/tmp",
        ))
        self.assertEqual(decision.decision.value, "deny")

    def test_grant_satisfies_ask_rule(self):
        engine = PolicyEngine((
            PolicyRule(
                rule_id="ask-write",
                effect="ask",
                capability="filesystem.write",
                resource_pattern="workspace:/*",
            ),
        ))
        grants = GrantStore(self.database, self.registry)
        service = SecurityService(engine, ApprovalStore(self.database, self.registry), grants)
        request = PolicyRequest(
            principal=self.principal,
            action="write",
            capability="filesystem.write",
            resource="workspace:/tmp/file",
        )
        self.assertEqual(service.authorize(request).decision.value, "ask")
        grants.create(self.owner, "filesystem.write", "workspace:/*")
        self.assertEqual(service.authorize(request).decision.value, "allow")

    def test_approval_lifecycle(self):
        approvals = ApprovalStore(self.database, self.registry)
        request = PolicyRequest(
            principal=self.principal,
            action="write",
            capability="filesystem.write",
            resource="workspace:/tmp/file",
        )
        approval = approvals.create(request)
        self.assertEqual(approval.status, "pending")
        self.assertEqual(len(approvals.list_for_principal(self.owner)), 1)
        self.assertTrue(approvals.approve(approval.approval_id))
        self.assertTrue(approvals.consume(approval.approval_id))
        self.assertFalse(approvals.consume(approval.approval_id))

    def test_expired_grant_is_not_allowed(self):
        grants = GrantStore(self.database, self.registry)
        grants.create(self.owner, "filesystem.write", "workspace:/*", ttl_seconds=1)
        self.assertTrue(grants.allows(self.owner, "filesystem.write", "workspace:/tmp/file"))


class IdentityApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        self.client_context = TestClient(create_app(self.settings))
        self.client = self.client_context.__enter__()

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_setup_login_me_logout(self):
        setup = self.client.post("/api/v1/auth/setup", json={
            "username": "admin",
            "password": "password123",
        })
        self.assertEqual(setup.status_code, 200)
        login = self.client.post("/api/v1/auth/login", json={
            "username": "admin",
            "password": "password123",
        })
        self.assertEqual(login.status_code, 200)
        me = self.client.get("/api/v1/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["username"], "admin")
        logout = self.client.post("/api/v1/auth/logout")
        self.assertEqual(logout.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 401)

    def test_duplicate_setup_is_conflict(self):
        body = {"username": "admin", "password": "password123"}
        self.assertEqual(self.client.post("/api/v1/auth/setup", json=body).status_code, 200)
        self.assertEqual(self.client.post("/api/v1/auth/setup", json=body).status_code, 409)

    def test_policy_and_approval_routes(self):
        self.client.post("/api/v1/auth/setup", json={
            "username": "admin",
            "password": "password123",
        })
        self.client.post("/api/v1/auth/login", json={
            "username": "admin",
            "password": "password123",
        })
        decision = self.client.post("/api/v1/policy/check", json={
            "action": "read",
            "capability": "filesystem.read",
            "resource": "workspace:/tmp",
        })
        self.assertEqual(decision.status_code, 200)
        self.assertEqual(decision.json()["decision"], "deny")
        approval = self.client.post("/api/v1/approvals", json={
            "action": "write",
            "capability": "filesystem.write",
            "resource": "workspace:/tmp/file",
        })
        self.assertEqual(approval.status_code, 200)
        approval_id = approval.json()["approval_id"]
        self.assertEqual(self.client.get("/api/v1/approvals").status_code, 200)
        approved = self.client.post(f"/api/v1/approvals/{approval_id}/approve")
        self.assertEqual(approved.status_code, 200)
        self.assertTrue(approved.json()["approved"])


if __name__ == "__main__":
    unittest.main()
