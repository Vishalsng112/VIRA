"""Platform-level ports and contracts shared by components and services.

The concrete protocol definitions live in :mod:`vira.core`; this package is the
stable import point for platform consumers that should not reach into kernel
modules directly.
"""
from vira.core.capabilities import (
    CapabilityBinding,
    CapabilityMissing,
    CapabilityNotDeclared,
    CapabilityResolver,
)
from vira.core.component import (
    Component,
    ComponentContext,
    EventPort,
    Health,
    PolicyPort,
    StatePort,
)
from vira.core.component_manifest import (
    Capability,
    Manifest,
    ManifestError,
    Requirement,
)

__all__ = [
    "Capability",
    "CapabilityBinding",
    "CapabilityMissing",
    "CapabilityNotDeclared",
    "CapabilityResolver",
    "Component",
    "ComponentContext",
    "EventPort",
    "Health",
    "Manifest",
    "ManifestError",
    "PolicyPort",
    "Requirement",
    "StatePort",
]
