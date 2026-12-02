# vira/llm/providers/anthropic.py
import json
import os
from typing import Dict, List, AsyncIterator
from anthropic import AsyncAnthropic
from vira.llm.base import (
    BaseLLMProvider,
    ChatResponse,
    LLMResponse,
    ToolCall,
    parse_json_object,
)


def _content_text(content) -> str:
    if isinstance(content, list):
        return " ".join(
            str(part.get("text", "")) if isinstance(part, dict) else str(part)
            for part in content
        )
    return str(content or "")


def _anthropic_messages(messages: List[Dict]) -> tuple[List[Dict], List[str]]:
    """Translate canonical messages to Anthropic content blocks."""
    system: List[str] = []
    out: List[Dict] = []

    def append(role: str, blocks: List[Dict]) -> None:
        if out and out[-1]["role"] == role:
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": role, "content": blocks})

    for message in messages:
        role = message.get("role") or "user"
        text = _content_text(message.get("content"))
        if role == "system":
            if text:
                system.append(text)
            continue
        if role == "tool":
            append("user", [{
                "type": "tool_result",
                "tool_use_id": message.get("tool_call_id") or "",
                "content": text,
            }])
            continue
        if role == "assistant":
            blocks: List[Dict] = []
            if text:
                blocks.append({"type": "text", "text": text})
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                blocks.append({
                    "type": "tool_use",
                    "id": call.get("id") or "",
                    "name": function.get("name") or "",
                    "input": function.get("arguments") or {},
                })
            if blocks:
                append("assistant", blocks)
            continue
        if text:
            append("user", [{"type": "text", "text": text}])
    return out, system


class AnthropicProvider(BaseLLMProvider):
    supports_native_tools = True

    def __init__(self, api_key: str, model: str, **kwargs):
        self.client = AsyncAnthropic(api_key=api_key)
        self.model = model
        self.default_params = kwargs

    async def chat(
        self,
        messages: List[Dict],
        tools: List[Dict] | None = None,
        **kwargs,
    ) -> ChatResponse:
        params = {**self.default_params, **kwargs}
        params.setdefault("max_tokens", 1024)
        translated, system = _anthropic_messages(messages)
        create_args = {
            "model": self.model,
            "messages": translated,
            **params,
        }
        if system:
            create_args["system"] = "\n\n".join(system)
        if tools:
            create_args["tools"] = [
                {
                    "name": (tool.get("function") or {}).get("name", ""),
                    "description": (tool.get("function") or {}).get("description", ""),
                    "input_schema": (tool.get("function") or {}).get("parameters")
                    or {"type": "object", "properties": {}},
                }
                for tool in tools
            ]
        response = await self.client.messages.create(**create_args)
        text_parts: List[str] = []
        calls: List[ToolCall] = []
        for block in response.content:
            if getattr(block, "type", "") == "text":
                text_parts.append(block.text or "")
            elif getattr(block, "type", "") == "tool_use":
                calls.append(ToolCall(
                    id=block.id,
                    name=block.name,
                    arguments=block.input if isinstance(block.input, dict) else {},
                ))
        usage = {
            "prompt_tokens": response.usage.input_tokens,
            "completion_tokens": response.usage.output_tokens,
            "total_tokens": response.usage.input_tokens + response.usage.output_tokens,
        }
        return ChatResponse(
            text="".join(text_parts),
            model=response.model,
            usage=usage,
            finish_reason=response.stop_reason,
            tool_calls=calls,
            raw=response,
        )

    async def stream_chat(
        self,
        messages: List[Dict],
        tools: List[Dict] | None = None,
        **kwargs,
    ):
        params = {**self.default_params, **kwargs}
        params.setdefault("max_tokens", 1024)
        translated, system = _anthropic_messages(messages)
        create_args = {
            "model": self.model,
            "messages": translated,
            **params,
        }
        if system:
            create_args["system"] = "\n\n".join(system)
        if tools:
            create_args["tools"] = [
                {
                    "name": (tool.get("function") or {}).get("name", ""),
                    "description": (tool.get("function") or {}).get("description", ""),
                    "input_schema": (tool.get("function") or {}).get("parameters")
                    or {"type": "object", "properties": {}},
                }
                for tool in tools
            ]
        text_parts: List[str] = []
        blocks: Dict[int, Dict[str, str]] = {}
        finish_reason = None
        async with self.client.messages.stream(**create_args) as stream:
            async for event in stream:
                event_type = getattr(event, "type", "")
                if event_type == "content_block_start":
                    block = getattr(event, "content_block", None)
                    if getattr(block, "type", "") == "tool_use":
                        blocks[int(event.index)] = {
                            "id": getattr(block, "id", "") or "",
                            "name": getattr(block, "name", "") or "",
                            "arguments": "",
                        }
                elif event_type == "content_block_delta":
                    delta = getattr(event, "delta", None)
                    delta_type = getattr(delta, "type", "")
                    if delta_type == "text_delta":
                        text = getattr(delta, "text", "") or ""
                        if text:
                            text_parts.append(text)
                            yield {"type": "text_delta", "text": text}
                    elif delta_type == "input_json_delta":
                        index = int(getattr(event, "index", 0))
                        state = blocks.setdefault(
                            index, {"id": "", "name": "", "arguments": ""})
                        partial = getattr(delta, "partial_json", "") or ""
                        state["arguments"] += partial
                        yield {
                            "type": "tool_call_delta", "index": index,
                            "id": state["id"], "name": state["name"],
                            "arguments_delta": partial,
                        }
                elif event_type == "message_delta":
                    finish_reason = getattr(
                        getattr(event, "delta", None), "stop_reason", None) or finish_reason
                elif event_type == "message_stop":
                    break
        tool_calls = []
        for index in sorted(blocks):
            state = blocks[index]
            if not state["name"]:
                continue
            try:
                arguments = json.loads(state["arguments"]) if state["arguments"] else {}
            except ValueError:
                arguments = {}
            tool_calls.append(ToolCall(
                id=state["id"] or f"call_{index}",
                name=state["name"],
                arguments=arguments if isinstance(arguments, dict) else {},
            ))
        yield {"type": "done", "response": ChatResponse(
            text="".join(text_parts),
            model=self.model,
            usage={},
            finish_reason=finish_reason or ("tool_calls" if tool_calls else "stop"),
            tool_calls=tool_calls,
        )}

    async def generate(self, prompt: str, **kwargs) -> LLMResponse:
        params = {**self.default_params, **kwargs}
        response = await self.client.messages.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            **params
        )
        return LLMResponse(
            text=response.content[0].text,
            model=response.model,
            usage={"prompt_tokens": response.usage.input_tokens,
                   "completion_tokens": response.usage.output_tokens,
                   "total_tokens": response.usage.input_tokens + response.usage.output_tokens},
            finish_reason=response.stop_reason,
            raw=response
        )

    async def stream(self, prompt: str, **kwargs) -> AsyncIterator[str]:
        params = {**self.default_params, **kwargs}
        async with self.client.messages.stream(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            **params
        ) as stream:
            async for chunk in stream:
                if chunk.type == "content_block_delta":
                    yield chunk.delta.text

    async def generate_structured(self, prompt: str, schema: Dict, **kwargs) -> Dict:
        # Anthropic does not have native JSON mode, so ask for JSON and parse it
        # the same way the other providers do.
        instruction = (
            "\n\nRespond only with a single JSON object matching this schema:\n"
            + json.dumps(schema)
        )
        resp = await self.generate(prompt + instruction, **kwargs)
        return parse_json_object(resp.text)

    async def tool_call(self, prompt: str, tools: List[Dict], **kwargs) -> Dict:
        # Anthropic's tool use is similar; we pass tools in the request.
        params = {**self.default_params, **kwargs}
        response = await self.client.messages.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            tools=tools,
            tool_choice={"type": "auto"},
            **params
        )
        # Extract tool call from content
        for block in response.content:
            if block.type == "tool_use":
                return {"name": block.name, "arguments": block.input}
        return {}

    async def health_check(self) -> bool:
        try:
            await self.client.models.list()
            return True
        except Exception:
            return False