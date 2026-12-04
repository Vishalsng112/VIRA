"""Scoped repository access bound to one owning module."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator, Sequence

from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry


class RepositoryScope:
    def __init__(
        self,
        database: Database,
        registry: OwnershipRegistry,
        module: str,
        tables: tuple[str, ...],
    ) -> None:
        self.database = database
        self.registry = registry
        self.module = module
        self.tables = tables
        self.assert_scope()

    def assert_scope(self) -> None:
        for table in self.tables:
            self.registry.require(self.module, table)

    def table(self, name: str) -> str:
        self.registry.require(self.module, name)
        return name

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        with self.database.transaction() as connection:
            yield connection

    def fetchone(
        self,
        sql: str,
        params: Sequence[Any] | dict[str, Any] = (),
    ) -> Any:
        with self.transaction() as connection:
            return connection.execute(sql, params).fetchone()

    def fetchall(
        self,
        sql: str,
        params: Sequence[Any] | dict[str, Any] = (),
    ) -> list[Any]:
        with self.transaction() as connection:
            return connection.execute(sql, params).fetchall()

    def execute(
        self,
        sql: str,
        params: Sequence[Any] | dict[str, Any] = (),
    ) -> None:
        with self.transaction() as connection:
            connection.execute(sql, params)
