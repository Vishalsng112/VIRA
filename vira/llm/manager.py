# vira/llm/manager.py
import random
import time
from typing import List, Optional
from vira.llm.base import BaseLLMProvider, LLMResponse
from typing import Dict
from loguru import logger

class LLMManager:
    """
    Manages multiple providers with routing, failover, and fallback.
    """

    def __init__(self):
        self._providers: Dict[str, BaseLLMProvider] = {}
        self._routing_config: Dict[str, List[str]] = {}  # model -> list of provider names
        self._tool_registry = None   # will be injected later


    def set_tool_registry(self, tool_registry):
        self._tool_registry = tool_registry

    def register_provider(self, name: str, provider: BaseLLMProvider, models: List[str]):
        self._providers[name] = provider
        for model in models:
            if model not in self._routing_config:
                self._routing_config[model] = []
            self._routing_config[model].append(name)

    async def generate(self, prompt: str, model: Optional[str] = None, **kwargs) -> LLMResponse:
        """Route to appropriate provider(s) with failover, usage and quotas."""
        user_id = kwargs.pop("user_id", None)
        agent_id = kwargs.pop("agent_id", None)
        organization_id = kwargs.pop("organization_id", None)
        from vira.llm import usage
        usage.check_quota(user_id, organization_id, agent_id)

        if model and model in self._routing_config:
            providers = self._routing_config[model]
        else:
            # Use default or pick first available
            providers = list(self._providers.keys())

        # Try each provider in order
        for provider_name in providers:
            started = time.perf_counter()
            try:
                provider = self._providers[provider_name]
                response = await provider.generate(prompt, **kwargs)
                try:
                    counts = response.usage or {}
                    usage.record(
                        user_id=user_id,
                        agent_id=agent_id,
                        provider=provider_name,
                        model=getattr(response, "model", None) or model or "unknown",
                        prompt_tokens=int(counts.get("prompt_tokens", 0) or 0),
                        completion_tokens=int(counts.get("completion_tokens", 0) or 0),
                        latency_ms=(time.perf_counter() - started) * 1000,
                        organization_id=organization_id,
                    )
                except Exception as exc:
                    logger.warning("Failed to record LLM usage: {}", exc)
                return response
            except Exception as e:
                logger.warning(f"Provider {provider_name} failed: {e}")
                continue
        raise RuntimeError("All LLM providers failed")

    async def chat(
        self,
        messages: List[Dict],
        tools: Optional[List[Dict]] = None,
        model: Optional[str] = None,
        **kwargs,
    ):
        """Route a structured chat turn, including native tool calls."""
        from vira.llm.base import NativeToolsUnavailable

        user_id = kwargs.pop("user_id", None)
        agent_id = kwargs.pop("agent_id", None)
        organization_id = kwargs.pop("organization_id", None)
        from vira.llm import usage
        usage.check_quota(user_id, organization_id, agent_id)

        if model and model in self._routing_config:
            providers = self._routing_config[model]
        else:
            providers = list(self._providers.keys())

        unsupported: List[str] = []
        last_error: Optional[BaseException] = None
        for provider_name in providers:
            started = time.perf_counter()
            try:
                provider = self._providers[provider_name]
                response = await provider.chat(messages, tools=tools, **kwargs)
                try:
                    counts = response.usage or {}
                    usage.record(
                        user_id=user_id,
                        agent_id=agent_id,
                        provider=provider_name,
                        model=getattr(response, "model", None) or model or "unknown",
                        prompt_tokens=int(counts.get("prompt_tokens", 0) or 0),
                        completion_tokens=int(counts.get("completion_tokens", 0) or 0),
                        latency_ms=(time.perf_counter() - started) * 1000,
                        organization_id=organization_id,
                    )
                except Exception as exc:
                    logger.warning("Failed to record LLM usage: {}", exc)
                return response
            except NativeToolsUnavailable as exc:
                unsupported.append(provider_name)
                last_error = exc
                continue
            except Exception as exc:
                last_error = exc
                logger.warning("Provider {} chat failed: {}", provider_name, exc)
                continue
        if unsupported and len(unsupported) == len(providers):
            raise NativeToolsUnavailable(
                f"Native tool calling is unavailable: {last_error}"
            )
        raise RuntimeError(f"All LLM providers failed for chat: {last_error}")

    async def stream_chat(
        self,
        messages: List[Dict],
        tools: Optional[List[Dict]] = None,
        model: Optional[str] = None,
        **kwargs,
    ):
        """Route a streaming chat turn; the final event carries usage."""
        from vira.llm.base import NativeToolsUnavailable

        user_id = kwargs.pop("user_id", None)
        agent_id = kwargs.pop("agent_id", None)
        organization_id = kwargs.pop("organization_id", None)
        from vira.llm import usage
        usage.check_quota(user_id, organization_id, agent_id)

        if model and model in self._routing_config:
            providers = self._routing_config[model]
        else:
            providers = list(self._providers.keys())

        unsupported: List[str] = []
        last_error: Optional[BaseException] = None
        for provider_name in providers:
            provider = self._providers[provider_name]
            started = time.perf_counter()
            received = False
            try:
                async for event in provider.stream_chat(
                        messages, tools=tools, **kwargs):
                    received = True
                    response = event.get("response") if isinstance(event, dict) else None
                    if event.get("type") == "done" and response is not None:
                        try:
                            counts = response.usage or {}
                            usage.record(
                                user_id=user_id, agent_id=agent_id,
                                provider=provider_name,
                                model=getattr(response, "model", None) or model or "unknown",
                                prompt_tokens=int(counts.get("prompt_tokens", 0) or 0),
                                completion_tokens=int(counts.get("completion_tokens", 0) or 0),
                                latency_ms=(time.perf_counter() - started) * 1000,
                                organization_id=organization_id,
                            )
                        except Exception as exc:
                            logger.warning("Failed to record LLM usage: {}", exc)
                    yield event
                return
            except NativeToolsUnavailable as exc:
                unsupported.append(provider_name)
                last_error = exc
                continue
            except Exception as exc:
                last_error = exc
                logger.warning("Provider {} stream failed: {}", provider_name, exc)
                if received:
                    raise
                continue
        if unsupported and len(unsupported) == len(providers):
            raise NativeToolsUnavailable(
                f"Native tool calling is unavailable: {last_error}"
            )
        raise RuntimeError(f"All LLM providers failed for streaming: {last_error}")


    async def get_tool_schemas(self) -> List[dict]:
        if not self._tool_registry:
            return []
        schemas = []
        for tool_name in self._tool_registry.list():
            tool = self._tool_registry.get(tool_name)
            schemas.append({
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.get_schema()
                }
            })
        return schemas

    async def tool_call(self, prompt: str, model: Optional[str] = None, **kwargs) -> Dict:
        providers = self._routing_config.get(model, list(self._providers.keys()))
        for provider_name in providers:
            try:
                provider = self._providers[provider_name]
                tools = await self.get_tool_schemas()
                return await provider.tool_call(prompt, tools, **kwargs)
            except Exception as e:
                logger.warning(f"Provider {provider_name} tool_call failed: {e}")
                continue
        raise RuntimeError("All LLM providers failed for tool call")
