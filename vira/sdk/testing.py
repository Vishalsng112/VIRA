"""Contract helpers for SDK components and plugin conformance tests."""
from __future__ import annotations

from typing import Any


def assert_component_contract(component: Any) -> None:
    manifest = getattr(component, "manifest", None)
    if manifest is None:
        raise AssertionError("component must expose a manifest")
    manifest.validate()
    for method in ("validate", "start", "drain", "stop", "health"):
        if not callable(getattr(component, method, None)):
            raise AssertionError(f"component must implement {method}()")


def assert_provides(component: Any, capability: str) -> None:
    manifest = component.manifest
    if capability not in manifest.capability_names():
        raise AssertionError(
            f"{manifest.id} does not provide {capability!r}; "
            f"provides={manifest.capability_names()}")
