"""Login failure throttling and account lockout."""

from __future__ import annotations

import time
from collections import defaultdict


class LoginThrottle:
    def __init__(
        self,
        max_attempts: int = 5,
        window_seconds: float = 300.0,
        lock_seconds: float = 900.0,
    ) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.lock_seconds = lock_seconds
        self._failures: dict[str, list[float]] = defaultdict(list)
        self._locked: dict[str, float] = {}

    def _now(self) -> float:
        return time.monotonic()

    def locked(self, key: str) -> bool:
        locked_until = self._locked.get(key)
        if locked_until is None:
            return False
        if self._now() >= locked_until:
            self._locked.pop(key, None)
            self._failures.pop(key, None)
            return False
        return True

    def record_failure(self, key: str) -> None:
        now = self._now()
        attempts = [
            item for item in self._failures[key]
            if now - item <= self.window_seconds
        ]
        attempts.append(now)
        self._failures[key] = attempts
        if len(attempts) >= self.max_attempts:
            self._locked[key] = now + self.lock_seconds

    def record_success(self, key: str) -> None:
        self._failures.pop(key, None)
        self._locked.pop(key, None)
