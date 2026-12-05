"""Login failure throttling and account lockout."""

from __future__ import annotations

import time
from typing import Callable, Protocol, runtime_checkable


@runtime_checkable
class LoginThrottleState(Protocol):
    def load_login_attempts(self, key: str) -> tuple[list[float], float]: ...

    def save_login_attempts(
        self,
        key: str,
        failures: list[float],
        locked_until: float,
    ) -> None: ...

    def clear_login_attempts(self, key: str) -> None: ...


class LoginThrottle:
    def __init__(
        self,
        max_attempts: int = 5,
        window_seconds: float = 300.0,
        lock_seconds: float = 900.0,
        state: LoginThrottleState | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.lock_seconds = lock_seconds
        self.state = state
        self._clock = clock or time.time
        self._failures: dict[str, list[float]] = {}
        self._locked: dict[str, float] = {}

    def _now(self) -> float:
        return self._clock()

    def _load(self, key: str) -> tuple[list[float], float]:
        if self.state is not None:
            return self.state.load_login_attempts(key)
        return list(self._failures.get(key, [])), self._locked.get(key, 0.0)

    def _save(
        self,
        key: str,
        failures: list[float],
        locked_until: float,
    ) -> None:
        if self.state is not None:
            if failures or locked_until:
                self.state.save_login_attempts(key, failures, locked_until)
            else:
                self.state.clear_login_attempts(key)
            return
        if failures:
            self._failures[key] = failures
        else:
            self._failures.pop(key, None)
        if locked_until:
            self._locked[key] = locked_until
        else:
            self._locked.pop(key, None)

    def locked(self, key: str) -> bool:
        now = self._now()
        _, locked_until = self._load(key)
        if locked_until and now >= locked_until:
            self._save(key, [], 0.0)
            return False
        return locked_until > now

    def record_failure(self, key: str) -> None:
        now = self._now()
        failures, locked_until = self._load(key)
        attempts = [
            item for item in failures
            if now - item <= self.window_seconds
        ]
        attempts.append(now)
        locked = locked_until if locked_until > now else 0.0
        if len(attempts) >= self.max_attempts:
            locked = now + self.lock_seconds
        self._save(key, attempts, locked)

    def record_success(self, key: str) -> None:
        self._save(key, [], 0.0)
