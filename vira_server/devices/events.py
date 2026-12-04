"""Device event schema validation and ingestion rate limiting."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from vira_server.devices.contracts import DeviceEvent

EVENT_SCHEMAS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "screen_time": (("focus_minutes", "screen_minutes"), ("focus_minutes", "screen_minutes")),
    "focus": (("focus_minutes",), ("focus_minutes",)),
    "activity": (("activity",), ()),
    "app_usage": (("app", "minutes"), ("minutes",)),
    "device_status": (("battery",), ("battery",)),
    "heartbeat": ((), ()),
    "location": (("latitude", "longitude"), ("latitude", "longitude")),
    "notification": (("title",), ()),
    "network": (("connected",), ()),
}


def validate_event(event: DeviceEvent) -> str | None:
    schema = EVENT_SCHEMAS.get(event.event_type)
    if schema is None:
        return f"{event.event_id}: unknown event type {event.event_type}"
    required, numeric = schema
    for key in required:
        if key not in event.payload:
            return f"{event.event_id}: missing payload field {key}"
    for key in numeric:
        value = event.payload.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return f"{event.event_id}: payload field {key} must be numeric"
    if event.schema_version < 1:
        return f"{event.event_id}: schema version must be positive"
    return None


class EventRateLimiter:
    def __init__(self, limit: int = 600, window_seconds: float = 60.0) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._clock = time.monotonic

    def allow(self, device_id: str) -> bool:
        now = self._clock()
        events = self._events[device_id]
        while events and now - events[0] > self.window_seconds:
            events.popleft()
        if len(events) >= self.limit:
            return False
        events.append(now)
        return True
