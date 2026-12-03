"""Tests for the Pydantic-first tool foundation."""
import asyncio
import unittest

from vira.tooling import (
    BaseTool,
    EchoInput,
    EchoTool,
    Toolbox,
    ToolCatalog,
    ToolContext,
    ToolEnvelope,
    ToolPolicy,
    ToolRegistry,
    StrictModel,
    ToolError,
)
from vira.tooling.catalog import CatalogEntry
from vira.tooling.servers import all_tools
from vira.tooling.servers.workspace.sandbox import SandboxTool


class _FailInput(StrictModel):
    message: str


class _FailTool(BaseTool):
    namespace = "test"
    name = "fail"
    title = "Fail"
    description = "Raise a typed tool error."
    when_to_use = "Tests."
    category = "test"
    tags = ("failure", "error")
    input_model = _FailInput
    output_model = EchoInput

    async def run(self, params: _FailInput, context: ToolContext) -> EchoInput:
        raise ToolError("expected", params.message, retryable=True)


class _SlowTool(BaseTool):
    namespace = "test"
    name = "slow"
    title = "Slow"
    description = "Sleep longer than its timeout."
    when_to_use = "Timeout contract tests."
    category = "test"
    tags = ("timeout",)
    timeout_seconds = 1
    input_model = EchoInput
    output_model = EchoInput

    async def run(self, params: EchoInput, context: ToolContext) -> EchoInput:
        await asyncio.sleep(2)
        return EchoInput(text=params.text)


class _BadOutputTool(BaseTool):
    namespace = "test"
    name = "bad_output"
    title = "Bad output"
    description = "Return a value that does not match the output model."
    when_to_use = "Output validation tests."
    category = "test"
    tags = ("output",)
    input_model = EchoInput
    output_model = EchoInput

    async def run(self, params: EchoInput, context: ToolContext) -> EchoInput:
        return {"wrong": "shape"}


class ToolContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_valid_input_and_output_round_trip(self):
        envelope = await EchoTool().invoke({"text": "hello"}, ToolContext())
        self.assertTrue(envelope.ok)
        self.assertEqual(envelope.data.text, "hello")
        self.assertIsNone(envelope.error)

    async def test_invalid_arguments_are_structured(self):
        envelope = await EchoTool().invoke({"text": "x", "extra": 1})
        self.assertFalse(envelope.ok)
        self.assertEqual(envelope.error.code, "invalid_arguments")
        self.assertTrue(envelope.error.details["errors"])
        self.assertTrue(envelope.error.retryable)
        self.assertTrue(envelope.error.next_steps)
        self.assertIn("unknown field", envelope.error.message.lower())

    async def test_missing_arguments_are_actionable(self):
        envelope = await _FailTool().invoke({})
        self.assertFalse(envelope.ok)
        self.assertEqual(envelope.error.code, "invalid_arguments")
        self.assertTrue(envelope.error.retryable)
        self.assertIn("missing required field 'message'",
                      envelope.error.message.lower())
        self.assertIn("message", " ".join(envelope.error.next_steps))

    async def test_tool_errors_are_structured(self):
        envelope = await _FailTool().invoke({"message": "nope"})
        self.assertFalse(envelope.ok)
        self.assertEqual(envelope.error.code, "expected")
        self.assertTrue(envelope.error.retryable)

    async def test_timeout_is_structured(self):
        envelope = await _SlowTool().invoke({"text": "x"})
        self.assertFalse(envelope.ok)
        self.assertEqual(envelope.error.code, "timeout")
        self.assertTrue(envelope.error.retryable)

    async def test_invalid_output_is_structured(self):
        envelope = await _BadOutputTool().invoke({"text": "x"})
        self.assertFalse(envelope.ok)
        self.assertEqual(envelope.error.code, "invalid_output")
        self.assertTrue(envelope.error.details["errors"])

    def test_pydantic_models_generate_mcp_schemas(self):
        tool = EchoTool.as_mcp_tool()
        self.assertEqual(tool.name, "echo")
        self.assertIn("text", tool.input_schema["properties"])
        self.assertIn("EchoOutput", tool.output_schema["$defs"])
        self.assertIn("data", tool.output_schema["properties"])


class DomainToolConformanceTests(unittest.IsolatedAsyncioTestCase):
    """Every shipped tool must honour the same metadata and envelope contract."""

    @classmethod
    def setUpClass(cls):
        cls.tools = [*all_tools(), SandboxTool]

    def _instance(self, tool):
        # SandboxTool needs a manager; invalid input is rejected before run(),
        # so a dummy manager is safe here.
        return SandboxTool(None) if tool is SandboxTool else tool()

    def test_metadata_is_complete_and_qualified(self):
        self.assertGreaterEqual(len(self.tools), 15)
        for tool in self.tools:
            with self.subTest(tool=tool.qualified_name()):
                metadata = tool.metadata()
                self.assertIn(".", metadata.qualified_name)
                self.assertTrue(metadata.title.strip())
                self.assertTrue(metadata.description.strip())
                self.assertTrue(metadata.when_to_use.strip())
                self.assertTrue(metadata.category.strip())
                self.assertTrue(metadata.tags)
                self.assertGreater(metadata.timeout_seconds, 0)
                self.assertTrue(issubclass(tool.input_model, StrictModel))
                self.assertTrue(issubclass(tool.output_model, StrictModel))

    async def test_invalid_input_returns_a_structured_envelope(self):
        sentinel = {"__conformance_unexpected__": True}
        for tool in self.tools:
            with self.subTest(tool=tool.qualified_name()):
                envelope = await self._instance(tool).invoke(sentinel)
                self.assertFalse(envelope.ok)
                self.assertEqual(envelope.error.code, "invalid_arguments")
                self.assertTrue(envelope.error.details["errors"])
                self.assertIsNone(envelope.data)

    def test_every_tool_has_a_unique_qualified_name(self):
        names = [tool.qualified_name() for tool in self.tools]
        self.assertEqual(len(names), len(set(names)))


class MetaToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_toolbox_meta_tools(self):
        registry = ToolRegistry([EchoTool, _FailTool])
        toolbox = Toolbox(registry, ToolPolicy(expose=["example.*", "test.*"]))
        search_cls, describe_cls = toolbox.meta_tools()
        search = await search_cls().invoke({"query": "echo"})
        self.assertTrue(search.ok)
        self.assertEqual(search.data.entries[0].qualified_name, "example.echo")
        described = await describe_cls().invoke({"name": "example.echo"})
        self.assertTrue(described.ok)
        self.assertEqual(described.data.entry.name, "example.echo")


class CatalogTests(unittest.TestCase):
    def test_select_balances_namespaces(self):
        tools = [
            {"name": f"alpha.tool{i}", "description": "Alpha tool.",
             "parameters": {"type": "object", "properties": {}}}
            for i in range(6)
        ]
        tools.append(
            {"name": "beta.best", "description": "Best beta tool.",
             "parameters": {"type": "object", "properties": {}}})
        catalog = ToolCatalog(tools)
        selected = [item["name"] for item in catalog.select("zzz", limit=3)]
        self.assertIn("beta.best", selected)
        self.assertGreaterEqual(
            sum(1 for name in selected if name.startswith("alpha.")), 1)

    def test_duck_typed_tools_are_catalogued_with_their_registry_name(self):
        class Duck:
            name = "search"
            description = "Search a remote service."
            server_name = "external"
            input_schema = {"type": "object", "properties": {"query": {"type": "string"}}}
            permissions = ["read"]

        registry = ToolRegistry()
        registry.register(Duck(), qualified_name="external.search")
        metadata = registry.metadata()
        self.assertEqual(metadata[0]["name"], "external.search")
        self.assertEqual(metadata[0]["provider"], "external")
        self.assertEqual(registry.catalog.search("remote")[0].qualified_name, "external.search")

    def test_search_uses_when_to_use_and_tags(self):
        catalog = ToolCatalog([EchoTool, _FailTool])
        self.assertEqual(catalog.search("echo")[0].qualified_name, "example.echo")
        self.assertEqual(catalog.search("failure")[0].qualified_name, "test.fail")
        self.assertEqual(catalog.search("nothing-matches")[0].qualified_name is not None, True)

    def test_select_puts_required_tools_first(self):
        catalog = ToolCatalog([EchoTool, _FailTool])
        selected = catalog.select(
            "echo", limit=2, required=["test.fail"], allowed=["test.fail", "example.echo"]
        )
        self.assertEqual(selected[0]["name"], "test.fail")

    def test_policy_expose_and_pinned(self):
        policy = ToolPolicy(expose=["web.*", "workspace.*"], pinned=["workspace.read_file"])
        self.assertTrue(policy.exposes("web.search"))
        self.assertFalse(policy.exposes("database.query"))
        self.assertTrue(policy.is_pinned("workspace.read_file"))
        self.assertEqual(
            policy.visible(["web.search", "web.browse", "database.query"]),
            ["web.search", "web.browse"],
        )

    def test_toolbox_raises_for_unknown_tool(self):
        registry = ToolRegistry([EchoTool])
        envelope = asyncio.run(Toolbox(registry).invoke("missing.tool", {}))
        self.assertFalse(envelope.ok)
        self.assertEqual(envelope.error.code, "not_found")
