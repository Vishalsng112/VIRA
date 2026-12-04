"""In-memory state store for platform components."""

from __future__ import annotations

import json
import uuid
from typing import Any

from vira_server.platform.clock import iso_now


class InMemoryStateStore:
    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        self._values: dict[str, Any] = dict(initial or {})

    def get(self, key: str, default: Any = None) -> Any:
        return self._values.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._values[key] = value

    def delete(self, key: str) -> bool:
        return self._values.pop(key, None) is not None

    def snapshot(self) -> dict[str, Any]:
        return dict(self._values)

    def clear(self) -> None:
        self._values.clear()


class StateCorruptionError(RuntimeError):
    """A persisted state value cannot be decoded."""


class DurableStateStore:
    def __init__(self, database, registry) -> None:
        from vira_server.platform.repository import RepositoryScope

        self.scope = RepositoryScope(
            database,
            registry,
            "platform",
            ("platform_state", "platform_checkpoints"),
        )

    def get(self, key: str, default=None):
        row = self.scope.fetchone(
            "SELECT value FROM platform_state WHERE key = ?",
            (key,),
        )
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except json.JSONDecodeError as exc:
            raise StateCorruptionError(f"state key {key!r} is corrupted") from exc

    def set(self, key: str, value) -> None:
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO platform_state (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT (key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (key, json.dumps(value, default=str), iso_now()),
            )

    def delete(self, key: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM platform_state WHERE key = ?",
                (key,),
            )
            return cursor.rowcount == 1

    def snapshot(self) -> dict:
        rows = self.scope.fetchall("SELECT key, value FROM platform_state")
        result = {}
        for row in rows:
            try:
                result[row["key"]] = json.loads(row["value"])
            except json.JSONDecodeError as exc:
                raise StateCorruptionError(f"state key {row['key']!r} is corrupted") from exc
        return result

    def checkpoint(self) -> str:
        checkpoint_id = str(uuid.uuid4())
        with self.scope.transaction() as connection:
            connection.execute(
                "INSERT INTO platform_checkpoints (checkpoint_id, state, created_at) VALUES (?, ?, ?)",
                (checkpoint_id, json.dumps(self.snapshot(), default=str), iso_now()),
            )
        return checkpoint_id

    def restore_latest(self) -> bool:
        row = self.scope.fetchone(
            "SELECT checkpoint_id, state FROM platform_checkpoints "
            "ORDER BY created_at DESC LIMIT 1"
        )
        if row is None:
            return False
        try:
            snapshot = json.loads(row["state"])
        except json.JSONDecodeError as exc:
            raise StateCorruptionError("checkpoint is corrupted") from exc
        with self.scope.transaction() as connection:
            connection.execute("DELETE FROM platform_state")
            for key, value in snapshot.items():
                connection.execute(
                    "INSERT INTO platform_state (key, value, updated_at) VALUES (?, ?, ?)",
                    (key, json.dumps(value, default=str), iso_now()),
                )
        return True

    def clear(self) -> None:
        with self.scope.transaction() as connection:
            connection.execute("DELETE FROM platform_state")
