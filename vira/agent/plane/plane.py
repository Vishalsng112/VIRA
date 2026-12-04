"""Facade for the Phase 6 agent plane."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from vira.agent.base_agent import BaseAgent
from vira.platform.kernel.supervisor import ComponentSupervisor

from vira.agent.plane.component import AgentComponent
from vira.agent.plane.directory import AgentDirectory, AgentRecord
from vira.agent.plane.router import AgentRouter, AgentRouterComponent
from vira.agent.plane.scheduler import AgentScheduler


class AgentPlane:
    """Owns the agent directory, scheduler and router for one supervisor.

    Agents are ordinary components, so add/restart/remove goes through the
    same supervisor and policy path as modules and sensors.
    """

    def __init__(self, supervisor: ComponentSupervisor, bus: Any, *,
                 scheduler: Optional[AgentScheduler] = None,
                 router_component_id: str = "core.agent_router",
                 retire_timeout: float = 10.0,
                 agent_message_bus: Any = None) -> None:
        self.supervisor = supervisor
        self.directory = AgentDirectory()
        self.scheduler = scheduler or AgentScheduler()
        self.router = AgentRouter(
            bus, self.directory, self.scheduler,
            agent_message_bus=agent_message_bus)
        self.router_component = AgentRouterComponent(
            self.router, component_id=router_component_id)
        self._by_agent: Dict[str, AgentComponent] = {}
        self._retire_timeout = retire_timeout
        self._started = False
        self.supervisor.register(self.router_component)

    @property
    def started(self) -> bool:
        return self._started

    def register(self, agent: BaseAgent) -> AgentComponent:
        if agent.agent_id in self._by_agent:
            raise ValueError(f"agent {agent.agent_id!r} is already registered")
        component = AgentComponent(
            agent, self.directory, self.scheduler,
            retire_timeout=self._retire_timeout)
        self.supervisor.register(component)
        self._by_agent[agent.agent_id] = component
        return component

    def component(self, agent_id: str) -> Optional[AgentComponent]:
        return self._by_agent.get(agent_id)

    def records(self) -> List[AgentRecord]:
        return self.directory.records()

    async def start(self) -> None:
        await self.supervisor.start_all()
        self._started = True

    async def add_agent(self, agent: BaseAgent) -> AgentComponent:
        component = self.register(agent)
        await self.supervisor.start_component(component.manifest.id)
        return component

    async def update_agent(self, agent_id: str, agent: BaseAgent) -> AgentComponent:
        component = self._by_agent.get(agent_id)
        if component is None:
            raise KeyError(f"agent {agent_id!r} is not registered")
        await component.update(agent)
        self.supervisor.update_component(component)
        return component

    async def restart_agent(self, agent_id: str,
                            deadline_seconds: float = 5.0) -> None:
        component = self._by_agent.get(agent_id)
        if component is None:
            raise KeyError(f"agent {agent_id!r} is not registered")
        await self.supervisor.restart_component(
            component.manifest.id, deadline_seconds=deadline_seconds)

    def set_enabled(self, agent_id: str, enabled: bool) -> bool:
        component = self._by_agent.get(agent_id)
        if component is None:
            return False
        return self.directory.set_enabled(agent_id, enabled) is not None

    async def remove_agent(self, agent_id: str,
                           deadline_seconds: float = 5.0) -> bool:
        component = self._by_agent.get(agent_id)
        if component is None:
            return False
        removed = await self.supervisor.unregister_component(
            component.manifest.id, deadline_seconds=deadline_seconds)
        if removed:
            self._by_agent.pop(agent_id, None)
        return removed

    async def drain(self, agent_id: Optional[str] = None,
                    timeout: float = 5.0) -> bool:
        drained = await self.scheduler.drain(agent_id, timeout=timeout)
        if agent_id is None:
            for component in list(self._by_agent.values()):
                await component.wait_retired()
        else:
            component = self._by_agent.get(agent_id)
            if component is not None:
                await component.wait_retired()
        return drained

    async def stop(self, deadline_seconds: float = 5.0) -> None:
        await self.supervisor.stop_all(deadline_seconds=deadline_seconds)
        self._started = False
        self._by_agent.clear()

    def health(self) -> Dict[str, Any]:
        components = self.supervisor.health()
        agents = {
            record.agent_id: {
                "component_id": record.component_id,
                "name": record.name,
                "version": record.version,
                "epoch": record.epoch,
                "health": components.get(record.component_id, {}),
            }
            for record in self.directory.records()
        }
        status = "healthy"
        if any(item["health"].get("health") in {"failed", "degraded"}
               for item in agents.values()):
            status = "degraded"
        return {
            "status": status,
            "directory_epoch": self.directory.epoch,
            "agents": agents,
            "scheduler": self.scheduler.metrics(),
        }
