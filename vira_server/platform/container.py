"""Explicit dependency container for module composition."""

from __future__ import annotations

from typing import Any, Callable, TypeVar

T = TypeVar("T")


class DependencyNotRegistered(KeyError):
    """Requested dependency has no registered factory or value."""


class DependencyContainer:
    """Small explicit container; no global registry and no import-time I/O."""

    def __init__(self) -> None:
        self._values: dict[str, Any] = {}
        self._factories: dict[str, Callable[["DependencyContainer"], Any]] = {}
        self._singletons: set[str] = set()

    def register_value(self, key: str, value: Any) -> None:
        self._values[key] = value
        self._singletons.discard(key)

    def register(
        self,
        key: str,
        factory: Callable[["DependencyContainer"], Any],
        *,
        singleton: bool = False,
    ) -> None:
        if key in self._values:
            raise ValueError(f"dependency {key!r} is already registered as a value")
        self._factories[key] = factory
        if singleton:
            self._singletons.add(key)
        else:
            self._singletons.discard(key)

    def has(self, key: str) -> bool:
        return key in self._values or key in self._factories

    def resolve(self, key: str) -> Any:
        if key in self._values:
            return self._values[key]
        if key not in self._factories:
            raise DependencyNotRegistered(key)
        value = self._factories[key](self)
        if key in self._singletons:
            self._values[key] = value
        return value

    def clear(self) -> None:
        self._values.clear()
        self._factories.clear()
        self._singletons.clear()
