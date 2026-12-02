"""Stable durable-job port."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Protocol, runtime_checkable


@runtime_checkable
class JobPort(Protocol):
    def enqueue(self, kind: str, payload: Optional[Dict[str, Any]] = None,
                **kwargs) -> Optional[str]: ...

    def claim(self, worker_id: str, limit: int = 10) -> List[Dict[str, Any]]: ...

    def complete(self, job_id: str) -> None: ...

    def fail(self, job_id: str, error: str) -> None: ...

    def retry(self, job_id: str) -> bool: ...

    def stats(self) -> Dict[str, int]: ...
