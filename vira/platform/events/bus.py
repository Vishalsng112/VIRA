"""Backpressure-aware event bus for the supervisor rewrite."""
from __future__ import annotations

from vira.platform.events.dispatch import EventDispatcher


class EventBus(EventDispatcher):
    """The single event plane used by the kernel."""
