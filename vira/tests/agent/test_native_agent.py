"""Native tool-calling loop and provider-boundary tests."""
import asyncio
import inspect
import json
import unittest
from types import SimpleNamespace

from vira.agent.profiles.loader import parse_definition
from vira.agent.native_loop import NativeLoop, NativeLoopConfig, ToolNameMap
from vira.integrations.llm.contracts import ChatResponse, NativeToolsUnavailable, ToolCall
from vira.integrations.llm.ollama import OllamaProvider, _ollama_messages

SPECS = [
    {
        "name": "workspace.read_file",
        "description": "Read a file",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                       "required": ["path"]},
        "side_effects": "read",
        "actions": ["read"],
    },
    {
        "name": "workspace.write_file",
        "description": "Write a file",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"},
                                                        "content": {"type": "string"}}},
        "side_effects": "write",
        "actions": ["write"],
    },
]


class FakeChatRuntime:
    """Scripted chat turns; records tool calls and messages."""

    def __init__(self, turns, tool=None):
        self.turns = list(turns)
        self.calls = []
        self.tool_calls = []
        self._tool = tool or (lambda name, **kwargs: "tool result")

    async def chat_llm(self, **kwargs):
        self.calls.append(kwargs)
        return self.turns.pop(0)

    async def use_tool(self, agent_id, name, **kwargs):
        self.tool_calls.append((name, kwargs))
        result = self._tool(name, **kwargs)
        return await result if inspect.isawaitable(result) else result


def call(name, **arguments):
    return ChatResponse(tool_calls=[ToolCall(id="c1", name=name, arguments=arguments)])


class NativeLoopTests(unittest.IsolatedAsyncioTestCase):
    def loop(self, runtime, specs=None, **config):
        return NativeLoop(
            runtime, "agent-1", "You are a test agent.", specs or SPECS,
            NativeLoopConfig(**config),
        )

    async def test_truncated_output_continues_instead_of_finishing(self):
        runtime = FakeChatRuntime([
            ChatResponse(text="I will write the file",
                         finish_reason="length"),
            ChatResponse(text="Done."),
        ])
        result = await self.loop(
            runtime, streaming=False, max_steps=4,
            max_output_continuations=1,
        ).run("write the file", user_id=7)
        self.assertEqual(result.text, "Done.")
        self.assertEqual(result.stopped, "final")
        self.assertEqual(len(runtime.calls), 2)
        self.assertIn("truncated", runtime.calls[1]["messages"][-1]["content"])

    async def test_permanent_truncation_never_returns_partial_text(self):
        runtime = FakeChatRuntime([
            ChatResponse(text="partial answer that must not be final",
                         finish_reason="length"),
        ])
        result = await self.loop(
            runtime, streaming=False, max_steps=2,
            max_output_continuations=0,
        ).run("write the file", user_id=7)
        self.assertEqual(result.stopped, "max_tokens")
        self.assertIn("output limit", result.text.lower())
        self.assertNotIn("partial answer", result.text)

    async def test_tool_call_round_trip_uses_structured_messages(self):
        runtime = FakeChatRuntime([
            call("workspace__read_file", path="notes.txt"),
            ChatResponse(text="The file says hello."),
        ])
        result = await self.loop(runtime).run("read notes.txt", user_id=7)
        self.assertEqual(result.text, "The file says hello.")
        self.assertEqual(result.tool_calls, 1)
        self.assertEqual(runtime.tool_calls[0][0], "workspace.read_file")

        second = runtime.calls[1]["messages"]
        self.assertEqual(second[0]["role"], "system")
        self.assertEqual(second[-1]["role"], "tool")
        self.assertEqual(second[-1]["tool_call_id"], "c1")
        self.assertIn("tool result", second[-1]["content"])
        self.assertIn('trust="untrusted"', second[-1]["content"])
        self.assertEqual(second[-2]["tool_calls"][0]["function"]["name"],
                         "workspace__read_file")
        # Schema-free system prompt and native tools on the first turn.
        self.assertNotIn("workspace__read_file", second[0]["content"])
        self.assertEqual(runtime.calls[0]["tools"][0]["function"]["name"],
                         "workspace__read_file")

    async def test_parallel_read_calls_overlap(self):
        started = []
        both_started = asyncio.Event()

        async def tool(name, **kwargs):
            started.append(name)
            if len(started) == 2:
                both_started.set()
            await asyncio.wait_for(both_started.wait(), 1.0)
            return "ok:" + kwargs["path"]

        runtime = FakeChatRuntime([
            ChatResponse(tool_calls=[
                ToolCall(id="a", name="workspace__read_file", arguments={"path": "a"}),
                ToolCall(id="b", name="workspace__read_file", arguments={"path": "b"}),
            ]),
            ChatResponse(text="both read"),
        ], tool=tool)
        result = await self.loop(runtime).run("read both")
        self.assertEqual(result.text, "both read")
        self.assertTrue(all(step.ok for step in result.steps), result.steps)
        self.assertEqual(sorted(step.params["path"] for step in result.steps),
                         ["a", "b"])

    async def test_write_calls_stay_sequential(self):
        runtime = FakeChatRuntime([
            ChatResponse(tool_calls=[
                ToolCall(id="a", name="workspace__write_file",
                         arguments={"path": "a", "content": "1"}),
                ToolCall(id="b", name="workspace__write_file",
                         arguments={"path": "b", "content": "2"}),
            ]),
            ChatResponse(text="written"),
        ])
        result = await self.loop(runtime).run("write both")
        self.assertEqual(result.text, "written")
        self.assertEqual([name for name, _ in runtime.tool_calls],
                         ["workspace.write_file", "workspace.write_file"])

    async def test_unknown_tool_is_fed_back_and_does_not_abort(self):
        runtime = FakeChatRuntime([
            call("nope", value=1),
            ChatResponse(text="recovered"),
        ])
        result = await self.loop(runtime).run("try")
        self.assertEqual(result.text, "recovered")
        tool_message = runtime.calls[1]["messages"][-1]
        self.assertIn("not an available tool", tool_message["content"])

    async def test_duplicate_calls_run_once(self):
        runtime = FakeChatRuntime([
            ChatResponse(tool_calls=[
                ToolCall(id="a", name="workspace__read_file", arguments={"path": "x"}),
                ToolCall(id="b", name="workspace__read_file", arguments={"path": "x"}),
            ]),
            ChatResponse(text="done"),
        ])
        result = await self.loop(runtime).run("read")
        self.assertEqual(len(runtime.tool_calls), 1)
        self.assertEqual([step.kind for step in result.steps], ["tool", "repeat"])

    async def test_final_step_removes_tools(self):
        runtime = FakeChatRuntime([
            call("workspace__read_file", path="x"),
            ChatResponse(text="final"),
        ])
        result = await self.loop(runtime, max_steps=2).run("go")
        self.assertEqual(result.text, "final")
        self.assertIsNone(runtime.calls[1]["tools"])
        self.assertIn("Do NOT call tools", runtime.calls[1]["messages"][-1]["content"])

    async def test_compaction_shrinks_old_tool_output(self):
        big = "x" * 5000
        runtime = FakeChatRuntime([
            call("workspace__read_file", path="big"),
            ChatResponse(text="ok"),
        ], tool=lambda *a, **k: big)
        result = await self.loop(
            runtime, keep_recent_tools=0, old_tool_chars=200,
            max_prompt_chars=4000,
        ).run("read")
        self.assertEqual(result.text, "ok")
        tool_message = runtime.calls[1]["messages"][-1]
        self.assertLessEqual(len(tool_message["content"]), 260)

    async def test_tool_search_reveals_tools_on_later_turns(self):
        from vira.tools.core.catalog import ToolCatalog

        runtime = FakeChatRuntime([
            ChatResponse(tool_calls=[ToolCall(
                id="s1", name="tool_search", arguments={"query": "sql query"})]),
            ChatResponse(tool_calls=[ToolCall(
                id="q1", name="database__query", arguments={"sql": "select 1"})]),
            ChatResponse(text="one"),
        ])
        catalog = ToolCatalog([{
            "name": "database.query",
            "description": "Run a read-only SQL query.",
            "parameters": {"type": "object", "properties": {"sql": {"type": "string"}}},
            "side_effects": "read",
            "actions": ["read"],
        }])
        result = await NativeLoop(
            runtime, "agent-1", "sys", SPECS, NativeLoopConfig(), catalog=catalog,
        ).run("count rows")
        self.assertEqual(result.text, "one")
        self.assertEqual([name for name, _ in runtime.tool_calls],
                         ["database.query"])
        # The revealed tool is advertised on the next turn.
        names = [tool["function"]["name"] for tool in runtime.calls[-1]["tools"]]
        self.assertIn("database__query", names)

    async def test_unsupported_native_tools_raise_for_fallback(self):
        class NoTools(FakeChatRuntime):
            async def chat_llm(self, **kwargs):
                raise NativeToolsUnavailable("model does not support tools")

        with self.assertRaises(NativeToolsUnavailable):
            await self.loop(NoTools([])).run("hi")


class ToolNameMapTests(unittest.TestCase):
    def test_round_trips_and_avoids_collisions(self):
        names = ToolNameMap(["web.search", "workspace.read_file", "web__search"])
        self.assertEqual(names.real(names.wire("web.search")), "web.search")
        self.assertEqual(names.real(names.wire("workspace.read_file")),
                         "workspace.read_file")
        self.assertEqual(names.real(names.wire("web__search")), "web__search")
        self.assertEqual(len({names.wire(name) for name in
                              ["web.search", "workspace.read_file", "web__search"]}), 3)


class ProviderBoundaryTests(unittest.TestCase):
    def test_ollama_translates_tool_results_and_calls(self):
        messages = [
            {"role": "system", "content": "sys"},
            {"role": "assistant", "content": "", "tool_calls": [{
                "id": "1", "type": "function",
                "function": {"name": "web__search", "arguments": {"query": "x"}},
            }]},
            {"role": "tool", "tool_call_id": "1", "tool_name": "web__search",
             "content": "result"},
        ]
        translated = _ollama_messages(messages)
        self.assertEqual(translated[0], {"role": "system", "content": "sys"})
        self.assertEqual(translated[1]["tool_calls"][0]["function"]["name"],
                         "web__search")
        self.assertEqual(translated[2]["tool_name"], "web__search")
        self.assertNotIn("tool_call_id", translated[2])

    def test_ollama_parses_structured_tool_calls(self):
        message = {"tool_calls": [{"function": {
            "name": "web__search", "arguments": json.dumps({"query": "x"})}}]}
        calls = OllamaProvider._tool_calls(message)
        self.assertEqual(calls[0].name, "web__search")
        self.assertEqual(calls[0].arguments, {"query": "x"})

    def test_ollama_stream_payload_requests_streaming(self):
        provider = OllamaProvider(model="m")
        payload = provider._chat_payload(
            [{"role": "user", "content": "hi"}], None, {}, stream=True)
        self.assertTrue(payload["stream"])


class StreamRuntime(FakeChatRuntime):
    def __init__(self, turns, events, tool=None):
        super().__init__(turns, tool)
        self.stream_events = list(events)

    async def stream_chat(self, **kwargs):
        for event in self.stream_events:
            yield event


class StreamingLoopTests(unittest.IsolatedAsyncioTestCase):
    async def test_streamed_tool_call_executes_then_streams_the_answer(self):
        class MultiStream(FakeChatRuntime):
            def __init__(self, turns, tool=None):
                super().__init__(turns, tool)
                self.streams = [
                    [
                        {"type": "text_delta", "text": "Checking. "},
                        {"type": "done", "response": ChatResponse(
                            text="Checking. ",
                            tool_calls=[ToolCall(
                                id="c1", name="workspace__read_file",
                                arguments={"path": "x"})])},
                    ],
                    [
                        {"type": "text_delta", "text": "The answer."},
                        {"type": "done", "response": ChatResponse(text="The answer.")},
                    ],
                ]

            async def stream_chat(self, **kwargs):
                for event in self.streams.pop(0):
                    yield event

        runtime = MultiStream([], tool=lambda name, **kw: "file body")
        events = []
        loop = NativeLoop(
            runtime, "agent-1", "sys", SPECS, NativeLoopConfig(max_steps=3))
        loop.on_event = events.append
        result = await loop.run("read x")
        self.assertEqual(result.text, "The answer.")
        self.assertEqual(result.tool_calls, 1)
        self.assertEqual(runtime.tool_calls[0][0], "workspace.read_file")
        self.assertEqual(
            "".join(e["text"] for e in events if e["type"] == "assistant_delta"),
            "Checking. The answer.")

    async def test_streams_text_and_uses_the_final_response(self):
        runtime = StreamRuntime([], [
            {"type": "text_delta", "text": "Hello "},
            {"type": "text_delta", "text": "world"},
            {"type": "done", "response": ChatResponse(text="Hello world")},
        ])
        events = []
        loop = NativeLoop(
            runtime, "agent-1", "sys", [], NativeLoopConfig(max_steps=2),
        )
        loop.on_event = events.append
        result = await loop.run("hi")
        self.assertEqual(result.text, "Hello world")
        deltas = [e["text"] for e in events if e["type"] == "assistant_delta"]
        self.assertEqual("".join(deltas), "Hello world")
        metrics = [e for e in events if e["type"] == "metrics"]
        self.assertTrue(metrics)
        self.assertEqual(metrics[0]["completion_tokens"], 0)

    async def test_mid_stream_failure_keeps_the_partial_answer(self):
        class Broken(StreamRuntime):
            async def stream_chat(self, **kwargs):
                yield {"type": "text_delta", "text": "Partial"}
                raise RuntimeError("connection dropped")

        runtime = Broken([], [])
        loop = NativeLoop(
            runtime, "agent-1", "sys", [], NativeLoopConfig(max_steps=2),
        )
        result = await loop.run("hi")
        self.assertEqual(result.text, "Partial")

    async def test_buffered_fallback_still_works(self):
        class Buffered(FakeChatRuntime):
            async def stream_chat(self, **kwargs):
                yield {"type": "done", "response": ChatResponse(text="buffered")}

        result = await NativeLoop(
            Buffered([]), "agent-1", "sys", [], NativeLoopConfig(max_steps=1),
        ).run("hi")
        self.assertEqual(result.text, "buffered")


class DefinitionTests(unittest.TestCase):
    def test_parses_mode_hidden_expose_policy_and_steps(self):
        text = """---
name: reviewer
description: Reviews changes
mode: subagent
hidden: false
steps: 8
policy: chat
expose: [workspace.read_file]
color: "#ff6b6b"
---
Review only.
"""
        definition = parse_definition(text)
        self.assertEqual(definition.mode, "subagent")
        self.assertFalse(definition.hidden)
        self.assertEqual(definition.max_steps, 8)
        self.assertEqual(definition.expose, ["workspace.read_file"])
        self.assertEqual(definition.policy, "chat")
        self.assertEqual(definition.color, "#ff6b6b")


if __name__ == "__main__":
    unittest.main()
