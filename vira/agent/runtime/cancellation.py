"""Cooperative cancellation for agent runs.

A request is written to the run row so any worker process can observe it.  The
in-process set keeps the common same-worker path free of repeated database
reads while the database flag supplies cross-worker durability.
"""
from __future__ import annotations

from threading import Lock
from typing import Set

from loguru import logger

from vira.identity.auth import database

_LOCK = Lock()
_CANCELLED: Set[str] = set()


class RunCancelled(Exception):
    """Raised inside a loop when the user cancels the run."""


def request(run_id: str) -> None:
    if not run_id:
        return
    run_id = str(run_id)
    with _LOCK:
        _CANCELLED.add(run_id)
    try:
        database.request_run_cancel(run_id)
    except Exception as exc:
        logger.warning("Could not persist cancellation for {}: {}",
                       run_id, exc)


def is_cancelled(run_id: str | None) -> bool:
    if not run_id:
        return False
    run_id = str(run_id)
    with _LOCK:
        if run_id in _CANCELLED:
            return True
    try:
        if database.is_run_cancel_requested(run_id):
            with _LOCK:
                _CANCELLED.add(run_id)
            return True
    except Exception as exc:
        logger.debug("Could not read cancellation for {}: {}", run_id, exc)
    return False


def clear(run_id: str | None) -> None:
    """Clear the local cache; the durable run flag is terminal state."""
    if not run_id:
        return
    with _LOCK:
        _CANCELLED.discard(str(run_id))
