"""Layer 4: summarised compaction."""
import unittest

from vira.agent.compaction import (
    SUMMARY_PREFIX,
    apply_plan,
    estimate_tokens,
    is_summary,
    merge_summary,
    plan_compaction,
    summarize,
    total_chars,
)
from vira.agent.native_loop import NativeLoop, NativeLoopConfig
from vira.llm.base import ChatResponse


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


if __name__ == "__main__":
    unittest.main()
