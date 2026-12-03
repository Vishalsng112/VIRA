"""Shared platform services used by the kernel host and the API."""
from __future__ import annotations

_NAMES = {
    "ConfigManager": ".config",
    "ContextManager": ".context",
    "MetricsManager": ".observability.metrics",
    "OutboxPublisher": ".outbox",
    "Scheduler": ".scheduler",
    "StateManager": ".state",
}

__all__ = sorted(_NAMES)


def __getattr__(name: str):
    if name not in _NAMES:
        raise AttributeError(name)
    import importlib
    module = importlib.import_module(_NAMES[name], __name__)
    value = getattr(module, name)
    globals()[name] = value
    return value
