"""Compatibility re-export for the core memory-type contract."""
from vira.core.memory_types import (
    MEMORY_TYPES,
    MemoryType,
    normalize_memory_type,
)

__all__ = ["MEMORY_TYPES", "MemoryType", "normalize_memory_type"]
