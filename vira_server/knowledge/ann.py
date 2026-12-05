"""Optional SQLite sqlite-vec and PostgreSQL pgvector ANN indexes."""

from __future__ import annotations

from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope


class AnnIndex:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.backend = database.backend()
        self.enabled = False
        self.dimension = 0
        if self.backend not in {"sqlite", "postgresql"}:
            return
        if self.backend == "sqlite":
            try:
                import sqlite_vec
            except ImportError:
                return
        self.scope = RepositoryScope(
            database, registry, "knowledge", ("knowledge_items",))
        try:
            with self.scope.transaction() as connection:
                if self.backend == "postgresql":
                    connection.execute(
                        "CREATE EXTENSION IF NOT EXISTS vector")
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS ann_meta "
                    "(name TEXT PRIMARY KEY, value TEXT NOT NULL)"
                )
                if self.backend == "sqlite":
                    connection.execute(
                        "CREATE TABLE IF NOT EXISTS ann_items "
                        "(rowid INTEGER PRIMARY KEY, item_id TEXT NOT NULL UNIQUE)"
                    )
                row = connection.execute(
                    "SELECT value FROM ann_meta WHERE name = 'dimensions'"
                ).fetchone()
                if row is not None:
                    self.dimension = int(row["value"])
        except Exception:
            return
        self.enabled = True

    def _ensure_sqlite(self, connection, dimension: int) -> None:
        if self.dimension == dimension:
            return
        connection.execute("DROP TABLE IF EXISTS ann_vectors")
        connection.execute(
            f"CREATE VIRTUAL TABLE ann_vectors USING vec0("
            f"embedding float[{dimension}] distance_metric=cosine)"
        )
        self._save_dimension(connection, dimension)

    def _ensure_postgres(self, connection, dimension: int) -> None:
        if self.dimension == dimension:
            return
        connection.execute("DROP TABLE IF EXISTS ann_vectors")
        connection.execute(
            f"CREATE TABLE ann_vectors ("
            f"item_id TEXT PRIMARY KEY, embedding vector({dimension}))"
        )
        connection.execute(
            "CREATE INDEX ann_vectors_embedding ON ann_vectors "
            "USING hnsw (embedding vector_cosine_ops)"
        )
        self._save_dimension(connection, dimension)

    def _save_dimension(self, connection, dimension: int) -> None:
        connection.execute(
            "INSERT INTO ann_meta (name, value) VALUES ('dimensions', ?) "
            "ON CONFLICT (name) DO UPDATE SET value = excluded.value",
            (str(dimension),),
        )
        self.dimension = dimension

    def _upsert_sqlite(self, connection, entries: list[tuple[str, list[float]]]) -> None:
        self._ensure_sqlite(connection, len(entries[0][1]))
        for item_id, vector in entries:
            row = connection.execute(
                "SELECT rowid FROM ann_items WHERE item_id = ?", (item_id,)
            ).fetchone()
            if row is not None:
                rowid = int(row["rowid"])
                connection.execute(
                    "DELETE FROM ann_vectors WHERE rowid = ?", (rowid,))
            else:
                cursor = connection.execute(
                    "INSERT INTO ann_items (item_id) VALUES (?)", (item_id,))
                rowid = int(cursor.lastrowid)
            connection.execute(
                "INSERT INTO ann_vectors (rowid, embedding) VALUES (?, ?)",
                (rowid, str(vector)),
            )

    def _upsert_postgres(self, connection, entries: list[tuple[str, list[float]]]) -> None:
        self._ensure_postgres(connection, len(entries[0][1]))
        for item_id, vector in entries:
            connection.execute(
                "INSERT INTO ann_vectors (item_id, embedding) VALUES (?, ?::vector) "
                "ON CONFLICT (item_id) DO UPDATE SET "
                "embedding = EXCLUDED.embedding",
                (item_id, str(vector)),
            )

    def upsert(self, entries: list[tuple[str, list[float]]]) -> None:
        if not self.enabled or not entries:
            return
        try:
            with self.scope.transaction() as connection:
                if self.backend == "sqlite":
                    self._upsert_sqlite(connection, entries)
                else:
                    self._upsert_postgres(connection, entries)
        except Exception:
            self.enabled = False

    def delete_many(self, item_ids: list[str]) -> None:
        if not self.enabled or not item_ids:
            return
        try:
            with self.scope.transaction() as connection:
                if self.backend == "sqlite":
                    for item_id in item_ids:
                        row = connection.execute(
                            "SELECT rowid FROM ann_items WHERE item_id = ?",
                            (item_id,),
                        ).fetchone()
                        if row is None:
                            continue
                        rowid = int(row["rowid"])
                        connection.execute(
                            "DELETE FROM ann_vectors WHERE rowid = ?", (rowid,))
                        connection.execute(
                            "DELETE FROM ann_items WHERE rowid = ?", (rowid,))
                else:
                    placeholders = ", ".join("?" for _ in item_ids)
                    connection.execute(
                        f"DELETE FROM ann_vectors WHERE item_id IN ({placeholders})",
                        tuple(item_ids),
                    )
        except Exception:
            self.enabled = False

    def search(self, vector: list[float], k: int = 100) -> list[tuple[str, float]]:
        if not self.enabled or not self.dimension:
            return []
        try:
            with self.scope.transaction() as connection:
                if self.backend == "sqlite":
                    rows = connection.execute(
                        "SELECT v.rowid, v.distance, m.item_id "
                        "FROM ann_vectors v JOIN ann_items m ON m.rowid = v.rowid "
                        "WHERE v.embedding MATCH ? AND v.k = ? "
                        "ORDER BY v.distance",
                        (str(vector), max(1, int(k))),
                    ).fetchall()
                    return [
                        (
                            str(row["item_id"]),
                            0.0 if row["distance"] is None
                            else 1.0 - float(row["distance"]),
                        )
                        for row in rows
                    ]
                rows = connection.execute(
                    "SELECT item_id, embedding <=> ?::vector AS distance "
                    "FROM ann_vectors ORDER BY distance LIMIT ?",
                    (str(vector), max(1, int(k))),
                ).fetchall()
        except Exception:
            return []
        return [
            (str(row["item_id"]), 1.0 - float(row["distance"]))
            for row in rows
        ]

    def rebuild(self, entries: list[tuple[str, list[float]]]) -> int:
        if not self.enabled:
            return 0
        try:
            with self.scope.transaction() as connection:
                if self.backend == "sqlite":
                    connection.execute(
                        "CREATE TABLE IF NOT EXISTS ann_items "
                        "(rowid INTEGER PRIMARY KEY, item_id TEXT NOT NULL UNIQUE)"
                    )
                    connection.execute("DELETE FROM ann_items")
                    connection.execute("DROP TABLE IF EXISTS ann_vectors")
                    self.dimension = 0
                    if entries:
                        self._upsert_sqlite(connection, entries)
                else:
                    connection.execute("DROP TABLE IF EXISTS ann_vectors")
                    self.dimension = 0
                    if entries:
                        self._upsert_postgres(connection, entries)
        except Exception:
            self.enabled = False
            return 0
        return len(entries)

    def count(self) -> int:
        if not self.enabled or not self.dimension:
            return 0
        table = "ann_items" if self.backend == "sqlite" else "ann_vectors"
        row = self.scope.fetchone(f"SELECT COUNT(*) AS count FROM {table}")
        return int(row["count"]) if row else 0

    def info(self) -> dict:
        backend = {
            "sqlite": "sqlite-vec",
            "postgresql": "pgvector",
        }.get(self.backend, "exact")
        return {
            "enabled": self.enabled,
            "backend": backend if self.enabled else "exact",
            "dimensions": self.dimension,
            "count": self.count(),
        }
