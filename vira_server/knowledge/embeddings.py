"""Deterministic embeddings and vector index storage."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Iterable, Protocol, runtime_checkable

from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope


@runtime_checkable
class EmbeddingProvider(Protocol):
    dimension: int

    def embed(self, text: str) -> list[float]: ...


class HashingEmbeddingProvider:
    def __init__(self, dimension: int = 128) -> None:
        self.dimension = dimension

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        for token in (text or "").lower().split():
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if digest[4] % 2 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(item * item for item in vector)) or 1.0
        return [item / norm for item in vector]


def cosine(left: Iterable[float], right: Iterable[float]) -> float:
    a = list(left)
    b = list(right)
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))


class VectorIndex:
    def __init__(
        self,
        database: Database,
        registry: OwnershipRegistry,
        provider: EmbeddingProvider | None = None,
    ) -> None:
        self.scope = RepositoryScope(database, registry, "knowledge", ("embedding_index",))
        self.provider = provider or HashingEmbeddingProvider()

    def upsert(self, object_id: str, object_type: str, text: str) -> list[float]:
        vector = self.provider.embed(text)
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO embedding_index (item_id, object_type, vector)
                VALUES (?, ?, ?)
                ON CONFLICT (item_id) DO UPDATE SET
                    object_type = excluded.object_type,
                    vector = excluded.vector
                """,
                (object_id, object_type, json.dumps(vector)),
            )
        return vector

    def vector(self, object_id: str) -> list[float] | None:
        row = self.scope.fetchone(
            "SELECT vector FROM embedding_index WHERE item_id = ?",
            (object_id,),
        )
        if row is None:
            return None
        try:
            return json.loads(row["vector"])
        except json.JSONDecodeError:
            return None

    def score(self, query: str, object_ids: Iterable[str]) -> dict[str, float]:
        query_vector = self.provider.embed(query)
        scores = {}
        for object_id in object_ids:
            vector = self.vector(object_id)
            if vector is not None:
                scores[object_id] = cosine(query_vector, vector)
        return scores

    def count(self) -> int:
        row = self.scope.fetchone("SELECT COUNT(*) AS count FROM embedding_index")
        return int(row["count"]) if row else 0

    def delete(self, object_id: str) -> None:
        with self.scope.transaction() as connection:
            connection.execute("DELETE FROM embedding_index WHERE item_id = ?", (object_id,))

    def export(self, object_type: str | None = None) -> list[dict]:
        if object_type is None:
            rows = self.scope.fetchall("SELECT * FROM embedding_index ORDER BY item_id")
        else:
            rows = self.scope.fetchall(
                "SELECT * FROM embedding_index WHERE object_type = ? ORDER BY item_id",
                (object_type,),
            )
        return [
            {"item_id": row["item_id"], "object_type": row["object_type"], "vector": json.loads(row["vector"])}
            for row in rows
        ]

    def import_vectors(self, entries: Iterable[dict], replace: bool = False) -> int:
        count = 0
        with self.scope.transaction() as connection:
            if replace:
                connection.execute("DELETE FROM embedding_index")
            for entry in entries:
                connection.execute(
                    """
                    INSERT INTO embedding_index (item_id, object_type, vector)
                    VALUES (?, ?, ?)
                    ON CONFLICT (item_id) DO UPDATE SET
                        object_type = excluded.object_type,
                        vector = excluded.vector
                    """,
                    (entry["item_id"], entry["object_type"], json.dumps(entry["vector"])),
                )
                count += 1
        return count
