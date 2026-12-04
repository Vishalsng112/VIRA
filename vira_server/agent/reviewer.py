"""Structured output review and repair guidance."""

from __future__ import annotations

import json
import re
import uuid
from typing import Sequence

from vira_server.agent.contracts import (
    AgentDefinition,
    Plan,
    ReviewResult,
    TaskRequest,
    TaskStep,
)
from vira_server.integrations.contracts import (
    LLMMessage,
    LLMRequest,
    LLMRole,
)
from vira_server.platform.clock import iso_now

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class Reviewer:
    def __init__(self, provider, max_tokens: int = 1024) -> None:
        self.provider = provider
        self.max_tokens = max_tokens

    async def review(
        self,
        definition: AgentDefinition,
        request: TaskRequest,
        answer: str,
        steps: Sequence[TaskStep] = (),
        plan: Plan | None = None,
        attempt: int = 1,
    ) -> ReviewResult:
        prompt = self._prompt(definition, request, answer, steps, plan)
        try:
            response = await self.provider.chat(LLMRequest(
                model=self._model(definition),
                messages=[
                    LLMMessage(
                        role=LLMRole.SYSTEM,
                        content=(
                            "You are VIRA's review component. Return JSON only. "
                            "Do not include markdown fences or prose."
                        ),
                    ),
                    LLMMessage(role=LLMRole.USER, content=prompt),
                ],
                max_tokens=self.max_tokens,
            ))
            result = self.parse(response.text)
            result.source = "model"
        except Exception:
            result = self.fallback(answer, steps)
            result.source = "fallback"
        result.review_id = result.review_id or str(uuid.uuid4())
        result.run_id = request.run_id or ""
        result.attempt = attempt
        result.created_at = iso_now()
        return result

    def fallback(
        self,
        answer: str,
        steps: Sequence[TaskStep] = (),
    ) -> ReviewResult:
        issues = []
        if not answer.strip():
            issues.append("the answer is empty")
        failures = [step for step in steps if step.error]
        if failures:
            issues.append(
                "tool failures: " + ", ".join(
                    f"{step.tool}: {step.error}" for step in failures
                )
            )
        return ReviewResult(
            review_id=str(uuid.uuid4()),
            passed=not issues,
            issues=tuple(issues),
            required_fixes=tuple(issues),
            source="fallback",
            summary="deterministic review",
        )

    def parse(self, text: str) -> ReviewResult:
        cleaned = _FENCE.sub("", (text or "").strip()).strip()
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("reviewer returned no JSON object")
        try:
            payload = json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError as exc:
            raise ValueError("reviewer returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("reviewer JSON must be an object")
        return ReviewResult(
            review_id=str(payload.get("review_id") or uuid.uuid4()),
            passed=bool(payload.get("passed")),
            issues=tuple(str(item) for item in payload.get("issues") or ()),
            required_fixes=tuple(
                str(item) for item in payload.get("required_fixes") or ()
            ),
            summary=str(payload.get("summary") or ""),
        )

    def _prompt(
        self,
        definition: AgentDefinition,
        request: TaskRequest,
        answer: str,
        steps: Sequence[TaskStep],
        plan: Plan | None,
    ) -> str:
        tool_lines = "\n".join(
            f"- {step.tool}: {step.error or step.output[:300]}"
            for step in steps
        ) or "- No tools were called."
        plan_text = plan.model_dump_json() if plan else "No structured plan."
        return "\n".join([
            "Review the answer against the original request and evidence.",
            f"Agent: {definition.name}",
            f"Request: {request.message}",
            "",
            "Answer:",
            answer or "(empty)",
            "",
            "Plan:",
            plan_text,
            "",
            "Tool evidence:",
            tool_lines,
            "",
            "Return this JSON shape:",
            (
                '{"passed":true,"issues":[],"required_fixes":[],'
                '"summary":"short reason"}'
            ),
            "Rules:",
            "- Fail empty, evasive or unsupported answers.",
            "- Fail when required evidence is missing.",
            "- Keep required_fixes actionable and specific.",
        ])

    def _model(self, definition: AgentDefinition) -> str:
        if definition.model:
            return definition.model
        resolver = getattr(self.provider, "default_model", None)
        if callable(resolver):
            return str(resolver())
        return "echo"
