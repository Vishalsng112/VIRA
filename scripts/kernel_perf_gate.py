#!/usr/bin/env python3
"""Performance gate for the kernel supervisor and event plane.

    python3 scripts/kernel_perf_gate.py --quick
    python3 scripts/kernel_perf_gate.py --json
    python3 scripts/kernel_perf_gate.py --boot

Exit code is non-zero when a budget is exceeded.
"""
from __future__ import annotations

import argparse
import asyncio
import json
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


async def event_gate(events: int, subscribers: int) -> Dict[str, Any]:
    bus = EventBus(
        contracts=ContractRegistry(require_contracts=False),
        queue_size=max(events * 2, 512),
        authorizer=AllowAllEventAuthorizer(),
    )
    await bus.start()
    delivered = 0
    done = asyncio.Event()
    expected = events * subscribers

    async def handler(event: Event) -> None:
        nonlocal delivered
        delivered += 1
        if delivered >= expected:
            done.set()

    for _ in range(subscribers):
        bus.subscribe("perf.event", handler)
    started = time.perf_counter()
    for _ in range(events):
        await bus.publish(Event("perf.event", {"n": 1}))
    try:
        await asyncio.wait_for(done.wait(), timeout=30)
    except asyncio.TimeoutError:
        pass
    elapsed = time.perf_counter() - started
    await bus.stop()
    return {
        "events": events,
        "subscribers": subscribers,
        "delivered": delivered,
        "elapsed_ms": round(elapsed * 1000, 2),
        "events_per_second": round(events / elapsed, 1) if elapsed else 0,
        "deliveries_per_second": (
            round(delivered / elapsed, 1) if elapsed else 0),
    }


def index_gate(agents: int, lookups: int) -> Dict[str, Any]:
    directory = AgentDirectory()
    for index in range(agents):
        directory.add(AgentRecord(
            agent_id=f"agent-{index}",
            component_id=f"agent.agent-{index}",
            name=f"Agent {index}",
            version="1.0.0",
            agent=None,
            manifest=Manifest(id=f"agent.agent-{index}", kind="agent"),
            subscribed_events=("perf.event",) if index % 2 else ("other.event",),
        ))
    snapshot = directory.snapshot
    started = time.perf_counter()
    for _ in range(lookups):
        snapshot.for_event("perf.event")
    elapsed = time.perf_counter() - started
    return {
        "agents": agents,
        "lookups": lookups,
        "us_per_lookup": (
            round(elapsed / lookups * 1_000_000, 3) if lookups else 0),
    }


def swap_gate(agents: int) -> Dict[str, Any]:
    directory = AgentDirectory()
    for index in range(agents):
        directory.add(AgentRecord(
            agent_id=f"agent-{index}",
            component_id=f"agent.agent-{index}",
            name=f"Agent {index}",
            version="1.0.0",
            agent=None,
            manifest=Manifest(id=f"agent.agent-{index}", kind="agent"),
            subscribed_events=("perf.event",),
        ))
    started = time.perf_counter()
    directory.add(AgentRecord(
        agent_id="agent-swap",
        component_id="agent.agent-swap",
        name="Swap",
        version="1.0.0",
        agent=None,
        manifest=Manifest(id="agent.agent-swap", kind="agent"),
        subscribed_events=("perf.event",),
    ))
    elapsed = time.perf_counter() - started
    return {"agents": agents, "swap_ms": round(elapsed * 1000, 3)}


def boot_gate() -> Dict[str, Any]:
    import subprocess
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "kernel_boot_bench.py"),
         "--json"],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    if result.returncode != 0:
        return {"ok": False, "error": result.stdout + result.stderr}
    payload = json.loads(result.stdout)
    return {"ok": bool(payload.get("ok")), "seconds": payload.get("seconds")}


def evaluate(args) -> Dict[str, Any]:
    if args.quick:
        events, subscribers = 100, 2
        agents, lookups = 50, 200
    else:
        events, subscribers = 1000, 8
        agents, lookups = 200, 2000
    failures: List[str] = []
    event = asyncio.run(event_gate(events, subscribers))
    index = index_gate(agents, lookups)
    swap = swap_gate(agents)
    result: Dict[str, Any] = {
        "event_bus": event,
        "agent_index": index,
        "routing_swap": swap,
        "budgets": {
            "min_events_per_second": args.min_events_per_second,
            "min_us_per_lookup_ceiling": args.max_us_per_lookup,
            "max_swap_ms": args.max_swap_ms,
        },
    }
    if event["events_per_second"] < args.min_events_per_second:
        failures.append(
            f"event throughput {event['events_per_second']} < "
            f"{args.min_events_per_second}")
    if index["us_per_lookup"] > args.max_us_per_lookup:
        failures.append(
            f"index lookup {index['us_per_lookup']}us > "
            f"{args.max_us_per_lookup}us")
    if swap["swap_ms"] > args.max_swap_ms:
        failures.append(
            f"routing swap {swap['swap_ms']}ms > {args.max_swap_ms}ms")
    if args.boot:
        boot = boot_gate()
        result["boot"] = boot
        if not boot.get("ok") or boot.get("seconds", 999) > args.max_boot_seconds:
            failures.append(
                f"boot {boot.get('seconds')}s > {args.max_boot_seconds}s")
    result["ok"] = not failures
    result["failures"] = failures
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--boot", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--min-events-per-second", type=float, default=5000)
    parser.add_argument("--max-us-per-lookup", type=float, default=25.0)
    parser.add_argument("--max-swap-ms", type=float, default=50.0)
    parser.add_argument("--max-boot-seconds", type=float, default=3.0)
    args = parser.parse_args(argv)
    result = evaluate(args)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"Kernel performance gate: {'ok' if result['ok'] else 'FAILED'}")
        print(f"  events/s: {result['event_bus']['events_per_second']}")
        print(f"  index:    {result['agent_index']['us_per_lookup']} us/lookup")
        print(f"  swap:     {result['routing_swap']['swap_ms']} ms")
        if "boot" in result:
            print(f"  boot:     {result['boot'].get('seconds')} s")
        for failure in result["failures"]:
            print(f"  - {failure}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
