"""Layer 6: markdown profiles, discovery and primary selection."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from vira.agent.conversational_agent import ConversationalAgent
from vira.agent.profiles.loader import parse_definition, load_definitions
from vira.agent.profiles.loader import selectable_profiles
from vira.tests.support import tool_actions, tool_spec
from vira.tools import ToolPermission


def definition_text(name, description="A profile.", body="Do the task.",
                    extra=""):
    heading = f"name: {name}\n" if name else ""
    return f"---\n{heading}description: {description}\n{extra}---\n{body}\n"


class DiscoveryTests(unittest.TestCase):
    def test_nested_paths_become_ids_and_disabled_removes(self):
        workspace = Path(tempfile.mkdtemp())
        agents = workspace / ".vira" / "agents"
        (agents / "team").mkdir(parents=True)
        (agents / "team" / "reviewer.md").write_text(
            definition_text(None, extra="mode: subagent\n"), encoding="utf-8")
        (agents / "writer.md").write_text(
            definition_text("writer", extra="mode: primary\ncolor: '#ff6b6b'\n"),
            encoding="utf-8")
        (agents / "gone.md").write_text(
            definition_text("gone", extra="disabled: true\n"), encoding="utf-8")
        definitions = load_definitions(workspace=str(workspace))
        self.assertIn("team/reviewer", definitions)
        self.assertIn("writer", definitions)
        self.assertNotIn("gone", definitions)
        self.assertEqual(definitions["writer"].color, "#ff6b6b")

    def test_later_directories_override_earlier(self):
        first = Path(tempfile.mkdtemp())
        second = Path(tempfile.mkdtemp())
        (first / "writer.md").write_text(definition_text("writer", "First"), encoding="utf-8")
        (second / "writer.md").write_text(definition_text("writer", "Second"), encoding="utf-8")
        definitions = load_definitions([str(first), str(second)])
        self.assertEqual(definitions["writer"].description, "Second")

    def test_frontmatter_defaults_and_mode_validation(self):
        parsed = parse_definition(
            "---\ndescription: no explicit name\nmode: weird\n---\nbody",
            default_name="team/helper")
        self.assertEqual(parsed.name, "team/helper")
        self.assertEqual(parsed.mode, "subagent")

    def test_selectable_profiles_respect_mode_and_visibility(self):
        primary = parse_definition(definition_text("writer", extra="mode: primary\n"))
        specialist = parse_definition(definition_text("reviewer", extra="mode: subagent\n"))
        hidden = parse_definition(definition_text("secret", extra="mode: primary\nhidden: true\n"))
        profiles = selectable_profiles({
            primary.name: primary, specialist.name: specialist, hidden.name: hidden})
        self.assertEqual(list(profiles), ["writer"])


class _Tool:
    def __init__(self, name, actions=("write",), effect="write"):
        self.name = name
        self.description = f"{name} tool"
        self.permissions = ToolPermission(actions=list(actions))
        self.server_name = None
        self.side_effects = SimpleNamespace(value=effect)
        self.tags = ()
        self.aliases = ()

    def get_schema(self):
        return {"type": "object", "properties": {"path": {"type": "string"}}}


class _Registry:
    version = 1

    def __init__(self, tools):
        self._tools = {tool.name: tool for tool in tools}

    def get(self, name):
        return self._tools.get(name)


class _Executor:
    def __init__(self, tools):
        self._registry = _Registry(tools)
        self._approval_config = {"enabled": True}

    @property
    def version(self):
        return self._registry.version

    def list_tools(self):
        return list(self._registry._tools)

    def tool_actions(self, name):
        tool = self._registry.get(name)
        return tool_actions(tool) if tool is not None else []

    def tool_spec(self, name):
        tool = self._registry.get(name)
        return tool_spec(name, tool) if tool is not None else None


class _Runtime:
    def __init__(self, tools=None):
        self.tool_executor = _Executor(tools or [_Tool("workspace.write_file")])

    async def get_context(self, agent_id):
        return SimpleNamespace(agent_id=agent_id)

    async def chat_llm(self, **kwargs):
        raise RuntimeError("not used")

    async def use_tool(self, *args, **kwargs):
        raise RuntimeError("not used")

    async def memory_operation(self, *args, **kwargs):
        return []

    async def send_agent_message(self, *args, **kwargs):
        pass


PROFILE = """---
name: writer
description: Writes source files.
mode: primary
policy: coder
expose: [workspace.write_file]
---
You are the writer profile.
"""


class ProfileConfigTests(unittest.TestCase):
    def test_profile_config_passes_the_profiles_directory(self):
        from vira.agent.service import AgentService

        service = object.__new__(AgentService)
        service._config_manager = SimpleNamespace(
            get=lambda key, default=None: (
                "/tmp/profiles" if key == "agent_policy.profiles_dir"
                else default))
        definition = parse_definition(
            definition_text("build", extra="mode: primary\npolicy: coder\n"))
        config = AgentService._profile_config(
            service, definition, "profile:build")
        self.assertEqual(config["definitions_dir"], "/tmp/profiles")


class ProfileAgentTests(unittest.IsolatedAsyncioTestCase):
    def agent(self, **config):
        definition = parse_definition(PROFILE)
        runtime = _Runtime()
        agent = ConversationalAgent(runtime, {
            "name": definition.name,
            "description": definition.description,
            "system_prompt": definition.prompt,
            "agent_id": "profile:writer",
            "profile_name": definition.name,
            "policy": definition.policy,
            "learn_lessons": False,
            "delegation": False,
            "background_subagents": False,
            "questions": False,
            **config,
        })
        return agent, definition

    async def test_profile_routing_and_policy(self):
        directory = Path(tempfile.mkdtemp())
        (directory / "writer.md").write_text(PROFILE, encoding="utf-8")
        agent, definition = self.agent(definitions_dir=str(directory))
        self.assertTrue(await agent.accepts(
            {"data": {"agent_id": "profile:writer"}}))
        self.assertTrue(await agent.accepts({"data": {"agent_id": "writer"}}))
        self.assertFalse(await agent.accepts({"data": {}}))
        agent._refresh_capabilities()
        self.assertEqual(agent.policy_name, "coder")
        self.assertTrue(agent.tool_policy.exposes("workspace.write_file"))
        self.assertFalse(agent.tool_policy.exposes("web.search"))

    def test_profile_refresh_reads_edited_definition(self):
        directory = Path(tempfile.mkdtemp())
        path = directory / "writer.md"
        path.write_text(PROFILE, encoding="utf-8")
        agent, _ = self.agent(definitions_dir=str(directory))
        agent._refresh_capabilities()
        self.assertEqual(agent.system_prompt, "You are the writer profile.")
        path.write_text(PROFILE.replace(
            "You are the writer profile.", "You are the writer profile v2."),
            encoding="utf-8")
        agent._refresh_capabilities()
        self.assertEqual(agent.system_prompt, "You are the writer profile v2.")

    async def test_chat_agents_endpoint_lists_profiles(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from vira.api.routes.client import build_client_router

        agent, _ = self.agent()
        agent.is_default_agent = True

        class Registry:
            async def list_agents(self):
                return [SimpleNamespace(
                    agent_id="profile:writer", name="writer", description="Writes.",
                    enabled=True)]

            async def get_instance(self, agent_id):
                return agent

        class Kernel:
            agent_service = SimpleNamespace(registry=Registry())

            class config_manager:
                @staticmethod
                def get(key, default=None):
                    return default

        app = FastAPI()
        app.include_router(build_client_router(
            lambda: SimpleNamespace(user_id=1), Kernel()))
        response = TestClient(app).get("/api/v1/chat/agents")
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["agents"][0]["id"], "profile:writer")
        self.assertTrue(payload["agents"][0]["default"])


if __name__ == "__main__":
    unittest.main()
