"""In-process metrics registry for requests, tools, runs and events."""

from __future__ import annotations

from threading import Lock


class MetricsService:
    def __init__(self) -> None:
        self._lock = Lock()
        self._counters: dict[str, int] = {}
        self._gauges: dict[str, float] = {}

    def increment(self, name: str, value: int = 1) -> None:
        with self._lock:
            self._counters[name] = self._counters.get(name, 0) + int(value)

    def set(self, name: str, value: float) -> None:
        with self._lock:
            self._gauges[name] = float(value)

    def counter(self, name: str) -> int:
        with self._lock:
            return self._counters.get(name, 0)

    def snapshot(self) -> dict[str, dict[str, float]]:
        with self._lock:
            return {
                "counters": dict(self._counters),
                "gauges": dict(self._gauges),
            }

    def record_request(self, method: str, path: str, status: int) -> None:
        self.increment("http.requests")
        self.increment(f"http.method.{method.upper()}")
        self.increment(f"http.status.{status}")

    def record_tool(self, name: str, ok: bool) -> None:
        self.increment("tools.calls")
        self.increment(f"tools.{name}.{'ok' if ok else 'failed'}")

    def record_run(self, status: str) -> None:
        self.increment("agent.runs")
        self.increment(f"agent.runs.{status}")

    def record_event(self, status: str) -> None:
        self.increment("events.published")
        self.increment(f"events.{status}")
