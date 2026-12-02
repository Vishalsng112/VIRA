"""Progress events for framework tools outside an agent loop."""
from __future__ import annotations

import time
from typing import Any, Dict

from loguru import logger

from vira.agent.progress import hub
from vira.agent_runtime import run_store


def emit_run_event(run_id: str, event_type: str, payload: Dict[str, Any]) -> None:
    if not run_id:
        return
    event = {"type": event_type, "ts": time.time(), "run_id": run_id, **payload}
    try:
        run_store.append(run_id, event_type, event)
    except Exception as exc:
        logger.debug("run event persist failed: {}", exc)
    try:
        hub.emit(run_id, event)
    except Exception:
        pass
