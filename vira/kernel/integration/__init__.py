"""Adapters that expose existing modules, sensors and tool packs as components.

These adapters are the Phase 5 bridge. They follow the frozen component
contract while the legacy kernel remains authoritative. Phase 7 replaces the
remaining legacy ownership and removes the adapters.
"""
from .context import component_context, context_factory
from .events import EventBusPort, LegacyEventPublisher
from .sensors import (
    SensorComponent,
    builtin_sensor_component,
    builtin_sensor_components,
    sensor_manifest,
)
from .tools import ToolProviderComponent, tool_provider_manifest, tool_providers

__all__ = [
    "EventBusPort",
    "LegacyEventPublisher",
    "SensorComponent",
    "builtin_sensor_component",
    "builtin_sensor_components",
    "ToolProviderComponent",
    "component_context",
    "context_factory",
    "sensor_manifest",
    "tool_provider_manifest",
    "tool_providers",
]
