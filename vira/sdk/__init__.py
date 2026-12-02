"""Stable SDK for VIRA components and plugins.

Plugins and third-party components import only this package, never kernel or
platform internals.
"""
from .component import (
    BaseRouteProvider,
    BaseToolProvider,
    Component,
    ComponentContext,
    Health,
    RouteProvider,
    ServiceComponent,
    ToolProvider,
)
from .context import (
    CapabilityBinding,
    CapabilityMissing,
    CapabilityNotDeclared,
    CapabilityResolver,
    ScopedCapabilities,
    EventPort,
    PolicyPort,
    StatePort,
)
from .ports import (
    DevicePort,
    IngestionPort,
    InsightsPort,
    JobPort,
    KnowledgeReadPort,
    KnowledgeWritePort,
    MemoryPort,
    ToolCatalogPort,
    ToolInvokePort,
    WorkflowPort,
)
from .manifest import (
    Capability,
    Manifest,
    ManifestError,
    QuotaSpec,
    Requirement,
    RouteContract,
)
from .plugin import (
    DEFAULT_ALLOWED,
    PermissionDenied,
    Plugin,
    PluginContext,
    PluginManifest,
)
from .testing import assert_component_contract, assert_provides

__all__ = [
    "BaseRouteProvider",
    "BaseToolProvider",
    "Capability",
    "CapabilityBinding",
    "CapabilityMissing",
    "CapabilityNotDeclared",
    "CapabilityResolver",
    "ScopedCapabilities",
    "Component",
    "ComponentContext",
    "DEFAULT_ALLOWED",
    "DevicePort",
    "EventPort",
    "Health",
    "IngestionPort",
    "InsightsPort",
    "JobPort",
    "KnowledgeReadPort",
    "KnowledgeWritePort",
    "Manifest",
    "MemoryPort",
    "ManifestError",
    "PermissionDenied",
    "Plugin",
    "PluginContext",
    "PluginManifest",
    "PolicyPort",
    "QuotaSpec",
    "Requirement",
    "RouteContract",
    "RouteProvider",
    "ServiceComponent",
    "StatePort",
    "ToolCatalogPort",
    "ToolInvokePort",
    "ToolProvider",
    "WorkflowPort",
    "assert_component_contract",
    "assert_provides",
]
