#!/usr/bin/env python3
"""Benchmark the new event plane (contracts + copy-on-write dispatch)."""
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

from vira.platform.events import ContractRegistry, Event, EventBus, EventContract  # noqa: E402
from vira.platform.kernel.policy import AllowAllEventAuthorizer  # noqa: E402


async def bench(events: int, subscribers: int) -> Dict[str, Any]:
    contracts = ContractRegistry()
    contracts.register(EventContract("bench.event"))
    bus = EventBus(contracts=contracts, queue_size=max(events * 2, 1000),
                   authorizer=AllowAllEventAuthorizer())
    await bus.start()
    stamps: List[float] = []
    expected = events * subscribers
    done = asyncio.Event()
    lock = asyncio.Lock()

    async def handler(event: Event) -> None:
        stamps.append(time.perf_counter())
        async with lock:
            if len(stamps) >= expected:
                done.set()

    for _ in range(subscribers):
        bus.subscribe("bench.event", handler)
    started = time.perf_counter()
    for _ in range(events):
        await bus.publish(Event("bench.event"))
    await asyncio.wait_for(done.wait(), timeout=30)
    elapsed = time.perf_counter() - started
    metrics = bus.metrics()
    await bus.stop()
    ordered = sorted(stamps)
    def pct(p: float) -> float:
        if not ordered:
            return 0.0
        index = min(len(ordered) - 1, int(len(ordered) * p))
        return (ordered[index] - started) * 1000
    return {
        "events": events,
        "subscribers": subscribers,
        "delivered": len(stamps),
        "elapsed_ms": round(elapsed * 1000, 2),
        "events_per_second": round(events / elapsed, 1) if elapsed else 0,
        "deliveries_per_second": round(len(stamps) / elapsed, 1) if elapsed else 0,
        "p50_ms": round(pct(0.50), 3),
        "p95_ms": round(pct(0.95), 3),
        "p99_ms": round(pct(0.99), 3),
        "epoch": bus.epoch,
        "dropped": sum(item.get("dropped", 0) for item in metrics.values()),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=int, default=2000)
    parser.add_argument("--subscribers", type=int, default=8)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = asyncio.run(bench(args.events, args.subscribers))
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print("New event plane")
    print(f"  {result['events']} events x {result['subscribers']} subscribers")
    print(f"  {result['events_per_second']} events/s, "
          f"{result['deliveries_per_second']} deliveries/s")
    print(f"  p50 {result['p50_ms']} ms  p95 {result['p95_ms']} ms  "
          f"p99 {result['p99_ms']} ms")
    print(f"  epoch {result['epoch']}, dropped {result['dropped']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
