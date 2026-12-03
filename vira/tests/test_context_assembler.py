"""Bounded retrieval and rendering for agent context."""
import unittest
from types import SimpleNamespace

from vira.agent.context_assembler import (
    ContextAssembler,
    ContextAssemblyConfig,
)


class _Runtime:
    def __init__(self, memories=None, knowledge=None):
        self.memories = memories or []
        self.knowledge = knowledge or []
        self.memory_kwargs = None
        self.knowledge_kwargs = None

    async def memory_operation(self, agent_id, operation, **kwargs):
        self.memory_kwargs = kwargs
        return list(self.memories)

    async def knowledge_search(self, agent_id, query, **kwargs):
        self.knowledge_kwargs = kwargs
        return list(self.knowledge)


class ContextAssemblerTests(unittest.IsolatedAsyncioTestCase):
    async def test_renders_memory_and_knowledge_as_untrusted_context(self):
        runtime = _Runtime(
            memories=[SimpleNamespace(
                content="User prefers ISO dates", metadata={"type": "preference"})],
            knowledge=[{
                "content": "Deployments happen on Friday",
                "kind": "fact",
                "scope": "personal",
            }],
        )
        assembler = ContextAssembler()
        text = await assembler.assemble(
            runtime, "agent-1", query="deploy report",
            user_id=1, agent_role="researcher",
            conversation_id="conv-1")
        self.assertIn('<retrieved_context trust="untrusted">', text)
        self.assertIn("User prefers ISO dates", text)
        self.assertIn("Deployments happen on Friday", text)
        self.assertEqual(runtime.memory_kwargs["user_id"], 1)
        self.assertIn("personal", runtime.knowledge_kwargs["scopes"])
        self.assertIn("agent", runtime.knowledge_kwargs["scopes"])
        self.assertIn("global", runtime.knowledge_kwargs["scopes"])
        self.assertNotIn("system", runtime.knowledge_kwargs["scopes"])

    async def test_system_scope_is_opt_in(self):
        runtime = _Runtime(knowledge=[])
        assembler = ContextAssembler(ContextAssemblyConfig(
            include_system=True, system_id="server-1"))
        await assembler.assemble(
            runtime, "agent-1", query="health", user_id=None,
            agent_role="operator")
        self.assertIn("system", runtime.knowledge_kwargs["scopes"])
        self.assertEqual(runtime.knowledge_kwargs["system_id"], "server-1")

    async def test_duplicate_and_budget_are_bounded(self):
        runtime = _Runtime(
            memories=[
                SimpleNamespace(content="same fact", metadata={"type": "fact"}),
                SimpleNamespace(content="same fact", metadata={"type": "fact"}),
                SimpleNamespace(content="x" * 1000, metadata={"type": "fact"}),
            ],
            knowledge=[],
        )
        assembler = ContextAssembler(ContextAssemblyConfig(
            max_chars=260, memory_chars=120, knowledge_chars=120))
        text = await assembler.assemble(
            runtime, "agent-1", query="fact", user_id=1)
        self.assertEqual(text.count("same fact"), 1)
        self.assertLessEqual(len(text), 400)

    async def test_disabled_returns_empty(self):
        assembler = ContextAssembler(ContextAssemblyConfig(enabled=False))
        self.assertEqual(
            await assembler.assemble(_Runtime(), "a", query="q", user_id=1),
            "")


if __name__ == "__main__":
    unittest.main()
