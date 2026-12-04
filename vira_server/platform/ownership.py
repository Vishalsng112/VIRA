"""Table ownership registry and repository contracts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class OwnershipError(ValueError):
    """Table ownership registration is invalid."""


class CrossModuleAccessError(PermissionError):
    """A module attempted to access another module's table."""


@dataclass(frozen=True)
class TableOwner:
    table: str
    module: str


class OwnershipRegistry:
    def __init__(self) -> None:
        self._owners: dict[str, str] = {}

    def register(self, module: str, tables: tuple[str, ...]) -> None:
        for table in tables:
            existing = self._owners.get(table)
            if existing is not None and existing != module:
                raise OwnershipError(
                    f"table {table!r} is already owned by {existing!r}"
                )
            self._owners[table] = module

    def owner_of(self, table: str) -> str | None:
        return self._owners.get(table)

    def require(self, module: str, table: str) -> None:
        owner = self.owner_of(table)
        if owner is None:
            raise OwnershipError(f"table {table!r} has no owner")
        if owner != module:
            raise CrossModuleAccessError(
                f"module {module!r} cannot access table {table!r} owned by {owner!r}"
            )

    def tables_for(self, module: str) -> tuple[str, ...]:
        return tuple(
            sorted(table for table, owner in self._owners.items() if owner == module)
        )

    def snapshot(self) -> tuple[TableOwner, ...]:
        return tuple(
            TableOwner(table=table, module=module)
            for table, module in sorted(self._owners.items())
        )


@runtime_checkable
class Repository(Protocol):
    module: str
    tables: tuple[str, ...]

    def assert_scope(self, registry: OwnershipRegistry) -> None: ...
