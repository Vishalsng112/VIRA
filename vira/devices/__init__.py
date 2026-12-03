"""Device domain: registration, credentials, access grants and event ingestion.

The concrete device core lives in :mod:`vira.devices.core`; sensors, push,
clients, access providers and insights are sibling subpackages.
"""
from .core import (
    DeviceService,
    EventIngestionService,
    EventPolicy,
    LocalDeviceDispatcher,
    LocalDeviceManager,
)

__all__ = [
    "DeviceService",
    "EventIngestionService",
    "EventPolicy",
    "LocalDeviceDispatcher",
    "LocalDeviceManager",
]
