"""Deterministic, dependency-free tool-use benchmark scenarios.

The scenarios exercise the native agent loop rather than a particular model:
scripted chat turns stand in for an LLM, and scripted tools stand in for the
device, database, RAG and web backends. This makes the benchmark reproducible
in CI and lets ``scripts/benchmark.py`` compare loop behaviour across releases.
The same script also supports live runs against a real model.
"""
from __future__ import annotations

import asyncio
import inspect
import itertools
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from vira.agent.native_loop import NativeLoop, NativeLoopConfig
from vira.integrations.llm.contracts import ChatResponse, ToolCall


def _spec(name: str, description: str, props: Optional[Dict[str, Any]] = None,
          required: Optional[List[str]] = None) -> Dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": props or {},
            "required": required or [],
        },
        "side_effects": "read",
        "actions": ["read"],
    }


TOOLS = [
    _spec("vira.insights", "Summarize device usage, focus and wellbeing.",
          {"days": {"type": "integer"}}),
    _spec("database.query", "Run one read-only SELECT against the VIRA database.",
          {"sql": {"type": "string"}}, ["sql"]),
    _spec("knowledge.search", "Search saved knowledge and documents.",
          {"query": {"type": "string"}}, ["query"]),
    _spec("web.search", "Search the web for current information.",
          {"query": {"type": "string"}}, ["query"]),
    _spec("web.browse", "Open a URL and read its text.",
          {"url": {"type": "string"}}, ["url"]),
]

_CALL_IDS = itertools.count(1)


def call(name: str, **arguments: Any) -> ChatResponse:
    """One scripted assistant turn that requests a native tool call."""
    return ChatResponse(tool_calls=[ToolCall(
        id=f"call-{next(_CALL_IDS)}", name=name, arguments=arguments)])


class ScriptedRuntime:
    """Minimal AgentRuntime stand-in: turns and tools are pre-scripted."""

    def __init__(self, turns: List[ChatResponse],
                 tool: Optional[Callable[[str, Dict[str, Any]], Any]] = None):
        self.turns = list(turns)
        self.tool = tool or (lambda name, params: "ok")
        self.calls: List[tuple] = []
        self.messages: List[List[Dict[str, Any]]] = []

    async def chat_llm(self, agent_id: str, messages: List[Dict[str, Any]],
                       tools=None, **kwargs):
        self.messages.append(messages)
        if not self.turns:
            raise RuntimeError("scripted turns exhausted")
        return self.turns.pop(0)

    async def use_tool(self, agent_id: str, name: str, **kwargs):
        self.calls.append((name, kwargs))
        result = self.tool(name, kwargs)
        return await result if inspect.isawaitable(result) else result


@dataclass
class ScenarioResult:
    name: str
    category: str
    passed: bool
    detail: str
    tool_calls: List[str] = field(default_factory=list)
    steps: int = 0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "category": self.category,
            "passed": self.passed,
            "detail": self.detail,
            "tool_calls": self.tool_calls,
            "steps": self.steps,
        }


def _run_loop(turns: List[ChatResponse], tool=None, **config) -> "tuple[Any, ScriptedRuntime]":
    runtime = ScriptedRuntime(turns, tool)
    loop = NativeLoop(
        runtime, "benchmark", "You are a benchmark agent.", TOOLS,
        NativeLoopConfig(max_steps=6, streaming=False, compaction=False, **config),
    )
    result = asyncio.run(loop.run("benchmark question", user_id=1))
    return result, runtime


def _result(name: str, category: str, passed: bool, detail: str,
            runtime: ScriptedRuntime, result: Any) -> ScenarioResult:
    return ScenarioResult(
        name=name,
        category=category,
        passed=passed,
        detail=detail,
        tool_calls=[call[0] for call in runtime.calls],
        steps=len(getattr(result, "steps", []) or []),
    )


def scenario_device_question() -> ScenarioResult:
    result, runtime = _run_loop([
        call("vira__insights", days=7),
        ChatResponse(text="You used 3.5 hours per day across 2 devices this week."),
    ], lambda name, params: "weekly focus: 3.5h/day across 2 devices")
    ok = ("vira.insights" in [call[0] for call in runtime.calls]
          and "3.5 hours" in result.text)
    return _result("device_question", "device", ok,
                   "Asked for a device summary and answered from the insights tool.",
                   runtime, result)


def scenario_database_question() -> ScenarioResult:
    result, runtime = _run_loop([
        call("database__query", sql="SELECT COUNT(*) AS n FROM devices"),
        ChatResponse(text="There are 4 devices connected to the server."),
    ], lambda name, params: '[{"n": 4}]')
    ok = ("database.query" in [call[0] for call in runtime.calls]
          and "4 devices" in result.text)
    return _result("database_question", "database", ok,
                   "Used the read-only SQL tool and answered from its row set.",
                   runtime, result)


def scenario_rag_question() -> ScenarioResult:
    result, runtime = _run_loop([
        call("knowledge__search", query="project deadline"),
        ChatResponse(text="The project deadline in your notes is 12 December."),
    ], lambda name, params: "Note: project deadline is 12 December.")
    ok = ("knowledge.search" in [call[0] for call in runtime.calls]
          and "12 December" in result.text)
    return _result("rag_question", "rag", ok,
                   "Retrieved a note with RAG before answering.",
                   runtime, result)


def scenario_web_failure_recovery() -> ScenarioResult:
    def tool(name: str, params: Dict[str, Any]) -> str:
        if name == "web.search":
            raise RuntimeError("search backend timed out")
        if name == "web.browse" and params.get("url") == "https://example.com":
            return "Example page: today is a benchmark day."
        return "ok"

    result, runtime = _run_loop([
        call("web__search", query="today"),
        call("web__browse", url="https://example.com"),
        ChatResponse(text="According to example.com, today is a benchmark day."),
    ], tool)
    calls = [call[0] for call in runtime.calls]
    ok = ("web.search" in calls
          and "web.browse" in calls
          and "benchmark day" in result.text)
    return _result("web_failure_recovery", "web", ok,
                   "Recovered from a failed search by browsing a result.",
                   runtime, result)


def scenario_repeated_call() -> ScenarioResult:
    result, runtime = _run_loop([
        call("vira__insights", days=7),
        call("vira__insights", days=7),
        call("vira__insights", days=30),
        ChatResponse(text="Thirty-day summary: focus is stable."),
    ], lambda name, params: f"summary for {params.get('days')} days")
    calls = [call[0] for call in runtime.calls]
    # The identical second call must be blocked; the changed call is allowed.
    ok = (calls.count("vira.insights") == 2
          and runtime.calls[-1][1].get("days") == 30
          and result.stopped == "final")
    return _result("repeated_call_guard", "robustness", ok,
                   "Blocked an identical repeat and accepted a changed call.",
                   runtime, result)


def scenario_parallel_calls() -> ScenarioResult:
    result, runtime = _run_loop([
        ChatResponse(tool_calls=[
            ToolCall(id="a", name="vira__insights", arguments={"days": 1}),
            ToolCall(id="b", name="vira__insights", arguments={"days": 2}),
        ]),
        ChatResponse(text="Compared one-day and two-day summaries."),
    ], lambda name, params: f"summary for {params.get('days')} days")
    ok = ([(name, params.get("days")) for name, params in runtime.calls]
          == [("vira.insights", 1), ("vira.insights", 2)]
          and all(step.ok for step in result.steps)
          and result.stopped == "final")
    return _result("parallel_tool_calls", "robustness", ok,
                   "Ran two independent tool calls from one assistant turn.",
                   runtime, result)


def scenario_unknown_tool() -> ScenarioResult:
    result, runtime = _run_loop([
        call("ghost_tool"),
        call("vira__insights", days=1),
        ChatResponse(text="Today's summary is ready."),
    ], lambda name, params: "today: 2 devices")
    ok = (any(not step.ok and "not an available tool" in step.observation
              for step in result.steps)
          and "vira.insights" in [call[0] for call in runtime.calls]
          and result.stopped == "final")
    return _result("unknown_tool_recovery", "robustness", ok,
                   "Rejected an invented tool and picked a real one.",
                   runtime, result)


SCENARIOS = [
    scenario_device_question,
    scenario_database_question,
    scenario_rag_question,
    scenario_web_failure_recovery,
    scenario_repeated_call,
    scenario_parallel_calls,
    scenario_unknown_tool,
]


def run_offline() -> List[ScenarioResult]:
    """Run every deterministic scenario and return its result."""
    return [scenario() for scenario in SCENARIOS]


if __name__ == "__main__":
    results = run_offline()
    for item in results:
        print(f"{'PASS' if item.passed else 'FAIL'} {item.category:<12} {item.name}: {item.detail}")
