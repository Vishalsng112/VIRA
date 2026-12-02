"""Stable knowledge ports."""
from __future__ import annotations

from typing import Any, Dict, List, Protocol, runtime_checkable


@runtime_checkable
class KnowledgeReadPort(Protocol):
    async def search(self, query: str, **kwargs) -> List[Dict[str, Any]]: ...

    async def list_items(self, **kwargs) -> List[Dict[str, Any]]: ...

    def revisions(self, item_id: str) -> List[Dict[str, Any]]: ...


@runtime_checkable
class KnowledgeWritePort(Protocol):
    async def write(self, content: str, **kwargs) -> Dict[str, Any]: ...

    async def correct(self, item_id: str, content: str,
                      **kwargs) -> Dict[str, Any]: ...

    async def promote(self, item_id: str, **kwargs) -> Dict[str, Any]: ...

    def deprecate(self, item_id: str, **kwargs) -> bool: ...
