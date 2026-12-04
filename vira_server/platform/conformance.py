"""Component and manifest conformance checks."""

from __future__ import annotations

import re

from vira_server.core.contracts import Component, Manifest
from vira_server.platform.registry import ComponentRegistry

_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
_CAPABILITY = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")


class ConformanceError(ValueError):
    """A component or manifest violates the contract."""


def assert_manifest(manifest: Manifest) -> None:
    if not _ID.match(manifest.id):
        raise ConformanceError(f"invalid component id: {manifest.id!r}")
    if not manifest.kind.strip():
        raise ConformanceError(f"{manifest.id}: kind is required")
    seen = set()
    for capability in manifest.provides:
        if not _CAPABILITY.match(capability.name):
            raise ConformanceError(f"{manifest.id}: invalid capability {capability.name!r}")
        key = (capability.name, capability.version)
        if key in seen:
            raise ConformanceError(f"{manifest.id}: duplicate capability {capability.name}")
        seen.add(key)


def assert_component(component: Component) -> None:
    assert_manifest(component.manifest)


def assert_registry(registry: ComponentRegistry) -> None:
    for component in registry.all():
        assert_component(component)
