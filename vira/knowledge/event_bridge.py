"""Bridge durable knowledge events onto the kernel event plane.

The API and worker can run in different processes. Every knowledge mutation is
written to ``knowledge_events``; this bridge polls new rows and republishes them
as kernel events, which the API forwards to the SSE stream. The cursor starts at
the current head so a restart never replays old history.
"""
from __future__ import annotations

import asyncio
from typing import Any, Optional, Tuple

from loguru import logger

from vira.platform.events import Event

from . import events


class KnowledgeEventBridge:
    def __init__(self, bus: Any, *, poll_interval: float = 1.0,
                 batch_size: int = 100) -> None:
        self.bus = bus
        self.poll_interval = max(0.1, float(poll_interval))
        self.batch_size = max(1, int(batch_size))
        self._cursor: Optional[Tuple[str, str]] = None
        self._task: Optional[asyncio.Task] = None
        self._running = False

    @property
    def cursor(self) -> Optional[Tuple[str, str]]:
        return self._cursor

    def seed(self, cursor: Optional[Tuple[str, str]] = None) -> None:
        self._cursor = cursor if cursor is not None else events.latest_cursor()

    async def poll_once(self) -> int:
        rows = events.events_after(self._cursor, limit=self.batch_size)
        published = 0
        for row in rows:
            event = Event(
                type=str(row["event"]),
                data={
                    "item_id": row.get("item_id"),
                    "knowledge_event_id": row["id"],
                    **(row.get("data") or {}),
                },
                source=str(row.get("actor") or "knowledge"),
            )
            try:
                await self.bus.publish(event)
                published += 1
            except Exception as exc:
                logger.warning("knowledge event bridge publish failed: {}", exc)
                break
            self._cursor = (str(row["created_at"]), str(row["id"]))
        return published

    async def start(self) -> None:
        if self._running:
            return
        self.seed()
        self._running = True
        self._task = asyncio.create_task(self._poll())

    async def stop(self) -> None:
        self._running = False
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def _poll(self) -> None:
        while self._running:
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("knowledge event bridge poll failed: {}", exc)
            await asyncio.sleep(self.poll_interval)
