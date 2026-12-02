# vira/llm/providers/ollama.py
import aiohttp
from typing import Dict, List, AsyncIterator
import json
from vira.llm.base import (
    BaseLLMProvider,
    ChatResponse,
    LLMResponse,
    NativeToolsUnavailable,
    ToolCall,
)

# Sampling/context settings must live under "options"; Ollama silently ignores
# them at the top level of the request (which is where they used to be sent).
_OPTION_KEYS = {"temperature", "top_p", "top_k", "seed", "num_ctx", "num_predict",
                "repeat_penalty", "stop"}
_TOP_LEVEL_KEYS = {"keep_alive", "think", "system", "template", "raw"}
DEFAULT_NUM_CTX = 8192  # Ollama's own default (2k-4k) drops the start of long prompts


def _ollama_messages(messages: List[Dict]) -> List[Dict]:
    """Translate canonical chat messages to Ollama's /api/chat shape."""
    out: List[Dict] = []
    for message in messages or []:
        role = message.get("role") or "user"
        content = message.get("content") or ""
        if isinstance(content, list):
            content = " ".join(
                str(part.get("text", "")) if isinstance(part, dict) else str(part)
                for part in content
            )
        item = {"role": role, "content": content}
        calls = message.get("tool_calls")
        if calls:
            item["tool_calls"] = [
                {"function": {
                    "name": (call.get("function") or {}).get("name", ""),
                    "arguments": (call.get("function") or {}).get("arguments", {}),
                }}
                for call in calls
            ]
        if role == "tool" and message.get("tool_name"):
            item["tool_name"] = message["tool_name"]
        out.append(item)
    return out


class OllamaProvider(BaseLLMProvider):
    supports_native_tools = True

    def __init__(self, model: str, base_url: str = "http://localhost:11434", **kwargs):
        self.model = model
        self.base_url = base_url
        self.default_params = kwargs

    def _payload(self, prompt: str, stream: bool, overrides: Dict, **extra) -> Dict:
        params = {**self.default_params, **overrides}
        options = dict(params.pop("options", None) or {})
        if "max_tokens" in params:
            options.setdefault("num_predict", params.pop("max_tokens"))
        for key in list(params):
            if key in _OPTION_KEYS:
                options[key] = params.pop(key)
        options.setdefault("num_ctx", DEFAULT_NUM_CTX)
        payload = {"model": self.model, "prompt": prompt, "stream": stream, **extra}
        payload.update({k: v for k, v in params.items() if k in _TOP_LEVEL_KEYS})
        payload["options"] = options
        return payload

    @staticmethod
    def _check(data: Dict) -> Dict:
        if "response" not in data:
            raise RuntimeError(f"Ollama error: {data.get('error', data)}")
        return data

    async def generate(self, prompt: str, **kwargs) -> LLMResponse:
        payload = self._payload(prompt, False, kwargs)
        async with aiohttp.ClientSession() as session:
            async with session.post(f"{self.base_url}/api/generate", json=payload) as resp:
                data = self._check(await resp.json())
                return LLMResponse(
                    text=data["response"],
                    model=self.model,
                    usage={"prompt_tokens": data.get("prompt_eval_count", 0),
                           "completion_tokens": data.get("eval_count", 0),
                           "total_tokens": data.get("prompt_eval_count", 0) + data.get("eval_count", 0)},
                    finish_reason="stop",
                    raw=data
                )

    def _chat_payload(self, messages: List[Dict], tools: List[Dict] | None,
                      overrides: Dict, stream: bool = False) -> Dict:
        params = {**self.default_params, **overrides}
        options = dict(params.pop("options", None) or {})
        if "max_tokens" in params:
            options.setdefault("num_predict", params.pop("max_tokens"))
        for key in list(params):
            if key in _OPTION_KEYS:
                options[key] = params.pop(key)
        options.setdefault("num_ctx", DEFAULT_NUM_CTX)
        payload = {
            "model": self.model,
            "messages": _ollama_messages(messages),
            "stream": stream,
        }
        if tools:
            payload["tools"] = tools
        payload.update({k: v for k, v in params.items() if k in _TOP_LEVEL_KEYS})
        payload["options"] = options
        return payload

    @staticmethod
    def _tool_calls(message: Dict) -> List[ToolCall]:
        calls: List[ToolCall] = []
        for index, raw in enumerate(message.get("tool_calls") or []):
            function = raw.get("function") or {}
            arguments = function.get("arguments") or {}
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments) if arguments.strip() else {}
                except ValueError:
                    arguments = {}
            if not isinstance(arguments, dict):
                arguments = {}
            name = str(function.get("name") or "")
            if not name:
                continue
            calls.append(ToolCall(
                id=str(raw.get("id") or f"call_{index}"),
                name=name,
                arguments=arguments,
            ))
        return calls

    async def chat(
        self,
        messages: List[Dict],
        tools: List[Dict] | None = None,
        **kwargs,
    ) -> ChatResponse:
        payload = self._chat_payload(messages, tools, kwargs)
        async with aiohttp.ClientSession() as session:
            async with session.post(f"{self.base_url}/api/chat", json=payload) as resp:
                data = await resp.json()
        if "error" in data:
            error = str(data.get("error") or "")
            lowered = error.lower()
            if ("does not support tools" in lowered
                    or "does not support tool calling" in lowered
                    or "tool calling is not supported" in lowered):
                raise NativeToolsUnavailable(error)
            raise RuntimeError(f"Ollama error: {error}")
        message = data.get("message") or {}
        prompt_tokens = data.get("prompt_eval_count", 0)
        completion_tokens = data.get("eval_count", 0)
        return ChatResponse(
            text=message.get("content") or "",
            model=self.model,
            usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
            finish_reason=data.get("done_reason") or ("tool_calls" if message.get("tool_calls") else "stop"),
            tool_calls=self._tool_calls(message),
            raw=data,
        )

    async def stream_chat(
        self,
        messages: List[Dict],
        tools: List[Dict] | None = None,
        **kwargs,
    ):
        payload = self._chat_payload(messages, tools, kwargs, stream=True)
        text_parts: List[str] = []
        calls: List[ToolCall] = []
        seen: set = set()
        prompt_tokens = completion_tokens = 0
        done_reason = None
        async with aiohttp.ClientSession() as session:
            async with session.post(f"{self.base_url}/api/chat", json=payload) as resp:
                if resp.status != 200:
                    body = await resp.text()
                    raise RuntimeError(f"Ollama chat failed ({resp.status}): {body[:300]}")
                async for line in resp.content:
                    if not line.strip():
                        continue
                    data = json.loads(line.decode("utf-8"))
                    if "error" in data:
                        error = str(data.get("error") or "")
                        lowered = error.lower()
                        if ("does not support tools" in lowered
                                or "tool calling is not supported" in lowered):
                            raise NativeToolsUnavailable(error)
                        raise RuntimeError(f"Ollama error: {error}")
                    message = data.get("message") or {}
                    thinking = message.get("thinking") or ""
                    if thinking:
                        yield {"type": "thinking_delta", "text": thinking}
                    content = message.get("content") or ""
                    if content:
                        text_parts.append(content)
                        yield {"type": "text_delta", "text": content}
                    for raw in message.get("tool_calls") or []:
                        function = raw.get("function") or {}
                        name = str(function.get("name") or "")
                        arguments = function.get("arguments") or {}
                        if isinstance(arguments, str):
                            try:
                                arguments = json.loads(arguments) if arguments.strip() else {}
                            except ValueError:
                                arguments = {}
                        if not name or not isinstance(arguments, dict):
                            continue
                        signature = (name, json.dumps(arguments, sort_keys=True, default=str))
                        if signature in seen:
                            continue
                        seen.add(signature)
                        call = ToolCall(
                            id=str(raw.get("id") or f"call_{len(calls)}"),
                            name=name, arguments=arguments)
                        calls.append(call)
                        yield {
                            "type": "tool_call_delta", "index": len(calls) - 1,
                            "id": call.id, "name": name,
                            "arguments_delta": json.dumps(arguments, default=str),
                        }
                    if data.get("done"):
                        prompt_tokens = int(data.get("prompt_eval_count") or 0)
                        completion_tokens = int(data.get("eval_count") or 0)
                        done_reason = data.get("done_reason")
                        break
        yield {"type": "done", "response": ChatResponse(
            text="".join(text_parts),
            model=self.model,
            usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
            finish_reason=done_reason or ("tool_calls" if calls else "stop"),
            tool_calls=calls,
        )}

    async def stream(self, prompt: str, **kwargs) -> AsyncIterator[str]:
        payload = self._payload(prompt, True, kwargs)
        async with aiohttp.ClientSession() as session:
            async with session.post(f"{self.base_url}/api/generate", json=payload) as resp:
                async for line in resp.content:
                    if line:
                        data = json.loads(line.decode())
                        yield data.get("response", "")

    async def generate_structured(self, prompt: str, schema: Dict, **kwargs) -> Dict:
        # Ollama can use format parameter
        payload = self._payload(prompt, False, kwargs, format=schema)
        async with aiohttp.ClientSession() as session:
            async with session.post(f"{self.base_url}/api/generate", json=payload) as resp:
                data = self._check(await resp.json())
                return json.loads(data["response"])

    async def tool_call(self, prompt: str, tools: List[Dict], **kwargs) -> Dict:
        # Kept for the legacy interface; new code uses ``chat`` with tools.
        response = await self.chat(
            [{"role": "user", "content": prompt}], tools=tools, **kwargs)
        if not response.tool_calls:
            return {}
        call = response.tool_calls[0]
        return {"name": call.name, "arguments": call.arguments}

    async def health_check(self) -> bool:
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(f"{self.base_url}/api/tags") as resp:
                    return resp.status == 200
        except Exception:
            return False