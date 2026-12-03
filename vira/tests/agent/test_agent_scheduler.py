"""Agent scheduler tracks every direct and re-entrant task."""
from __future__ import annotations

import asyncio
import unittest

from vira.agent.plane.directory import AgentRecord
from vira.agent.plane.scheduler import AgentScheduler
from vira.core.component_manifest import Manifest


class _DirectAgent:
    agent_id = "direct"

    def __init__(self) -> None:
        self.started = 0
        self.gate = asyncio.Event()

    async def run_task(self, request):
        self.started += 1
        await self.gate.wait()
        return request

    async def run(self, input_data=None):
        self.started += 1
        await self.gate.wait()
        return input_data


class _ReentrantAgent:
    agent_id = "reentrant"

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.gate = asyncio.Event()

    async def handle(self, event):
        self.started.set()
        await self.gate.wait()


def _record(agent) -> AgentRecord:
    manifest = Manifest(id=f"agent.{agent.agent_id}", kind="agent")
    return AgentRecord(
        agent_id=agent.agent_id, component_id=manifest.id,
        name=agent.agent_id, version="1.0.0", agent=agent,
        manifest=manifest, reentrant=True, subscribed_events=("*",))


class AgentSchedulerTests(unittest.IsolatedAsyncioTestCase):
    async def test_multiple_direct_tasks_are_counted_and_cancelled(self):
        scheduler = AgentScheduler(max_concurrent=4)
        agent = _DirectAgent()
        first = asyncio.create_task(scheduler.run_task(agent, "one"))
        second = asyncio.create_task(scheduler.run_task(agent, "two"))
        for _ in range(100):
            if agent.started == 2:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(agent.started, 2)
        self.assertEqual(scheduler.pending("direct"), 2)

        scheduler.cancel("direct")
        for task in (first, second):
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(scheduler.pending(), 0)

    async def test_reentrant_task_cancellation_clears_pending(self):
        scheduler = AgentScheduler()
        agent = _ReentrantAgent()
        scheduler.submit(_record(agent), object())
        await asyncio.wait_for(agent.started.wait(), timeout=2)
        self.assertEqual(scheduler.pending("reentrant"), 1)

        scheduler.cancel("reentrant")
        await asyncio.sleep(0)
        self.assertEqual(scheduler.pending(), 0)

    async def test_cancel_all_clears_direct_and_reentrant_tasks(self):
        scheduler = AgentScheduler(max_concurrent=4)
        direct = _DirectAgent()
        reentrant = _ReentrantAgent()
        task = asyncio.create_task(scheduler.run_agent(direct, "x"))
        scheduler.submit(_record(reentrant), object())
        await asyncio.wait_for(reentrant.started.wait(), timeout=2)
        for _ in range(100):
            if direct.started:
                break
            await asyncio.sleep(0.01)

        scheduler.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0)
        self.assertEqual(scheduler.pending(), 0)


if __name__ == "__main__":
    unittest.main()
