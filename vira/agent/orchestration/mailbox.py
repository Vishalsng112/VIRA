"""Durable agent mailbox with targeted, broadcast and request/reply delivery."""
from __future__ import annotations

import asyncio
import time
from typing import Any, Callable, Iterable, List, Optional, Sequence

from loguru import logger

from vira.agent.orchestration import mailbox_store
from vira.agent.orchestration.message_bus import AgentMessageBus
from vira.agent.orchestration.messages import AgentMessage

TargetResolver = Callable[[str], Iterable[Any]]
LocalAgentResolver = Callable[[], Sequence[str]]


def _agent_id(item: Any) -> str:
    if isinstance(item, dict):
        return str(item.get("agent_id") or "")
    return str(getattr(item, "agent_id", "") or "")


def _message(row: dict) -> AgentMessage:
    return AgentMessage(
        message_id=row["message_id"],
        type=row["type"],
        data=row.get("data"),
        sender_agent_id=row.get("sender_agent_id"),
        target_agent_ids=row.get("target_agent_ids") or [],
        correlation_id=row.get("correlation_id"),
        reply_to=row.get("reply_to"),
        created_at=row.get("created_at"),
        actor_user_id=row.get("actor_user_id"),
        device_id=row.get("device_id"),
        status=row.get("status"),
        attempts=int(row.get("attempts") or 0),
        last_error=row.get("last_error"),
    )


class AgentMailbox:
    """Persist agent messages, deliver locally and poll for remote deliveries.

    Message + delivery rows live in the normal VIRA database, so targeted
    messages survive restarts and can be picked up by the worker that hosts the
    recipient. The in-process bus remains the low-latency local notification
    path.
    """

    def __init__(self, bus: AgentMessageBus, *,
                 retention_days: int = 7,
                 poll_interval: float = 1.0,
                 target_resolver: Optional[TargetResolver] = None,
                 local_agents: Optional[LocalAgentResolver] = None) -> None:
        self.bus = bus
        self.retention_days = max(1, int(retention_days))
        self.poll_interval = max(0.1, float(poll_interval))
        self._target_resolver = target_resolver
        self._local_agents = local_agents
        self._task: Optional[asyncio.Task] = None
        self._running = False

    def set_target_resolver(self, resolver: TargetResolver) -> None:
        self._target_resolver = resolver

    def set_local_agents(self, resolver: LocalAgentResolver) -> None:
        self._local_agents = resolver

    # ------------------------------------------------------------------ send
    def _targets(self, event_type: str,
                 target_agent_ids: Optional[Sequence[str]],
                 sender_agent_id: Optional[str],
                 exclude_sender: bool) -> List[str]:
        if target_agent_ids is None:
            if self._target_resolver is None:
                return []
            candidates = [_agent_id(item)
                          for item in self._target_resolver(event_type)]
        else:
            candidates = [str(item) for item in target_agent_ids]
        results = [item for item in dict.fromkeys(candidates) if item]
        if exclude_sender and sender_agent_id:
            results = [item for item in results if item != sender_agent_id]
        return results

    async def send(self, *, sender_agent_id: Optional[str], event_type: str,
                   data: Any,
                   target_agent_ids: Optional[Sequence[str]] = None,
                   exclude_sender: bool = True,
                   correlation_id: Optional[str] = None,
                   reply_to: Optional[str] = None,
                   actor_user_id: Optional[int] = None,
                   device_id: Optional[str] = None,
                   expires_in_seconds: Optional[float] = None
                   ) -> AgentMessage:
        targets = self._targets(event_type, target_agent_ids,
                                sender_agent_id, exclude_sender)
        row = mailbox_store.create_message(
            event_type=event_type,
            data=data,
            sender_agent_id=sender_agent_id,
            recipients=targets,
            correlation_id=correlation_id,
            reply_to=reply_to,
            broadcast=target_agent_ids is None,
            actor_user_id=actor_user_id,
            device_id=device_id,
            expires_in_seconds=expires_in_seconds,
        )
        message = _message(row)
        local_ids = self._local_ids()
        if (not targets or self._local_agents is None or any(
                recipient in set(local_ids) for recipient in targets)):
            await self.bus.publish(message)
        for recipient in local_ids:
            if recipient in targets:
                mailbox_store.mark_delivered(message.message_id, recipient)
        return message

    # --------------------------------------------------------------- inbox
    def inbox(self, agent_id: str, *, status: Optional[str] = None,
              limit: int = 100) -> List[AgentMessage]:
        return [_message(row) for row in
                mailbox_store.list_inbox(agent_id, status=status, limit=limit)]

    def ack(self, message_id: str, agent_id: str) -> bool:
        return mailbox_store.mark_acked(message_id, agent_id)

    def fail(self, message_id: str, agent_id: str, error: str,
             *, retry: bool = False) -> bool:
        return mailbox_store.mark_failed(message_id, agent_id, error,
                                         retry=retry)

    # -------------------------------------------------------- request/reply
    async def request(self, *, sender_agent_id: Optional[str],
                      event_type: str, data: Any,
                      target_agent_ids: Optional[Sequence[str]] = None,
                      exclude_sender: bool = True,
                      timeout: float = 30.0,
                      poll_interval: float = 0.1,
                      actor_user_id: Optional[int] = None,
                      device_id: Optional[str] = None,
                      ) -> Optional[AgentMessage]:
        message = await self.send(
            sender_agent_id=sender_agent_id,
            event_type=event_type,
            data=data,
            target_agent_ids=target_agent_ids,
            exclude_sender=exclude_sender,
            actor_user_id=actor_user_id,
            device_id=device_id,
            expires_in_seconds=max(1.0, timeout),
        )
        deadline = time.monotonic() + max(0.0, float(timeout))
        while time.monotonic() < deadline:
            reply = mailbox_store.find_reply(message.message_id)
            if reply is not None:
                return _message(reply)
            await asyncio.sleep(max(0.02, float(poll_interval)))
        return None

    # ------------------------------------------------------------ delivery
    def _local_ids(self) -> List[str]:
        if self._local_agents is None:
            return []
        try:
            return [str(item) for item in self._local_agents() if item]
        except Exception:
            return []

    async def deliver_pending(self, limit: int = 100) -> int:
        ids = self._local_ids()
        if not ids:
            return 0
        delivered = 0
        for row in mailbox_store.pending_deliveries(ids, limit=limit):
            if not mailbox_store.mark_delivered(
                    row["message_id"], row["recipient_agent_id"]):
                continue
            await self.bus.publish(_message(row))
            delivered += 1
        return delivered

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._poll())

    async def stop(self) -> None:
        self._running = False
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _poll(self) -> None:
        while self._running:
            try:
                mailbox_store.expire_old()
                await self.deliver_pending()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("agent mailbox poll failed: {}", exc)
            await asyncio.sleep(self.poll_interval)
