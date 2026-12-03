"""Stable memory kinds used by episodic memory and agent lessons."""
from __future__ import annotations

from enum import Enum


class MemoryType(str, Enum):
    """Known memory kinds.

    Long-term and short-term remain for API compatibility; new code should
    prefer the more specific kinds.
    """

    LONG_TERM = "long_term"
    SHORT_TERM = "short_term"
    PREFERENCE = "preference"
    FACT = "fact"
    EPISODE = "episode"
    LESSON = "lesson"
    TASK = "task"
    SUMMARY = "summary"
    SYSTEM = "system"


MEMORY_TYPES = tuple(item.value for item in MemoryType)
_ALIASES = {
    "episodic": MemoryType.EPISODE.value,
    "procedural": MemoryType.LESSON.value,
    "working": MemoryType.SHORT_TERM.value,
}


def normalize_memory_type(value: object) -> str:
    value = getattr(value, "value", value)
    text = str(value or MemoryType.LONG_TERM.value).strip().lower()
    text = _ALIASES.get(text, text)
    if text not in MEMORY_TYPES:
        raise ValueError(
            f"unknown memory_type {value!r}; expected one of: "
            + ", ".join(MEMORY_TYPES))
    return text
