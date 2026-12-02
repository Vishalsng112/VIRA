# vira/llm/base.py
import json
import re
from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional, AsyncIterator
from pydantic import BaseModel

_JSON_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def parse_json_object(text: Any) -> Dict[str, Any]:
    """Parse a JSON object from an LLM response.

    Handles fenced JSON, surrounding prose and the occasional trailing text.
    Raises ``ValueError`` when no JSON object can be recovered, so callers get a
    clear failure instead of a raw string that violates the return contract.
    """
    if isinstance(text, dict):
        return text
    if text is None:
        raise ValueError("LLM returned no structured content")
    raw = str(text).strip()
    fenced = _JSON_FENCE.search(raw)
    if fenced:
        raw = fenced.group(1).strip()

    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        value = None
    if value is None:
        decoder = json.JSONDecoder()
        for index, char in enumerate(raw):
            if char != "{":
                continue
            try:
                value, _ = decoder.raw_decode(raw[index:])
            except ValueError:
                continue
            if isinstance(value, dict):
                break
            value = None
    if not isinstance(value, dict):
        raise ValueError("LLM response was not a JSON object")
    return value


class LLMResponse(BaseModel):
    text: str
    model: str
    usage: Dict[str, int]  # {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}
    finish_reason: Optional[str] = None
    raw: Any = None


class ToolCall(BaseModel):
    """One native tool call requested by the model."""

    id: str = ""
    name: str
    arguments: Dict[str, Any] = {}


class ChatResponse(BaseModel):
    """Structured assistant turn, including native tool calls."""

    text: str = ""
    model: str = ""
    usage: Dict[str, int] = {}
    finish_reason: Optional[str] = None
    tool_calls: List[ToolCall] = []
    raw: Any = None


class NativeToolsUnavailable(RuntimeError):
    """The selected provider or model cannot accept native tool definitions."""


def messages_to_prompt(messages: List[Dict[str, Any]]) -> str:
    """Flatten chat messages for providers without a chat endpoint."""
    lines: List[str] = []
    for message in messages or []:
        role = str(message.get("role", "user")).capitalize()
        content = message.get("content") or ""
        if isinstance(content, list):
            content = " ".join(
                str(part.get("text", "")) if isinstance(part, dict) else str(part)
                for part in content
            )
        if content:
            lines.append(f"{role}: {content}")
    return "\n\n".join(lines)


class BaseLLMProvider(ABC):
    """Abstract interface for LLM providers."""

    #: Providers that implement native chat/tool calling override this.
    supports_native_tools: bool = False

    @abstractmethod
    async def generate(self, prompt: str, **kwargs) -> LLMResponse:
        """Generate a complete response."""
        pass

    @abstractmethod
    async def stream(self, prompt: str, **kwargs) -> AsyncIterator[str]:
        """Stream response tokens."""
        pass

    @abstractmethod
    async def generate_structured(self, prompt: str, schema: Dict, **kwargs) -> Dict:
        """Generate structured output conforming to a JSON schema."""
        pass

    @abstractmethod
    async def tool_call(self, prompt: str, tools: List[Dict], **kwargs) -> Dict:
        """Call tools with the LLM."""
        pass

    @abstractmethod
    async def health_check(self) -> bool:
        pass

    async def chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        **kwargs,
    ) -> ChatResponse:
        """Send a structured conversation.

        Providers with a real chat endpoint override this. The default keeps
        text-only backends working by flattening the conversation, and refuses
        native tools so the caller can fall back to the text protocol.
        """
        if tools:
            raise NativeToolsUnavailable(
                f"{type(self).__name__} does not support native tool calling"
            )
        response = await self.generate(messages_to_prompt(messages), **kwargs)
        return ChatResponse(
            text=response.text,
            model=response.model,
            usage=response.usage,
            finish_reason=response.finish_reason,
            raw=response.raw,
        )

    async def stream_chat(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        **kwargs,
    ):
        """Yield incremental chat events, ending with a ``done`` response.

        Providers with streaming support override this. The default buffers the
        full response, so callers always see the same event contract.
        """
        response = await self.chat(messages, tools=tools, **kwargs)
        yield {"type": "done", "response": response}