"""Persistence and retrieval for knowledge, memory and documents."""

from __future__ import annotations

import hashlib
import json
import math
import uuid

from vira_server.knowledge.contracts import (
    DocumentRef,
    KnowledgeEvent,
    KnowledgeItem,
    KnowledgeKind,
    KnowledgeQuery,
    KnowledgeResult,
    KnowledgeScope,
    KnowledgeStatus,
    KnowledgeWriteRequest,
    MemoryItem,
    MemoryType,
)
from vira_server.knowledge.chunking import chunk_text
from vira_server.knowledge.embeddings import VectorIndex, cosine
from vira_server.knowledge.lexical import LexicalIndex
from vira_server.knowledge.migrations import TABLES
from vira_server.knowledge.policy import KnowledgeAccess, can_read, scope_filters
from vira_server.knowledge.ranking import score
from vira_server.platform.clock import iso_after, iso_now, parse_iso, utc_now
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope

MODULE = "knowledge"


def _json(value) -> str:
    return json.dumps(value, default=str)


def _load(value: str) -> dict:
    try:
        loaded = json.loads(value or "{}")
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


class KnowledgeStore:
    def __init__(
        self,
        database: Database,
        registry: OwnershipRegistry,
        vectors: VectorIndex | None = None,
    ) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)
        self.vectors = vectors or VectorIndex(database, registry)
        self.lexical = LexicalIndex(database, registry)

    def write(self, request: KnowledgeWriteRequest, embed: bool = True) -> KnowledgeItem:
        now = iso_now()
        item = KnowledgeItem(
            item_id=str(uuid.uuid4()),
            scope=request.scope,
            kind=request.kind,
            status=KnowledgeStatus.PROPOSED,
            content=request.content.strip(),
            title=str(request.metadata.get("title") or request.content.strip()[:80]),
            confidence=float(request.metadata.get("confidence", 0.5)),
            importance=float(request.metadata.get("importance", 0.0)),
            user_id=request.user_id,
            organization_id=request.organization_id,
            created_at=now,
            updated_at=now,
            source=request.metadata.get("source", {}),
            metadata=request.metadata,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO knowledge_items
                    (item_id, user_id, organization_id, scope, kind, status,
                     title, content, confidence, importance, source, metadata,
                     use_count, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    item.item_id,
                    request.user_id,
                    request.organization_id,
                    item.scope.value,
                    item.kind.value,
                    item.status.value,
                    item.title,
                    item.content,
                    item.confidence,
                    item.importance,
                    _json(item.source),
                    _json(item.metadata),
                    now,
                    now,
                ),
            )
            connection.execute(
                """
                INSERT INTO knowledge_revisions
                    (revision_id, item_id, content, version, created_at)
                VALUES (?, ?, ?, 1, ?)
                """,
                (str(uuid.uuid4()), item.item_id, item.content, now),
            )
        if embed:
            self.vectors.upsert(
                item.item_id, "knowledge", f"{item.title} {item.content}")
        self.lexical.upsert(item.item_id, item.title, item.content)
        return item

    def embed_item(self, item_id: str) -> bool:
        row = self.scope.fetchone(
            "SELECT title, content FROM knowledge_items WHERE item_id = ?",
            (item_id,),
        )
        if row is None:
            return False
        self.vectors.upsert(
            item_id, "knowledge", f"{row['title']} {row['content']}")
        return True

    def get(
        self,
        item_id: str,
        user_id: int | None = None,
        organization_id: str | None = None,
        is_admin: bool = False,
    ) -> KnowledgeItem | None:
        row = self.scope.fetchone(
            "SELECT * FROM knowledge_items WHERE item_id = ?",
            (item_id,),
        )
        if row is None:
            return None
        item = self._item(row)
        access = KnowledgeAccess(
            user_id=user_id,
            organization_id=organization_id,
            is_admin=is_admin,
        )
        if not can_read(item, access):
            return None
        return item

    def list_items(
        self,
        user_id: int | None = None,
        scope: KnowledgeScope | None = None,
        limit: int = 100,
    ) -> list[KnowledgeItem]:
        clauses = []
        params: list = []
        if user_id is not None:
            clauses.append("user_id = ?")
            params.append(user_id)
        if scope is not None:
            clauses.append("scope = ?")
            params.append(scope.value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(int(limit), 200)))
        rows = self.scope.fetchall(
            f"SELECT * FROM knowledge_items {where} ORDER BY updated_at DESC LIMIT ?",
            tuple(params),
        )
        return [self._item(row) for row in rows]

    def _visible_rows(self, query: KnowledgeQuery) -> list:
        access = KnowledgeAccess(
            user_id=query.user_id,
            organization_id=query.organization_id,
            is_admin=query.is_admin,
        )
        filters = scope_filters(query.scopes, access)
        if not filters:
            return []
        clauses = ["(" + " OR ".join(item[0] for item in filters) + ")"]
        params: list = [
            value for _, values in filters for value in values
        ]
        clauses.append("status <> ?")
        params.append(KnowledgeStatus.DEPRECATED.value)
        if access.user_id is not None:
            clauses.append(
                "NOT EXISTS ("
                "SELECT 1 FROM knowledge_feedback muted "
                "WHERE muted.item_id = knowledge_items.item_id "
                "AND muted.user_id = ? AND muted.muted = 1)"
            )
            params.append(access.user_id)
        if query.kinds:
            kind_placeholders = ", ".join("?" for _ in query.kinds)
            clauses.append(f"kind IN ({kind_placeholders})")
            params.extend(kind.value for kind in query.kinds)
        return self.scope.fetchall(
            f"SELECT * FROM knowledge_items WHERE {' AND '.join(clauses)}",
            tuple(params),
        )

    @staticmethod
    def _rrf(rankings: list[list[str]], k: int = 60) -> dict[str, float]:
        scores: dict[str, float] = {}
        for ranking in rankings:
            for rank, item_id in enumerate(ranking, 1):
                scores[item_id] = scores.get(item_id, 0.0) + 1.0 / (k + rank)
        return scores

    @staticmethod
    def _weighted(base: float, item: KnowledgeItem, now) -> float:
        status = {
            KnowledgeStatus.VERIFIED: 1.0,
            KnowledgeStatus.PROPOSED: 0.85,
            KnowledgeStatus.DEPRECATED: 0.4,
        }[item.status]
        confidence = 0.6 + 0.4 * min(max(item.confidence, 0.0), 1.0)
        importance = 1.0 + 0.2 * min(max(item.importance, 0.0), 1.0)
        recency = 0.5
        if item.updated_at:
            try:
                age_days = max(
                    0.0, (now - parse_iso(item.updated_at)).total_seconds() / 86400
                )
                recency = 0.5 + 0.5 / (1.0 + age_days / 30.0)
            except ValueError:
                pass
        usage = 1.0 + min(0.2, math.log1p(max(0, item.use_count)) * 0.05)
        return base * status * confidence * importance * recency * usage

    @staticmethod
    def _mmr(
        results: list[KnowledgeResult],
        vectors: dict[str, tuple[list[float], float]],
        limit: int,
        weight: float = 0.7,
    ) -> list[KnowledgeResult]:
        selected: list[KnowledgeResult] = []
        remaining = list(results)
        while remaining and len(selected) < limit:
            best = None
            best_value = 0.0
            for candidate in remaining:
                penalty = 0.0
                candidate_vector = vectors.get(candidate.item.item_id)
                if candidate_vector:
                    for chosen in selected:
                        chosen_vector = vectors.get(chosen.item.item_id)
                        if chosen_vector:
                            penalty = max(
                                penalty,
                                cosine(
                                    candidate_vector[0],
                                    chosen_vector[0],
                                    candidate_vector[1],
                                    chosen_vector[1],
                                ),
                            )
                value = weight * candidate.score - (1.0 - weight) * penalty
                if best is None or value > best_value:
                    best = candidate
                    best_value = value
            if best is None:
                break
            selected.append(best)
            remaining.remove(best)
        return selected

    def search(self, query: KnowledgeQuery) -> list[KnowledgeResult]:
        rows = self._visible_rows(query)
        if not rows:
            return []
        items = {row["item_id"]: self._item(row) for row in rows}
        lexical_ids: list[str] = []
        vector_ids: list[str] = []
        try:
            lexical_ids = [
                item_id for item_id in self.lexical.search(query.text)
                if item_id in items
            ]
        except Exception:
            lexical_ids = []
        try:
            vector_ids = [
                item_id for item_id, score in self.vectors.rank(
                    query.text, items.keys())
                if score > 0
            ]
        except Exception:
            vector_ids = []
        fused = self._rrf([lexical_ids, vector_ids])
        if not fused:
            return []
        now = utc_now()
        results = []
        for item_id, base in fused.items():
            item = items[item_id]
            results.append(KnowledgeResult(
                item=item,
                score=self._weighted(base, item, now),
                origin="knowledge",
                excerpt=item.content[:240],
            ))
        results.sort(key=lambda result: result.score, reverse=True)
        candidates = results[:max(int(query.limit) * 3, int(query.limit))]
        try:
            vectors = self.vectors.vectors_for(
                [result.item.item_id for result in candidates])
        except Exception:
            vectors = {}
        selected = self._mmr(candidates, vectors, max(1, int(query.limit)))
        if selected:
            ids = [result.item.item_id for result in selected]
            placeholders = ", ".join("?" for _ in ids)
            with self.scope.transaction() as connection:
                connection.execute(
                    f"UPDATE knowledge_items SET use_count = use_count + 1, "
                    f"last_used_at = ? WHERE item_id IN ({placeholders})",
                    (iso_now(), *ids),
                )
        return selected

    def revisions(self, item_id: str) -> list:
        from vira_server.knowledge.contracts import KnowledgeRevision

        rows = self.scope.fetchall(
            "SELECT * FROM knowledge_revisions WHERE item_id = ? ORDER BY version",
            (item_id,),
        )
        return [
            KnowledgeRevision(
                revision_id=row["revision_id"],
                item_id=row["item_id"],
                content=row["content"],
                version=int(row["version"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def correct(
        self,
        item_id: str,
        content: str,
        user_id: int | None = None,
        organization_id: str | None = None,
        is_admin: bool = False,
        embed: bool = True,
    ) -> KnowledgeItem | None:
        item = self.get(item_id, user_id, organization_id, is_admin)
        if item is None:
            return None
        now = iso_now()
        with self.scope.transaction() as connection:
            row = connection.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 AS version FROM knowledge_revisions WHERE item_id = ?",
                (item_id,),
            ).fetchone()
            version = int(row["version"])
            connection.execute(
                "UPDATE knowledge_items SET content = ?, status = ?, updated_at = ? WHERE item_id = ?",
                (content, KnowledgeStatus.VERIFIED.value, now, item_id),
            )
            connection.execute(
                "INSERT INTO knowledge_revisions (revision_id, item_id, content, version, created_at) VALUES (?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), item_id, content, version, now),
            )
        if embed:
            self.vectors.upsert(
                item_id, "knowledge", f"{item.title} {content}")
        self.lexical.upsert(item_id, item.title, content)
        return self.get(item_id, user_id)

    def rollback(
        self,
        item_id: str,
        version: int,
        user_id: int | None = None,
        organization_id: str | None = None,
        is_admin: bool = False,
    ) -> KnowledgeItem | None:
        revisions = self.revisions(item_id)
        target = next((item for item in revisions if item.version == version), None)
        if target is None:
            return None
        return self.correct(item_id, target.content, user_id, organization_id, is_admin)

    def set_scope(
        self,
        item_id: str,
        scope: KnowledgeScope,
        user_id: int | None = None,
        organization_id: str | None = None,
        is_admin: bool = False,
        target_organization_id: str | None = None,
    ) -> bool:
        if self.get(item_id, user_id, organization_id, is_admin) is None:
            return False
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE knowledge_items SET scope = ?, organization_id = ?, updated_at = ? WHERE item_id = ?",
                (scope.value, target_organization_id, iso_now(), item_id),
            )
            return cursor.rowcount == 1

    def mark_superseded(
        self,
        item_id: str,
        replacement_id: str,
        user_id: int | None = None,
        organization_id: str | None = None,
        is_admin: bool = False,
    ) -> bool:
        item = self.get(item_id, user_id, organization_id, is_admin)
        if item is None:
            return False
        metadata = dict(item.metadata)
        metadata["superseded_by"] = replacement_id
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE knowledge_items SET status = ?, metadata = ?, updated_at = ? WHERE item_id = ?",
                (KnowledgeStatus.DEPRECATED.value, _json(metadata), iso_now(), item_id),
            )
            return cursor.rowcount == 1

    def record_feedback(self, item_id: str, user_id: int, useful: bool = True, muted: bool = False, note: str = "") -> None:
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO knowledge_feedback
                    (feedback_id, item_id, user_id, useful, muted, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), item_id, user_id, int(useful), int(muted), note, iso_now()),
            )
            connection.execute(
                "UPDATE knowledge_items SET use_count = use_count + 1, updated_at = ? WHERE item_id = ?",
                (iso_now(), item_id),
            )

    def record_event(
        self,
        item_id: str,
        event_type: str,
        actor_user_id: int | None = None,
        payload: dict | None = None,
    ) -> str:
        event_id = str(uuid.uuid4())
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO knowledge_events
                    (event_id, item_id, event_type, actor_user_id, payload, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    item_id,
                    event_type,
                    actor_user_id,
                    _json(payload or {}),
                    iso_now(),
                ),
            )
        return event_id

    def events(self, item_id: str, limit: int = 100) -> list[dict]:
        rows = self.scope.fetchall(
            "SELECT * FROM knowledge_events WHERE item_id = ? "
            "ORDER BY created_at DESC LIMIT ?",
            (item_id, max(1, min(int(limit), 500))),
        )
        return [
            {
                "event_id": row["event_id"],
                "item_id": row["item_id"],
                "event_type": row["event_type"],
                "actor_user_id": row["actor_user_id"],
                "payload": _load(row["payload"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def recent_events(self, limit: int = 100) -> list[KnowledgeEvent]:
        rows = self.scope.fetchall(
            "SELECT * FROM knowledge_events "
            "ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (max(1, min(int(limit), 500)),),
        )
        return [
            KnowledgeEvent(
                event_id=row["event_id"],
                item_id=row["item_id"],
                event_type=row["event_type"],
                actor_user_id=row["actor_user_id"],
                payload=_load(row["payload"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def save_evaluation(self, metrics: dict, created_by: int | None = None) -> str:
        evaluation_id = str(uuid.uuid4())
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO knowledge_evaluations
                    (evaluation_id, provider, model, dimensions, k,
                     cases, metrics, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    evaluation_id,
                    str(metrics.get("provider") or ""),
                    str(metrics.get("model") or ""),
                    int(metrics.get("dimensions") or 0),
                    int(metrics.get("k") or 0),
                    int(metrics.get("cases") or 0),
                    _json(metrics),
                    created_by,
                    str(metrics.get("evaluated_at") or iso_now()),
                ),
            )
        return evaluation_id

    def list_evaluations(self, limit: int = 20) -> list[dict]:
        rows = self.scope.fetchall(
            "SELECT * FROM knowledge_evaluations ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 100)),),
        )
        return [
            {
                "evaluation_id": row["evaluation_id"],
                "provider": row["provider"],
                "model": row["model"],
                "dimensions": int(row["dimensions"]),
                "k": int(row["k"]),
                "cases": int(row["cases"]),
                "metrics": _load(row["metrics"]),
                "created_by": row["created_by"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def reindex_vectors(self) -> int:
        rows = self.scope.fetchall(
            "SELECT item_id, title, content FROM knowledge_items"
        )
        entries = [
            (row["item_id"], "knowledge", f"{row['title']} {row['content']}")
            for row in rows
        ]
        count = self.vectors.upsert_many(entries)
        self.vectors.prune("knowledge", [item[0] for item in entries])
        return count

    def reindex_lexical(self) -> int:
        return self.lexical.rebuild()

    def count_items(self, user_id: int) -> int:
        row = self.scope.fetchone(
            "SELECT COUNT(*) AS count FROM knowledge_items WHERE user_id = ?",
            (user_id,),
        )
        return int(row["count"]) if row else 0

    def stats(self) -> dict[str, int]:
        rows = self.scope.fetchall(
            "SELECT status, COUNT(*) AS count FROM knowledge_items GROUP BY status"
        )
        counts = {row["status"]: int(row["count"]) for row in rows}
        feedback = self.scope.fetchone("SELECT COUNT(*) AS count FROM knowledge_feedback")
        return {
            "total": sum(counts.values()),
            "verified": counts.get("verified", 0),
            "proposed": counts.get("proposed", 0),
            "deprecated": counts.get("deprecated", 0),
            "feedback": int(feedback["count"]) if feedback else 0,
        }

    def delete_user_data(self, user_id: int) -> int:
        item_ids = [
            row["item_id"]
            for row in self.scope.fetchall(
                "SELECT item_id FROM knowledge_items WHERE user_id = ?",
                (user_id,),
            )
        ]
        with self.scope.transaction() as connection:
            connection.execute(
                "DELETE FROM knowledge_feedback WHERE user_id = ?",
                (user_id,),
            )
            connection.execute(
                "DELETE FROM knowledge_revisions WHERE item_id IN "
                "(SELECT item_id FROM knowledge_items WHERE user_id = ?)",
                (user_id,),
            )
            cursor = connection.execute(
                "DELETE FROM knowledge_items WHERE user_id = ?",
                (user_id,),
            )
        self.vectors.delete_many(item_ids)
        self.lexical.delete_many(item_ids)
        return cursor.rowcount

    def deprecate(
        self,
        item_id: str,
        user_id: int | None = None,
        organization_id: str | None = None,
        is_admin: bool = False,
    ) -> bool:
        item = self.get(item_id, user_id, organization_id, is_admin)
        if item is None:
            return False
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE knowledge_items SET status = ?, updated_at = ? WHERE item_id = ?",
                (KnowledgeStatus.DEPRECATED.value, iso_now(), item_id),
            )
            return cursor.rowcount == 1

    @staticmethod
    def _item(row) -> KnowledgeItem:
        return KnowledgeItem(
            item_id=row["item_id"],
            scope=KnowledgeScope(row["scope"]),
            kind=KnowledgeKind(row["kind"]),
            status=KnowledgeStatus(row["status"]),
            content=row["content"],
            title=row["title"],
            confidence=float(row["confidence"]),
            importance=float(row["importance"]),
            user_id=row["user_id"],
            organization_id=row["organization_id"],
            use_count=int(row["use_count"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_used_at=row["last_used_at"] or "",
            source=_load(row["source"]),
            metadata=_load(row["metadata"]),
        )


class MemoryStore:
    def __init__(
        self,
        database: Database,
        registry: OwnershipRegistry,
        vectors: VectorIndex | None = None,
    ) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)
        self.vectors = vectors or VectorIndex(database, registry)

    @staticmethod
    def _hash(content: str) -> str:
        return hashlib.sha256((content or "").encode("utf-8")).hexdigest()

    @staticmethod
    def _canonical_key(item: MemoryItem, content_hash: str) -> str:
        metadata = item.metadata or {}
        claim = str(metadata.get("claim_key") or "").strip()
        if claim:
            return claim
        subject = str(metadata.get("subject") or "").strip()
        predicate = str(metadata.get("predicate") or "").strip()
        if subject and predicate:
            return f"{subject}|{predicate}"
        return content_hash

    def store(self, item: MemoryItem, embed: bool = True) -> str:
        content_hash = self._hash(item.content)
        existing = self.scope.fetchone(
            "SELECT * FROM memories WHERE user_id = ? AND content_hash = ? LIMIT 1",
            (item.user_id, content_hash),
        )
        if existing is not None:
            with self.scope.transaction() as connection:
                connection.execute(
                    "UPDATE memories SET use_count = use_count + 1, "
                    "last_accessed_at = ?, updated_at = ?, "
                    "importance = MAX(importance, ?) WHERE memory_id = ?",
                    (iso_now(), iso_now(), item.importance, existing["memory_id"]),
                )
            return existing["memory_id"]
        memory_id = item.memory_id or str(uuid.uuid4())
        canonical_key = self._canonical_key(item, content_hash)
        now = iso_now()
        if canonical_key != content_hash:
            previous = self.scope.fetchone(
                "SELECT memory_id, metadata FROM memories "
                "WHERE user_id = ? AND canonical_key = ? "
                "AND (expires_at IS NULL OR expires_at = '' OR expires_at > ?) "
                "ORDER BY created_at DESC LIMIT 1",
                (item.user_id, canonical_key, now),
            )
            if previous is not None:
                metadata = _load(previous["metadata"])
                metadata["superseded_by"] = memory_id
                with self.scope.transaction() as connection:
                    connection.execute(
                        "UPDATE memories SET expires_at = ?, metadata = ?, updated_at = ? "
                        "WHERE memory_id = ?",
                        (now, _json(metadata), now, previous["memory_id"]),
                    )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO memories
                    (memory_id, user_id, memory_type, content, metadata,
                     created_at, agent_id, conversation_id, run_id, content_hash,
                     canonical_key, importance, use_count, last_accessed_at,
                     expires_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    memory_id,
                    item.user_id,
                    item.memory_type.value,
                    item.content,
                    _json(item.metadata),
                    now,
                    item.agent_id,
                    item.conversation_id,
                    item.run_id,
                    content_hash,
                    canonical_key,
                    item.importance,
                    now,
                    item.expires_at or None,
                    now,
                ),
            )
        if embed:
            self.vectors.upsert(memory_id, "memory", item.content)
        return memory_id

    def embed_item(self, memory_id: str) -> bool:
        row = self.scope.fetchone(
            "SELECT content FROM memories WHERE memory_id = ?", (memory_id,))
        if row is None:
            return False
        self.vectors.upsert(memory_id, "memory", row["content"])
        return True

    def retrieve(self, query: str, user_id: int, limit: int = 8) -> list[MemoryItem]:
        now = iso_now()
        rows = self.scope.fetchall(
            "SELECT * FROM memories WHERE user_id = ? "
            "AND (expires_at IS NULL OR expires_at = '' OR expires_at > ?) "
            "ORDER BY created_at DESC LIMIT ?",
            (user_id, now, max(1, min(int(limit) * 20, 2000))),
        )
        items = [self._memory(row) for row in rows]
        semantic = self.vectors.score(query, [item.memory_id for item in items])
        now_dt = utc_now()
        scored = []
        for item in items:
            lexical = score(query, item.content)
            vector = semantic.get(item.memory_id, 0.0)
            recency = 0.5
            if item.created_at:
                try:
                    age = max(0.0, (now_dt - parse_iso(item.created_at)).total_seconds() / 86400)
                    recency = 0.5 + 0.5 / (1.0 + age / 30.0)
                except ValueError:
                    pass
            usage = 1.0 + min(0.2, math.log1p(max(0, item.use_count)) * 0.05)
            value = (lexical + vector * 0.5 + item.importance * 0.3) * recency * usage
            if value > 0:
                scored.append((value, item))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        selected = [item for _, item in scored[:limit]]
        if selected:
            ids = [item.memory_id for item in selected]
            placeholders = ", ".join("?" for _ in ids)
            with self.scope.transaction() as connection:
                connection.execute(
                    f"UPDATE memories SET use_count = use_count + 1, "
                    f"last_accessed_at = ? WHERE memory_id IN ({placeholders})",
                    (iso_now(), *ids),
                )
        return selected

    def summarize(self, user_id: int, conversation_id: str = "") -> str:
        items = self.list_for_user(user_id, limit=20)
        if not items:
            return ""
        ranked = sorted(
            items,
            key=lambda item: (item.importance, item.use_count, item.created_at),
            reverse=True,
        )
        lines = []
        for item in ranked[:8]:
            lines.append(f"{item.memory_type.value}: {item.content}")
        return "\n".join(lines)

    def delete(self, memory_id: str, user_id: int) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM memories WHERE memory_id = ? AND user_id = ?",
                (memory_id, user_id),
            )
        if cursor.rowcount == 1:
            self.vectors.delete(memory_id)
            return True
        return False

    def compact(self, user_id: int, keep: int = 50, threshold: float = 0.94) -> int:
        now = iso_now()
        expired = [
            row["memory_id"]
            for row in self.scope.fetchall(
                "SELECT memory_id FROM memories WHERE user_id = ? "
                "AND expires_at IS NOT NULL AND expires_at != '' AND expires_at <= ?",
                (user_id, now),
            )
        ]
        items = self.list_for_user(user_id, limit=10000)
        by_hash: dict[str, MemoryItem] = {}
        for item in items:
            key = self._hash(item.content)
            current = by_hash.get(key)
            if current is None or (item.importance, item.created_at) > (
                current.importance, current.created_at
            ):
                by_hash[key] = item
        candidates = sorted(
            by_hash.values(),
            key=lambda item: (item.importance, item.use_count, item.created_at),
            reverse=True,
        )
        vectors = self.vectors.vectors_for([item.memory_id for item in candidates])
        kept: list[MemoryItem] = []
        stale: list[str] = list(expired)
        for item in candidates:
            vector = vectors.get(item.memory_id)
            duplicate = False
            if vector:
                for chosen in kept:
                    chosen_vector = vectors.get(chosen.memory_id)
                    if chosen_vector and cosine(
                        vector[0], chosen_vector[0], vector[1], chosen_vector[1]
                    ) >= threshold:
                        duplicate = True
                        break
            if duplicate:
                stale.append(item.memory_id)
                continue
            if len(kept) < keep:
                kept.append(item)
            else:
                stale.append(item.memory_id)
        stale = list(dict.fromkeys(stale))
        if stale:
            with self.scope.transaction() as connection:
                for memory_id in stale:
                    connection.execute(
                        "DELETE FROM memories WHERE memory_id = ? AND user_id = ?",
                        (memory_id, user_id),
                    )
            self.vectors.delete_many(stale)
        return len(stale)

    def compact_all(self, keep: int = 50, threshold: float = 0.94) -> int:
        rows = self.scope.fetchall(
            "SELECT DISTINCT user_id FROM memories")
        return sum(
            self.compact(int(row["user_id"]), keep=keep, threshold=threshold)
            for row in rows
        )

    def delete_user_data(self, user_id: int) -> int:
        memory_ids = [
            row["memory_id"]
            for row in self.scope.fetchall(
                "SELECT memory_id FROM memories WHERE user_id = ?",
                (user_id,),
            )
        ]
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM memories WHERE user_id = ?",
                (user_id,),
            )
        self.vectors.delete_many(memory_ids)
        return cursor.rowcount

    def save_evaluation(self, metrics: dict, created_by: int | None = None) -> str:
        evaluation_id = str(uuid.uuid4())
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO knowledge_evaluations
                    (evaluation_id, provider, model, dimensions, k,
                     cases, metrics, created_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    evaluation_id,
                    str(metrics.get("provider") or ""),
                    str(metrics.get("model") or ""),
                    int(metrics.get("dimensions") or 0),
                    int(metrics.get("k") or 0),
                    int(metrics.get("cases") or 0),
                    _json(metrics),
                    created_by,
                    str(metrics.get("evaluated_at") or iso_now()),
                ),
            )
        return evaluation_id

    def list_evaluations(self, limit: int = 20) -> list[dict]:
        rows = self.scope.fetchall(
            "SELECT * FROM knowledge_evaluations ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 100)),),
        )
        return [
            {
                "evaluation_id": row["evaluation_id"],
                "provider": row["provider"],
                "model": row["model"],
                "dimensions": int(row["dimensions"]),
                "k": int(row["k"]),
                "cases": int(row["cases"]),
                "metrics": _load(row["metrics"]),
                "created_by": row["created_by"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def reindex_vectors(self) -> int:
        rows = self.scope.fetchall(
            "SELECT memory_id, content FROM memories"
        )
        entries = [
            (row["memory_id"], "memory", row["content"])
            for row in rows
        ]
        count = self.vectors.upsert_many(entries)
        self.vectors.prune("memory", [item[0] for item in entries])
        return count

    def count(self) -> int:
        row = self.scope.fetchone("SELECT COUNT(*) AS count FROM memories")
        return int(row["count"]) if row else 0

    def list_all(self, limit: int = 10000) -> list[MemoryItem]:
        rows = self.scope.fetchall(
            "SELECT * FROM memories ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 10000)),),
        )
        return [self._memory(row) for row in rows]

    def list_for_user(self, user_id: int, limit: int = 50) -> list[MemoryItem]:
        now = iso_now()
        rows = self.scope.fetchall(
            "SELECT * FROM memories WHERE user_id = ? "
            "AND (expires_at IS NULL OR expires_at = '' OR expires_at > ?) "
            "ORDER BY created_at DESC LIMIT ?",
            (user_id, now, max(1, min(int(limit), 200))),
        )
        return [self._memory(row) for row in rows]

    @staticmethod
    def _memory(row) -> MemoryItem:
        return MemoryItem(
            memory_id=row["memory_id"],
            user_id=int(row["user_id"]),
            memory_type=MemoryType(row["memory_type"]),
            content=row["content"],
            agent_id=row["agent_id"] or "",
            conversation_id=row["conversation_id"] or "",
            run_id=row["run_id"] or "",
            importance=float(row["importance"] or 0.0),
            use_count=int(row["use_count"] or 0),
            created_at=row["created_at"],
            last_accessed_at=row["last_accessed_at"] or "",
            expires_at=row["expires_at"] or "",
            metadata=_load(row["metadata"]),
        )

class DocumentStore:
    def __init__(
        self,
        database: Database,
        registry: OwnershipRegistry,
        vectors: VectorIndex | None = None,
        chunk_tokens: int = 256,
        chunk_overlap_tokens: int = 32,
    ) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)
        self.vectors = vectors or VectorIndex(database, registry)
        self.chunk_tokens = max(32, int(chunk_tokens))
        self.chunk_overlap_tokens = max(0, int(chunk_overlap_tokens))

    @staticmethod
    def _hash(content: str) -> str:
        return hashlib.sha256((content or "").encode("utf-8")).hexdigest()

    @staticmethod
    def _ref(row) -> DocumentRef:
        return DocumentRef(
            document_id=row["document_id"],
            title=row["title"],
            source=row["source"],
            user_id=int(row["user_id"]),
            organization_id=row["organization_id"],
            version=int(row["version"]),
            content_hash=row["content_hash"],
            chunk_count=int(row["chunk_count"]),
        )

    def _chunks(self, content: str, pages: list[str] | None = None) -> list:
        return chunk_text(
            content,
            pages=pages,
            max_tokens=self.chunk_tokens,
            overlap_tokens=self.chunk_overlap_tokens,
        )

    def ingest(
        self,
        document: DocumentRef,
        content: str,
        pages: list[str] | None = None,
    ) -> DocumentRef:
        content = (content or "").strip()
        content_hash = self._hash(content)
        source = document.source or document.title
        row = self.scope.fetchone(
            "SELECT * FROM rag_documents WHERE user_id = ? AND source = ? "
            "AND COALESCE(organization_id, '') = COALESCE(?, '') LIMIT 1",
            (document.user_id, source, document.organization_id),
        )
        now = iso_now()
        if row is not None:
            existing = self._ref(row)
            if existing.content_hash == content_hash:
                return existing
            old_chunks = [
                item["chunk_id"]
                for item in self.scope.fetchall(
                    "SELECT chunk_id FROM rag_chunks WHERE document_id = ?",
                    (existing.document_id,),
                )
            ]
            document_id = existing.document_id
            version = existing.version + 1
            chunks = self._chunks(content, pages)
            with self.scope.transaction() as connection:
                connection.execute(
                    "UPDATE rag_documents SET title = ?, source = ?, content = ?, "
                    "content_hash = ?, version = ?, chunk_count = ?, updated_at = ? "
                    "WHERE document_id = ?",
                    (
                        document.title, source, content, content_hash,
                        version, len(chunks), now, document_id,
                    ),
                )
                connection.execute(
                    "DELETE FROM rag_chunks WHERE document_id = ?", (document_id,))
                self._insert_chunks(connection, document_id, chunks, now)
        else:
            document_id = document.document_id or str(uuid.uuid4())
            version = 1
            chunks = self._chunks(content, pages)
            old_chunks = []
            with self.scope.transaction() as connection:
                connection.execute(
                    """
                    INSERT INTO rag_documents
                        (document_id, user_id, organization_id, title, source,
                         content, created_at, content_hash, version, metadata,
                         updated_at, chunk_count)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        document_id, document.user_id, document.organization_id,
                        document.title, source, content, now, content_hash,
                        version, "{}", now, len(chunks),
                    ),
                )
                self._insert_chunks(connection, document_id, chunks, now)
        self.vectors.delete_many(old_chunks)
        return DocumentRef(
            document_id=document_id,
            title=document.title,
            source=source,
            user_id=document.user_id,
            organization_id=document.organization_id,
            version=version,
            content_hash=content_hash,
            chunk_count=len(chunks),
        )

    def _insert_chunks(self, connection, document_id: str, chunks: list, now: str) -> None:
        for index, chunk in enumerate(chunks):
            connection.execute(
                """
                INSERT INTO rag_chunks
                    (chunk_id, document_id, chunk_index, content, heading,
                     page, token_count, content_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()), document_id, index, chunk.content,
                    chunk.heading, chunk.page, chunk.token_count,
                    self._hash(chunk.content),
                ),
            )

    @staticmethod
    def _embedding_text(heading: str, content: str) -> str:
        return f"{heading}\n{content}" if heading else content

    def embed_document(self, document_id: str) -> int:
        rows = self.scope.fetchall(
            "SELECT chunk_id, heading, content FROM rag_chunks "
            "WHERE document_id = ? ORDER BY chunk_index",
            (document_id,),
        )
        entries = [
            (
                row["chunk_id"],
                "chunk",
                self._embedding_text(row["heading"], row["content"]),
            )
            for row in rows
        ]
        return self.vectors.upsert_many(entries)

    def search(
        self,
        query: str,
        user_id: int,
        limit: int = 8,
        organization_id: str | None = None,
    ) -> list[KnowledgeResult]:
        clauses = ["d.user_id = ?"]
        params = [user_id]
        if organization_id is not None:
            clauses.append("d.organization_id = ?")
            params.append(organization_id)
        params.append(max(1, min(int(limit) * 40, 2000)))
        rows = self.scope.fetchall(
            "SELECT c.chunk_id, c.content, c.heading, c.page, "
            "d.document_id, d.title, d.source "
            "FROM rag_chunks c JOIN rag_documents d ON d.document_id = c.document_id "
            f"WHERE {' AND '.join(clauses)} LIMIT ?",
            tuple(params),
        )
        semantic = self.vectors.score(query, [row["chunk_id"] for row in rows])
        results = []
        for row in rows:
            value = score(query, row["content"]) + semantic.get(row["chunk_id"], 0.0) * 0.5
            if value <= 0:
                continue
            item = KnowledgeItem(
                item_id=row["document_id"],
                scope=KnowledgeScope.PERSONAL,
                kind=KnowledgeKind.NOTE,
                status=KnowledgeStatus.VERIFIED,
                title=row["title"],
                content=row["content"],
                metadata={
                    "heading": row["heading"],
                    "page": row["page"],
                    "chunk_id": row["chunk_id"],
                },
                source={"uri": row["source"]},
            )
            results.append(KnowledgeResult(
                item=item,
                score=value,
                origin="document",
                excerpt=row["content"][:240],
            ))
        results.sort(key=lambda result: result.score, reverse=True)
        return results[:limit]

    def list_documents(self, user_id: int, limit: int = 100) -> list[DocumentRef]:
        rows = self.scope.fetchall(
            "SELECT * FROM rag_documents WHERE user_id = ? "
            "ORDER BY updated_at DESC LIMIT ?",
            (user_id, max(1, min(int(limit), 200))),
        )
        return [self._ref(row) for row in rows]

    def count(self) -> int:
        row = self.scope.fetchone("SELECT COUNT(*) AS count FROM rag_documents")
        return int(row["count"]) if row else 0

    def reindex(self) -> int:
        rows = self.scope.fetchall(
            "SELECT chunk_id, heading, content FROM rag_chunks"
        )
        entries = [
            (row["chunk_id"], "chunk", self._embedding_text(row["heading"], row["content"]))
            for row in rows
        ]
        count = self.vectors.upsert_many(entries)
        self.vectors.prune("chunk", [item[0] for item in entries])
        return count

    def delete_user_data(self, user_id: int) -> int:
        chunk_ids = [
            row["chunk_id"]
            for row in self.scope.fetchall(
                "SELECT c.chunk_id FROM rag_chunks c JOIN rag_documents d "
                "ON d.document_id = c.document_id WHERE d.user_id = ?",
                (user_id,),
            )
        ]
        with self.scope.transaction() as connection:
            connection.execute(
                "DELETE FROM rag_chunks WHERE document_id IN "
                "(SELECT document_id FROM rag_documents WHERE user_id = ?)",
                (user_id,),
            )
            cursor = connection.execute(
                "DELETE FROM rag_documents WHERE user_id = ?",
                (user_id,),
            )
        self.vectors.delete_many(chunk_ids)
        return cursor.rowcount

    def delete(self, document_id: str, user_id: int) -> bool:
        chunks = []
        with self.scope.transaction() as connection:
            chunks = [
                row["chunk_id"]
                for row in connection.execute(
                    "SELECT chunk_id FROM rag_chunks WHERE document_id = ?",
                    (document_id,),
                ).fetchall()
            ]
            cursor = connection.execute(
                "DELETE FROM rag_documents WHERE document_id = ? AND user_id = ?",
                (document_id, user_id),
            )
            if cursor.rowcount != 1:
                return False
            connection.execute(
                "DELETE FROM rag_chunks WHERE document_id = ?",
                (document_id,),
            )
        self.vectors.delete_many(chunks)
        return True
