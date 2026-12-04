"""Agents as supervised components with epoch-scoped updates."""
from __future__ import annotations

import asyncio
import re
from typing import Any, List, Optional

from loguru import logger

from vira.agent.base_agent import BaseAgent
from vira.agent.orchestration.types import AgentState
from vira.core.component import ComponentContext, Health
from vira.core.component_manifest import Manifest

from vira.agent.plane.directory import AgentDirectory, AgentRecord
from vira.agent.plane.scheduler import AgentScheduler


def component_id_for_agent(agent_id: str) -> str:
    safe = re.sub(r"[^a-z0-9._-]+", "-", str(agent_id).lower()).strip("-")
    if not safe or not re.match(r"^[a-z0-9]", safe):
        safe = f"a-{safe}".strip("-")
    return f"agent.{safe[:110]}"


def _capability_name(value: str) -> str:
    name = re.sub(r"[^a-z0-9._-]+", "-", str(value).lower()).strip("-")
    return name or "agent"


def agent_manifest(agent: BaseAgent, *,
                   component_id: Optional[str] = None) -> Manifest:
    capabilities = tuple(dict.fromkeys(
        _capability_name(item.name) for item in (agent.capabilities or [])))
    provides = tuple(dict.fromkeys(
        (f"agent.{_capability_name(agent.name)}",) + capabilities))
    events = tuple(dict.fromkeys(
        str(item) for item in (agent.subscribed_events or [])))
    return Manifest(
        id=component_id or component_id_for_agent(agent.agent_id),
        kind="agent",
        version=str(getattr(agent, "version", "1.0.0")),
        provides=provides,
        consumes_events=events,
    )


class AgentComponent:
    def __init__(self, agent: BaseAgent, directory: AgentDirectory,
                 scheduler: Optional[AgentScheduler] = None,
                 *, component_id: Optional[str] = None,
                 retire_timeout: float = 10.0) -> None:
        self.agent = agent
        self.directory = directory
        self.scheduler = scheduler
        self._retire_timeout = max(0.0, float(retire_timeout))
        self.manifest = agent_manifest(agent, component_id=component_id)
        self._record: Optional[AgentRecord] = None
        self._retire_tasks: List[asyncio.Task] = []

    @property
    def agent_id(self) -> str:
        return self.agent.agent_id

    @property
    def record(self) -> Optional[AgentRecord]:
        return self._record

    @property
    def running(self) -> bool:
        return self._record is not None

    def _make_record(self, agent: BaseAgent) -> AgentRecord:
        manifest = agent_manifest(agent, component_id=self.manifest.id)
        return AgentRecord(
            agent_id=agent.agent_id,
            component_id=manifest.id,
            name=agent.name,
            version=str(getattr(agent, "version", "1.0.0")),
            agent=agent,
            manifest=manifest,
            reentrant=bool(getattr(agent, "reentrant", False)),
            capabilities=tuple(
                str(item.name) for item in (agent.capabilities or [])),
            subscribed_events=tuple(
                str(item) for item in (agent.subscribed_events or [])),
        )

    async def validate(self) -> None:
        self.manifest.validate()
        agent_id = getattr(self.agent, "agent_id", "")
        if not agent_id:
            raise ValueError(f"{self.manifest.id}: agent has no id")
        if not getattr(self.agent, "name", ""):
            raise ValueError(f"{self.manifest.id}: agent has no name")

    async def start(self, ctx: ComponentContext) -> None:
        await self.agent.initialize()
        await self.agent.start()
        self._record = self.directory.add(self._make_record(self.agent))

    async def update(self, agent: BaseAgent) -> AgentRecord:
        """Swap to a new agent version without stopping in-flight runs."""
        if agent.agent_id != self.agent_id:
            raise ValueError(
                f"cannot update {self.agent_id} with agent {agent.agent_id}")
        new_manifest = agent_manifest(agent, component_id=self.manifest.id)
        new_manifest.validate()
        if self._record is None:
            self.agent = agent
            self.manifest = new_manifest
            return self._make_record(agent)

        await agent.initialize()
        await agent.start()
        previous = self._record
        self.agent = agent
        self.manifest = new_manifest
        self._record = self.directory.replace(self._make_record(agent))
        if self.scheduler is not None:
            self.scheduler.retarget(self.agent_id, self._record)
            task = asyncio.create_task(self._retire(previous))
            self._retire_tasks.append(task)
            task.add_done_callback(self._forget_retire_task)
        return self._record

    def _forget_retire_task(self, task: asyncio.Task) -> None:
        if task in self._retire_tasks:
            self._retire_tasks.remove(task)

    async def _retire(self, record: AgentRecord) -> None:
        """Let old-epoch runs finish, then stop the replaced agent."""
        if self.scheduler is not None:
            drained = await self.scheduler.drain(
                record.agent_id, epoch=record.epoch,
                timeout=self._retire_timeout)
            if not drained:
                logger.warning(
                    "agent {} epoch {} did not drain before retirement",
                    record.agent_id, record.epoch)
        try:
            await record.agent.stop()
        except Exception as exc:
            logger.error("agent {} failed to stop: {}",
                         record.agent_id, exc)

    async def drain(self, deadline_seconds: float) -> None:
        record, self._record = self._record, None
        if record is None:
            return
        self.directory.remove(record.agent_id)
        if self.scheduler is not None:
            self.scheduler.drop_queued(record.agent_id)
            drained = await self.scheduler.drain(
                record.agent_id, timeout=deadline_seconds)
            if not drained:
                logger.warning(
                    "agent {} drain timed out; cancelling remaining work",
                    record.agent_id)
                self.scheduler.cancel(record.agent_id)

    async def stop(self) -> None:
        record, self._record = self._record, None
        if record is not None:
            self.directory.remove(record.agent_id)
        if record is not None and self.scheduler is not None:
            self.scheduler.cancel(record.agent_id)
        try:
            await self.agent.stop()
        except Exception as exc:
            logger.error("agent {} failed to stop: {}",
                         self.agent_id, exc)
        await self.wait_retired()

    async def wait_retired(self) -> None:
        tasks = list(self._retire_tasks)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._retire_tasks.clear()

    def health(self) -> Health:
        if self._record is None:
            return Health.degraded("not running")
        state = getattr(self.agent, "state", None)
        if state == AgentState.FAILED:
            return Health.failed("agent state failed")
        if state == AgentState.TERMINATED:
            return Health.degraded("agent terminated")
        return Health.healthy()
