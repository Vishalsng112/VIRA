"""Tool schema, batch, timeout, cancellation, usage and provider tests."""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from httpx import Response

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.core.contracts import StrictModel
from vira_server.identity.contracts import UserPrincipal
from vira_server.platform.settings import ServerSettings
from vira_server.security.contracts import PolicyRule
from vira_server.security.policy import PolicyEngine
from vira_server.security.service import SecurityService
from vira_server.security.store import ApprovalStore, GrantStore
from vira_server.tools.contracts import (
    ToolBatchRequest,
    ToolCall,
    ToolContext,
    ToolMetadata,
)
from vira_server.tools.executor import ToolExecutor
from vira_server.tools.packs import build_builtin_registry
from vira_server.tools.registry import ToolRegistryImpl
from vira_server.tools.schemas import describe_tools, provider_schemas
from vira_server.integrations.contracts import LLMMessage, LLMRequest, LLMRole, LLMToolSpec
from vira_server.integrations.providers import OpenAICompatibleProvider
from vira_server.tools.store import ToolCallStore
from vira_server.tools.tool import BaseTool


class SlowInput(StrictModel):
    seconds: float = 0.1


class SlowOutput(StrictModel):
    ok: bool = True


class SlowTool(BaseTool[SlowInput, SlowOutput]):
    metadata = ToolMetadata(
        name="core.slow",
        title="Slow",
        description="Sleep for the requested duration.",
        capabilities=("tool.execute",),
    )
    input_model = SlowInput
    output_model = SlowOutput

    async def execute(self, value: SlowInput, context: ToolContext) -> SlowOutput:
        await asyncio.sleep(value.seconds)
        return SlowOutput()


class SerialTool(SlowTool):
    metadata = SlowTool.metadata.model_copy(update={
        "name": "core.serial",
        "parallel_safe": False,
    })


class FailingInput(StrictModel):
    pass


class FailingOutput(StrictModel):
    pass


class FailingTool(BaseTool[FailingInput, FailingOutput]):
    metadata = ToolMetadata(
        name="core.failing",
        title="Failing",
        description="Always raise an error.",
        capabilities=("tool.execute",),
    )
    input_model = FailingInput
    output_model = FailingOutput

    async def execute(self, value: FailingInput, context: ToolContext) -> FailingOutput:
        raise RuntimeError("tool exploded")


class SecretInput(StrictModel):
    pass


class SecretOutput(StrictModel):
    text: str


class SecretTool(BaseTool[SecretInput, SecretOutput]):
    metadata = ToolMetadata(
        name="core.secret",
        title="Secret",
        description="Return a value containing a secret.",
        capabilities=("tool.execute",),
    )
    input_model = SecretInput
    output_model = SecretOutput

    async def execute(self, value: SecretInput, context: ToolContext) -> SecretOutput:
        return SecretOutput(text="token=super-secret")


class ToolParityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.ownership = build_ownership_registry()
        self.principal = UserPrincipal(
            user_id=1,
            public_id="public",
            username="admin",
            roles=("admin",),
        )
        self.registry = ToolRegistryImpl()
        self.registry.register(SlowTool())
        self.registry.register(SerialTool())
        self.registry.register(FailingTool())
        self.registry.register(SecretTool())
        for tool in build_builtin_registry().list_tools():
            self.registry.register(build_builtin_registry().require(tool.name))

    def tearDown(self):
        self.tmp.cleanup()

    def _executor(self, timeout: float = 1.0):
        security = SecurityService(
            PolicyEngine((
                PolicyRule(
                    rule_id="allow",
                    effect="allow",
                    capability="tool.execute",
                    resource_pattern="core.*",
                ),
            )),
            ApprovalStore(self.database, self.ownership),
            GrantStore(self.database, self.ownership),
        )
        return ToolExecutor(
            self.registry,
            security,
            ToolCallStore(self.database, self.ownership),
            timeout_seconds=timeout,
        )

    def _context(self):
        return ToolContext(principal=self.principal, user_id=1)

    def test_schema_snapshot_and_provider_adapters(self):
        echo = self.registry.require("core.echo")
        descriptor = echo.describe()
        self.assertEqual(
            descriptor.input_schema["properties"]["text"]["type"], "string"
        )
        self.assertFalse(descriptor.input_schema["additionalProperties"])
        snapshot = json.loads(
            (Path(__file__).parent / "contracts" / "tool_schemas.json").read_text()
        )
        self.assertEqual(
            snapshot["core.echo"],
            json.loads(descriptor.model_dump_json()),
        )
        openai = provider_schemas("openai", [descriptor])
        self.assertEqual(openai[0]["type"], "function")
        self.assertEqual(openai[0]["function"]["name"], "core.echo")
        anthropic = provider_schemas("anthropic", [descriptor])
        self.assertIn("input_schema", anthropic[0])
        with self.assertRaises(ValueError):
            provider_schemas("unknown", [descriptor])

    def test_parallel_safe_calls_and_serial_calls(self):
        executor = self._executor()

        async def run(names, prefix):
            started = time.monotonic()
            result = await executor.execute_many([
                ToolCall(call_id=f"{prefix}-{index}", name=name, arguments={"seconds": 0.15})
                for index, name in enumerate(names)
            ], self._context())
            return time.monotonic() - started, result

        parallel_elapsed, parallel = asyncio.run(run(["core.slow", "core.slow"], "parallel"))
        self.assertTrue(all(item.envelope.ok for item in parallel.results))
        self.assertLess(parallel_elapsed, 0.26)
        serial_elapsed, serial = asyncio.run(run(["core.serial", "core.serial"], "serial"))
        self.assertTrue(all(item.envelope.ok for item in serial.results))
        self.assertGreaterEqual(serial_elapsed, 0.28)

    def test_duplicate_unknown_and_malformed_calls(self):
        executor = self._executor()
        result = asyncio.run(executor.execute_many([
            ToolCall(call_id="same", name="core.echo", arguments={"text": "one"}),
            ToolCall(call_id="same", name="core.echo", arguments={"text": "two"}),
            ToolCall(call_id="unknown", name="core.missing", arguments={}),
            ToolCall(call_id="malformed", name="core.echo", arguments={}),
        ], self._context()))
        self.assertEqual(result.results[0].envelope.data["text"], "one")
        self.assertEqual(result.results[1].envelope.error.code, "tool.duplicate_call")
        self.assertEqual(result.results[2].envelope.error.code, "tool.unknown")
        self.assertEqual(result.results[3].envelope.error.code, "tool.invalid_arguments")

    def test_timeout_and_cancellation(self):
        executor = self._executor(timeout=0.05)
        timed_out = asyncio.run(executor.execute(
            ToolCall(call_id="timeout", name="core.slow", arguments={"seconds": 1}),
            self._context(),
        ))
        self.assertEqual(timed_out.envelope.error.code, "tool.timeout")
        self.assertFalse(timed_out.envelope.ok)

        async def cancel_flow():
            task = asyncio.create_task(executor.execute(
                ToolCall(call_id="cancel", name="core.slow", arguments={"seconds": 1}),
                self._context(),
            ))
            await asyncio.sleep(0.02)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        asyncio.run(cancel_flow())
        statuses = {
            call.call_id: call.status
            for call in ToolCallStore(self.database, self.ownership).list_calls(1)
        }
        self.assertEqual(statuses["cancel"], "cancelled")

    def test_provider_request_includes_tool_schemas(self):
        captured = {}

        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "model": "test",
                    "choices": [{"message": {"content": "ok", "tool_calls": []}}],
                    "usage": {},
                }

        class FakeClient:
            def __init__(self, timeout):
                self.timeout = timeout

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def post(self, url, headers=None, json=None):
                captured["url"] = url
                captured["payload"] = json
                return FakeResponse()

        import vira_server.integrations.providers as providers

        original = providers.httpx.AsyncClient
        providers.httpx.AsyncClient = FakeClient
        try:
            descriptor = self.registry.require("core.echo").describe()
            specs = [
                LLMToolSpec(
                    name=item["function"]["name"],
                    description=item["function"]["description"],
                    parameters=item["function"]["parameters"],
                )
                for item in provider_schemas("openai", [descriptor])
            ]
            response = asyncio.run(OpenAICompatibleProvider("http://model.test").chat(
                LLMRequest(
                    model="test",
                    messages=[LLMMessage(role=LLMRole.USER, content="hi")],
                    tools=specs,
                )
            ))
        finally:
            providers.httpx.AsyncClient = original
        self.assertEqual(response.text, "ok")
        tool = captured["payload"]["tools"][0]
        self.assertEqual(tool["function"]["name"], "core.echo")
        self.assertEqual(tool["function"]["parameters"]["properties"]["text"]["type"], "string")

    def test_failure_redaction_and_usage(self):
        executor = self._executor()
        failed = asyncio.run(executor.execute(
            ToolCall(call_id="fail", name="core.failing", arguments={}),
            self._context(),
        ))
        self.assertEqual(failed.envelope.error.code, "tool.failed")
        secret = asyncio.run(executor.execute(
            ToolCall(call_id="secret", name="core.secret", arguments={}),
            self._context(),
        ))
        self.assertIn("[REDACTED]", secret.envelope.data["text"])
        usage = ToolCallStore(self.database, self.ownership).usage()
        by_name = {item.tool_name: item for item in usage}
        self.assertEqual(by_name["core.failing"].failures, 1)
        self.assertEqual(by_name["core.secret"].successes, 1)


class ToolParityApiTests(unittest.TestCase):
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

    def test_search_describe_schemas_usage_and_batch(self):
        search = self.client.get("/api/v1/tools/search", params={"q": "echo"})
        self.assertEqual(search.status_code, 200)
        self.assertEqual(search.json()[0]["metadata"]["name"], "core.echo")
        described = self.client.get("/api/v1/tools/core.echo")
        self.assertEqual(described.status_code, 200)
        self.assertIn("input_schema", described.json())
        schemas = self.client.get("/api/v1/tools/schemas", params={"provider": "anthropic"})
        self.assertEqual(schemas.status_code, 200)
        self.assertEqual(schemas.json()["provider"], "anthropic")
        self.assertTrue(schemas.json()["tools"])
        invalid = self.client.get("/api/v1/tools/schemas", params={"provider": "unknown"})
        self.assertEqual(invalid.status_code, 422)
        batch = self.client.post("/api/v1/tools/batch", json={
            "calls": [
                {"call_id": "one", "name": "core.echo", "arguments": {"text": "hello"}},
                {"call_id": "two", "name": "core.now", "arguments": {}},
            ],
        })
        self.assertEqual(batch.status_code, 200)
        self.assertTrue(all(item["envelope"]["ok"] for item in batch.json()["results"]))
        usage = self.client.get("/api/v1/tools/usage")
        self.assertEqual(usage.status_code, 200)
        self.assertTrue(any(item["tool_name"] == "core.echo" for item in usage.json()))

    def test_catalog_endpoints_require_authentication(self):
        protected_paths: tuple[str, ...] = (
            "/api/v1/tools",
            "/api/v1/tools/search",
            "/api/v1/tools/schemas",
            "/api/v1/tools/core.echo",
        )
        self.client.cookies.clear()
        for path in protected_paths:
            response: Response = self.client.get(path)
            self.assertEqual(response.status_code, 401, path)
        login: Response = self.client.post("/api/v1/auth/login", json={
            "username": "admin", "password": "password123",
        })
        self.assertEqual(login.status_code, 200)
        for path in protected_paths:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)


if __name__ == "__main__":
    unittest.main()
