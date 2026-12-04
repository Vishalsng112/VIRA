"""Run-scoped reflection without prompt mutation."""

from __future__ import annotations

import json
import re
import uuid

from vira_server.agent.contracts import (
    AgentDefinition,
    Reflection,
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


class Reflector:
    def __init__(self, provider, max_tokens: int = 512) -> None:
        self.provider = provider
        self.max_tokens = max_tokens

    async def create(
        self,
        definition: AgentDefinition,
        request: TaskRequest,
        failure: str,
        steps: list[TaskStep] | tuple[TaskStep, ...] = (),
        attempt: int = 1,
    ) -> Reflection:
        try:
            response = await self.provider.chat(LLMRequest(
                model=self._model(definition),
                messages=[
                    LLMMessage(
                        role=LLMRole.SYSTEM,
                        content=(
                            "You are VIRA's reflection component. Return JSON only. "
                            "Do not include markdown fences or prose."
                        ),
                    ),
                    LLMMessage(
                        role=LLMRole.USER,
                        content=self._prompt(request, failure, steps),
                    ),
                ],
                max_tokens=self.max_tokens,
            ))
            payload = self._payload(response.text)
            reflection = Reflection(
                reflection_id=str(payload.get("reflection_id") or uuid.uuid4()),
                failure=str(payload.get("failure") or failure),
                lesson=str(payload.get("lesson") or ""),
                source="model",
            )
        except Exception:
            reflection = Reflection(
                reflection_id=str(uuid.uuid4()),
                failure=failure,
                lesson=self._fallback_lesson(failure, steps),
                source="fallback",
            )
        reflection.run_id = request.run_id or ""
        reflection.attempt = attempt
        reflection.created_at = iso_now()
        return reflection

    @staticmethod
    def _payload(text: str) -> dict:
        cleaned = _FENCE.sub("", (text or "").strip()).strip()
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("reflector returned no JSON object")
        payload = json.loads(cleaned[start:end + 1])
        if not isinstance(payload, dict):
            raise ValueError("reflector JSON must be an object")
        return payload

    @staticmethod
    def _fallback_lesson(failure: str, steps) -> str:
        errors = [step.error for step in steps if step.error]
        if errors:
            return "Avoid the failed tool path and use a different tool or arguments."
        return f"Change the approach: {failure}"

    @staticmethod
    def _prompt(request: TaskRequest, failure: str, steps) -> str:
        evidence = "\n".join(
            f"- {step.tool}: {step.error or step.output[:240]}"
            for step in steps
        ) or "- No tool evidence."
        return "\n".join([
            "Explain the failure and give one short correction for the next attempt.",
            f"Request: {request.message}",
            f"Failure: {failure}",
            "Tool evidence:",
            evidence,
            "",
            'Return {"failure":"...","lesson":"..."}',
            "Do not rewrite the agent system prompt.",
        ])

    def _model(self, definition: AgentDefinition) -> str:
        if definition.model:
            return definition.model
        resolver = getattr(self.provider, "default_model", None)
        if callable(resolver):
            return str(resolver())
        return "echo"
