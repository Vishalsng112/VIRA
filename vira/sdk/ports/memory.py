"""Stable memory port."""
from __future__ import annotations

from typing import Any, List, Protocol, runtime_checkable


@runtime_checkable
class MemoryPort(Protocol):
    async def store(self, content: str, **kwargs) -> str: ...

    async def retrieve(self, query: str, **kwargs) -> List[Any]: ...

    async def delete(self, memory_id: str, **kwargs) -> bool: ...

    async def compact(self, **kwargs) -> int: ...

    async def summarize(self, **kwargs) -> str: ...
