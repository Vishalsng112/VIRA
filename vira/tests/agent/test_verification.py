"""Build verification gate tests."""
import unittest
from types import SimpleNamespace

from vira.agent.loop_result import Step
from vira.agent.native_loop import NativeLoop, NativeLoopConfig
from vira.integrations.llm.contracts import ChatResponse, ToolCall


def _spec(name, actions, capabilities, side_effects="write"):
    return {
        "name": name,
        "description": name,
        "parameters": {"type": "object", "properties": {}},
        "actions": actions,
        "capabilities": capabilities,
        "side_effects": side_effects,
    }


SPECS = [
    _spec("workspace.write_file", ["write"], ["filesystem.write"]),
    _spec("workspace.edit_file", ["write"], ["filesystem.write"]),
    _spec("shell.run", ["execute"], ["process.execute"], "execute"),
    _spec("vira.verify", ["write"], ["verification.write"], "none"),
]


def _result(payload, text="ok"):
    return SimpleNamespace(
        content=[SimpleNamespace(text=text)],
        structured_content={"ok": True, "data": payload},
        is_error=False,
    )


class _Runtime:
    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = []

    async def chat_llm(self, **kwargs):
        return self.turns.pop(0)

    async def use_tool(self, agent_id, name, **kwargs):
        self.calls.append((name, kwargs))
        if name == "workspace.write_file":
            return _result({"path": "note.txt"})
        if name == "shell.run":
            return _result({
                "environment": "project", "workdir": ".",
                "command": ["tool", "test"], "exit_code": 0, "ok": True,
            })
        if name == "vira.verify":
            return _result({"payload": {
                "passed": True, "summary": "reviewed the output"}})
        return _result({})


def _call(name, **arguments):
    return ChatResponse(tool_calls=[ToolCall(
        id=f"c-{name}", name=name, arguments=arguments)])


def _loop(runtime, **config):
    return NativeLoop(
        runtime, "agent-1", "Build.", SPECS,
        NativeLoopConfig(
            streaming=False, max_steps=config.pop("max_steps", 8),
            verification="on_write", verification_retries=1, **config),
    )


class _RetryRuntime(_Runtime):
    def __init__(self, turns):
        super().__init__(turns)
        self.shell_calls = 0

    async def use_tool(self, agent_id, name, **kwargs):
        if name == "shell.run":
            self.shell_calls += 1
            exit_code = 1 if self.shell_calls == 1 else 0
            return _result({
                "ok": exit_code == 0, "environment": "project",
                "workdir": "app", "command": ["tool", "test"],
                "exit_code": exit_code,
            })
        if name == "workspace.edit_file":
            return _result({"path": "note.txt"})
        return await super().use_tool(agent_id, name, **kwargs)


class _FailingRuntime(_Runtime):
    async def use_tool(self, agent_id, name, **kwargs):
        if name == "shell.run":
            return _result({
                "ok": False, "environment": "project", "workdir": ".",
                "command": ["tool", "test"], "exit_code": 1,
                "stdout": "failure output",
            })
        return await super().use_tool(agent_id, name, **kwargs)


class VerificationGateTests(unittest.IsolatedAsyncioTestCase):
    async def test_write_without_verification_requests_it_then_completes(self):
        runtime = _Runtime([
            _call("workspace.write_file", path="note.txt", content="x"),
            ChatResponse(text="I am done."),
            _call("shell.run", environment="project", command=["tool", "test"]),
            ChatResponse(text="Verified."),
        ])
        result = await _loop(runtime).run("do work", user_id=7)
        self.assertEqual(result.text, "Verified.")
        self.assertEqual(result.stopped, "final")
        self.assertTrue(result.verification["complete"])
        self.assertEqual(len(result.verification["evidence"]), 1)
        self.assertEqual(runtime.calls[-1][0], "shell.run")

    async def test_unverified_write_cannot_finish_successfully(self):
        runtime = _Runtime([
            _call("workspace.write_file", path="note.txt", content="x"),
            ChatResponse(text="I am done."),
            ChatResponse(text="Still done."),
        ])
        result = await _loop(runtime).run("do work", user_id=7)
        self.assertEqual(result.stopped, "unverified")
        self.assertFalse(result.verification["complete"])
        self.assertIn("verification", result.text.lower())
        self.assertIn("Still done.", result.text)

    async def test_manual_verification_accepts_non_command_work(self):
        runtime = _Runtime([
            _call("workspace.write_file", path="report.md", content="x"),
            ChatResponse(text="draft"),
            _call("vira.verify", summary="checked the report",
                  checks=["read back the file"], passed=True),
            ChatResponse(text="Report ready."),
        ])
        result = await _loop(runtime).run("write report", user_id=7)
        self.assertEqual(result.text, "Report ready.")
        self.assertEqual(result.stopped, "final")
        self.assertEqual(result.verification["evidence"][0]["kind"], "manual")

    async def test_no_write_does_not_require_verification(self):
        runtime = _Runtime([ChatResponse(text="Research answer.")])
        result = await _loop(runtime).run("research", user_id=7)
        self.assertEqual(result.text, "Research answer.")
        self.assertEqual(result.stopped, "final")
        self.assertFalse(result.verification["required"])

    async def test_failed_shell_command_is_not_verification_evidence(self):
        runtime = _FailingRuntime([
            _call("workspace.write_file", path="note.txt", content="x"),
            _call("shell.run", environment="project", command=["tool", "test"]),
            ChatResponse(text="I am done."),
            ChatResponse(text="Still done."),
        ])
        result = await _loop(runtime).run("do work", user_id=7)
        self.assertEqual(result.stopped, "unverified")
        self.assertFalse(result.verification["complete"])

    async def test_manual_verification_cannot_override_failed_command(self):
        runtime = _FailingRuntime([
            _call("workspace.write_file", path="note.txt", content="x"),
            _call("shell.run", environment="project", command=["tool", "test"]),
            _call("vira.verify", summary="I checked it manually", passed=True),
            ChatResponse(text="I am done."),
            ChatResponse(text="Still done."),
        ])
        result = await _loop(runtime).run("do work", user_id=7)
        self.assertEqual(result.stopped, "unverified")
        self.assertFalse(result.verification["complete"])
        self.assertFalse(result.verification["last_command_ok"])

    async def test_repeated_identical_calls_stop_the_loop(self):
        runtime = _Runtime([
            _call("workspace.write_file", path="note.txt", content="x"),
            _call("workspace.write_file", path="note.txt", content="x"),
            _call("workspace.write_file", path="note.txt", content="x"),
            ChatResponse(text="done"),
        ])
        result = await _loop(runtime).run("do work", user_id=7)
        self.assertEqual(result.stopped, "repeat")
        self.assertIn("repeated", result.text.lower())

    async def test_verification_command_can_rerun_after_an_edit(self):
        runtime = _RetryRuntime([
            _call("workspace.write_file", path="note.txt", content="x"),
            _call("shell.run", environment="project", command=["tool", "test"]),
            _call("workspace.edit_file", path="note.txt",
                  old_string="x", new_string="y"),
            _call("shell.run", environment="project", command=["tool", "test"]),
            ChatResponse(text="Verified after the edit."),
        ])
        result = await _loop(runtime).run("do work", user_id=7)
        self.assertEqual(runtime.shell_calls, 2)
        self.assertEqual(result.stopped, "final")
        self.assertTrue(result.verification["complete"])

    async def test_verification_reserve_extends_the_work_budget(self):
        runtime = _Runtime([
            _call("workspace.write_file", path="a.txt", content="a"),
            _call("workspace.write_file", path="b.txt", content="b"),
            _call("shell.run", environment="project", command=["tool", "test"]),
            ChatResponse(text="Verified after the reserved step."),
        ])
        result = await _loop(runtime, max_steps=2).run("do work", user_id=7)
        self.assertEqual(result.stopped, "final")
        self.assertTrue(result.verification["complete"])
        self.assertIn("Verified", result.text)

    async def test_step_limit_without_verification_is_unverified(self):
        runtime = _Runtime([ChatResponse(text="Best effort answer.")])
        loop = _loop(runtime)
        loop._steps = [Step(
            "tool", "workspace.write_file", {}, "ok", ok=True, mutates=True)]
        loop._stopped = "max_steps"
        result = await loop._final("write the final answer")
        self.assertEqual(result.stopped, "unverified")
        self.assertFalse(result.verification["complete"])
        self.assertIn("incomplete", result.text.lower())


if __name__ == "__main__":
    unittest.main()
