"""Runtime provider configuration and persistence."""

from __future__ import annotations

from pathlib import Path

import yaml

from vira_server.core.contracts import ValidationError
from vira_server.integrations.contracts import (
    ModelInfo,
    ProviderConfigInfo,
    ProviderConfigRequest,
)
from vira_server.integrations.providers import (
    AnthropicProvider,
    OllamaProvider,
    OpenAICompatibleProvider,
    provider_options,
)
from vira_server.platform.settings import ServerSettings

_ALLOWED = {"openai", "openai_compatible", "ollama_openai", "ollama", "anthropic"}


class ProviderConfigService:
    def __init__(self, settings: ServerSettings, registry) -> None:
        self.settings = settings
        self.registry = registry

    def list(self) -> list[ProviderConfigInfo]:
        return [
            ProviderConfigInfo(
                name=name,
                type=str(config.get("type") or name),
                base_url=str(config.get("base_url") or ""),
                models=[str(item) for item in config.get("models", [])],
                context_window=int(config.get("context_window", 0) or 0),
                options=provider_options(config),
                keep_alive=config.get("keep_alive"),
                think=config.get("think"),
                has_api_key=bool(config.get("api_key")),
            )
            for name, config in (self.settings.llm_providers or {}).items()
        ]

    def upsert(self, request: ProviderConfigRequest) -> ProviderConfigInfo:
        name = request.name.strip().lower()
        kind = request.type.strip().lower()
        if not name:
            raise ValidationError("provider name is required")
        if kind not in _ALLOWED:
            raise ValidationError("unsupported provider type")
        if not request.models:
            raise ValidationError("at least one model is required")
        config = {
            "type": kind,
            "base_url": request.base_url.strip(),
            "api_key": request.api_key,
            "models": [item.strip() for item in request.models if item.strip()],
            "context_window": max(0, request.context_window),
        }
        existing = dict(self.settings.llm_providers or {})
        current = dict(existing.get(name) or {})
        if request.api_key:
            current["api_key"] = request.api_key
        current.update({
            "type": config["type"],
            "base_url": config["base_url"],
            "models": config["models"],
            "context_window": config["context_window"],
        })
        if "options" in request.model_fields_set:
            current["options"] = dict(request.options or {})
        if "keep_alive" in request.model_fields_set:
            current["keep_alive"] = request.keep_alive
        if "think" in request.model_fields_set:
            current["think"] = request.think
        existing[name] = current
        self.settings.llm_providers = existing
        provider = self._provider(name, current)
        models = [
            ModelInfo(
                name=model,
                provider=name,
                context_window=config["context_window"],
            )
            for model in config["models"]
        ]
        self.registry.register(
            name,
            provider,
            models,
            default=self.settings.default_llm_provider == name,
        )
        self._persist(existing)
        return ProviderConfigInfo(
            name=name,
            type=config["type"],
            base_url=config["base_url"],
            models=config["models"],
            context_window=config["context_window"],
            options=provider_options(current),
            keep_alive=current.get("keep_alive"),
            think=current.get("think"),
            has_api_key=bool(current.get("api_key")),
        )

    @staticmethod
    def _provider(name: str, config: dict):
        kind = str(config.get("type") or name).lower()
        if kind in {"openai", "openai_compatible", "ollama_openai"}:
            return OpenAICompatibleProvider(
                str(config.get("base_url") or ""),
                str(config.get("api_key") or ""),
            )
        if kind == "ollama":
            return OllamaProvider(
                str(config.get("base_url") or "http://127.0.0.1:11434"),
                options=provider_options(config),
                keep_alive=config.get("keep_alive"),
                think=config.get("think"),
                context_window=int(config.get("context_window", 0) or 0),
            )
        if kind == "anthropic":
            return AnthropicProvider(
                str(config.get("api_key") or ""),
                str(config.get("base_url") or "https://api.anthropic.com"),
            )
        raise ValidationError("unsupported provider type")

    def _persist(self, values: dict) -> None:
        path = self.settings.config_path
        if path is None:
            return
        target = Path(path)
        if not target.exists():
            return
        try:
            data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            return
        if not isinstance(data, dict):
            return
        server = data.get("server") if isinstance(data.get("server"), dict) else data
        server["llm_providers"] = values
        server["default_llm_provider"] = self.settings.default_llm_provider
        try:
            target.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        except OSError:
            return
