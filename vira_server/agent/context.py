"""Context assembly, compaction and knowledge injection."""

from __future__ import annotations

from vira_server.agent.contracts import AgentDefinition
from vira_server.integrations.contracts import LLMMessage, LLMRole


class ContextAssembler:
    def __init__(self, max_chars: int = 12000) -> None:
        self.max_chars = max(1000, int(max_chars))

    def system_prompt(
        self,
        definition: AgentDefinition,
        knowledge: list[str] | None = None,
        lessons: list[str] | None = None,
    ) -> str:
        parts = [definition.prompt]
        context = [line for line in (knowledge or []) if line]
        if context:
            parts.append("Relevant knowledge:\n- " + "\n- ".join(context[:6]))
        reminders = [line for line in (lessons or []) if line]
        if reminders:
            parts.append("Lessons from earlier runs:\n- " + "\n- ".join(reminders[:5]))
        return "\n\n".join(parts)

    def assemble(
        self,
        definition: AgentDefinition,
        message: str,
        history: list[LLMMessage] | None = None,
        knowledge: list[str] | None = None,
        lessons: list[str] | None = None,
    ) -> list[LLMMessage]:
        messages = [
            LLMMessage(
                role=LLMRole.SYSTEM,
                content=self.system_prompt(definition, knowledge, lessons),
            )
        ]
        messages.extend(history or [])
        messages.append(LLMMessage(role=LLMRole.USER, content=message))
        return self.compact(messages)

    def compact(self, messages: list[LLMMessage]) -> list[LLMMessage]:
        total = sum(len(message.content) for message in messages)
        if total <= self.max_chars or len(messages) <= 3:
            return messages
        system = messages[0]
        recent = list(messages[-3:])
        dropped = messages[1:-3]
        summary = "Earlier context: " + " | ".join(
            message.content[:160] for message in dropped[-6:]
        )
        compacted = [
            system,
            LLMMessage(role=LLMRole.SYSTEM, content=summary),
            *recent,
        ]
        return compacted
