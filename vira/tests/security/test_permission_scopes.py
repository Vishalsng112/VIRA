"""Phase 1 scoped-permission context, grant storage and audit."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vira.agent.native_loop import NativeLoop, NativeLoopConfig
from vira.api.routes.approvals import build_approval_router
from vira.api.routes.permissions import build_permission_router
from vira.identity.auth import auth, database
from vira.identity.ports import UserPrincipal
from vira.integrations.llm.contracts import ChatResponse, ToolCall
from vira.security import approvals, grants
from vira.security.context import PermissionContext
from vira.tools.core import context as tool_context
from vira.tools.core.executor import ToolExecutor
from vira.tools.core.registry import ToolRegistry
from vira.tools.packs.workspace.tools import WriteFileTool


class _Runtime:
    def __init__(self, turns=None, executor=None):
        self.turns = list(turns or [])
        self.executor = executor
        self.tool_calls = []

    async def chat_llm(self, **kwargs):
        return self.turns.pop(0)

    async def use_tool(self, agent_id, name, **kwargs):
        self.tool_calls.append((name, kwargs))
        return await self.executor.execute(
            name, agent_id=agent_id, caller_user_id=kwargs.get("user_id"),
            approval_id=kwargs.get("approval_id"),
            required_action=kwargs.get("required_action"),
            **{key: value for key, value in kwargs.items()
               if key not in {"user_id", "approval_id", "required_action"}},
        )


def _loop(runtime, extra_tools=None, extra_specs=None):
    return NativeLoop(
        runtime, "agent-1", "Test.", [], NativeLoopConfig(
            streaming=False, max_steps=2),
        extra_tools=extra_tools, extra_specs=extra_specs,
    )


class PermissionContextTests(unittest.TestCase):
    def test_context_round_trips(self):
        context = PermissionContext(
            principal_id=7, organization_id="org-1", device_id="dev-1",
            agent_id="agent-1", agent_role="researcher",
            conversation_id="conv-1", run_id="run-1",
            parent_run_id="run-0", project_id="proj-1",
            workspace_id="ws-1", sandbox_id="box-1",
            delegation_chain=("chatbot", "coder"), trace_id="trace-1",
        )
        restored = PermissionContext.from_dict(context.to_dict())
        self.assertEqual(restored, context)
        self.assertEqual(restored.to_dict()["delegation_chain"],
                         ["chatbot", "coder"])

    def test_context_propagates_to_tool_execution(self):
        captured = []

        async def capture(params):
            captured.append(tool_context.permission_context.get())
            return "ok"

        spec = {
            "name": "capture",
            "description": "capture context",
            "parameters": {"type": "object", "properties": {}},
        }
        runtime = _Runtime([
            ChatResponse(tool_calls=[ToolCall(name="capture", arguments={})]),
            ChatResponse(text="done"),
        ])
        loop = _loop(runtime, extra_tools={"capture": capture},
                     extra_specs=[spec])
        result = asyncio.run(loop.run(
            "capture", user_id=7, device_id="dev-1",
            organization_id="org-1", run_id="run-1",
            conversation_id="conv-1", agent_role="researcher",
            parent_run_id="run-0", delegation_chain=("chatbot",),
            project_id="proj-1", workspace_id="ws-1", sandbox_id="box-1",
        ))
        self.assertEqual(result.text, "done")
        self.assertEqual(len(captured), 1)
        context = captured[0]
        self.assertIsInstance(context, PermissionContext)
        self.assertEqual(context.principal_id, 7)
        self.assertEqual(context.organization_id, "org-1")
        self.assertEqual(context.device_id, "dev-1")
        self.assertEqual(context.agent_id, "agent-1")
        self.assertEqual(context.agent_role, "researcher")
        self.assertEqual(context.conversation_id, "conv-1")
        self.assertEqual(context.run_id, "run-1")
        self.assertEqual(context.parent_run_id, "run-0")
        self.assertEqual(context.project_id, "proj-1")
        self.assertEqual(context.workspace_id, "ws-1")
        self.assertEqual(context.sandbox_id, "box-1")
        self.assertEqual(context.delegation_chain, ("chatbot",))


class GrantStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old_path = database.DB_PATH
        old_url = database.DATABASE_URL
        database.DB_PATH = Path(self.tmp.name) / "grants.sqlite3"
        database.DATABASE_URL = ""
        self.addCleanup(setattr, database, "DB_PATH", old_path)
        self.addCleanup(setattr, database, "DATABASE_URL", old_url)
        database.init_db()
        auth.create_admin("grantuser", "grantpass1")
        self.user_id = 1

    def test_resource_matching(self):
        self.assertTrue(grants.resource_matches(
            "workspace:/repo/flutter_gym_app/**",
            "workspace:/repo/flutter_gym_app/lib/main.dart"))
        self.assertFalse(grants.resource_matches(
            "workspace:/repo/flutter_gym_app/**",
            "workspace:/repo/client/pubspec.yaml"))
        self.assertTrue(grants.resource_matches(
            "url:https://example.com/*", "url:https://example.com/a"))
        self.assertTrue(grants.resource_matches("*", "workspace:/anything"))

    def test_create_find_revoke_and_expire(self):
        created = grants.create_grant(
            principal_id=self.user_id,
            capability="filesystem.write",
            action="write",
            resource_kind="path",
            resource_pattern="workspace:/repo/flutter_gym_app/**",
            environment="host_workspace",
            temporal_scope="run",
            scope_id="run-1",
            agent_scope="chatbot",
            constraints={"no_symlink": True},
        )
        self.assertEqual(created["principal_id"], self.user_id)
        self.assertEqual(created["constraints"], {"no_symlink": True})
        matches = grants.matching_grants(
            principal_id=self.user_id,
            capability="filesystem.write",
            action="write",
            resource="workspace:/repo/flutter_gym_app/lib/main.dart",
            environment="host_workspace",
            agent_scope="chatbot",
            temporal_scope="run",
            scope_id="run-1",
        )
        self.assertEqual([item["id"] for item in matches], [created["id"]])
        self.assertEqual(grants.matching_grants(
            principal_id=self.user_id,
            capability="filesystem.write",
            action="write",
            resource="workspace:/repo/other/file.py",
            environment="host_workspace",
            agent_scope="chatbot",
            temporal_scope="run",
            scope_id="run-1",
        ), [])
        self.assertTrue(grants.revoke_grant(created["id"]))
        self.assertEqual(grants.matching_grants(
            principal_id=self.user_id,
            capability="filesystem.write",
            action="write",
            resource="workspace:/repo/flutter_gym_app/lib/main.dart",
            environment="host_workspace",
            agent_scope="chatbot",
            temporal_scope="run",
            scope_id="run-1",
        ), [])

        expired = grants.create_grant(
            principal_id=self.user_id,
            capability="filesystem.read",
            action="read",
            resource_pattern="workspace:/repo/**",
            expires_at="2000-01-01T00:00:00+00:00",
        )
        self.assertEqual(grants.expire_grants(), 1)
        self.assertIsNotNone(grants.get_grant(expired["id"])["revoked_at"])

    def test_organization_scope_does_not_leak(self):
        grant = grants.create_grant(
            principal_id=self.user_id, organization_id="org-1",
            capability="filesystem.write", action="write",
            resource_pattern="workspace:/repo/**",
        )
        self.assertEqual(grants.matching_grants(
            principal_id=self.user_id, capability="filesystem.write",
            action="write", resource="workspace:/repo/a",
            environment="host_workspace",
        ), [])
        self.assertEqual(len(grants.matching_grants(
            principal_id=self.user_id, organization_id="org-1",
            capability="filesystem.write", action="write",
            resource="workspace:/repo/a", environment="host_workspace",
        )), 1)
        self.assertEqual(grants.matching_grants(
            principal_id=self.user_id, organization_id="org-2",
            capability="filesystem.write", action="write",
            resource="workspace:/repo/a", environment="host_workspace",
        ), [])

    def test_applicable_grants_cover_broader_scopes_in_order(self):
        common = dict(
            principal_id=self.user_id, agent_scope="agent-1",
            capability="filesystem.write", action="write",
            resource_pattern="workspace:/repo/**", environment="host_workspace",
        )
        run_grant = grants.create_grant(
            **common, temporal_scope="run", scope_id="run-1")
        conversation = grants.create_grant(
            **common, temporal_scope="conversation", scope_id="conv-1")
        persistent = grants.create_grant(
            **common, temporal_scope="persistent")
        matches = grants.applicable_grants(
            principal_id=self.user_id, agent_scope="agent-1",
            capability="filesystem.write", action="write",
            resource="workspace:/repo/a", environment="host_workspace",
            run_id="run-1", conversation_id="conv-1",
        )
        self.assertEqual([item["id"] for item in matches], [
            run_grant["id"], conversation["id"], persistent["id"],
        ])
        matches = grants.applicable_grants(
            principal_id=self.user_id, agent_scope="agent-1",
            capability="filesystem.write", action="write",
            resource="workspace:/repo/a", environment="host_workspace",
            run_id="run-2", conversation_id="conv-2",
        )
        self.assertEqual([item["id"] for item in matches], [persistent["id"]])

    def test_delegate_grants_are_required_for_delegated_calls(self):
        plain = grants.create_grant(
            principal_id=self.user_id, agent_scope="agent-1",
            capability="filesystem.write", action="write",
            resource_pattern="workspace:/repo/**", environment="host_workspace",
            temporal_scope="run", scope_id="run-1",
        )
        self.assertEqual(grants.applicable_grants(
            principal_id=self.user_id, agent_scope="agent-1",
            capability="filesystem.write", action="write",
            resource="workspace:/repo/a", environment="host_workspace",
            run_id="run-1", delegated=True,
        ), [])
        delegated = grants.create_grant(
            principal_id=self.user_id, agent_scope="agent-1",
            capability="filesystem.write", action="write",
            resource_pattern="workspace:/repo/**", environment="host_workspace",
            temporal_scope="run", scope_id="run-1", delegate=True,
        )
        matches = grants.applicable_grants(
            principal_id=self.user_id, agent_scope="agent-1",
            capability="filesystem.write", action="write",
            resource="workspace:/repo/a", environment="host_workspace",
            run_id="run-1", delegated=True,
        )
        self.assertEqual([item["id"] for item in matches], [delegated["id"]])
        self.assertNotIn(plain["id"], [item["id"] for item in matches])

    def test_max_uses_is_enforced_by_matcher(self):
        created = grants.create_grant(
            principal_id=self.user_id,
            capability="filesystem.write", action="write",
            resource_pattern="workspace:/repo/**", max_uses=1,
        )
        self.assertTrue(grants.mark_used(created["id"]))
        self.assertEqual(grants.matching_grants(
            principal_id=self.user_id, capability="filesystem.write",
            action="write", resource="workspace:/repo/a",
            environment="host_workspace",
        ), [])


class MigrationAndAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old_path = database.DB_PATH
        old_url = database.DATABASE_URL
        database.DB_PATH = Path(self.tmp.name) / "audit.sqlite3"
        database.DATABASE_URL = ""
        self.addCleanup(setattr, database, "DB_PATH", old_path)
        self.addCleanup(setattr, database, "DATABASE_URL", old_url)
        database.init_db()
        auth.create_admin("audituser", "auditpass1")
        self.user_id = 1
        self.workspace = Path(self.tmp.name) / "workspace"
        self.workspace.mkdir()

    def test_schema_contains_grants_and_audit_columns(self):
        with database.get_connection() as conn:
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
            self.assertIn("permission_grants", tables)
            columns = {row[1] for row in conn.execute(
                "PRAGMA table_info(tool_calls)")}
            self.assertTrue({"approval_id", "grant_id",
                             "permission_scope"}.issubset(columns))

    def test_tool_call_records_permission_scope_and_approval(self):
        registry = ToolRegistry([WriteFileTool()])
        executor = ToolExecutor(
            registry, approval_config={"enabled": True})
        arguments = {"path": "note.txt", "content": "hello"}
        request = approvals.request_approval(
            "workspace.write_file", "write", arguments,
            user_id=self.user_id, run_id="run-1", ttl_minutes=5)
        approvals.decide(request["id"], True, self.user_id)
        context = PermissionContext(
            principal_id=self.user_id, agent_id="agent-1",
            agent_role="coder", run_id="run-1", conversation_id="conv-1",
            project_id="proj-1",
        )
        workspace = tool_context.workspace.set(str(self.workspace))
        run = tool_context.run_id.set("run-1")
        permission = tool_context.permission_context.set(context)
        self.addCleanup(tool_context.workspace.reset, workspace)
        self.addCleanup(tool_context.run_id.reset, run)
        self.addCleanup(tool_context.permission_context.reset, permission)
        result = asyncio.run(executor.execute(
            "workspace.write_file", agent_id="agent-1",
            caller_user_id=self.user_id, approval_id=request["id"],
            **arguments))
        self.assertFalse(result.is_error, result.content[0].text)
        row = database.list_tool_calls(1)[0]
        self.assertEqual(row["approval_id"], request["id"])
        scope = json.loads(row["permission_scope"])
        self.assertEqual(scope["run_id"], "run-1")
        self.assertEqual(scope["agent_role"], "coder")
        self.assertEqual(scope["project_id"], "proj-1")


    def test_approval_proposal_derives_folder(self):
        registry = ToolRegistry([WriteFileTool()])
        executor = ToolExecutor(
            registry, approval_config={"enabled": True})
        proposal, _request = executor.approval_proposal(
            "workspace.write_file", "write",
            {"path": "flutter_gym_app/pubspec.yaml"},
            caller_user_id=self.user_id, agent_id="agent-1",
            workspace_root=str(self.workspace),
        )
        self.assertEqual(proposal["exact"],
                         "workspace:/flutter_gym_app/pubspec.yaml")
        self.assertEqual(proposal["folder"],
                         "workspace:/flutter_gym_app/**")
        self.assertEqual(proposal["capability"], "filesystem.write")
        self.assertEqual(proposal["environment"], "host_workspace")

    def test_executor_accepts_folder_grant_for_other_file(self):
        (self.workspace / "flutter_gym_app").mkdir()
        grant = grants.create_grant(
            principal_id=self.user_id, agent_scope="agent-1",
            capability="filesystem.write", action="write",
            resource_pattern="workspace:/flutter_gym_app/**",
            environment="host_workspace", temporal_scope="run",
            scope_id="run-1",
        )
        registry = ToolRegistry([WriteFileTool()])
        executor = ToolExecutor(
            registry, approval_config={"enabled": True})
        context = PermissionContext(
            principal_id=self.user_id, agent_id="agent-1",
            run_id="run-1",
        )
        workspace = tool_context.workspace.set(str(self.workspace))
        run = tool_context.run_id.set("run-1")
        permission = tool_context.permission_context.set(context)
        self.addCleanup(tool_context.workspace.reset, workspace)
        self.addCleanup(tool_context.run_id.reset, run)
        self.addCleanup(tool_context.permission_context.reset, permission)
        result = asyncio.run(executor.execute(
            "workspace.write_file", agent_id="agent-1",
            caller_user_id=self.user_id, grant_id=grant["id"],
            path="flutter_gym_app/lib/main.dart", content="hello"))
        self.assertFalse(result.is_error, result.content[0].text)
        self.assertEqual(
            (self.workspace / "flutter_gym_app/lib/main.dart").read_text(),
            "hello")

        outside = asyncio.run(executor.execute(
            "workspace.write_file", agent_id="agent-1",
            caller_user_id=self.user_id, grant_id=grant["id"],
            path="outside.txt", content="no"))
        self.assertTrue(outside.is_error)
        self.assertIn("GRANT_INVALID", outside.content[0].text)


class ApprovalGrantApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old_path = database.DB_PATH
        old_url = database.DATABASE_URL
        database.DB_PATH = Path(self.tmp.name) / "approval-grants.sqlite3"
        database.DATABASE_URL = ""
        self.addCleanup(setattr, database, "DB_PATH", old_path)
        self.addCleanup(setattr, database, "DATABASE_URL", old_url)
        database.init_db()
        auth.create_admin("grantapi", "grantapi1")
        self.user_id = 1
        self.principal = UserPrincipal(
            user_id=self.user_id, username="grantapi", roles=("admin",),
            session_id="session")
        app = FastAPI()
        app.include_router(build_approval_router(
            lambda: self.principal, lambda: self.principal))
        self.client = TestClient(app)

    def test_approve_run_folder_creates_grant(self):
        proposal = {
            "tool": "workspace.write_file",
            "capability": "filesystem.write",
            "action": "write",
            "resource_kind": "path",
            "environment": "host_workspace",
            "exact": "workspace:/flutter_gym_app/pubspec.yaml",
            "folder": "workspace:/flutter_gym_app/**",
        }
        request = approvals.request_approval(
            "workspace.write_file", "write",
            {"path": "flutter_gym_app/pubspec.yaml"},
            user_id=self.user_id, agent_id="agent-1", run_id="run-1",
            proposal=proposal,
        )
        response = self.client.post(
            f"/api/v1/approvals/{request['id']}",
            json={"approved": True, "scope": "run",
                  "resource_scope": "folder", "delegate": True},
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["approval"]["status"], "approved")
        self.assertEqual(body["approval"]["grant_id"], body["grant"]["id"])
        self.assertEqual(body["grant"]["resource_pattern"],
                         "workspace:/flutter_gym_app/**")
        self.assertEqual(body["grant"]["temporal_scope"], "run")
        self.assertEqual(body["grant"]["scope_id"], "run-1")
        self.assertEqual(body["grant"]["agent_scope"], "agent-1")
        self.assertEqual(body["grant"]["delegate"], 1)

    def test_call_scope_does_not_create_grant(self):
        request = approvals.request_approval(
            "workspace.write_file", "write", {"path": "a.txt"},
            user_id=self.user_id, run_id="run-2", proposal={
                "exact": "workspace:/a.txt",
                "folder": "workspace:/a.txt",
                "capability": "filesystem.write",
            },
        )
        response = self.client.post(
            f"/api/v1/approvals/{request['id']}",
            json={"approved": True, "scope": "call"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertIsNone(body["grant"])
        self.assertIsNone(body["approval"].get("grant_id"))

    def test_approve_conversation_and_project_scopes(self):
        for scope, context, key, value in (
            ("conversation", {"conversation_id": "conv-1"},
             "scope_id", "conv-1"),
            ("project", {"project_id": "proj-1"}, "scope_id", "proj-1"),
            ("project", {"workspace_id": "ws-1"}, "scope_id", "ws-1"),
        ):
            request = approvals.request_approval(
                "workspace.write_file", "write", {"path": "a.txt"},
                user_id=self.user_id, run_id="run-1", context=context,
                proposal={
                    "exact": "workspace:/a.txt",
                    "folder": "workspace:/a.txt",
                    "capability": "filesystem.write",
                    "resource_kind": "path",
                    "environment": "host_workspace",
                },
            )
            response = self.client.post(
                f"/api/v1/approvals/{request['id']}",
                json={"approved": True, "scope": scope,
                      "resource_scope": "exact"},
            )
            self.assertEqual(response.status_code, 200, response.text)
            grant = response.json()["grant"]
            self.assertEqual(grant["temporal_scope"], scope)
            self.assertEqual(grant[key], value)
            self.assertTrue(grant["expires_at"])

    def test_persistent_scope_can_be_disabled(self):
        class Config:
            def get(self, key, default=None):
                return {
                    "security.grants.persistent_enabled": False,
                }.get(key, default)

        class Kernel:
            config_manager = Config()

        app = FastAPI()
        app.include_router(build_approval_router(
            lambda: self.principal, lambda: self.principal, Kernel()))
        client = TestClient(app)
        request = approvals.request_approval(
            "workspace.write_file", "write", {"path": "a.txt"},
            user_id=self.user_id, run_id="run-1", proposal={
                "exact": "workspace:/a.txt",
                "capability": "filesystem.write",
            },
        )
        response = client.post(
            f"/api/v1/approvals/{request['id']}",
            json={"approved": True, "scope": "persistent"},
        )
        self.assertEqual(response.status_code, 403, response.text)


class PermissionApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old_path = database.DB_PATH
        old_url = database.DATABASE_URL
        database.DB_PATH = Path(self.tmp.name) / "permissions.sqlite3"
        database.DATABASE_URL = ""
        self.addCleanup(setattr, database, "DB_PATH", old_path)
        self.addCleanup(setattr, database, "DATABASE_URL", old_url)
        database.init_db()
        auth.create_admin("permissions", "permissions1")
        self.user_id = 1
        self.principal = UserPrincipal(
            user_id=self.user_id, username="permissions", roles=("admin",),
            session_id="session")
        app = FastAPI()
        app.include_router(build_permission_router(lambda: self.principal))
        self.client = TestClient(app)

    def test_list_and_revoke_grants(self):
        grant = grants.create_grant(
            principal_id=self.user_id, agent_scope="agent-1",
            capability="filesystem.write", action="write",
            resource_pattern="workspace:/repo/**", temporal_scope="run",
            scope_id="run-1",
        )
        response = self.client.get("/api/v1/permissions")
        self.assertEqual(response.status_code, 200, response.text)
        rows = response.json()["grants"]
        self.assertEqual([row["id"] for row in rows], [grant["id"]])

        response = self.client.delete(
            f"/api/v1/permissions/{grant['id']}")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["revoked"])
        self.assertIsNotNone(grants.get_grant(grant["id"])["revoked_at"])


if __name__ == "__main__":
    unittest.main()
