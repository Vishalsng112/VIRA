"""Stable device and ingestion ports."""
from __future__ import annotations

from typing import Any, Dict, Protocol, runtime_checkable


@runtime_checkable
class DevicePort(Protocol):
    def authorize(self, actor: Any, device_id: str, **kwargs) -> tuple: ...

    def authenticate_credential(self, token: Any, **kwargs) -> Any: ...

    def validate_user_device(self, actor: Any, device_id: str) -> str: ...

    def list_devices(self, actor: Any, **kwargs) -> Dict[str, Any]: ...


@runtime_checkable
class IngestionPort(Protocol):
    async def ingest(self, *args, **kwargs) -> Any: ...

    async def ingest_local(self, *args, **kwargs) -> Any: ...

    def to_event_dict(self, envelope: Dict[str, Any]) -> Dict[str, Any]: ...
