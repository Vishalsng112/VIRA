"""Process-wide cooperative cancellation for agent runs."""
from __future__ import annotations

from threading import Lock
from typing import Set

_LOCK = Lock()
_CANCELLED: Set[str] = set()


class RunCancelled(Exception):
    """Raised inside a loop when the user cancels the run."""


def request(run_id: str) -> None:
    if run_id:
        with _LOCK:
            _CANCELLED.add(str(run_id))


def is_cancelled(run_id: str | None) -> bool:
    if not run_id:
        return False
    with _LOCK:
        return str(run_id) in _CANCELLED


def clear(run_id: str | None) -> None:
    if not run_id:
        return
    with _LOCK:
        _CANCELLED.discard(str(run_id))
