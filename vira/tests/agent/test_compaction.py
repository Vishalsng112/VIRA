"""Layer 4: summarised compaction."""
import json
import unittest

from vira.agent.compaction import (
    SUMMARY_PREFIX,
    TOOL_CALL_COMPACTED,
    apply_plan,
    compact_tool_call_arguments,
    estimate_tokens,
    is_summary,
    merge_summary,
    plan_compaction,
    summarize,
    total_chars,
)
from vira.agent.native_loop import NativeLoop, NativeLoopConfig
from vira.integrations.llm.contracts import ChatResponse, ToolCall


def messages():
    return [
        {"role": "system", "content": "system prompt"},
        {"role": "user", "content": "first question " + "x" * 500},
        {"role": "assistant", "content": "working", "tool_calls": [{
            "id": "1", "type": "function",
            "function": {"name": "read", "arguments": {"path": "a"}}}]},
        {"role": "tool", "tool_call_id": "1", "content": "file contents " + "y" * 500},
        {"role": "user", "content": "latest instruction"},
        {"role": "assistant", "content": "recent answer"},
    ]


class PlanTests(unittest.TestCase):
    def test_plan_keeps_the_latest_user_and_never_starts_on_a_tool(self):
        plan = plan_compaction(messages(), keep_recent_chars=10)
        self.assertIsNotNone(plan)
        self.assertGreaterEqual(plan.start, 1)
        self.assertNotEqual(messages()[plan.start]["role"], "tool")
        self.assertNotEqual(messages()[plan.end]["role"], "tool")
        self.assertLessEqual(plan.end, 4)
        self.assertEqual(messages()[plan.end]["role"], "user")

    def test_plan_starts_after_an_existing_summary(self):
        items = messages()
        items.insert(1, {"role": "system",
                         "content": f"{SUMMARY_PREFIX}\nold summary"})
        plan = plan_compaction(items, keep_recent_chars=10)
        self.assertIsNotNone(plan)
        self.assertEqual(plan.start, 2)
        self.assertTrue(plan.has_summary)
        # The previous summary is not part of the region.
        self.assertFalse(is_summary(items[plan.start]))

    def test_plan_never_leaves_an_orphan_tool_result(self):
        items = [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "q " + "x" * 400},
            {"role": "assistant", "content": "a", "tool_calls": [{"id": "1"}]},
            {"role": "tool", "tool_call_id": "1", "content": "r " + "y" * 400},
            {"role": "assistant", "content": "b", "tool_calls": [{"id": "2"}]},
            {"role": "tool", "tool_call_id": "2", "content": "r " + "z" * 400},
            {"role": "user", "content": "latest"},
        ]
        plan = plan_compaction(items, keep_recent_chars=100)
        self.assertIsNotNone(plan)
        self.assertNotEqual(items[plan.end].get("role"), "tool")
        updated = apply_plan(items, plan, "summary")
        self.assertNotEqual(updated[2].get("role"), "tool")

    def test_apply_replaces_the_region_and_keeps_the_instruction(self):
        items = messages()
        plan = plan_compaction(items, keep_recent_chars=10)
        updated = apply_plan(items, plan, "we read a; next: answer")
        self.assertEqual(updated[0]["content"], "system prompt")
        self.assertTrue(is_summary(updated[1]))
        self.assertIn("we read a", updated[1]["content"])
        self.assertTrue(any(m.get("content") == "latest instruction" for m in updated))
        self.assertNotIn("first question", " ".join(
            str(m.get("content") or "") for m in updated))
        # No orphaned tool result.
        self.assertNotEqual(updated[1].get("role"), "tool")

    def test_merge_is_bounded_and_keeps_the_latest_text(self):
        merged = merge_summary("old " * 100, "new decision", max_chars=50)
        self.assertLessEqual(len(merged), 50)
        self.assertIn("new decision", merged)

    def test_estimate_tokens(self):
        self.assertEqual(total_chars(messages()) > 1000, True)
        self.assertEqual(estimate_tokens(messages()), total_chars(messages()) // 4)

    def test_no_plan_for_short_conversations(self):
        self.assertIsNone(plan_compaction([
            {"role": "system", "content": "s"},
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
        ], keep_recent_chars=100))


class SummaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_summary_is_redacted(self):
        class Runtime:
            async def chat_llm(self, **kwargs):
                return ChatResponse(text="deploy key token=sk-abcdefghijklmnop done")

        summary = await summarize(Runtime(), "a", messages()[1:4], "")
        self.assertIn("[REDACTED]", summary)
        self.assertNotIn("sk-abcdefghijklmnop", summary)

    async def test_summary_failure_returns_none(self):
        class Runtime:
            async def chat_llm(self, **kwargs):
                raise RuntimeError("model down")

        self.assertIsNone(await summarize(Runtime(), "a", messages()[1:4], ""))


class NativeCompactionTests(unittest.IsolatedAsyncioTestCase):
    def loop(self, runtime, **config):
        return NativeLoop(
            runtime, "agent-1", "system prompt", [],
            NativeLoopConfig(compaction=True, **config),
        )

    async def test_native_loop_compacts_and_emits_an_event(self):
        class Runtime:
            async def chat_llm(self, **kwargs):
                return ChatResponse(text="summarised decisions and paths")

            async def stream_chat(self, **kwargs):
                yield {"type": "done", "response": ChatResponse(text="ok")}

        loop = self.loop(Runtime(), max_prompt_chars=1200,
                         keep_recent_tokens=100, max_summary_tokens=100)
        loop._messages = [
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "q1 " + "x" * 700},
            {"role": "assistant", "content": "a1 " + "y" * 700},
            {"role": "assistant", "content": "a2 " + "z" * 700},
            {"role": "user", "content": "latest"},
            {"role": "assistant", "content": "recent"},
        ]
        events = []
        loop.on_event = events.append
        await loop._maybe_compact()
        self.assertTrue(is_summary(loop._messages[1]))
        self.assertIn("summarised decisions", loop._messages[1]["content"])
        self.assertTrue(any(e["type"] == "compaction" for e in events))

    async def test_failed_summary_leaves_the_messages_alone(self):
        class Runtime:
            async def chat_llm(self, **kwargs):
                raise RuntimeError("nope")

        loop = self.loop(Runtime(), max_prompt_chars=1200)
        loop._messages = [
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "q " + "x" * 900},
            {"role": "assistant", "content": "a " + "y" * 900},
            {"role": "assistant", "content": "b " + "z" * 900},
            {"role": "user", "content": "latest"},
            {"role": "assistant", "content": "recent"},
        ]
        before = [dict(m) for m in loop._messages]
        await loop._maybe_compact()
        self.assertEqual(loop._messages, before)

    async def test_truncation_preserves_a_summary(self):
        loop = self.loop(type("R", (), {})(), max_prompt_chars=100)
        loop._messages = [
            {"role": "system", "content": "system prompt"},
            {"role": "system", "content": f"{SUMMARY_PREFIX}\nkept summary"},
            {"role": "user", "content": "old " + "x" * 300},
            {"role": "user", "content": "latest"},
            {"role": "assistant", "content": "recent"},
        ]
        loop._compact()
        self.assertTrue(is_summary(loop._messages[1]))
        self.assertEqual(loop._messages[1]["content"], f"{SUMMARY_PREFIX}\nkept summary")

    async def test_truncation_never_deletes_the_current_turn(self):
        loop = self.loop(type("R", (), {})(), max_prompt_chars=1500,
                         old_tool_chars=200, keep_recent_tools=2)
        note = {"role": "user", "content": "Tool step limit reached. Do NOT call tools."}
        loop._final_note = note
        loop._messages = [
            {"role": "system", "content": "system prompt " + "s" * 100},
            {"role": "user", "content": "first question " + "x" * 400},
            {"role": "assistant", "content": "working", "tool_calls": [{
                "id": "1", "type": "function",
                "function": {"name": "workspace.sandbox",
                             "arguments": {"command": "a" * 1200}}}]},
            {"role": "tool", "content": "ERROR invalid " + "e" * 800},
            {"role": "user", "content": "verify the code"},
            {"role": "assistant", "content": "", "tool_calls": [{
                "id": "2", "type": "function",
                "function": {"name": "workspace.sandbox",
                             "arguments": {"command": "b" * 1200,
                                           "operation": "run"}}}]},
            {"role": "tool", "content": "All tests passed " + "t" * 800},
            note,
        ]
        before = len(loop._messages)
        loop._compact()
        contents = [m.get("content") for m in loop._messages]
        self.assertIn("verify the code", contents)
        self.assertTrue(any(
            m.get("role") == "tool" and "All tests passed" in str(m.get("content"))
            for m in loop._messages))
        self.assertIs(loop._messages[-1], note)
        self.assertLess(len(loop._messages), before)

    async def test_summary_compaction_never_summarises_the_current_turn(self):
        class Runtime:
            async def chat_llm(self, **kwargs):
                return ChatResponse(text="earlier work summary")

        loop = self.loop(Runtime(), max_prompt_chars=1200,
                         keep_recent_tokens=100, max_summary_tokens=100)
        note = {"role": "user", "content": "Tool step limit reached. Do NOT call tools."}
        loop._final_note = note
        loop._messages = [
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "old question one " + "x" * 700},
            {"role": "assistant", "content": "old answer one " + "y" * 700},
            {"role": "user", "content": "old question two " + "z" * 700},
            {"role": "assistant", "content": "old answer two " + "w" * 700},
            {"role": "user", "content": "verify the code"},
            {"role": "assistant", "content": "", "tool_calls": [{
                "id": "1", "type": "function",
                "function": {"name": "workspace.sandbox",
                             "arguments": {"command": "run tests",
                                           "operation": "run"}}}]},
            {"role": "tool", "content": "All tests passed"},
            note,
        ]
        await loop._maybe_compact()
        contents = [m.get("content") for m in loop._messages]
        self.assertIn("verify the code", contents)
        self.assertTrue(any(
            m.get("role") == "tool" and "All tests passed" in str(m.get("content"))
            for m in loop._messages))
        self.assertIs(loop._messages[-1], note)
        self.assertTrue(is_summary(loop._messages[1]))

    def test_compact_tool_call_arguments_is_bounded_and_idempotent(self):
        args = {"command": "x" * 5000, "operation": "run"}
        compacted = compact_tool_call_arguments(args)
        self.assertEqual(compacted,
                         {TOOL_CALL_COMPACTED: "arguments omitted"})
        self.assertEqual(compact_tool_call_arguments(compacted), compacted)

    async def test_truncation_compacts_old_arguments_before_deleting_history(self):
        loop = self.loop(type("R", (), {})(), max_prompt_chars=2500,
                         old_tool_chars=200, keep_recent_tools=1)
        note = {"role": "user", "content": "Tool step limit reached. Do NOT call tools."}
        loop._final_note = note
        loop._messages = [
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "old question"},
            {"role": "assistant", "content": "", "tool_calls": [{
                "id": "old", "type": "function",
                "function": {"name": "fake.run",
                             "arguments": {"command": "a" * 1200}}}]},
            {"role": "tool", "content": "old result"},
            {"role": "user", "content": "verify the code"},
            {"role": "assistant", "content": "", "tool_calls": [{
                "id": "new", "type": "function",
                "function": {"name": "fake.run",
                             "arguments": {"command": "b" * 1200,
                                           "operation": "run"}}}]},
            {"role": "tool", "content": "All tests passed"},
            note,
        ]
        loop._compact()
        contents = [m.get("content") for m in loop._messages]
        self.assertIn("old question", contents)
        old_call = loop._messages[2]["tool_calls"][0]
        new_call = loop._messages[5]["tool_calls"][0]
        self.assertEqual(old_call["id"], "old")
        self.assertEqual(old_call["function"]["name"], "fake.run")
        self.assertEqual(old_call["function"]["arguments"],
                         {TOOL_CALL_COMPACTED: "arguments omitted"})
        self.assertEqual(new_call["function"]["arguments"],
                         {"command": "b" * 1200, "operation": "run"})
        self.assertIn("verify the code", contents)
        self.assertTrue(any(
            m.get("role") == "tool" and "All tests passed" in str(m.get("content"))
            for m in loop._messages))

    async def test_truncation_compacts_oldest_calls_first_and_stops_at_budget(self):
        loop = self.loop(type("R", (), {})(), max_prompt_chars=1_000_000,
                         old_tool_chars=200, keep_recent_tools=1)
        note = {"role": "user", "content": "Tool step limit reached. Do NOT call tools."}
        loop._final_note = note
        calls = []
        for index, marker in enumerate(("a", "b", "c"), start=1):
            calls.extend([
                {"role": "assistant", "content": "", "tool_calls": [{
                    "id": str(index), "type": "function",
                    "function": {"name": "fake.run",
                                 "arguments": {"command": marker * 1000}}}]},
                {"role": "tool", "content": f"result {index}"},
            ])
        loop._messages = [
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "verify the code"},
            *calls,
            note,
        ]
        full = loop._size()
        first_call = loop._messages[2]["tool_calls"][0]
        before = len(json.dumps(first_call, default=str))
        compacted_call = {
            **first_call,
            "function": {
                **first_call["function"],
                "arguments": compact_tool_call_arguments(
                    first_call["function"]["arguments"]),
            },
        }
        saved = before - len(json.dumps(compacted_call, default=str))
        loop.cfg.max_prompt_chars = full - saved + 1
        loop._compact()
        arguments = [
            message["tool_calls"][0]["function"]["arguments"]
            for message in loop._messages
            if message.get("tool_calls")
        ]
        self.assertEqual(arguments[0],
                         {TOOL_CALL_COMPACTED: "arguments omitted"})
        self.assertEqual(arguments[1], {"command": "b" * 1000})
        self.assertEqual(arguments[2], {"command": "c" * 1000})
        self.assertIn("verify the code",
                      [m.get("content") for m in loop._messages])

    async def test_truncation_compacts_recent_arguments_when_needed(self):
        loop = self.loop(type("R", (), {})(), max_prompt_chars=2500,
                         old_tool_chars=200, keep_recent_tools=1)
        note = {"role": "user", "content": "Tool step limit reached. Do NOT call tools."}
        loop._final_note = note
        loop._messages = [
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "verify the code"},
            {"role": "assistant", "content": "", "tool_calls": [{
                "id": "new", "type": "function",
                "function": {"name": "workspace.sandbox",
                             "arguments": {"command": "b" * 3000,
                                           "operation": "run"}}}]},
            {"role": "tool", "content": "All tests passed"},
            note,
        ]
        loop._compact()
        call = loop._messages[2]["tool_calls"][0]
        self.assertEqual(call["function"]["arguments"],
                         {TOOL_CALL_COMPACTED: "arguments omitted"})
        self.assertIn("verify the code",
                      [m.get("content") for m in loop._messages])
        self.assertTrue(any(
            m.get("role") == "tool" and "All tests passed" in str(m.get("content"))
            for m in loop._messages))
        self.assertIs(loop._messages[-1], note)

    def test_compaction_does_not_grow_small_arguments(self):
        loop = self.loop(type("R", (), {})(), max_prompt_chars=100)
        loop._messages = [
            {"role": "assistant", "content": "", "tool_calls": [{
                "id": "1", "type": "function",
                "function": {"name": "fake.run", "arguments": {"a": 1}}}]},
        ]
        before = loop._size()
        saved = loop._compact_call_arguments(0, 0)
        self.assertEqual(saved, 0)
        self.assertEqual(
            loop._messages[0]["tool_calls"][0]["function"]["arguments"],
            {"a": 1})
        self.assertEqual(loop._size(), before)

    async def test_run_keeps_tool_evidence_at_the_forced_final_step(self):
        captured = []

        class Runtime:
            async def chat_llm(self, **kwargs):
                captured.append([dict(message) for message in kwargs["messages"]])
                if len(captured) == 1:
                    return ChatResponse(text="", tool_calls=[ToolCall(
                        name="fake.run",
                        arguments={"command": "run the tests " + "x" * 1200},
                    )])
                return ChatResponse(text="final answer")

        async def fake_tool(params):
            return "All tests passed " + "t" * 800

        loop = NativeLoop(
            Runtime(), "agent-1", "system prompt", [],
            NativeLoopConfig(streaming=False, compaction=False,
                             max_steps=2, max_prompt_chars=1500,
                             old_tool_chars=200, keep_recent_tools=2),
            extra_tools={"fake.run": fake_tool},
            extra_specs=[{
                "name": "fake.run",
                "description": "Run a command.",
                "parameters": {
                    "type": "object",
                    "properties": {"command": {"type": "string"}},
                    "required": ["command"],
                },
            }],
        )
        result = await loop.run("verify the code", history=[
            {"role": "user", "content": "old question " + "q" * 400},
            {"role": "assistant", "content": "old answer " + "a" * 700},
            {"role": "user", "content": "another question " + "b" * 400},
            {"role": "assistant", "content": "another answer " + "c" * 700},
        ])
        self.assertEqual(result.text, "final answer")
        final_messages = captured[-1]
        contents = [message.get("content") for message in final_messages]
        self.assertIn("verify the code", contents)
        self.assertTrue(any(
            message.get("role") == "tool"
            and "All tests passed" in str(message.get("content"))
            for message in final_messages))
        self.assertEqual(final_messages[-1]["role"], "user")
        self.assertIn("Tool step limit reached", final_messages[-1]["content"])


if __name__ == "__main__":
    unittest.main()
