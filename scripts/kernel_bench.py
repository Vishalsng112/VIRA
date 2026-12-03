#!/usr/bin/env python3
"""Kernel baseline benchmark: event dispatch and current router lookup.

This is Phase 0 evidence for the supervisor rewrite. It intentionally measures
the current implementation, not the target one, so regressions and improvements
are comparable.

    python3 scripts/kernel_bench.py
    python3 scripts/kernel_bench.py --events 5000 --subscribers 8 --json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import resource
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vira.agent.plane import AgentDirectory, AgentRecord  # noqa: E402
from vira.platform.events import (  # noqa: E402
    ContractRegistry,
    Event,
    EventBus,
)
from vira.core.component_manifest import Manifest  # noqa: E402
from vira.platform.kernel.policy import AllowAllEventAuthorizer  # noqa: E402


async def bench_event_bus(events: int, subscribers: int) -> Dict[str, Any]:
    bus = EventBus(
        contracts=ContractRegistry(require_contracts=False),
        queue_size=max(events * 2, 1000),
        authorizer=AllowAllEventAuthorizer(),
    )
    await bus.start()
    stamps: List[float] = []
    expected = events * (subscribers + 1)
    done = asyncio.Event()
    lock = asyncio.Lock()

    async def handler(event: Event) -> None:
        stamps.append(time.perf_counter())
        async with lock:
            if len(stamps) >= expected:
                done.set()

    for index in range(subscribers):
        bus.subscribe(f"bench.event", handler)
    # One wildcard subscriber is the common router pattern.
    bus.subscribe_all(handler)

    started = time.perf_counter()
    for _ in range(events):
        await bus.publish(Event(type="bench.event", data={"n": 1}))
    try:
        await asyncio.wait_for(done.wait(), timeout=30)
    except asyncio.TimeoutError:
        pass
    elapsed = time.perf_counter() - started
    await bus.stop()
    ordered = sorted(stamps)
    def pct(p: float) -> float:
        if not ordered:
            return 0.0
        index = min(len(ordered) - 1, int(len(ordered) * p))
        return (ordered[index] - started) * 1000
    return {
        "events": events,
        "subscribers": subscribers + 1,
        "delivered": len(stamps),
        "elapsed_ms": round(elapsed * 1000, 2),
        "events_per_second": round(events / elapsed, 1) if elapsed else 0,
        "deliveries_per_second": round(len(stamps) / elapsed, 1) if elapsed else 0,
        "p50_ms": round(pct(0.50), 3),
        "p95_ms": round(pct(0.95), 3),
        "p99_ms": round(pct(0.99), 3),
    }


async def bench_router_scan(agents: int, lookups: int) -> Dict[str, Any]:
    directory = AgentDirectory()
    for index in range(agents):
        record = AgentRecord(
            agent_id=f"agent-{index}",
            component_id=f"agent.agent-{index}",
            name=f"Agent {index}",
            version="1.0.0",
            agent=None,
            manifest=Manifest(id=f"agent.agent-{index}", kind="agent"),
            subscribed_events=(
                ("user.message",) if index % 2 else ("device.battery",)),
        )
        directory.add(record)
    snapshot = directory.snapshot
    started = time.perf_counter()
    for _ in range(lookups):
        snapshot.for_event("user.message")
    elapsed = time.perf_counter() - started
    return {
        "agents": agents,
        "lookups": lookups,
        "elapsed_ms": round(elapsed * 1000, 2),
        "lookups_per_second": round(lookups / elapsed, 1) if elapsed else 0,
        "us_per_lookup": round(elapsed / lookups * 1_000_000, 2) if lookups else 0,
    }


def memory_mb() -> float:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


async def main_async(args) -> Dict[str, Any]:
    event_result = await bench_event_bus(args.events, args.subscribers)
    router_result = await bench_router_scan(args.router_agents, args.router_lookups)
    return {
        "phase": 0,
        "python": sys.version.split()[0],
        "event_bus": event_result,
        "router_scan": router_result,
        "max_rss_mb": memory_mb(),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=int, default=2000)
    parser.add_argument("--subscribers", type=int, default=8)
    parser.add_argument("--router-agents", type=int, default=200)
    parser.add_argument("--router-lookups", type=int, default=2000)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = asyncio.run(main_async(args))
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    bus = result["event_bus"]
    router = result["router_scan"]
    print("Kernel baseline (new supervisor + event plane)")
    print(f"Python: {result['python']}  RSS: {result['max_rss_mb']} MB")
    print()
    print("Event bus")
    print(f"  {bus['events']} events x {bus['subscribers']} subscribers")
    print(f"  {bus['events_per_second']} events/s, "
          f"{bus['deliveries_per_second']} deliveries/s")
    print(f"  p50 {bus['p50_ms']} ms  p95 {bus['p95_ms']} ms  "
          f"p99 {bus['p99_ms']} ms")
    print()
    print("Agent event index")
    print(f"  {router['agents']} agents, {router['lookups']} lookups")
    print(f"  {router['us_per_lookup']} us/lookup, "
          f"{router['lookups_per_second']} lookups/s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
