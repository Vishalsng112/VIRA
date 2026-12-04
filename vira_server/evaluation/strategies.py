"""Deterministic strategy evaluation and comparable metrics."""

from __future__ import annotations

import json
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from vira_server import __version__
from vira_server.agent.contracts import (
    AgentDefinitionCreate,
    RunEvent,
    RunStatus,
    TaskRequest,
)
from vira_server.agent.runtime import AgentRuntime
from vira_server.agent.service import AgentService
from vira_server.agent.store import AgentStore
from vira_server.operations.persistence import (
    apply_migrations,
    build_ownership_registry,
    database_from_settings,
)
from vira_server.core.contracts import StrictModel
from vira_server.identity.contracts import UserPrincipal
from vira_server.integrations.contracts import LLMRequest, LLMResponse
from vira_server.platform.clock import iso_now
from vira_server.platform.settings import ServerSettings
from vira_server.security.contracts import PolicyRule
from vira_server.security.policy import PolicyEngine
from vira_server.security.service import SecurityService
from vira_server.security.store import ApprovalStore, GrantStore
from vira_server.tools.executor import ToolExecutor
from vira_server.tools.packs import build_builtin_registry
from vira_server.tools.store import ToolCallStore


class RunSample(StrictModel):
    """Metrics for one deterministic strategy case."""

    case: str
    strategy: str
    succeeded: bool = False
    steps: int = 0
    tool_calls: int = 0
    tool_failures: int = 0
    retries: int = 0
    reviews: int = 0
    reviews_passed: int = 0
    latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0


class StrategyReport(StrictModel):
    """Aggregate metrics for one strategy."""

    strategy: str
    cases: int = 0
    succeeded: int = 0
    success_rate: float = 0.0
    steps: int = 0
    tool_calls: int = 0
    tool_failures: int = 0
    retries: int = 0
    reviews: int = 0
    reviews_passed: int = 0
    review_pass_rate: float = 0.0
    latency_ms: float = 0.0
    total_latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class StrategyEvaluationReport(StrictModel):
    """Comparable report for all evaluated strategies."""

    version: str = __version__
    generated_at: str = ""
    strategies: tuple[StrategyReport, ...] = ()
    samples: tuple[RunSample, ...] = ()

    @property
    def ok(self) -> bool:
        return bool(self.strategies) and all(
            report.cases > 0 for report in self.strategies
        )

    def as_dict(self) -> dict:
        return {
            "version": self.version,
            "generated_at": self.generated_at,
            "ok": self.ok,
            "strategies": [
                report.model_dump(mode="json") for report in self.strategies
            ],
            "samples": [
                sample.model_dump(mode="json") for sample in self.samples
            ],
        }

    def markdown(self) -> str:
        lines = [
            "# Strategy evaluation",
            "",
            f"Generated: {self.generated_at} · VIRA `{self.version}`",
            "",
            "Deterministic, model-free cases for every registered strategy.",
            "",
            "| Strategy | Cases | Success | Steps | Calls | Failures | "
            "Retries | Review | Latency | Tokens | Cost |",
            "|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for report in self.strategies:
            review = (
                f"{report.review_pass_rate:.0%}"
                if report.reviews else "—"
            )
            lines.append(
                f"| {report.strategy} | {report.cases} "
                f"| {report.success_rate:.0%} | {report.steps} "
                f"| {report.tool_calls} | {report.tool_failures} "
                f"| {report.retries} | {review} "
                f"| {report.latency_ms:.1f} ms "
                f"| {report.input_tokens + report.output_tokens} "
                f"| ${report.cost_usd:.6f} |"
            )
        lines += [
            "",
            "Success is the completed-run rate. Review is the pass rate of "
            "recorded reviews. Latency is the per-case mean.",
            "",
        ]
        return "\n".join(lines)


@dataclass(frozen=True)
class CaseDefinition:
    """One deterministic case with its scripted model responses."""

    name: str
    strategy: str
    message: str
    responses: tuple[LLMResponse, ...]
    max_steps: int = 5


class ScriptedProvider:
    """Provider that replays fixed responses and reports token usage."""

    def __init__(self, responses: Iterable[LLMResponse]) -> None:
        self.responses = list(responses)

    async def chat(self, request: LLMRequest) -> LLMResponse:
        if self.responses:
            return self.responses.pop(0)
        return LLMResponse(text="deterministic fallback", model="eval")


def _response(
    text: str,
    *,
    tool_calls: list[dict] | None = None,
    input_tokens: int = 16,
    output_tokens: int | None = None,
) -> LLMResponse:
    return LLMResponse(
        text=text,
        model="eval",
        tool_calls=tool_calls or [],
        input_tokens=input_tokens,
        output_tokens=(
            output_tokens if output_tokens is not None
            else max(1, len(text) // 4)
        ),
    )


def default_cases(strategy: str) -> tuple[CaseDefinition, ...]:
    """Return fixed cases for a registered strategy."""

    if strategy == "direct":
        return (
            CaseDefinition(
                "direct_answer",
                strategy,
                "Answer directly.",
                (_response("direct answer"),),
                max_steps=2,
            ),
        )
    if strategy == "react":
        return (
            CaseDefinition(
                "react_tool_then_answer",
                strategy,
                "Echo a value, then answer.",
                (
                    _response("", tool_calls=[{
                        "id": "echo-1",
                        "name": "core.echo",
                        "arguments": {"text": "hello"},
                    }]),
                    _response("tool answer"),
                ),
                max_steps=4,
            ),
        )
    if strategy == "plan_execute":
        plan = json.dumps({
            "goal": "Two-step deterministic plan",
            "steps": [
                {"step_id": "step-1", "goal": "Prepare the result"},
                {"step_id": "step-2", "goal": "Return the final result"},
            ],
        })
        return (
            CaseDefinition(
                "plan_two_steps",
                strategy,
                "Plan and execute two steps.",
                (
                    _response(plan),
                    _response("step one result"),
                    _response("final planned answer"),
                ),
                max_steps=5,
            ),
        )
    if strategy == "review":
        fail = json.dumps({
            "passed": False,
            "issues": ["missing evidence"],
            "required_fixes": ["cite the evidence"],
            "summary": "needs repair",
        })
        passed = json.dumps({
            "passed": True,
            "issues": [],
            "required_fixes": [],
            "summary": "accepted",
        })
        return (
            CaseDefinition(
                "review_passes",
                strategy,
                "Answer with evidence.",
                (_response("supported answer"), _response(passed)),
                max_steps=4,
            ),
            CaseDefinition(
                "review_repairs_once",
                strategy,
                "Repair a rejected answer.",
                (
                    _response("draft answer"),
                    _response(fail),
                    _response("repaired answer"),
                    _response(passed),
                ),
                max_steps=4,
            ),
        )
    if strategy == "reflexion":
        reflection = json.dumps({
            "failure": "empty answer",
            "lesson": "produce a complete answer",
        })
        return (
            CaseDefinition(
                "reflexion_recovers",
                strategy,
                "Recover from an empty answer.",
                (
                    _response(""),
                    _response(reflection),
                    _response("recovered answer"),
                ),
                max_steps=4,
            ),
            CaseDefinition(
                "reflexion_fails_after_retry",
                strategy,
                "Remain empty after one retry.",
                (
                    _response(""),
                    _response(reflection),
                    _response(""),
                ),
                max_steps=4,
            ),
        )
    if strategy == "supervisor":
        return (
            CaseDefinition(
                "supervisor_merges_subagent",
                strategy,
                "alpha specialist",
                (
                    _response("alpha result"),
                    _response("merged alpha result"),
                ),
                max_steps=6,
            ),
        )
    raise ValueError(f"no evaluation case for strategy: {strategy}")


def sample_from_events(
    case: str,
    strategy: str,
    status: RunStatus | str,
    events: Sequence[RunEvent],
    *,
    latency_ms: float = 0.0,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
) -> RunSample:
    """Derive metrics for one run from its persisted events."""

    status_value = status.value if isinstance(status, RunStatus) else status
    model_calls = [event for event in events if event.event_type == "llm.response"]
    tool_events = [event for event in events if event.event_type == "tool.call"]
    review_events = [
        event for event in events if event.event_type == "run.review"
    ]
    retries = sum(
        1 for event in events
        if event.event_type in {"run.replan", "run.reflection"}
    )
    retries += sum(
        1 for event in review_events
        if int(event.payload.get("attempt", 1) or 1) > 1
    )
    if input_tokens is None:
        input_tokens = sum(
            int(event.payload.get("input_tokens", 0) or 0)
            for event in model_calls
        )
    if output_tokens is None:
        output_tokens = sum(
            int(event.payload.get("output_tokens", 0) or 0)
            for event in model_calls
        )
    return RunSample(
        case=case,
        strategy=strategy,
        succeeded=status_value == RunStatus.SUCCEEDED.value,
        steps=len(model_calls),
        tool_calls=len(tool_events),
        tool_failures=sum(
            1 for event in tool_events
            if event.payload.get("ok") is False
            or bool(event.payload.get("error"))
        ),
        retries=retries,
        reviews=len(review_events),
        reviews_passed=sum(
            1 for event in review_events if event.payload.get("passed")
        ),
        latency_ms=round(latency_ms, 3),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


def build_report(
    strategy: str,
    samples: Sequence[RunSample],
    *,
    input_cost_per_1m: float = 0.0,
    output_cost_per_1m: float = 0.0,
) -> StrategyReport:
    """Aggregate per-case samples into one strategy report."""

    cases = len(samples)
    succeeded = sum(1 for sample in samples if sample.succeeded)
    reviews = sum(sample.reviews for sample in samples)
    reviews_passed = sum(sample.reviews_passed for sample in samples)
    input_tokens = sum(sample.input_tokens for sample in samples)
    output_tokens = sum(sample.output_tokens for sample in samples)
    total_latency = sum(sample.latency_ms for sample in samples)
    cost = (
        input_tokens / 1_000_000 * input_cost_per_1m
        + output_tokens / 1_000_000 * output_cost_per_1m
    )
    return StrategyReport(
        strategy=strategy,
        cases=cases,
        succeeded=succeeded,
        success_rate=round(succeeded / cases, 4) if cases else 0.0,
        steps=sum(sample.steps for sample in samples),
        tool_calls=sum(sample.tool_calls for sample in samples),
        tool_failures=sum(sample.tool_failures for sample in samples),
        retries=sum(sample.retries for sample in samples),
        reviews=reviews,
        reviews_passed=reviews_passed,
        review_pass_rate=(
            round(reviews_passed / reviews, 4) if reviews else 0.0
        ),
        latency_ms=round(total_latency / cases, 3) if cases else 0.0,
        total_latency_ms=round(total_latency, 3),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=round(cost, 8),
    )


class EvaluationHarness:
    """Runs the deterministic suite against the real runtime and executor."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self._temporary = None
        if data_dir is None:
            self._temporary = tempfile.TemporaryDirectory()
            data_dir = Path(self._temporary.name)
        self.settings = ServerSettings(data_dir=data_dir)
        apply_migrations(self.settings)
        database = database_from_settings(self.settings)
        ownership = build_ownership_registry()
        security = SecurityService(
            PolicyEngine((
                PolicyRule(
                    rule_id="allow-core",
                    effect="allow",
                    capability="tool.execute",
                    resource_pattern="core.*",
                ),
            )),
            ApprovalStore(database, ownership),
            GrantStore(database, ownership),
        )
        self.store = AgentStore(database, ownership)
        tools = ToolExecutor(
            build_builtin_registry(),
            security,
            ToolCallStore(database, ownership),
        )
        self.runtime = AgentRuntime(
            self.store,
            tools,
            ScriptedProvider(()),
            settings=self.settings,
        )
        self.agents = AgentService(self.store, self.runtime, self.settings)
        self.principal = UserPrincipal(
            user_id=1,
            public_id="evaluation",
            username="evaluation",
            roles=("admin",),
        )
        self.agents.list_definitions()
        self._create_agent(
            "eval-alpha",
            "Alpha specialist",
            "Return the alpha specialist result.",
            "react",
            max_steps=3,
        )

    def close(self) -> None:
        if self._temporary is not None:
            self._temporary.cleanup()
            self._temporary = None

    def __enter__(self) -> "EvaluationHarness":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _create_agent(
        self,
        name: str,
        description: str,
        prompt: str,
        strategy: str,
        max_steps: int = 5,
    ) -> None:
        if self.store.get_definition(name) is not None:
            return
        self.agents.create_agent(AgentDefinitionCreate(
            name=name,
            description=description,
            prompt=prompt,
            mode="subagent",
            strategy=strategy,
            max_steps=max_steps,
        ), user_id=1)

    def _agent_id(self, strategy: str) -> str:
        if strategy == "supervisor":
            return "supervisor"
        name = f"eval-{strategy}"
        self._create_agent(
            name,
            f"Deterministic strategy evaluation case for {strategy}",
            "Answer the evaluation request.",
            strategy,
            max_steps=6,
        )
        return name

    async def run_case(self, case: CaseDefinition) -> RunSample:
        self.runtime.provider = ScriptedProvider(case.responses)
        agent_id = self._agent_id(case.strategy)
        started = time.perf_counter()
        run = await self.agents.run(
            agent_id,
            TaskRequest(
                message=case.message,
                user_id=1,
                principal=self.principal,
            ),
        )
        elapsed_ms = (time.perf_counter() - started) * 1000
        events = self.agents.list_events(run.run_id)
        return sample_from_events(
            case.name,
            case.strategy,
            run.status,
            events,
            latency_ms=elapsed_ms,
        )

    async def evaluate(
        self,
        strategies: Sequence[str] | None = None,
        *,
        input_cost_per_1m: float = 0.0,
        output_cost_per_1m: float = 0.0,
    ) -> StrategyEvaluationReport:
        from vira_server.agent.strategies import STRATEGIES

        selected = tuple(strategies or STRATEGIES)
        samples: list[RunSample] = []
        reports: list[StrategyReport] = []
        for strategy in selected:
            case_samples = [
                await self.run_case(case)
                for case in default_cases(strategy)
            ]
            samples.extend(case_samples)
            reports.append(build_report(
                strategy,
                case_samples,
                input_cost_per_1m=input_cost_per_1m,
                output_cost_per_1m=output_cost_per_1m,
            ))
        return StrategyEvaluationReport(
            generated_at=iso_now(),
            strategies=tuple(reports),
            samples=tuple(samples),
        )


def run_all(
    strategies: Sequence[str] | None = None,
    *,
    data_dir: Path | None = None,
    input_cost_per_1m: float = 0.0,
    output_cost_per_1m: float = 0.0,
) -> StrategyEvaluationReport:
    """Convenience entry point used by ``scripts/evaluate.py``."""

    import asyncio

    harness = EvaluationHarness(data_dir)
    try:
        return asyncio.run(harness.evaluate(
            strategies,
            input_cost_per_1m=input_cost_per_1m,
            output_cost_per_1m=output_cost_per_1m,
        ))
    finally:
        harness.close()
