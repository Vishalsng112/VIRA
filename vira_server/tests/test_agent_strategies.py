"""Agent strategy registry and selection tests."""

from __future__ import annotations

import unittest

from vira_server.agent.contracts import AgentDefinition, RunEvent, RunStatus
from vira_server.evaluation.strategies import (
    RunSample,
    build_report,
    run_all,
    sample_from_events,
)
from vira_server.agent.strategies import (
    STRATEGIES,
    DirectStrategy,
    PlanExecuteStrategy,
    ReflexionStrategy,
    SupervisorStrategy,
    ReactStrategy,
    ReviewStrategy,
    normalize,
    resolve,
)


def definition(strategy: str, max_steps: int = 5) -> AgentDefinition:
    return AgentDefinition(
        name="test",
        description="test",
        prompt="test",
        strategy=strategy,
        max_steps=max_steps,
    )


class AgentStrategyTests(unittest.TestCase):
    def test_registry_has_expected_strategies(self):
        self.assertEqual(
            set(STRATEGIES),
            {"direct", "react", "plan_execute", "review", "reflexion", "supervisor"},
        )

    def test_resolve_returns_strategy_instances(self):
        self.assertIsInstance(resolve(definition("direct")), DirectStrategy)
        self.assertIsInstance(resolve(definition("react")), ReactStrategy)
        self.assertIsInstance(
            resolve(definition("plan_execute")), PlanExecuteStrategy)
        self.assertIsInstance(resolve(definition("review")), ReviewStrategy)
        self.assertIsInstance(
            resolve(definition("reflexion")), ReflexionStrategy)
        self.assertIsInstance(
            resolve(definition("supervisor")), SupervisorStrategy)

    def test_direct_does_not_use_tools(self):
        self.assertFalse(DirectStrategy().use_tools)
        self.assertTrue(ReactStrategy().use_tools)

    def test_auto_uses_step_budget(self):
        self.assertEqual(normalize(definition("auto", 5)), "react")
        self.assertEqual(normalize(definition("auto", 6)), "plan_execute")

    def test_unknown_strategy_falls_back_to_react(self):
        self.assertEqual(normalize(definition("missing")), "react")

    def test_events_produce_complete_run_metrics(self):
        events = [
            RunEvent(
                run_id="run",
                sequence=1,
                event_type="llm.response",
                payload={"input_tokens": 10, "output_tokens": 3},
            ),
            RunEvent(
                run_id="run",
                sequence=2,
                event_type="tool.call",
                payload={"tool": "core.echo", "ok": False, "error": "bad args"},
            ),
            RunEvent(
                run_id="run",
                sequence=3,
                event_type="run.reflection",
                payload={},
            ),
            RunEvent(
                run_id="run",
                sequence=4,
                event_type="run.review",
                payload={"attempt": 1, "passed": False},
            ),
            RunEvent(
                run_id="run",
                sequence=5,
                event_type="run.review",
                payload={"attempt": 2, "passed": True},
            ),
        ]
        sample = sample_from_events(
            "case", "review", RunStatus.SUCCEEDED, events, latency_ms=12.5
        )
        self.assertTrue(sample.succeeded)
        self.assertEqual(sample.steps, 1)
        self.assertEqual(sample.tool_calls, 1)
        self.assertEqual(sample.tool_failures, 1)
        self.assertEqual(sample.retries, 2)
        self.assertEqual(sample.reviews, 2)
        self.assertEqual(sample.reviews_passed, 1)
        self.assertEqual(sample.input_tokens, 10)
        self.assertEqual(sample.output_tokens, 3)

    def test_strategy_report_aggregates_metrics_and_cost(self):
        samples = (
            RunSample(
                case="a", strategy="react", succeeded=True, steps=2,
                tool_calls=1, tool_failures=0, retries=0, reviews=1,
                reviews_passed=1, latency_ms=10, input_tokens=1_000_000,
                output_tokens=500_000,
            ),
            RunSample(
                case="b", strategy="react", succeeded=False, steps=3,
                tool_calls=2, tool_failures=1, retries=1, reviews=1,
                reviews_passed=0, latency_ms=20, input_tokens=0,
                output_tokens=0,
            ),
        )
        report = build_report(
            "react",
            samples,
            input_cost_per_1m=2.0,
            output_cost_per_1m=4.0,
        )
        self.assertEqual(report.cases, 2)
        self.assertEqual(report.succeeded, 1)
        self.assertEqual(report.success_rate, 0.5)
        self.assertEqual(report.steps, 5)
        self.assertEqual(report.tool_calls, 3)
        self.assertEqual(report.tool_failures, 1)
        self.assertEqual(report.retries, 1)
        self.assertEqual(report.review_pass_rate, 0.5)
        self.assertEqual(report.latency_ms, 15.0)
        self.assertEqual(report.input_tokens, 1_000_000)
        self.assertEqual(report.output_tokens, 500_000)
        self.assertAlmostEqual(report.cost_usd, 4.0)

    def test_deterministic_suite_covers_every_strategy(self):
        report = run_all()
        self.assertTrue(report.ok)
        self.assertEqual(
            {item.strategy for item in report.strategies},
            set(STRATEGIES),
        )
        self.assertTrue(all(item.cases > 0 for item in report.strategies))
        review = next(
            item for item in report.strategies if item.strategy == "review"
        )
        self.assertGreater(review.reviews, 0)
        self.assertGreater(review.review_pass_rate, 0)
        reflexion = next(
            item for item in report.strategies if item.strategy == "reflexion"
        )
        self.assertGreater(reflexion.retries, 0)
        self.assertTrue(all(item.tool_failures == 0 for item in report.strategies))


if __name__ == "__main__":
    unittest.main()
