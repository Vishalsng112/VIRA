"""LLM provider adapters, streaming, fallback and model registry."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx

from vira_server.core.contracts import IntegrationError
from vira_server.integrations.contracts import (
    LLMMessage,
    LLMRequest,
    LLMResponse,
    LLMRole,
    LLMUsage,
    ModelInfo,
)
from vira_server.integrations.llm import EchoProvider
from vira_server.integrations.store import LLMUsageStore
from vira_server.platform.settings import ServerSettings


class ProviderError(IntegrationError):
    """An LLM provider request failed."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message, retryable=retryable)


NON_FALLBACK_PROVIDERS: frozenset[str] = frozenset({"echo"})


def provider_options(config: dict) -> dict[str, Any]:
    """Return a provider ``options`` mapping, ignoring malformed values."""
    values = config.get("options")
    return dict(values) if isinstance(values, dict) else {}


def _tool_payload(tools) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
            },
        }
        for tool in tools
    ]


class OpenAICompatibleProvider:
    provider = "openai"

    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        timeout: float = 60.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        headers = {"content-type": "application/json"}
        if self.api_key:
            headers["authorization"] = f"Bearer {self.api_key}"
        return headers

    def _payload(self, request: LLMRequest, stream: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": [
                {"role": message.role.value, "content": message.content}
                for message in request.messages
            ],
            "max_tokens": request.max_tokens,
        }
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.tools:
            payload["tools"] = _tool_payload(request.tools)
        if stream:
            payload["stream"] = True
        return payload

    async def chat(self, request: LLMRequest) -> LLMResponse:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=self._payload(request),
                )
                response.raise_for_status()
                data = response.json()
        except Exception as exc:
            raise ProviderError(str(exc)) from exc
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        tool_calls = []
        for item in message.get("tool_calls") or []:
            function = item.get("function") or {}
            try:
                arguments = json.loads(function.get("arguments") or "{}")
            except json.JSONDecodeError:
                arguments = {}
            tool_calls.append({
                "id": item.get("id", ""),
                "name": function.get("name", ""),
                "arguments": arguments,
            })
        usage = data.get("usage") or {}
        return LLMResponse(
            text=str(message.get("content") or ""),
            model=str(data.get("model") or request.model),
            provider=self.provider,
            tool_calls=tool_calls,
            input_tokens=int(usage.get("prompt_tokens", 0) or 0),
            output_tokens=int(usage.get("completion_tokens", 0) or 0),
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[str]:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream(
                    "POST",
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=self._payload(request, stream=True),
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if not data or data == "[DONE]":
                            continue
                        try:
                            item = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        choice = (item.get("choices") or [{}])[0]
                        delta = choice.get("delta") or {}
                        text = delta.get("content")
                        if text:
                            yield str(text)
        except Exception as exc:
            raise ProviderError(str(exc)) from exc


class OllamaProvider:
    provider = "ollama"

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        timeout: float = 120.0,
        options: dict[str, Any] | None = None,
        keep_alive: str | int | None = None,
        think: bool | None = None,
        context_window: int = 0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.options = dict(options or {})
        self.keep_alive = keep_alive
        self.think = think
        self.context_window = max(0, int(context_window or 0))

    def _payload(self, request: LLMRequest, stream: bool = False) -> dict[str, Any]:
        options: dict[str, Any] = {
            "num_predict": request.max_tokens,
        }
        if request.temperature is not None:
            options["temperature"] = request.temperature
        if self.context_window and "num_ctx" not in self.options:
            options["num_ctx"] = self.context_window
        options.update(self.options)
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": [
                {"role": message.role.value, "content": message.content}
                for message in request.messages
            ],
            "stream": stream,
            "options": options,
        }
        if request.tools:
            payload["tools"] = _tool_payload(request.tools)
        if self.keep_alive is not None:
            payload["keep_alive"] = self.keep_alive
        if self.think is not None:
            payload["think"] = self.think
        return payload

    async def chat(self, request: LLMRequest) -> LLMResponse:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/api/chat",
                    json=self._payload(request),
                )
                response.raise_for_status()
                data = response.json()
        except Exception as exc:
            raise ProviderError(str(exc)) from exc
        message = data.get("message") or {}
        tool_calls = []
        for item in message.get("tool_calls") or []:
            function = item.get("function") or {}
            arguments = function.get("arguments")
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except json.JSONDecodeError:
                    arguments = {}
            tool_calls.append({
                "id": item.get("id", ""),
                "name": function.get("name", ""),
                "arguments": arguments or {},
            })
        return LLMResponse(
            text=str(message.get("content") or ""),
            model=str(data.get("model") or request.model),
            provider=self.provider,
            tool_calls=tool_calls,
            input_tokens=int(data.get("prompt_eval_count", 0) or 0),
            output_tokens=int(data.get("eval_count", 0) or 0),
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[str]:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream(
                    "POST",
                    f"{self.base_url}/api/chat",
                    json=self._payload(request, stream=True),
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            item = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        text = (item.get("message") or {}).get("content")
                        if text:
                            yield str(text)
        except Exception as exc:
            raise ProviderError(str(exc)) from exc

    def discover_models(self, timeout: float = 2.0) -> list[tuple[str, int]]:
        try:
            with httpx.Client(timeout=timeout) as client:
                response = client.get(f"{self.base_url}/api/tags")
                response.raise_for_status()
                data = response.json()
        except Exception:
            return []
        found: dict[str, int] = {}
        for item in data.get("models") or []:
            name = item.get("name") or item.get("model")
            if not name:
                continue
            capabilities = item.get("capabilities")
            if capabilities and "completion" not in capabilities:
                continue
            details = item.get("details") or {}
            context_window = int(details.get("context_length") or 0)
            found[str(name)] = max(found.get(str(name), 0), context_window)
        return sorted(found.items())


class AnthropicProvider:
    provider = "anthropic"

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.anthropic.com",
        timeout: float = 60.0,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }

    def _payload(self, request: LLMRequest, stream: bool = False) -> dict[str, Any]:
        system = [
            message.content for message in request.messages
            if message.role is LLMRole.SYSTEM
        ]
        messages = [
            {"role": message.role.value, "content": message.content}
            for message in request.messages
            if message.role in {LLMRole.USER, LLMRole.ASSISTANT}
        ]
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": messages,
            "max_tokens": request.max_tokens,
        }
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if system:
            payload["system"] = "\n".join(system)
        if request.tools:
            payload["tools"] = [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.parameters,
                }
                for tool in request.tools
            ]
        if stream:
            payload["stream"] = True
        return payload

    async def chat(self, request: LLMRequest) -> LLMResponse:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.base_url}/v1/messages",
                    headers=self._headers(),
                    json=self._payload(request),
                )
                response.raise_for_status()
                data = response.json()
        except Exception as exc:
            raise ProviderError(str(exc)) from exc
        text = []
        tool_calls = []
        for block in data.get("content") or []:
            if block.get("type") == "text":
                text.append(str(block.get("text") or ""))
            elif block.get("type") == "tool_use":
                tool_calls.append({
                    "id": block.get("id", ""),
                    "name": block.get("name", ""),
                    "arguments": block.get("input") or {},
                })
        usage = data.get("usage") or {}
        return LLMResponse(
            text="".join(text),
            model=str(data.get("model") or request.model),
            provider=self.provider,
            tool_calls=tool_calls,
            input_tokens=int(usage.get("input_tokens", 0) or 0),
            output_tokens=int(usage.get("output_tokens", 0) or 0),
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[str]:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream(
                    "POST",
                    f"{self.base_url}/v1/messages",
                    headers=self._headers(),
                    json=self._payload(request, stream=True),
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if not data:
                            continue
                        try:
                            item = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        if item.get("type") == "content_block_delta":
                            text = (item.get("delta") or {}).get("text")
                            if text:
                                yield str(text)
        except Exception as exc:
            raise ProviderError(str(exc)) from exc


class LLMRegistry:
    def __init__(self, usage_store: LLMUsageStore | None = None) -> None:
        self._providers: dict[str, Any] = {}
        self._models: list[ModelInfo] = []
        self._default = ""
        self._default_model = ""
        self.usage = usage_store

    def register(
        self,
        name: str,
        provider: Any,
        models: list[ModelInfo],
        *,
        default: bool = False,
    ) -> None:
        self._providers[name] = provider
        self._models = [item for item in self._models if item.provider != name]
        for model in models:
            self._models = [item for item in self._models if item.name != model.name]
            self._models.append(model)
        if default or not self._default:
            self._default = name
            self._default_model = models[0].name if models else ""

    def get(self, name: str | None = None) -> Any:
        provider = self._providers.get(name or self._default)
        if provider is None:
            raise ProviderError(f"unknown LLM provider: {name or self._default}")
        return provider

    def default(self) -> Any:
        return self.get(self._default)

    def set_default(self, name: str) -> str:
        if name not in self._providers:
            raise ProviderError(f"unknown LLM provider: {name}")
        self._default = name
        return self._default

    def default_name(self) -> str:
        return self._default

    def models(self) -> list[ModelInfo]:
        return [
            model.model_copy(update={
                "default": model.provider == self._default
                and model.name == self.default_model(),
            })
            for model in self._models
        ]

    def refresh_models(self) -> list[ModelInfo]:
        for name, provider in list(self._providers.items()):
            discover = getattr(provider, "discover_models", None)
            if not callable(discover):
                continue
            discovered = discover()
            if not discovered:
                self._models = [
                    model.model_copy(update={"available": False})
                    if model.provider == name else model
                    for model in self._models
                ]
                continue
            existing = {
                model.name: model for model in self._models if model.provider == name
            }
            fallback_context = max(
                (model.context_window for model in existing.values()),
                default=0,
            )
            self._models = [
                model for model in self._models if model.provider != name
            ]
            for model_name, context_window in discovered:
                found = existing.get(model_name)
                resolved_context = context_window or (found.context_window if found else fallback_context)
                if found is not None:
                    self._models.append(found.model_copy(update={
                        "context_window": resolved_context,
                        "available": True,
                    }))
                else:
                    self._models.append(ModelInfo(
                        name=model_name,
                        provider=name,
                        context_window=resolved_context,
                        available=True,
                    ))
        return self.models()

    def default_model(self) -> str:
        if self._default_model:
            for model in self._models:
                if model.provider == self._default and model.name == self._default_model:
                    return model.name
        for model in self._models:
            if model.provider == self._default:
                return model.name
        return ""

    def select(self, provider: str, model: str | None = None) -> str:
        if provider not in self._providers:
            raise ProviderError(f"unknown LLM provider: {provider}")
        self._default = provider
        self._default_model = model or ""
        if model:
            found = next(
                (item for item in self._models
                 if item.provider == provider and item.name == model),
                None,
            )
            if found is None:
                raise ProviderError(f"unknown model for {provider}: {model}")
            self._default_model = found.name
        else:
            self._default_model = ""
        return self.default_model()

    def resolve(self, model_name: str, provider_name: str | None = None) -> tuple[str, str, Any]:
        if provider_name:
            return provider_name, model_name, self.get(provider_name)
        for model in self._models:
            if model.name == model_name:
                return model.provider, model.name, self.get(model.provider)
        return self._default, model_name, self.default()

    def _candidates(
        self,
        model_name: str,
        provider_name: str | None,
        fallback: bool,
    ) -> list[tuple[str, str, Any]]:
        provider, model, instance = self.resolve(model_name, provider_name)
        candidates = [(provider, model, instance)]
        if fallback:
            selected = {candidate[0] for candidate in candidates}
            for name, item in self._providers.items():
                if name in NON_FALLBACK_PROVIDERS or name in selected:
                    continue
                candidates.append((name, model_name, item))
        return candidates

    async def chat(
        self,
        request: LLMRequest,
        provider_name: str | None = None,
        fallback: bool = True,
    ) -> LLMResponse:
        errors = []
        for provider, model, instance in self._candidates(
            request.model, provider_name, fallback
        ):
            candidate = request.model_copy(update={"model": model})
            try:
                response = await instance.chat(candidate)
            except Exception as exc:
                errors.append(f"{provider}: {exc}")
                continue
            if not response.provider:
                response = response.model_copy(update={"provider": provider})
            if self.usage is not None:
                self.usage.record(
                    response.provider or provider,
                    response.model or model,
                    response.input_tokens,
                    response.output_tokens,
                )
            return response
        raise ProviderError("all LLM providers failed: " + "; ".join(errors))

    async def stream(
        self,
        request: LLMRequest,
        provider_name: str | None = None,
    ) -> AsyncIterator[str]:
        provider, model, instance = self.resolve(request.model, provider_name)
        candidate = request.model_copy(update={"model": model})
        chunks = []
        if hasattr(instance, "stream"):
            async for chunk in instance.stream(candidate):
                chunks.append(chunk)
                yield chunk
        else:
            response = await instance.chat(candidate)
            chunks.append(response.text)
            yield response.text
        if self.usage is not None:
            text = "".join(chunks)
            self.usage.record(provider, model, 0, max(0, len(text) // 4))


def build_provider_registry(
    settings: ServerSettings,
    usage_store: LLMUsageStore | None = None,
) -> LLMRegistry:
    registry = LLMRegistry(usage_store)
    registry.register(
        "echo",
        EchoProvider(),
        [ModelInfo(name="echo", provider="echo", context_window=0)],
        default=settings.default_llm_provider == "echo",
    )
    for name, config in (settings.llm_providers or {}).items():
        kind = str(config.get("type") or name).lower()
        models = [
            ModelInfo(
                name=str(model),
                provider=name,
                context_window=int(config.get("context_window", 0) or 0),
                available=kind != "ollama",
            )
            for model in config.get("models", [])
        ]
        if kind in {"openai", "openai_compatible", "ollama_openai"}:
            registry.register(
                name,
                OpenAICompatibleProvider(
                    str(config.get("base_url") or ""),
                    str(config.get("api_key") or ""),
                ),
                models,
                default=settings.default_llm_provider == name,
            )
        elif kind == "ollama":
            registry.register(
                name,
                OllamaProvider(
                    str(config.get("base_url") or "http://127.0.0.1:11434"),
                    options=provider_options(config),
                    keep_alive=config.get("keep_alive"),
                    think=config.get("think"),
                    context_window=int(config.get("context_window", 0) or 0),
                ),
                models,
                default=settings.default_llm_provider == name,
            )
        elif kind == "anthropic":
            registry.register(
                name,
                AnthropicProvider(
                    str(config.get("api_key") or ""),
                    str(config.get("base_url") or "https://api.anthropic.com"),
                ),
                models,
                default=settings.default_llm_provider == name,
            )
    return registry
