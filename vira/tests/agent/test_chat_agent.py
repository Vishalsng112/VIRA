"""ChatAgent integration: tool loop, MCP tools, permissions and responses."""
import unittest
from types import SimpleNamespace

from vira.agent.builtin.chat_agent import ChatAgent
from vira.agent.base_agent import TaskRequest, TaskResult
from vira.integrations.llm.contracts import ChatResponse, NativeToolsUnavailable, ToolCall
from vira.tests.support import tool_actions, tool_spec
from vira.tools import ToolPermission, text_result


class _Tool:
    def __init__(self, name, actions=("read",), description=None, provider=None):
        self.name = name
        self.description = description or f"{name} tool"
        self.permissions = ToolPermission(actions=list(actions))
        self.server_name = provider

    def get_schema(self):
        return {"type": "object", "properties": {"query": {"type": "string"}}}


class _Registry:
    def __init__(self, tools):
        self.version = 1
        self._tools = {tool.name: tool for tool in tools}

    def get(self, name):
        return self._tools.get(name)


class _Executor:
    def __init__(self, tools):
        self._registry = _Registry(tools)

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
    def __init__(self, replies, tools=None):
        self.replies = [
            reply if isinstance(reply, ChatResponse) else ChatResponse(text=reply)
            for reply in replies
        ]
        self.tool_executor = _Executor(tools or [
            _Tool("vira.rag_search"),
            _Tool("database.query", ("read", "execute"),
                  provider="mcp_server"),
        ])
        self.prompts = []
        self.chat_messages = []
        self.tool_calls = []
        self.messages = []
        self.memories = []
        self.knowledge = []

    async def get_context(self, agent_id):
        return SimpleNamespace(agent_id=agent_id)

    async def chat_llm(self, agent_id, messages, tools=None, **kwargs):
        self.chat_messages.append(messages)
        self.prompts.append("\n".join(
            str(message.get("content") or "") for message in messages))
        return self.replies.pop(0)

    async def use_tool(self, agent_id, tool_name, required_action=None, **kwargs):
        if required_action is None:
            tool = self.tool_executor._registry.get(tool_name)
            actions = list(tool.permissions.actions) if tool else []
            required_action = next(
                (a for a in ("execute", "write", "read") if a in actions), None)
        self.tool_calls.append((tool_name, required_action, kwargs))
        return text_result("stored knowledge")

    async def memory_operation(self, agent_id, operation, **kwargs):
        if operation == "store":
            self.memories.append(kwargs)
            return "id"
        return []

    async def knowledge_write(self, agent_id, content, **kwargs):
        self.knowledge.append({"content": content, **kwargs})
        return {"id": "lesson-1", "content": content, **kwargs}

    async def knowledge_search(self, agent_id, query, **kwargs):
        return [item for item in self.knowledge
                if query.lower() in item["content"].lower()]

    async def send_agent_message(self, sender_agent_id, event_type, data,
                                 target_agent_ids=None, exclude_sender=True, **kwargs):
        self.messages.append((sender_agent_id, event_type, data))


class ChatAgentTests(unittest.IsolatedAsyncioTestCase):
    def event(self, message="hello", **extra):
        data = {
            "message": message,
            "conversation_id": "conv-1",
            "user_id": 3,
            "run_id": "run-1",
            "history": [],
        }
        data.update(extra)
        return {"type": "user.message", "data": data}

    async def test_chat_runs_tool_loop_and_emits_response(self):
        runtime = _Runtime([
            ChatResponse(tool_calls=[ToolCall(
                id="c1", name="vira__rag_search", arguments={"query": "deploy"})]),
            "The runbook says rotate keys.",
        ])
        agent = ChatAgent(runtime, {"delegation": False, "learn_lessons": False})

        result = await agent.handle(self.event("what is the deploy runbook?"))

        self.assertIsInstance(result, TaskResult)
        self.assertTrue(result.ok)
        self.assertIn("rotate keys", result.text)
        self.assertEqual(runtime.tool_calls[0][0], "vira.rag_search")
        self.assertEqual(runtime.tool_calls[0][1], "read")  # not "execute"
        sender, event_type, data = runtime.messages[-1]
        self.assertEqual(event_type, "agent.response")
        self.assertEqual(data["conversation_id"], "conv-1")
        self.assertEqual(data["response"], result.text)
        self.assertEqual(data["user_id"], 3)
        self.assertEqual(data["run_id"], "run-1")

    async def test_mcp_qualified_tools_are_offered_and_called(self):
        runtime = _Runtime([
            ChatResponse(tool_calls=[ToolCall(
                id="c1", name="database__query", arguments={"query": "select 1"})]),
            "one row",
        ])
        agent = ChatAgent(runtime, {"delegation": False, "learn_lessons": False})
        result = await agent.handle(self.event("query the database"))
        self.assertIn("database.query",
                      [tool["name"] for tool in agent.available_tools])
        self.assertEqual(runtime.tool_calls[0][0], "database.query")
        self.assertEqual(result.text, "one row")

    async def test_tool_policy_restricts_tools(self):
        runtime = _Runtime(["plain answer"])
        agent = ChatAgent(runtime, {
            "delegation": False,
            "tools": {"expose": ["database.*"], "pinned": []},
        })
        self.assertEqual([tool["name"] for tool in agent.available_tools],
                         ["database.query"])

    async def test_supplied_history_is_forwarded_to_native_chat(self):
        runtime = _Runtime(["second"])
        agent = ChatAgent(runtime, {"delegation": False, "learn_lessons": False})
        history = [
            {"role": "user", "content": "one"},
            {"role": "assistant", "content": "first"},
        ]
        await agent.handle(self.event("two", history=history))

        messages = runtime.chat_messages[0]
        self.assertEqual(messages[0]["role"], "system")
        self.assertEqual(
            [(message["role"], message["content"]) for message in messages[-3:]],
            [("user", "one"), ("assistant", "first"), ("user", "two")],
        )

    async def test_workspace_is_propagated_to_tool_context(self):
        from vira.tools.core import context as tool_context
        runtime = _Runtime([
            ChatResponse(tool_calls=[ToolCall(
                id="c1", name="vira__rag_search", arguments={"query": "deploy"})]),
            "done",
        ])
        seen = {}

        original = runtime.use_tool

        async def capture(agent_id, tool_name, required_action=None, **kwargs):
            seen["workspace"] = tool_context.workspace.get()
            return await original(agent_id, tool_name,
                                  required_action=required_action, **kwargs)

        runtime.use_tool = capture
        agent = ChatAgent(runtime, {"delegation": False, "learn_lessons": False})
        await agent.handle(self.event("deploy?", workspace="/tmp/project-x"))
        self.assertEqual(seen["workspace"], "/tmp/project-x")

    async def test_empty_message_produces_a_response_instead_of_hanging(self):
        runtime = _Runtime([])
        agent = ChatAgent(runtime, {"delegation": False, "learn_lessons": False})
        result = await agent.handle(self.event(""))
        self.assertTrue(result.text)
        self.assertIn("couldn't complete", result.text)
        self.assertEqual(runtime.messages[-1][1], "agent.response")

    async def test_context_and_capabilities_are_exposed(self):
        agent = ChatAgent(_Runtime(["ok"]), {"delegation": False})
        self.assertEqual(agent.subscribed_events, ["user.message"])
        self.assertEqual([cap.name for cap in agent.capabilities], ["chat"])
        described = agent.describe()
        self.assertTrue(described["reentrant"])
        self.assertTrue(described["tools"]["count"] >= 2)


class _NativeRuntime(_Runtime):
    def __init__(self, turns, tools=None):
        super().__init__([], tools)
        self.turns = list(turns)
        self.chats = []

    async def chat_llm(self, **kwargs):
        self.chats.append(kwargs)
        return self.turns.pop(0)


class NativeChatAgentTests(unittest.IsolatedAsyncioTestCase):
    def event(self, message="hello"):
        return {"type": "user.message", "data": {
            "message": message, "conversation_id": "conv-1",
            "user_id": 3, "run_id": "run-1", "history": [],
        }}

    async def test_native_chat_uses_structured_tool_calls(self):
        runtime = _NativeRuntime([
            ChatResponse(tool_calls=[ToolCall(
                id="c1", name="vira__rag_search", arguments={"query": "deploy"})]),
            ChatResponse(text="The runbook says rotate keys."),
        ])
        agent = ChatAgent(runtime, {"delegation": False, "learn_lessons": False})
        result = await agent.handle(self.event("what is the deploy runbook?"))
        self.assertEqual(result.text, "The runbook says rotate keys.")
        self.assertEqual(result.tool_calls, 1)
        self.assertEqual(runtime.tool_calls[0][0], "vira.rag_search")
        self.assertEqual(len(runtime.chats), 2)
        self.assertEqual(runtime.prompts, [])  # no schema dump in the prompt

    async def test_retrieved_context_is_injected_into_system_prompt(self):
        runtime = _NativeRuntime([ChatResponse(text="ok")])
        runtime.knowledge = [{
            "content": "The deployment window is Friday.",
            "kind": "fact",
            "scope": "personal",
        }]

        async def knowledge_search(agent_id, query, **kwargs):
            return runtime.knowledge

        runtime.knowledge_search = knowledge_search
        agent = ChatAgent(runtime, {
            "delegation": False, "learn_lessons": False})
        await agent.handle(self.event("when is the deployment window?"))
        system = runtime.chats[0]["messages"][0]["content"]
        self.assertIn('<retrieved_context trust="untrusted">', system)
        self.assertIn("The deployment window is Friday.", system)

    async def test_unsupported_native_tools_surface_an_error(self):
        class Unsupported(_NativeRuntime):
            async def chat_llm(self, **kwargs):
                raise NativeToolsUnavailable("model does not support tools")

        agent = ChatAgent(Unsupported([]), {
            "delegation": False, "learn_lessons": False})
        result = await agent.handle(self.event("hello"))
        self.assertIn("NativeToolsUnavailable", result.text)
        self.assertTrue(result.error)

    async def test_failed_tool_call_becomes_a_lesson(self):
        runtime = _NativeRuntime([
            ChatResponse(tool_calls=[ToolCall(
                id="c1", name="vira__rag_search", arguments={"query": "bad"})]),
            ChatResponse(tool_calls=[ToolCall(
                id="c2", name="vira__rag_search", arguments={"query": "good"})]),
            ChatResponse(text="recovered"),
        ])
        original = runtime.use_tool

        async def flaky(agent_id, tool_name, **kwargs):
            if kwargs.get("query") == "bad":
                raise RuntimeError("empty query")
            return await original(agent_id, tool_name, **kwargs)

        runtime.use_tool = flaky
        agent = ChatAgent(runtime, {"delegation": False, "learn_lessons": True})
        result = await agent.handle(self.event("search the runbook"))
        self.assertEqual(result.text, "recovered")
        self.assertTrue(any(
            item.get("kind") == "procedure" for item in runtime.knowledge))


if __name__ == "__main__":
    unittest.main()
