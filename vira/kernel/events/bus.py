"""Backpressure-aware event bus for the supervisor rewrite."""
from __future__ import annotations

from .dispatch import EventDispatcher


class EventBus(EventDispatcher):
    """The new event plane; intentionally separate from the legacy bus."""
