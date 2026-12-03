"""Phase 3 security tests: approvals, redaction and cross-user isolation."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from vira.core import errors
from vira.identity.auth import auth, database
from vira.identity.ports import UserPrincipal
from vira.agent.orchestration import workflow_store
from vira.agent.orchestration.workflow import Workflow, WorkflowStep
from vira.devices.core import DeviceService
from vira.knowledge.rag import service as rag_service
from vira.security import approvals
from vira.security.redaction import REDACTED, redact
from vira.tools import BaseTool, StrictModel, ToolContext, ToolError
from vira.tools.packs.database import backend as database_query
from vira.tools.packs.workspace.tools import WriteFileTool, ReadFileTool
from vira.tools.core.executor import ToolExecutor
from vira.tools.core.registry import ToolRegistry


class _AuditInput(StrictModel):
    text: str = ""
    token: str = ""
    api_key: str = ""


class _AuditOutput(StrictModel):
    text: str


class _AuditTool(BaseTool):
    namespace = "audit"
    name = "record"
    title = "Audit record"
    description = "Return a value for audit tests."
    when_to_use = "Tests."
    category = "test"
    tags = ("audit",)
    input_model = _AuditInput
    output_model = _AuditOutput

    async def run(self, params: _AuditInput, context: ToolContext) -> _AuditOutput:
        return _AuditOutput(text=f"processed {params.text} {params.token} {params.api_key}".strip())


class _SlowAuditTool(_AuditTool):
    name = "slow"
    timeout_seconds = 1

    async def run(self, params: _AuditInput, context: ToolContext) -> _AuditOutput:
        await asyncio.sleep(2)
        return _AuditOutput(text="late")


class _ErrorAuditTool(_AuditTool):
    name = "error"

    async def run(self, params: _AuditInput, context: ToolContext) -> _AuditOutput:
        raise ToolError("audit_failure", "expected failure")


def principal_for(user_id: int) -> UserPrincipal:
    user = database.get_user_by_id(user_id)
    return UserPrincipal(
        user_id=user_id, username=user["username"],
        roles=(user["role"],), session_id="test", public_id=user["public_id"],
    )


class _AllowAll:
    def authorize(self, permission: str) -> bool:
        return True


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "approvals.sqlite3"
        database.init_db()
        auth.create_admin("approver", "approvepass1")
        self.user_id = 1
        self.workspace = Path(self.tmp.name) / "workspace"
        self.workspace.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_approve_consume_and_deny(self):
        request = approvals.request_approval(
            "filesystem", "execute", {"operation": "write", "path": "a.txt"},
            user_id=self.user_id, reason="test", ttl_minutes=5,
        )
        self.assertEqual(request["status"], "pending")
        args = {"operation": "write", "path": "a.txt"}
        self.assertIsNone(approvals.find_approved(self.user_id, "filesystem", "execute", args))

        approved = approvals.decide(request["id"], True, self.user_id, "ok")
        self.assertEqual(approved["status"], "approved")
        consumed = approvals.find_approved(self.user_id, "filesystem", "execute", args)
        self.assertEqual(consumed["id"], request["id"])
        # Single use: a second identical call has no approval left.
        self.assertIsNone(approvals.find_approved(self.user_id, "filesystem", "execute", args))

        denied_request = approvals.request_approval(
            "shell", "execute", {"command": "ls"}, user_id=self.user_id,
        )
        denied = approvals.decide(denied_request["id"], False, self.user_id, "no")
        self.assertEqual(denied["status"], "denied")
        self.assertIsNone(approvals.find_approved(
            self.user_id, "shell", "execute", {"command": "ls"}))

    def test_same_run_reuses_an_approved_exact_call(self):
        args = {"path": "a.txt", "content": "hello"}
        request = approvals.request_approval(
            "workspace.write_file", "write", args,
            user_id=self.user_id, run_id="run-a")
        approvals.decide(request["id"], True, self.user_id)

        first = approvals.consume(
            request["id"], self.user_id, "workspace.write_file", "write",
            args, run_id="run-a")
        self.assertIsNotNone(first)
        # The same exact call is reusable for the rest of the run.
        again = approvals.consume(
            request["id"], self.user_id, "workspace.write_file", "write",
            args, run_id="run-a")
        self.assertIsNotNone(again)
        self.assertIsNotNone(approvals.find_run_approved(
            self.user_id, "run-a", "workspace.write_file", "write", args))

        # It never crosses runs or authorizes a different call.
        self.assertIsNone(approvals.find_run_approved(
            self.user_id, "run-b", "workspace.write_file", "write", args))
        self.assertIsNone(approvals.find_run_approved(
            self.user_id, "run-a", "workspace.write_file", "write",
            {"path": "b.txt", "content": "hello"}))
        self.assertIsNone(approvals.consume(
            request["id"], self.user_id, "workspace.write_file", "write",
            args, run_id="run-b"))

    def test_identical_calls_in_different_runs_get_separate_approvals(self):
        args = {"command": "date"}
        first = approvals.request_approval(
            "shell.run", "read", args, user_id=self.user_id, run_id="run-a")
        second = approvals.request_approval(
            "shell.run", "read", args, user_id=self.user_id, run_id="run-b")
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["run_id"], "run-a")
        self.assertEqual(second["run_id"], "run-b")
        # Repeating within the same run still reuses the pending request.
        again = approvals.request_approval(
            "shell.run", "read", args, user_id=self.user_id, run_id="run-a")
        self.assertEqual(again["id"], first["id"])

    def test_arguments_are_redacted_before_storage(self):
        request = approvals.request_approval(
            "shell", "execute",
            {"command": "env", "api_key": "sk-abcdefghijklmnop", "token": "top-secret"},
            user_id=self.user_id,
        )
        self.assertNotIn("sk-abcdefghijklmnop", str(request["arguments"]))
        self.assertEqual(request["arguments"].get("token"), REDACTED)

    def test_executor_blocks_then_runs_after_approval(self):
        registry = ToolRegistry()
        registry.register(WriteFileTool())
        executor = ToolExecutor(registry, approval_config={"enabled": True})
        kwargs = {"agent_id": "agent", "caller_user_id": self.user_id,
                  "path": "note.txt", "content": "hello"}
        import vira.tools.core.context as tool_context
        token = tool_context.workspace.set(str(self.workspace))
        self.addCleanup(tool_context.workspace.reset, token)
        blocked = asyncio.run(executor.execute("workspace.write_file", **kwargs))
        self.assertTrue(blocked.is_error)
        self.assertIn("APPROVAL_REQUIRED", blocked.content[0].text)

        pending = approvals.list_requests(self.user_id, "pending")
        self.assertEqual(len(pending), 1)
        approvals.decide(pending[0]["id"], True, self.user_id)

        allowed = asyncio.run(executor.execute("workspace.write_file", **kwargs))
        self.assertFalse(allowed.is_error, allowed.content[0].text)
        self.assertEqual((self.workspace / "note.txt").read_text(), "hello")

        # The approval was consumed; the next write asks again.
        again = asyncio.run(executor.execute("workspace.write_file", **kwargs))
        self.assertIn("APPROVAL_REQUIRED", again.content[0].text)

    def test_reads_do_not_need_approval(self):
        (self.workspace / "note.txt").write_text("hello")
        registry = ToolRegistry()
        registry.register(ReadFileTool())
        executor = ToolExecutor(registry, approval_config={"enabled": True})
        import vira.tools.core.context as tool_context
        token = tool_context.workspace.set(str(self.workspace))
        self.addCleanup(tool_context.workspace.reset, token)
        result = asyncio.run(executor.execute(
            "workspace.read_file", agent_id="agent", caller_user_id=self.user_id,
            path="note.txt"))
        self.assertFalse(result.is_error, result.content[0].text)
        self.assertIn("hello", result.content[0].text)


class ToolCallAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "audit.sqlite3"
        database.init_db()
        auth.create_admin("auditor", "auditpass1")
        self.user_id = 1
        self.workspace = Path(self.tmp.name) / "workspace"
        self.workspace.mkdir()
        self.registry = ToolRegistry([
            _AuditTool(), _SlowAuditTool(), _ErrorAuditTool(), WriteFileTool(),
        ])
        self.executor = ToolExecutor(
            self.registry, approval_config={"enabled": True})
        import vira.tools.core.context as tool_context
        self.run_token = tool_context.run_id.set("run-audit")
        self.workspace_token = tool_context.workspace.set(str(self.workspace))
        self.addCleanup(tool_context.workspace.reset, self.workspace_token)
        self.addCleanup(tool_context.run_id.reset, self.run_token)

    def tearDown(self):
        self.tmp.cleanup()

    def _row(self, correlation_id: str):
        return next(
            row for row in database.list_tool_calls(50)
            if row["correlation_id"] == correlation_id
        )

    def _assert_common(self, row, expected_name, expected_status):
        self.assertEqual(row["tool_name"], expected_name)
        self.assertEqual(row["status"], expected_status)
        self.assertEqual(row["agent_id"], "agent-a")
        self.assertEqual(row["user_id"], self.user_id)
        self.assertEqual(row["run_id"], "run-audit")
        self.assertGreaterEqual(row["duration_seconds"], 0)

    def test_executor_audit_matrix_uses_qualified_names_and_redaction(self):
        results = {}
        cases = [
            ("success", "record", {"text": "hello", "token": "top-secret",
                                   "api_key": "sk-abcdefghijklmnop"},
             "audit.record", "succeeded"),
            ("timeout", "audit.slow", {}, "audit.slow", "failed"),
            ("tool_error", "audit.error", {}, "audit.error", "failed"),
        ]
        for name, tool_name, arguments, expected_name, expected_status in cases:
            with self.subTest(case=name):
                correlation = f"corr-{name}"
                results[name] = asyncio.run(self.executor.execute(
                    tool_name, agent_id="agent-a", caller_user_id=self.user_id,
                    correlation_id=correlation, **arguments))
                row = self._row(correlation)
                self._assert_common(row, expected_name, expected_status)
                self.assertEqual(json.loads(row["request"]).get("token", None) in (None, REDACTED), True)
                self.assertNotIn("top-secret", row["request"])
                self.assertNotIn("sk-abcdefghijklmnop", row["request"])
                self.assertNotIn("sk-abcdefghijklmnop", row["result"] or "")

        timeout = json.loads(results["timeout"].content[0].text)
        self.assertEqual(timeout["error"]["code"], "timeout")
        failure = json.loads(results["tool_error"].content[0].text)
        self.assertEqual(failure["error"]["code"], "audit_failure")

    def test_approval_denial_is_audited_with_qualified_name_and_redaction(self):
        correlation = "corr-approval"
        result = asyncio.run(self.executor.execute(
            "write_file", agent_id="agent-a", caller_user_id=self.user_id,
            correlation_id=correlation, path="note.txt",
            content="sk-abcdefghijklmnop"))
        self.assertTrue(result.is_error)
        self.assertIn("APPROVAL_REQUIRED", result.content[0].text)

        row = self._row(correlation)
        self._assert_common(row, "workspace.write_file", "approval_required")
        self.assertNotIn("sk-abcdefghijklmnop", row["request"])
        self.assertEqual(json.loads(row["request"])["content"], REDACTED)

    def test_run_timeline_uses_qualified_tool_names(self):
        from vira.agent.runtime import run_store
        conversation = database.create_conversation(self.user_id, "Audit")
        message = database.append_message(conversation, self.user_id, "user", "run")
        run_id = database.create_run(conversation, self.user_id, message["id"], None, "c")
        run_store.append(run_id, "tool_end", {
            "tool": "workspace.write_file",
            "params": {"token": "top-secret"},
            "preview": "Bearer abcdefghijklmnop",
        })
        timeline = run_store.timeline(run_id)
        self.assertEqual(timeline[0]["data"]["tool"], "workspace.write_file")
        self.assertNotIn("top-secret", str(timeline))
        self.assertNotIn("abcdefghijklmnop", str(timeline))


class RedactionTests(unittest.TestCase):
    def test_nested_keys_and_token_shapes(self):
        payload = {
            "username": "alice",
            "password": "hunter2",
            "nested": {"api_key": "abc", "note": "Bearer supersecrettoken12345"},
            "list": [{"authorization": "Bearer abcdefghijklmnop"}, "sk-abcdefghijklmnop"],
        }
        clean = redact(payload)
        self.assertEqual(clean["username"], "alice")
        self.assertEqual(clean["password"], REDACTED)
        self.assertEqual(clean["nested"]["api_key"], REDACTED)
        self.assertNotIn("supersecrettoken", clean["nested"]["note"])
        self.assertEqual(clean["list"][0]["authorization"], REDACTED)
        self.assertNotIn("sk-abcdefghijklmnop", str(clean))


class IsolationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        database.DB_PATH = Path(self.tmp.name) / "isolation.sqlite3"
        database.init_db()
        auth.create_admin("alice", "alicepass1")
        self.alice = 1
        self.bob = database.create_user("bob", "hash", "recovery", role="user")
        self.alice_principal = principal_for(self.alice)
        self.bob_principal = principal_for(self.bob)

    def tearDown(self):
        self.tmp.cleanup()

    def test_chat_isolation(self):
        conversation = database.create_conversation(self.alice, "Alice private")
        database.append_message(conversation, self.alice, "user", "alice secret")
        other = database.create_conversation(self.bob, "Bob private")
        database.append_message(other, self.bob, "user", "bob secret")
        self.assertIsNone(database.get_conversation(conversation, self.bob))
        self.assertEqual(database.list_messages(conversation, self.bob), [])
        self.assertFalse(database.delete_conversation(conversation, self.bob))
        self.assertTrue(database.get_conversation(conversation, self.alice))
        self.assertEqual(database.delete_all_conversations(self.alice), 1)
        self.assertIsNone(database.get_conversation(conversation, self.alice))
        self.assertIsNotNone(database.get_conversation(other, self.bob))

    def test_memory_isolation(self):
        database.store_memory(self.alice, "alice private memory", memory_type="long_term")
        self.assertEqual(database.search_memories(self.bob, "alice private"), [])
        self.assertTrue(database.search_memories(self.alice, "alice private"))

    def test_rag_isolation(self):
        asyncio.run(rag_service.ingest(
            self.alice, "Alice notes", "The secret launch date is Thursday."))
        self.assertEqual(rag_service.list_documents(self.bob), [])
        self.assertEqual(asyncio.run(rag_service.search(self.bob, "launch date")), [])
        self.assertTrue(asyncio.run(rag_service.search(self.alice, "launch date")))

    def test_device_and_insight_isolation(self):
        service = DeviceService()
        device = service.register_device(
            self.alice_principal, "Alice phone", "android", "phone")
        device_id = device["device_id"]
        self.assertEqual(service.authorize(self.alice_principal, device_id)[0]["id"], device_id)
        with self.assertRaises(errors.NotFound):
            service.authorize(self.bob_principal, device_id)
        # Insight routes call the same authorize() and never return aggregates
        # without a grant.
        with self.assertRaises(errors.NotFound):
            service.authorize(self.bob_principal, device_id, allow_admin=True)

    def test_workflow_isolation(self):
        workflow = Workflow(
            id="wf-alice", name="Alice workflow",
            steps=[WorkflowStep(id="s1", name="step", agent_id="agent")],
            created_by_user_id=self.alice,
        )
        workflow_store.create(workflow, self.alice)
        self.assertEqual(workflow_store.list_workflows(self.bob), [])
        self.assertEqual(len(workflow_store.list_workflows(self.alice)), 1)

    def test_database_tool_isolation(self):
        conversation = database.create_conversation(self.alice, "Alice chat")
        database.append_message(conversation, self.alice, "user", "hello")
        database.store_memory(self.bob, "bob memory")

        assert database_query.validate_sql("SELECT password_hash FROM users")[0] is False
        denied = database_query.run_query("SELECT 1", caller_user_id=self.bob)
        self.assertFalse(denied["ok"])
        self.assertIn("administrator", denied["error"])

        alice_summary = database_query.account_summary(self.alice)
        bob_summary = database_query.account_summary(self.bob)
        self.assertEqual(alice_summary["chat"]["conversations"], 1)
        self.assertEqual(alice_summary["chat"]["memories"], 0)
        self.assertEqual(bob_summary["chat"]["conversations"], 0)
        self.assertEqual(bob_summary["chat"]["memories"], 1)


try:
    from fastapi.testclient import TestClient

    from vira.api.app import create_app

    class _Config:
        def get(self, key, default=None):
            if key == "auth.https_only":
                return False
            if key == "auth.session_max_age":
                return 86400
            return default

        def get_all(self):
            return {}

        def set(self, key, value):
            pass

        def save(self, value):
            pass

    class _Bus:
        def subscribe_all(self, callback):
            return "sub"

        def unsubscribe_all(self, callback):
            return True

    class _Metrics:
        def record_error(self, *args, **kwargs):
            pass

        def increment_counter(self, *args, **kwargs):
            pass

        def observe_histogram(self, *args, **kwargs):
            pass

    class _Kernel:
        config_manager = _Config()
        event_bus = _Bus()
        metrics_manager = _Metrics()
        local_device = None
        device_service = None
        ingestion_service = None

    class AuditExportApiTests(unittest.TestCase):
        def setUp(self):
            self.tmp = tempfile.TemporaryDirectory()
            database.DB_PATH = Path(self.tmp.name) / "audit.sqlite3"
            database.init_db()
            auth.create_admin("auditor", "auditorpass1")
            self.client = TestClient(create_app(_Kernel()))
            response = self.client.post(
                "/api/v1/auth/login",
                json={"username": "auditor", "password": "auditorpass1"},
            )
            self.assertEqual(response.status_code, 200, response.text)

        def tearDown(self):
            self.tmp.cleanup()

        def test_redacted_json_export(self):
            database.record_auth_audit(
                "test", "secret.action", True, user_id=1,
                details="password=hunter2 api_key=sk-abcdefghijklmnop",
            )
            database.record_tool_call(
                "filesystem", {"operation": "write", "token": "top-secret"},
                {"ok": True}, "succeeded", True, "execute", 0.01,
            )
            response = self.client.get("/api/v1/admin/audit/export?kind=all&format=json")
            self.assertEqual(response.status_code, 200, response.text)
            payload = response.json()
            self.assertGreaterEqual(payload["count"], 2)
            body = str(payload)
            self.assertNotIn("hunter2", body)
            self.assertNotIn("top-secret", body)
            self.assertNotIn("sk-abcdefghijklmnop", body)

        def test_csv_export(self):
            database.record_auth_audit("test", "csv.action", True, user_id=1,
                                       details="token=supersecret")
            response = self.client.get("/api/v1/admin/audit/export?format=csv")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIn("text/csv", response.headers["content-type"])
            self.assertNotIn("supersecret", response.text)

        def test_client_diagnostics_are_redacted_and_listed(self):
            response = self.client.post(
                "/api/v1/diagnostics",
                json={
                    "app": "VIRA Link",
                    "app_version": "1.0.0",
                    "platform": "android",
                    "sync_state": "error",
                    "last_sync_error": "Bearer supersecrettoken12345",
                    "events": [{"message": "password=hunter2"}],
                },
            )
            self.assertEqual(response.status_code, 200, response.text)
            listing = self.client.get("/api/v1/admin/diagnostics")
            self.assertEqual(listing.status_code, 200, listing.text)
            body = listing.text
            self.assertIn("client_diagnostic", body)
            self.assertNotIn("supersecrettoken", body)
            self.assertNotIn("hunter2", body)

    tests_available = True
except ImportError:  # pragma: no cover - minimal installs without FastAPI
    tests_available = False


if __name__ == "__main__":
    unittest.main()
