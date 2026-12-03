"""Background subagent sessions.

A parent agent starts a specialist with :meth:`SubagentManager.start`. The
child gets its own run, fresh context, restricted tools and a bounded task. The
parent continues immediately; it can check, wait or cancel with the `subagent`
tool, and the parent timeline receives started/finished events.

Children are deliberately not nested beyond ``max_depth`` (default 1), so a
subagent cannot fan out without bound.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Optional

from loguru import logger

from vira.agent.progress import hub
from vira.agent.runtime import cancellation, run_store
from vira.identity.auth import database
from vira.integrations import notifications

Runner = Callable[[str], Awaitable[str]]
ParentEvent = Callable[[Dict[str, Any]], None]


@dataclass
class SubagentLimits:
    max_concurrent: int = 3
    timeout_seconds: float = 300.0
    max_depth: int = 1


def _clip(text: Any, limit: int = 20000) -> str:
    value = text if isinstance(text, str) else str(text)
    if len(value) <= limit:
        return value
    return value[:limit] + f"\n...[{len(value) - limit} chars omitted]"


def event_sink(run_id: str):
    """Progress callback that records events for a detached child run."""
    def emit(event: Dict[str, Any]) -> None:
        item = dict(event)
        item.setdefault("ts", time.time())
        try:
            run_store.append(run_id, str(item.get("type") or "event"), item)
        except Exception as exc:
            logger.debug("subagent event persist failed: {}", exc)
        try:
            hub.emit(run_id, item)
        except Exception:
            pass
    return emit


def _parent_event(parent_run_id: Optional[str], event_type: str,
                  payload: Dict[str, Any]) -> None:
    if not parent_run_id:
        return
    event = {"type": event_type, "ts": time.time(), "run_id": parent_run_id, **payload}
    try:
        run_store.append(parent_run_id, event_type, event)
    except Exception as exc:
        logger.debug("parent subagent event persist failed: {}", exc)
    try:
        hub.emit(parent_run_id, event)
    except Exception:
        pass


def _notify(user_id: int, run_id: str, definition: str, status: str,
            result: Optional[str] = None, error: Optional[str] = None) -> None:
    """In-app notification so a finished child is not lost if the parent ended."""
    if not user_id:
        return
    body = (result or error or "").strip()
    try:
        notifications.create(
            int(user_id),
            f"{definition} subagent {status}",
            body[:500],
            kind="agent",
            data={"run_id": run_id, "status": status},
            dedupe_key=f"subagent:{run_id}:{status}",
        )
    except Exception as exc:
        logger.debug("subagent notification failed: {}", exc)


class SubagentManager:
    def __init__(self) -> None:
        self._tasks: Dict[str, asyncio.Task] = {}

    def active(self, run_id: str) -> bool:
        task = self._tasks.get(run_id)
        return bool(task and not task.done())

    async def start(
        self,
        *,
        runner: Runner,
        definition: str,
        task: str,
        user_id: int,
        conversation_id: Optional[str],
        parent_run_id: Optional[str],
        correlation_id: Optional[str] = None,
        depth: int = 1,
        limits: Optional[SubagentLimits] = None,
        parent_event: Optional[ParentEvent] = None,
    ) -> Dict[str, Any]:
        limits = limits or SubagentLimits()
        if not conversation_id:
            raise ValueError("a subagent needs a conversation")
        if depth > limits.max_depth:
            raise ValueError(
                f"subagent depth {depth} exceeds the limit of {limits.max_depth}")
        active = database.count_active_subagents(user_id)
        if active >= limits.max_concurrent:
            raise ValueError(
                f"too many active subagents ({active}/{limits.max_concurrent})")
        run_id = database.create_subagent_run(
            parent_run_id or "", conversation_id, user_id, definition,
            correlation_id, definition, depth,
        )
        payload = {
            "run_id": run_id,
            "parent_run_id": parent_run_id,
            "agent": definition,
            "task": _clip(task, 500),
            "depth": depth,
        }
        if parent_event is not None:
            try:
                parent_event({"type": "subagent_started", **payload})
            except Exception:
                pass
        else:
            _parent_event(parent_run_id, "subagent_started", payload)

        async def wrapped() -> None:
            def emit_finished(finished: Dict[str, Any]) -> None:
                if parent_event is not None:
                    try:
                        parent_event({"type": "subagent_finished", **finished})
                    except Exception:
                        pass
                else:
                    _parent_event(parent_run_id, "subagent_finished", finished)

            database.set_run_result(run_id, "running")
            try:
                text = await asyncio.wait_for(
                    runner(run_id), timeout=max(1.0, limits.timeout_seconds))
                if cancellation.is_cancelled(run_id):
                    database.set_run_result(run_id, "cancelled",
                                            error="cancelled by user")
                    _notify(user_id, run_id, definition, "cancelled",
                            error="cancelled")
                    emit_finished({**payload, "status": "cancelled"})
                    return
                text = _clip(text)
                database.set_run_result(run_id, "succeeded", result_text=text)
                _notify(user_id, run_id, definition, "succeeded", result=text)
                emit_finished({**payload, "status": "succeeded",
                               "result": _clip(text, 1200)})
            except asyncio.CancelledError:
                database.set_run_result(run_id, "cancelled", error="cancelled by user")
                _notify(user_id, run_id, definition, "cancelled", error="cancelled")
                emit_finished({**payload, "status": "cancelled"})
                raise
            except asyncio.TimeoutError:
                database.set_run_result(
                    run_id, "failed", error=f"timed out after {limits.timeout_seconds:.0f}s")
                _notify(user_id, run_id, definition, "timed out",
                        error=f"timed out after {limits.timeout_seconds:.0f}s")
                emit_finished({**payload, "status": "failed", "error": "timed out"})
            except Exception as exc:
                logger.warning("subagent {} failed: {}", run_id, exc)
                database.set_run_result(
                    run_id, "failed", error=f"{type(exc).__name__}: {exc}")
                _notify(user_id, run_id, definition, "failed", error=str(exc))
                emit_finished({**payload, "status": "failed", "error": str(exc)})
            finally:
                self._tasks.pop(run_id, None)

        self._tasks[run_id] = asyncio.create_task(wrapped())
        return {"run_id": run_id, "status": "queued", "agent": definition}

    def status(self, run_id: str, user_id: int) -> Optional[Dict[str, Any]]:
        run = database.get_run(run_id, user_id)
        if not run or run.get("kind") != "subagent":
            return None
        return {
            "run_id": run.get("id"),
            "parent_run_id": run.get("parent_run_id"),
            "agent": run.get("agent_id"),
            "status": run.get("status"),
            "result": run.get("result_text"),
            "error": run.get("error"),
            "created_at": run.get("created_at"),
            "updated_at": run.get("updated_at"),
        }

    async def wait(self, run_id: str, user_id: int,
                   timeout: float = 120.0) -> Optional[Dict[str, Any]]:
        task = self._tasks.get(run_id)
        if task is not None:
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=max(0.1, timeout))
            except asyncio.TimeoutError:
                pass
            except asyncio.CancelledError:
                pass
        return self.status(run_id, user_id)

    def cancel(self, run_id: str, user_id: int) -> bool:
        run = database.get_run(run_id, user_id)
        if not run or run.get("kind") != "subagent":
            return False
        cancellation.request(run_id)
        task = self._tasks.get(run_id)
        if task is not None and not task.done():
            task.cancel()
            return True
        if run.get("status") in {"queued", "running"}:
            database.set_run_result(run_id, "cancelled", error="cancelled by user")
            return True
        return False


manager = SubagentManager()


def parent_events_for(run_id: Optional[str]) -> ParentEvent:
    """Callback used by an agent loop to surface child events live."""
    def emit(event: Dict[str, Any]) -> None:
        _parent_event(run_id, str(event.get("type") or "subagent_event"), event)
    return emit
