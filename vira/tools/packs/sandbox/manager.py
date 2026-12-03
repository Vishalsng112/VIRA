"""Shared sandbox manager for the shell and sandbox tool packs."""
from __future__ import annotations

_MANAGER = None


def configure_sandbox_manager(manager) -> None:
    global _MANAGER
    _MANAGER = manager


def sandbox_manager():
    global _MANAGER
    if _MANAGER is None:
        from vira.execution.sandbox import SandboxManager

        _MANAGER = SandboxManager()
    return _MANAGER
