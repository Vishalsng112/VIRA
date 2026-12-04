"""Tool schema generation and provider-specific adapters."""

from __future__ import annotations

from typing import Iterable

from vira_server.tools.contracts import ToolDescriptor, ToolMetadata


def describe_tools(tools: Iterable) -> list[ToolDescriptor]:
    return [tool.describe() for tool in tools]


def provider_schemas(provider: str, descriptors: Iterable[ToolDescriptor]) -> list[dict]:
    normalized = (provider or "openai").lower()
    if normalized in {"openai", "openai_compatible", "ollama", "ollama_openai", "echo"}:
        return [_openai(descriptor) for descriptor in descriptors]
    if normalized == "anthropic":
        return [_anthropic(descriptor) for descriptor in descriptors]
    raise ValueError(f"unsupported tool schema provider: {provider}")


def _description(metadata: ToolMetadata) -> str:
    if metadata.when_to_use:
        return f"{metadata.description} {metadata.when_to_use}".strip()
    return metadata.description


def _openai(descriptor: ToolDescriptor) -> dict:
    metadata = descriptor.metadata
    return {
        "type": "function",
        "function": {
            "name": metadata.name,
            "description": _description(metadata),
            "parameters": descriptor.input_schema,
        },
    }


def _anthropic(descriptor: ToolDescriptor) -> dict:
    metadata = descriptor.metadata
    return {
        "name": metadata.name,
        "description": _description(metadata),
        "input_schema": descriptor.input_schema,
    }
