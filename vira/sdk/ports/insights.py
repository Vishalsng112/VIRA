"""Stable device-insights port."""
from __future__ import annotations

from typing import Any, Dict, List, Protocol, runtime_checkable


@runtime_checkable
class InsightsPort(Protocol):
    def summarize_device(self, device_id: str, days: int = 7,
                         include_apps: bool = True) -> Dict[str, Any]: ...

    def build_summary(self, device_id: str, days: int = 7,
                      include_apps: bool = True,
                      user_id: int | None = None) -> Dict[str, Any]: ...

    def build_trends(self, device_id: str, days: int = 14) -> Dict[str, Any]: ...

    def build_fleet(self, days: int = 7,
                    include_apps: bool = False) -> Dict[str, Any]: ...

    def list_daily(self, device_id: str, days: int = 7) -> List[Dict[str, Any]]: ...

    def refresh_daily(self, days: int = 3) -> int: ...
