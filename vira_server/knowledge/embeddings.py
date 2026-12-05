"""Embedding providers and vector index storage."""

from __future__ import annotations

import hashlib
import json
import math
import struct
import time
from typing import Iterable, Protocol, runtime_checkable

import httpx

from vira_server.core.contracts import ViraError
from vira_server.knowledge.ann import AnnIndex
from vira_server.platform.clock import iso_now
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope


class EmbeddingError(ViraError):
    """An embedding provider failed to produce vectors."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(
            "knowledge.embedding_unavailable",
            message,
            503,
            retryable,
        )


@runtime_checkable
class EmbeddingProvider(Protocol):
    provider: str
    model: str
    dimension: int

    def embed_batch(self, texts: list[str]) -> list[list[float]]: ...


class HashingEmbeddingProvider:
    provider = "hash"

    def __init__(self, dimension: int = 128) -> None:
        self.dimension = dimension
        self.model = f"hash-{dimension}"

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        for token in (text or "").lower().split():
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if digest[4] % 2 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(item * item for item in vector)) or 1.0
        return [item / norm for item in vector]

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self.embed(text) for text in texts]


class OllamaEmbeddingProvider:
    provider = "ollama"

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "qwen3-embedding:0.6b",
        timeout: float = 30.0,
        batch_size: int = 32,
        dimension: int = 0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.batch_size = max(1, batch_size)
        self.dimension = dimension

    def _embed_batch(self, texts: list[str], timeout: float) -> list[list[float]]:
        if not texts:
            return []
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start:start + self.batch_size]
            try:
                response = httpx.post(
                    f"{self.base_url}/api/embed",
                    json={"model": self.model, "input": batch},
                    timeout=timeout,
                )
                response.raise_for_status()
                payload = response.json()
            except Exception as exc:
                raise EmbeddingError(str(exc)) from exc
            chunk = payload.get("embeddings") or []
            if len(chunk) != len(batch):
                raise EmbeddingError(
                    "embedding provider returned an unexpected vector count"
                )
            for vector in chunk:
                if self.dimension and len(vector) != self.dimension:
                    raise EmbeddingError(
                        f"embedding dimension changed: expected {self.dimension}, "
                        f"received {len(vector)}"
                    )
                if not self.dimension:
                    self.dimension = len(vector)
            vectors.extend(chunk)
        return vectors

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return self._embed_batch(texts, self.timeout)

    def probe(self) -> dict:
        started = time.monotonic()
        timeout = min(self.timeout, 5.0)
        vector = self._embed_batch(["retrieval health probe"], timeout)[0]
        return {
            "provider": self.provider,
            "model": self.model,
            "dimensions": len(vector),
            "latency_ms": round((time.monotonic() - started) * 1000, 2),
        }


def build_embedding_provider(settings) -> EmbeddingProvider:
    config = getattr(settings, "knowledge", None)
    provider = str(getattr(config, "embedding_provider", "hash") or "hash").lower()
    if provider == "hash":
        dimension = int(getattr(config, "embedding_dimensions", 0) or 128)
        return HashingEmbeddingProvider(dimension)
    if provider == "ollama":
        base_url = str(getattr(config, "embedding_base_url", "") or "")
        if not base_url:
            local = (getattr(settings, "llm_providers", {}) or {}).get("local") or {}
            base_url = str(local.get("base_url") or "http://127.0.0.1:11434")
        return OllamaEmbeddingProvider(
            base_url=base_url,
            model=str(getattr(config, "embedding_model", "") or "qwen3-embedding:0.6b"),
            timeout=float(getattr(config, "embedding_timeout_seconds", 30.0) or 30.0),
            batch_size=int(getattr(config, "embedding_batch_size", 32) or 32),
            dimension=int(getattr(config, "embedding_dimensions", 0) or 0),
        )
    raise EmbeddingError(f"unsupported embedding provider: {provider}")


def _norm(vector: Iterable[float]) -> float:
    return math.sqrt(sum(item * item for item in vector)) or 0.0


def cosine(
    left: Iterable[float],
    right: Iterable[float],
    left_norm: float = 0.0,
    right_norm: float = 0.0,
) -> float:
    a = list(left)
    b = list(right)
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    denominator = (left_norm or _norm(a)) * (right_norm or _norm(b))
    return dot / denominator if denominator else 0.0


def _pack(vector: Iterable[float]) -> bytes:
    values = list(vector)
    return struct.pack(f"<{len(values)}f", *values)


def _unpack(blob: bytes, dimensions: int) -> list[float]:
    return list(struct.unpack(f"<{dimensions}f", blob))


class VectorIndex:
    def __init__(
        self,
        database: Database,
        registry: OwnershipRegistry,
        provider: EmbeddingProvider | None = None,
    ) -> None:
        self.scope = RepositoryScope(database, registry, "knowledge", ("embedding_index",))
        self.provider = provider or HashingEmbeddingProvider()
        self.ann = AnnIndex(database, registry)

    def _store(
        self,
        connection,
        object_id: str,
        object_type: str,
        vector: list[float],
    ) -> None:
        connection.execute(
            """
            INSERT INTO embedding_index
                (item_id, object_type, model, dimensions, provider,
                 vector, vector_blob, norm, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (item_id) DO UPDATE SET
                object_type = excluded.object_type,
                model = excluded.model,
                dimensions = excluded.dimensions,
                provider = excluded.provider,
                vector = excluded.vector,
                vector_blob = excluded.vector_blob,
                norm = excluded.norm,
                updated_at = excluded.updated_at
            """,
            (
                object_id,
                object_type,
                self.provider.model,
                len(vector),
                self.provider.provider,
                "",
                _pack(vector),
                _norm(vector),
                iso_now(),
            ),
        )

    def upsert(self, object_id: str, object_type: str, text: str) -> list[float]:
        vector = self.provider.embed_batch([text or ""])[0]
        with self.scope.transaction() as connection:
            self._store(connection, object_id, object_type, vector)
        self.ann.upsert([(object_id, vector)])
        return vector

    def upsert_many(
        self,
        entries: Iterable[tuple[str, str, str]],
    ) -> int:
        values = list(entries)
        if not values:
            return 0
        vectors = self.provider.embed_batch([item[2] for item in values])
        with self.scope.transaction() as connection:
            for (object_id, object_type, _), vector in zip(values, vectors):
                self._store(connection, object_id, object_type, vector)
        self.ann.upsert([
            (item[0], vector) for item, vector in zip(values, vectors)
        ])
        return len(values)

    def vectors_for(
        self,
        object_ids: Iterable[str],
        model: str | None = None,
        dimensions: int | None = None,
    ) -> dict[str, tuple[list[float], float]]:
        active_model = model or self.provider.model
        active_dimensions = dimensions or self.provider.dimension
        if not active_dimensions:
            return {}
        ids = list(dict.fromkeys(object_ids))
        result: dict[str, tuple[list[float], float]] = {}
        for start in range(0, len(ids), 500):
            batch = ids[start:start + 500]
            placeholders = ", ".join("?" for _ in batch)
            rows = self.scope.fetchall(
                "SELECT item_id, vector, vector_blob, dimensions, norm "
                "FROM embedding_index "
                f"WHERE model = ? AND dimensions = ? AND item_id IN ({placeholders})",
                (active_model, active_dimensions, *batch),
            )
            for row in rows:
                if row["vector_blob"]:
                    vector = _unpack(row["vector_blob"], int(row["dimensions"]))
                else:
                    try:
                        vector = json.loads(row["vector"])
                    except (TypeError, json.JSONDecodeError):
                        continue
                norm = float(row["norm"] or 0.0) or _norm(vector)
                result[row["item_id"]] = (vector, norm)
        return result

    def vector(
        self,
        object_id: str,
        model: str | None = None,
        dimensions: int | None = None,
    ) -> list[float] | None:
        found = self.vectors_for([object_id], model, dimensions)
        item = found.get(object_id)
        return item[0] if item else None

    def score(self, query: str, object_ids: Iterable[str]) -> dict[str, float]:
        ids = list(object_ids)
        if not ids:
            return {}
        query_vector = self.provider.embed_batch([query])[0]
        query_norm = _norm(query_vector)
        vectors = self.vectors_for(ids)
        return {
            object_id: cosine(
                query_vector, vector, query_norm, norm)
            for object_id, (vector, norm) in vectors.items()
        }

    def rank(
        self,
        query: str,
        object_ids: Iterable[str],
        limit: int = 50,
    ) -> list[tuple[str, float]]:
        ids = list(object_ids)
        if not ids:
            return []
        query_vector = self.provider.embed_batch([query])[0]
        query_norm = _norm(query_vector)
        if self.ann.enabled:
            allowed = set(ids)
            candidates = [
                (object_id, score)
                for object_id, score in self.ann.search(
                    query_vector, max(200, int(limit) * 20))
                if object_id in allowed
            ]
            if len(candidates) >= limit:
                return candidates[:max(1, int(limit))]
        vectors = self.vectors_for(ids)
        scored = [
            (object_id, cosine(query_vector, vector, query_norm, norm))
            for object_id, (vector, norm) in vectors.items()
        ]
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:max(1, int(limit))]

    def count(self) -> int:
        row = self.scope.fetchone("SELECT COUNT(*) AS count FROM embedding_index")
        return int(row["count"]) if row else 0

    def count_by_model(self) -> dict[str, int]:
        rows = self.scope.fetchall(
            "SELECT model, COUNT(*) AS count FROM embedding_index GROUP BY model"
        )
        return {row["model"]: int(row["count"]) for row in rows}

    def inventory(self) -> dict:
        groups = [
            {
                "provider": row["provider"],
                "model": row["model"],
                "dimensions": int(row["dimensions"]),
                "vectors": int(row["count"]),
            }
            for row in self.scope.fetchall(
                "SELECT provider, model, dimensions, COUNT(*) AS count "
                "FROM embedding_index "
                "GROUP BY provider, model, dimensions "
                "ORDER BY provider, model, dimensions"
            )
        ]
        source_counts = {
            "knowledge": int(self.scope.fetchone(
                "SELECT COUNT(*) AS count FROM knowledge_items")["count"]),
            "memories": int(self.scope.fetchone(
                "SELECT COUNT(*) AS count FROM memories")["count"]),
            "chunks": int(self.scope.fetchone(
                "SELECT COUNT(*) AS count FROM rag_chunks")["count"]),
        }
        orphans = {
            "knowledge": int(self.scope.fetchone(
                "SELECT COUNT(*) AS count FROM embedding_index e "
                "LEFT JOIN knowledge_items k ON k.item_id = e.item_id "
                "WHERE e.object_type = 'knowledge' AND k.item_id IS NULL")["count"]),
            "memories": int(self.scope.fetchone(
                "SELECT COUNT(*) AS count FROM embedding_index e "
                "LEFT JOIN memories m ON m.memory_id = e.item_id "
                "WHERE e.object_type = 'memory' AND m.memory_id IS NULL")["count"]),
            "chunks": int(self.scope.fetchone(
                "SELECT COUNT(*) AS count FROM embedding_index e "
                "LEFT JOIN rag_chunks c ON c.chunk_id = e.item_id "
                "WHERE e.object_type = 'chunk' AND c.chunk_id IS NULL")["count"]),
        }
        active = self.spec()
        stale = sum(
            group["vectors"] for group in groups
            if group["model"] != active["model"]
            or (active["dimensions"] and group["dimensions"] != active["dimensions"])
        )
        window = self.scope.fetchone(
            "SELECT MIN(updated_at) AS oldest, MAX(updated_at) AS newest "
            "FROM embedding_index"
        )
        return {
            "active": active,
            "groups": groups,
            "source_counts": source_counts,
            "orphans": orphans,
            "stale_vectors": stale,
            "oldest_update": window["oldest"] or "",
            "newest_update": window["newest"] or "",
            "total": self.count(),
            "ann": self.ann.info(),
        }

    def spec(self) -> dict:
        return {
            "provider": self.provider.provider,
            "model": self.provider.model,
            "dimensions": self.provider.dimension,
        }

    def health(self) -> dict:
        probe = getattr(self.provider, "probe", None)
        started = time.monotonic()
        try:
            if callable(probe):
                detail = probe()
            else:
                vector = self.provider.embed_batch(["retrieval health probe"])[0]
                detail = {
                    "provider": self.provider.provider,
                    "model": self.provider.model,
                    "dimensions": len(vector),
                    "latency_ms": round((time.monotonic() - started) * 1000, 2),
                }
            detail["healthy"] = True
        except Exception as exc:
            detail = {
                "provider": self.provider.provider,
                "model": self.provider.model,
                "dimensions": self.provider.dimension,
                "latency_ms": round((time.monotonic() - started) * 1000, 2),
                "healthy": False,
                "error": str(exc),
            }
        detail["embeddings"] = self.count()
        detail["by_model"] = self.count_by_model()
        return detail

    def delete(self, object_id: str) -> None:
        self.delete_many([object_id])

    def delete_many(self, object_ids: Iterable[str]) -> int:
        ids = list(dict.fromkeys(object_ids))
        deleted = 0
        with self.scope.transaction() as connection:
            for start in range(0, len(ids), 500):
                batch = ids[start:start + 500]
                placeholders = ", ".join("?" for _ in batch)
                cursor = connection.execute(
                    f"DELETE FROM embedding_index WHERE item_id IN ({placeholders})",
                    tuple(batch),
                )
                deleted += cursor.rowcount
        self.ann.delete_many(ids)
        return deleted

    def prune(self, object_type: str, keep_ids: Iterable[str]) -> int:
        ids = list(dict.fromkeys(keep_ids))
        stale: list[str] = []
        with self.scope.transaction() as connection:
            if not ids:
                stale = [
                    row["item_id"] for row in connection.execute(
                        "SELECT item_id FROM embedding_index WHERE object_type = ?",
                        (object_type,),
                    ).fetchall()
                ]
                connection.execute(
                    "DELETE FROM embedding_index WHERE object_type = ?",
                    (object_type,),
                )
            else:
                for start in range(0, len(ids), 500):
                    batch = ids[start:start + 500]
                    placeholders = ", ".join("?" for _ in batch)
                    rows = connection.execute(
                        "SELECT item_id FROM embedding_index "
                        f"WHERE object_type = ? AND item_id NOT IN ({placeholders})",
                        (object_type, *batch),
                    ).fetchall()
                    stale.extend(row["item_id"] for row in rows)
                    connection.execute(
                        "DELETE FROM embedding_index "
                        f"WHERE object_type = ? AND item_id NOT IN ({placeholders})",
                        (object_type, *batch),
                    )
        self.ann.delete_many(stale)
        return len(stale)

    def export(self, object_type: str | None = None) -> list[dict]:
        if object_type is None:
            rows = self.scope.fetchall("SELECT * FROM embedding_index ORDER BY item_id")
        else:
            rows = self.scope.fetchall(
                "SELECT * FROM embedding_index WHERE object_type = ? ORDER BY item_id",
                (object_type,),
            )
        entries = []
        for row in rows:
            if row["vector_blob"]:
                vector = _unpack(row["vector_blob"], int(row["dimensions"]))
            else:
                vector = json.loads(row["vector"])
            entries.append({
                "item_id": row["item_id"],
                "object_type": row["object_type"],
                "model": row["model"],
                "dimensions": row["dimensions"],
                "provider": row["provider"],
                "norm": row["norm"],
                "vector": vector,
            })
        return entries

    def import_vectors(self, entries: Iterable[dict], replace: bool = False) -> int:
        values = list(entries)
        count = 0
        with self.scope.transaction() as connection:
            if replace:
                connection.execute("DELETE FROM embedding_index")
            for entry in values:
                vector = entry["vector"]
                dimensions = int(entry.get("dimensions") or len(vector))
                if len(vector) != dimensions:
                    raise EmbeddingError("vector dimensions do not match the payload")
                connection.execute(
                    """
                    INSERT INTO embedding_index
                        (item_id, object_type, model, dimensions, provider,
                         vector, vector_blob, norm, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (item_id) DO UPDATE SET
                        object_type = excluded.object_type,
                        model = excluded.model,
                        dimensions = excluded.dimensions,
                        provider = excluded.provider,
                        vector = excluded.vector,
                        vector_blob = excluded.vector_blob,
                        norm = excluded.norm,
                        updated_at = excluded.updated_at
                    """,
                    (
                        entry["item_id"],
                        entry["object_type"],
                        entry.get("model") or self.provider.model,
                        dimensions,
                        entry.get("provider") or self.provider.provider,
                        "",
                        _pack(vector),
                        _norm(vector),
                        iso_now(),
                    ),
                )
                count += 1
        ann_entries = [
            (entry["item_id"], entry["vector"]) for entry in values
        ]
        if replace:
            self.ann.rebuild(ann_entries)
        else:
            self.ann.upsert(ann_entries)
        return count
