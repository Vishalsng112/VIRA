"""Structured agent planning and validation."""

from __future__ import annotations

import json
import re
import uuid
from typing import Iterable, Sequence

from vira_server.agent.contracts import (
    AgentDefinition,
    Plan,
    PlanStep,
    TaskRequest,
)
from vira_server.integrations.contracts import (
    LLMMessage,
    LLMRequest,
    LLMRole,
)
from vira_server.platform.clock import iso_now
from vira_server.tools.contracts import ToolMetadata

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class PlanError(ValueError):
    """A plan is invalid or cannot be executed."""


class Planner:
    def __init__(
        self,
        provider,
        tools: Sequence[ToolMetadata] = (),
        max_tokens: int = 1024,
    ) -> None:
        self.provider = provider
        self.tools = tuple(tools)
        self.tool_names = {tool.name for tool in self.tools}
        self.max_tokens = max_tokens

    async def create(
        self,
        definition: AgentDefinition,
        request: TaskRequest,
        previous: Plan | None = None,
        observations: Iterable[str] = (),
        reason: str = "",
        context: str = "",
    ) -> Plan:
        prompt = self._prompt(
            definition,
            request,
            previous,
            observations,
            reason,
        )
        system = (
            "You are VIRA's planning component. Return JSON only. "
            "Do not include markdown fences or prose."
        )
        if context:
            system = f"{context}\n\n{system}"
        try:
            response = await self.provider.chat(LLMRequest(
                model=self._model(definition),
                messages=[
                    LLMMessage(role=LLMRole.SYSTEM, content=system),
                    LLMMessage(role=LLMRole.USER, content=prompt),
                ],
                max_tokens=self.max_tokens,
            ))
            plan = self.parse(response.text, request.message)
            plan.source = "model"
        except Exception:
            plan = self.fallback(request.message, definition.tools)
            plan.source = "fallback"
        plan.revision = (previous.revision + 1) if previous else 1
        plan.run_id = request.run_id or ""
        plan.created_at = iso_now()
        return plan

    def fallback(self, goal: str, tools: tuple[str, ...] = ()) -> Plan:
        from vira_server.agent.strategies.planning import build_plan

        prompts = build_plan(goal, tools)
        steps = []
        previous = ""
        for index, item in enumerate(prompts):
            step_id = f"step-{index + 1}"
            steps.append(PlanStep(
                step_id=step_id,
                goal=item,
                tools=tools if index == 1 and tools else (),
                depends_on=(previous,) if previous else (),
            ))
            previous = step_id
        return Plan(
            plan_id=str(uuid.uuid4()),
            goal=goal,
            steps=steps,
            source="fallback",
        )

    def parse(self, text: str, goal: str = "") -> Plan:
        payload = self._json_payload(text)
        try:
            plan = Plan.model_validate(payload)
        except Exception as exc:
            raise PlanError("planner returned invalid JSON") from exc
        if not plan.goal:
            plan.goal = goal
        if not plan.plan_id:
            plan.plan_id = str(uuid.uuid4())
        steps = list(plan.steps)
        if not steps:
            raise PlanError("plan has no steps")
        seen: set[str] = set()
        normalized = []
        for index, step in enumerate(steps):
            step_id = step.step_id.strip() or f"step-{index + 1}"
            if step_id in seen:
                raise PlanError(f"duplicate plan step: {step_id}")
            seen.add(step_id)
            known_tools = tuple(
                name for name in step.tools
                if name in self.tool_names
            )
            normalized.append(step.model_copy(update={
                "step_id": step_id,
                "goal": step.goal.strip() or f"Step {index + 1}",
                "tools": known_tools,
            }))
        plan = plan.model_copy(update={"steps": normalized})
        self.ordered_steps(plan)
        return plan

    def ordered_steps(self, plan: Plan) -> list[PlanStep]:
        steps = {step.step_id: step for step in plan.steps}
        if len(steps) != len(plan.steps):
            raise PlanError("plan step ids must be unique")
        for step in plan.steps:
            for dependency in step.depends_on:
                if dependency not in steps:
                    raise PlanError(
                        f"unknown plan dependency: {dependency}")
        order: list[PlanStep] = []
        visiting: set[str] = set()
        done: set[str] = set()

        def visit(step_id: str) -> None:
            if step_id in done:
                return
            if step_id in visiting:
                raise PlanError("plan dependency cycle")
            visiting.add(step_id)
            for dependency in steps[step_id].depends_on:
                visit(dependency)
            visiting.remove(step_id)
            done.add(step_id)
            order.append(steps[step_id])

        for step in plan.steps:
            visit(step.step_id)
        return order

    @staticmethod
    def _json_payload(text: str) -> dict:
        cleaned = _FENCE.sub("", (text or "").strip()).strip()
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise PlanError("planner returned no JSON object")
        try:
            payload = json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError as exc:
            raise PlanError("planner returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise PlanError("planner JSON must be an object")
        return payload

    def _prompt(
        self,
        definition: AgentDefinition,
        request: TaskRequest,
        previous: Plan | None,
        observations: Iterable[str],
        reason: str,
    ) -> str:
        tool_lines = "\n".join(
            f"- {tool.name}: {tool.description}"
            for tool in self.tools[:50]
        ) or "- No tools are available."
        lines = [
            "Create a concise execution plan for this request.",
            f"Agent: {definition.name}",
            f"Goal: {request.message}",
            "",
            "Available tools:",
            tool_lines,
            "",
            "Return this JSON shape:",
            (
                '{"goal":"...","steps":[{"step_id":"step-1","goal":"...",'
                '"tools":["tool.name"],"acceptance":"...",'
                '"depends_on":[]}]}'
            ),
            "Rules:",
            "- Use 2 to 6 steps.",
            "- Step ids must be unique.",
            "- Dependencies must refer to earlier step ids.",
            "- Only use tool names from the list above.",
            "- The final step must produce the user-facing answer.",
        ]
        if previous is not None:
            lines += [
                "",
                f"Previous plan revision: {previous.revision}",
                f"Replan reason: {reason or 'step failure'}",
                previous.model_dump_json(),
            ]
        notes = [line for line in observations if line]
        if notes:
            lines += ["", "Observations:"] + [f"- {line}" for line in notes]
        return "\n".join(lines)

    def _model(self, definition: AgentDefinition) -> str:
        if definition.model:
            return definition.model
        resolver = getattr(self.provider, "default_model", None)
        if callable(resolver):
            return str(resolver())
        return "echo"
