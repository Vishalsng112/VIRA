"""Stable tool catalog and invocation ports."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Protocol, runtime_checkable


@runtime_checkable
class ToolCatalogPort(Protocol):
    @property
    def version(self) -> int: ...

    def list_tools(self) -> List[str]: ...

    def tool_spec(self, name: str) -> Optional[Dict[str, Any]]: ...

    def tool_actions(self, name: str) -> List[str]: ...

    def metadata(self) -> List[Dict[str, Any]]: ...


@runtime_checkable
class ToolInvokePort(Protocol):
    async def execute(self, tool_name: str, **kwargs) -> Any: ...

    async def invoke(self, tool_name: str, arguments: Optional[dict] = None,
                     context: Any = None, **kwargs) -> Any: ...
