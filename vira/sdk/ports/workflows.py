"""Stable workflow port."""
from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class WorkflowPort(Protocol):
    async def create(self, workflow: Any, user_id: int | None = None) -> Any: ...

    async def start_workflow(self, workflow_id: str) -> Any: ...

    async def resume(self, workflow_id: str, retry_failed: bool = False) -> Any: ...

    async def resume_all(self) -> int: ...

    async def cancel(self, workflow_id: str) -> bool: ...
