"""Policy administration, grants, approvals, secrets, redaction and HTTP safety tests."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from httpx import Response

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.identity.contracts import AuthenticateRequest
from vira_server.identity.service import IdentityService
from vira_server.identity.store import IdentityStore
from vira_server.identity.throttle import LoginThrottle
from vira_server.platform.settings import ServerSettings
from vira_server.security.commands import classify_command
from vira_server.security.contracts import CommandRisk, PolicyRequest, PolicyRule
from vira_server.security.policy import PolicyEngine
from vira_server.core.redaction import redact, redact_value
from vira_server.security.secrets import SecretBox, SecretError, SecretStore
from vira_server.security.service import SecurityService
from vira_server.security.store import ApprovalStore, GrantStore, PolicyRuleStore


class SecurityServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.registry = build_ownership_registry()
        self.principal = __import__("vira_server.identity.contracts", fromlist=["UserPrincipal"]).UserPrincipal(
            user_id=1, public_id="p", username="admin", roles=("admin",)
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_configurable_rules_and_grants(self):
        rules = PolicyRuleStore(self.database, self.registry)
        grants = GrantStore(self.database, self.registry)
        service = SecurityService(
            PolicyEngine(),
            ApprovalStore(self.database, self.registry),
            grants,
            rules,
        )
        rules.upsert(PolicyRule(
            rule_id="ask-echo",
            effect="ask",
            capability="tool.execute",
            resource_pattern="core.echo",
        ))
        request = PolicyRequest(
            principal=self.principal,
            action="execute",
            capability="tool.execute",
            resource="core.echo",
        )
        self.assertEqual(service.authorize(request).decision.value, "ask")
        grant = service.add_grant("user:1", "tool.execute", "core.echo")
        self.assertEqual(service.authorize(request).decision.value, "allow")
        self.assertTrue(service.revoke_grant(grant.grant_id, "user:1"))

    def test_approval_lifecycle_and_mismatch(self):
        approvals = ApprovalStore(self.database, self.registry)
        service = SecurityService(
            PolicyEngine(),
            approvals,
            GrantStore(self.database, self.registry),
        )
        request = PolicyRequest(
            principal=self.principal,
            action="execute",
            capability="tool.execute",
            resource="core.echo",
        )
        approval = service.request_approval(request)
        self.assertEqual(service.get_approval(approval.approval_id).status, "pending")
        self.assertTrue(service.approve(approval.approval_id))
        self.assertTrue(service.consume_approval(approval.approval_id, request))
        self.assertFalse(service.consume_approval(approval.approval_id, request))
        self.assertFalse(service.approve(approval.approval_id))
        self.assertEqual(service.get_approval(approval.approval_id).status, "consumed")
        second = service.request_approval(request)
        self.assertTrue(service.deny(second.approval_id))

    def test_approval_ttl_default_and_override(self):
        request = PolicyRequest(
            principal=self.principal,
            action="execute",
            capability="tool.execute",
            resource="core.echo",
        )
        default_service = SecurityService(
            PolicyEngine(),
            ApprovalStore(self.database, self.registry),
            GrantStore(self.database, self.registry),
        )
        default_approval = default_service.request_approval(request)
        default_remaining = (
            datetime.fromisoformat(default_approval.expires_at)
            - datetime.now(timezone.utc)
        ).total_seconds()
        self.assertGreater(default_remaining, 1700)
        self.assertLessEqual(default_remaining, 1805)

        short_service = SecurityService(
            PolicyEngine(),
            ApprovalStore(self.database, self.registry),
            GrantStore(self.database, self.registry),
            approval_ttl_seconds=60,
        )
        short_approval = short_service.request_approval(request)
        short_remaining = (
            datetime.fromisoformat(short_approval.expires_at)
            - datetime.now(timezone.utc)
        ).total_seconds()
        self.assertGreater(short_remaining, 50)
        self.assertLessEqual(short_remaining, 65)


class SecretAndRedactionTests(unittest.TestCase):
    def test_secret_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = SecretBox("test-key")
            store = SecretStore(Path(tmp), box)
            store.set("api", "value-123")
            self.assertEqual(store.get("api"), "value-123")
            self.assertTrue(store.delete("api"))
            self.assertIsNone(store.get("api"))
        with self.assertRaises(SecretError):
            SecretBox("")

    def test_redaction_and_command_classification(self):
        text = "Authorization: Bearer abc123 api_key=secret password=hunter2"
        cleaned = redact(text)
        self.assertNotIn("abc123", cleaned)
        self.assertNotIn("hunter2", cleaned)
        self.assertEqual(
            redact('{"password": "hunter2"}'),
            '{"password": "[REDACTED]"}',
        )
        redacted = redact_value({
            "token": "abc",
            "nested": {"api_key": "sk-secret", "safe": "visible"},
            "safe": "visible",
        })
        self.assertEqual(redacted["token"], "[REDACTED]")
        self.assertEqual(redacted["nested"]["api_key"], "[REDACTED]")
        self.assertEqual(redacted["nested"]["safe"], "visible")
        self.assertEqual(redacted["safe"], "visible")
        self.assertEqual(classify_command("ls -la").risk, CommandRisk.SAFE_READ)
        self.assertEqual(classify_command("rm -rf /").risk, CommandRisk.DESTRUCTIVE)
        self.assertEqual(classify_command("unknown-binary").risk, CommandRisk.UNKNOWN)


class LoginThrottleTests(unittest.TestCase):
    def test_account_locks_after_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = ServerSettings(data_dir=Path(tmp))
            apply_migrations(settings)
            store = IdentityStore(database_from_settings(settings), build_ownership_registry())
            service = IdentityService(store, throttle=LoginThrottle(max_attempts=2))
            service.create_first_admin("admin", "password123")
            for _ in range(2):
                with self.assertRaises(Exception):
                    service.authenticate(AuthenticateRequest(username="admin", password="bad"))
            with self.assertRaises(Exception):
                service.authenticate(AuthenticateRequest(username="admin", password="password123"))

    def test_lockout_survives_service_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = ServerSettings(data_dir=Path(tmp))
            apply_migrations(settings)
            registry = build_ownership_registry()
            store = IdentityStore(database_from_settings(settings), registry)
            service = IdentityService(store)
            service.create_first_admin("admin", "password123")
            for _ in range(5):
                with self.assertRaises(Exception):
                    service.authenticate(AuthenticateRequest(
                        username="admin", password="bad"))
            restarted_store = IdentityStore(
                database_from_settings(settings), registry)
            restarted = IdentityService(restarted_store)
            with self.assertRaises(Exception):
                restarted.authenticate(AuthenticateRequest(
                    username="admin", password="password123"))


class SecurityApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        self.client_context = TestClient(create_app(self.settings))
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

    def test_policy_grants_and_approval_consumption(self):
        rule = self.client.post("/api/v1/policy/rules", json={
            "rule_id": "ask-echo",
            "effect": "ask",
            "capability": "tool.execute",
            "resource_pattern": "core.echo",
        })
        self.assertEqual(rule.status_code, 200)
        self.assertEqual(self.client.get("/api/v1/policy/rules").status_code, 200)
        first = self.client.post("/api/v1/tools/core.echo/invoke", json={
            "arguments": {"text": "hello"},
        })
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["error"]["code"], "tool.approval_required")
        approval_id = first.json()["error"]["details"]["approval_id"]
        self.assertEqual(self.client.get(f"/api/v1/approvals/{approval_id}").status_code, 200)
        self.assertEqual(self.client.post(f"/api/v1/approvals/{approval_id}/approve").status_code, 200)
        second = self.client.post("/api/v1/tools/core.echo/invoke", json={
            "arguments": {"text": "hello"},
            "approval_id": approval_id,
        })
        self.assertTrue(second.json()["ok"])
        reapproved: Response = self.client.post(
            f"/api/v1/approvals/{approval_id}/approve"
        )
        self.assertEqual(reapproved.status_code, 200)
        self.assertFalse(reapproved.json()["approved"])
        replayed: Response = self.client.post("/api/v1/tools/core.echo/invoke", json={
            "arguments": {"text": "hello"},
            "approval_id": approval_id,
        })
        self.assertEqual(replayed.json()["error"]["code"], "tool.approval_invalid")
        grant = self.client.post("/api/v1/grants", json={
            "capability": "tool.execute",
            "resource_pattern": "core.echo",
            "ttl_seconds": 60,
        })
        self.assertEqual(grant.status_code, 200)
        self.assertTrue(self.client.get("/api/v1/grants").json())
        self.assertTrue(self.client.delete(f"/api/v1/grants/{grant.json()['grant_id']}").json()["revoked"])

    def test_non_admin_cannot_create_approval_bypass_grant(self):
        rule = self.client.post("/api/v1/policy/rules", json={
            "rule_id": "ask-echo-grant",
            "effect": "ask",
            "capability": "tool.execute",
            "resource_pattern": "core.echo",
        })
        self.assertEqual(rule.status_code, 200)
        created = self.client.post("/api/v1/admin/users", json={
            "username": "member",
            "password": "password123",
            "role": "user",
        })
        self.assertEqual(created.status_code, 200)
        self.client.post("/api/v1/auth/logout")
        self.client.post("/api/v1/auth/login", json={
            "username": "member",
            "password": "password123",
        })
        grant = self.client.post("/api/v1/grants", json={
            "capability": "tool.execute",
            "resource_pattern": "core.echo",
            "ttl_seconds": 3600,
        })
        self.assertEqual(grant.status_code, 403)
        self.assertEqual(grant.json()["error"]["code"], "forbidden.action")
        invoked = self.client.post("/api/v1/tools/core.echo/invoke", json={
            "arguments": {"text": "still gated"},
        })
        self.assertEqual(
            invoked.json()["error"]["code"],
            "tool.approval_required",
        )

    def test_secure_cookie_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = ServerSettings(data_dir=Path(tmp), auth_cookie_secure=True)
            with TestClient(create_app(settings)) as client:
                client.post("/api/v1/auth/setup", json={
                    "username": "admin", "password": "password123",
                })
                response = client.post("/api/v1/auth/login", json={
                    "username": "admin", "password": "password123",
                })
            self.assertIn("secure", response.headers["set-cookie"].lower())

    def test_deny_approval_and_headers(self):
        approval = self.client.post("/api/v1/approvals", json={
            "action": "write",
            "capability": "filesystem.write",
            "resource": "workspace:/tmp/file",
        })
        approval_id = approval.json()["approval_id"]
        denied = self.client.post(f"/api/v1/approvals/{approval_id}/deny")
        self.assertEqual(denied.status_code, 200)
        self.assertTrue(denied.json()["denied"])
        livez = self.client.get("/livez")
        self.assertEqual(livez.headers["x-frame-options"], "DENY")
        blocked = self.client.post(
            "/api/v1/auth/login",
            headers={"origin": "http://evil.example"},
            json={"username": "admin", "password": "password123"},
        )
        self.assertEqual(blocked.status_code, 403)
        self.assertEqual(blocked.json()["error"]["code"], "forbidden.origin")
        self.assertEqual(
            blocked.json()["error"]["correlation_id"],
            blocked.headers["x-correlation-id"],
        )
        self.assertEqual(blocked.headers["x-frame-options"], "DENY")


if __name__ == "__main__":
    unittest.main()
