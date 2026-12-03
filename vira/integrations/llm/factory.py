# vira/integrations/llm/factory.py
import os
# from vira.integrations.llm.providers.openai import OpenAIProvider
# from vira.integrations.llm.providers.anthropic import AnthropicProvider
# from vira.integrations.llm.providers.ollama import OllamaProvider

from vira.integrations.llm.ollama import OllamaProvider
from vira.integrations.llm.openai import OpenAIProvider
from vira.integrations.llm.anthropic import AnthropicProvider

def create_provider(provider_config: dict):
    provider_type = provider_config.get("provider")
    if provider_type == "openai":
        return OpenAIProvider(
            api_key=os.environ.get(provider_config.get("api_key", "").strip("${}"), ""),
            model=provider_config["model"],
            base_url=provider_config.get("base_url"),
            **{k: v for k, v in provider_config.items() if k not in ["provider", "api_key", "model", "base_url"]}
        )
    elif provider_type == "anthropic":
        return AnthropicProvider(
            api_key=os.environ.get(provider_config.get("api_key", "").strip("${}"), ""),
            model=provider_config["model"],
            **{k: v for k, v in provider_config.items() if k not in ["provider", "api_key", "model"]}
        )
    elif provider_type == "ollama":
        # Ollama is an HTTP service.  In Docker its URL is usually
        # http://ollama:11434 (bundled) or http://host.docker.internal:11434
        # (native Ollama on the host), never localhost inside VIRA's container.
        base_url = (
            os.environ.get("VIRA_OLLAMA_URL")
            or provider_config.get("base_url")
            or "http://localhost:11434"
        )
        model = os.environ.get("VIRA_OLLAMA_MODEL") or provider_config["model"]
        return OllamaProvider(
            model=model,
            base_url=base_url,
            **{k: v for k, v in provider_config.items() if k not in ["provider", "model", "base_url"]}
        )
    else:
        raise ValueError(f"Unknown provider type: {provider_type}")