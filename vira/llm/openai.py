# vira/llm/providers/openai.py
import os
import json
from typing import Dict, List, AsyncIterator
from openai import AsyncOpenAI
from vira.llm.base import (
    BaseLLMProvider,
    ChatResponse,
    LLMResponse,
    ToolCall,
    parse_json_object,
)

class OpenAIProvider(BaseLLMProvider):
    supports_native_tools = True

    def __init__(self, api_key: str, model: str, base_url: str = None, **kwargs):
        self.client = AsyncOpenAI(api_key=api_key, base_url=base_url)
        self.model = model
        self.default_params = kwargs

    @staticmethod
    def _request_messages(messages: List[Dict]) -> List[Dict]:
        out = []
        for message in messages:
            item = dict(message)
            calls = item.get("tool_calls")
            if calls:
                item["tool_calls"] = [
                    {
                        "id": call.get("id") or f"call_{index}",
                        "type": "function",
                        "function": {
                            "name": (call.get("function") or {}).get("name", ""),
                            "arguments": json.dumps(
                                (call.get("function") or {}).get("arguments", {}),
                                ensure_ascii=False,
                            ),
                        },
                    }
                    for index, call in enumerate(calls)
                ]
            out.append(item)
        return out

    async def chat(
        self,
        messages: List[Dict],
        tools: List[Dict] | None = None,
        **kwargs,
    ) -> ChatResponse:
        params = {**self.default_params, **kwargs}
        create_args = {
            "model": self.model,
            "messages": self._request_messages(messages),
            **params,
        }
        if tools:
            create_args["tools"] = tools
            create_args.setdefault("tool_choice", "auto")
        response = await self.client.chat.completions.create(**create_args)
        choice = response.choices[0]
        message = choice.message
        calls = [
            ToolCall(
                id=call.id,
                name=call.function.name,
                arguments=parse_json_object(call.function.arguments or "{}"),
            )
            for call in (message.tool_calls or [])
        ]
        usage = response.usage.model_dump() if response.usage else {}
        return ChatResponse(
            text=message.content or "",
            model=response.model,
            usage=usage,
            finish_reason=choice.finish_reason,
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
        create_args = {
            "model": self.model,
            "messages": self._request_messages(messages),
            "stream": True,
            **params,
        }
        if tools:
            create_args["tools"] = tools
            create_args.setdefault("tool_choice", "auto")
        stream = await self.client.chat.completions.create(**create_args)
        text_parts: List[str] = []
        calls: Dict[int, Dict[str, str]] = {}
        finish_reason = None
        model = self.model
        usage: Dict[str, int] = {}
        async for chunk in stream:
            model = getattr(chunk, "model", None) or model
            if getattr(chunk, "usage", None):
                usage = chunk.usage.model_dump()
            choice = chunk.choices[0]
            delta = choice.delta
            if delta.content:
                text_parts.append(delta.content)
                yield {"type": "text_delta", "text": delta.content}
            for call in delta.tool_calls or []:
                state = calls.setdefault(
                    int(call.index), {"id": "", "name": "", "arguments": ""})
                if call.id:
                    state["id"] = call.id
                function = call.function
                if function is not None:
                    if function.name:
                        state["name"] += function.name
                    if function.arguments:
                        state["arguments"] += function.arguments
                yield {
                    "type": "tool_call_delta",
                    "index": int(call.index),
                    "id": state["id"],
                    "name": state["name"],
                    "arguments_delta": (function.arguments if function else "") or "",
                }
            if choice.finish_reason:
                finish_reason = choice.finish_reason
        tool_calls = []
        for index in sorted(calls):
            state = calls[index]
            if not state["name"]:
                continue
            try:
                arguments = parse_json_object(state["arguments"] or "{}")
            except ValueError:
                arguments = {}
            tool_calls.append(ToolCall(
                id=state["id"] or f"call_{index}",
                name=state["name"], arguments=arguments))
        yield {"type": "done", "response": ChatResponse(
            text="".join(text_parts),
            model=model,
            usage=usage,
            finish_reason=finish_reason or ("tool_calls" if tool_calls else "stop"),
            tool_calls=tool_calls,
        )}

    async def generate(self, prompt: str, **kwargs) -> LLMResponse:
        params = {**self.default_params, **kwargs}
        response = await self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            **params
        )
        choice = response.choices[0]
        return LLMResponse(
            text=choice.message.content,
            model=response.model,
            usage=response.usage.model_dump(),
            finish_reason=choice.finish_reason,
            raw=response
        )

    async def stream(self, prompt: str, **kwargs) -> AsyncIterator[str]:
        params = {**self.default_params, **kwargs}
        async for chunk in await self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            stream=True,
            **params
        ):
            if chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    async def generate_structured(self, prompt: str, schema: Dict, **kwargs) -> Dict:
        # Use function calling or JSON mode if available
        params = {**self.default_params, **kwargs}
        response = await self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"},
            **params
        )
        return parse_json_object(response.choices[0].message.content)

    async def tool_call(self, prompt: str, tools: List[Dict], **kwargs) -> Dict:
        params = {**self.default_params, **kwargs}
        response = await self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            tools=tools,
            tool_choice="auto",
            **params
        )
        choice = response.choices[0]
        if not choice.message.tool_calls:
            return {}
        function = choice.message.tool_calls[0].function
        arguments = function.arguments
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments) if arguments.strip() else {}
            except ValueError:
                arguments = {}
        if not isinstance(arguments, dict):
            arguments = {}
        return {"name": function.name, "arguments": arguments}

    async def health_check(self) -> bool:
        try:
            await self.client.models.list()
            return True
        except Exception:
            return False