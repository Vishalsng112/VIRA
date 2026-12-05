"""Database connections and transaction boundaries for the new server."""

from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

from pydantic import BaseModel


class DatabaseUnavailable(RuntimeError):
    """Configured database backend is unavailable."""


class DatabaseConfig(BaseModel):
    url: str = "sqlite:///data/vira-server.sqlite3"
    timeout: float = 5.0


def _translate(sql: str, params: Any = None) -> str:
    sql = sql.replace("?", "%s")
    if isinstance(params, dict) and ":" in sql:
        sql = re.sub(r":([A-Za-z_][A-Za-z0-9_]*)", r"%(\1)s", sql)
    if "INSERT OR IGNORE INTO" in sql:
        sql = sql.replace("INSERT OR IGNORE INTO", "INSERT INTO")
        if "ON CONFLICT" not in sql.upper():
            sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    return sql


class PostgresConnection:
    def __init__(self, raw: Any) -> None:
        self._raw = raw

    def execute(self, sql: str, params: Sequence[Any] | dict[str, Any] = ()) -> Any:
        return self._raw.execute(_translate(sql, params), params or ())

    def executemany(self, sql: str, params: Sequence[Sequence[Any]]) -> Any:
        return self._raw.executemany(_translate(sql), params)

    def executescript(self, script: str) -> None:
        for statement in script.split(";"):
            if statement.strip():
                self._raw.execute(statement.strip())

    def fetchone(self, sql: str, params: Sequence[Any] | dict[str, Any] = ()) -> Any:
        return self.execute(sql, params).fetchone()

    def fetchall(self, sql: str, params: Sequence[Any] | dict[str, Any] = ()) -> list[Any]:
        return self.execute(sql, params).fetchall()

    def commit(self) -> None:
        self._raw.commit()

    def rollback(self) -> None:
        self._raw.rollback()

    def close(self) -> None:
        self._raw.close()


class Database:
    def __init__(self, config: DatabaseConfig | None = None) -> None:
        self.config = config or DatabaseConfig()

    @classmethod
    def from_settings(cls, settings) -> "Database":
        url = settings.database_url or str(settings.data_dir / "vira-server.sqlite3")
        if not url.startswith(("sqlite://", "postgresql://", "postgres://")):
            url = f"sqlite:///{url}"
        return cls(DatabaseConfig(url=url))

    def _sqlite_path(self) -> str:
        url = self.config.url
        if url.startswith("sqlite:///"):
            return url[len("sqlite:///"):]
        if url.startswith("sqlite://"):
            return url[len("sqlite://"):]
        return url

    def sqlite_path(self) -> Path | None:
        if self.config.url.startswith(("postgresql://", "postgres://")):
            return None
        return Path(self._sqlite_path())

    def connect(self) -> Any:
        url = self.config.url
        if url.startswith("postgresql://") or url.startswith("postgres://"):
            try:
                import psycopg
                from psycopg.rows import dict_row
            except ImportError as exc:
                raise DatabaseUnavailable(
                    "PostgreSQL support requires psycopg[binary]"
                ) from exc
            return PostgresConnection(
                psycopg.connect(url, row_factory=dict_row)
            )
        path = Path(self._sqlite_path())
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(
            str(path), timeout=self.config.timeout, check_same_thread=False
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            import sqlite_vec
            connection.enable_load_extension(True)
            sqlite_vec.load(connection)
            connection.enable_load_extension(False)
        except Exception:
            pass
        return connection

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        connection = self.connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def health(self) -> bool:
        try:
            with self.transaction() as connection:
                connection.execute("SELECT 1").fetchone()
            return True
        except Exception:
            return False

    def backend(self) -> str:
        return "postgresql" if self.config.url.startswith(("postgresql://", "postgres://")) else "sqlite"
