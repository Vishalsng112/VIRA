"""Persistence and retrieval for knowledge, memory and documents."""

from __future__ import annotations

import json
import uuid

from vira_server.knowledge.contracts import (
    DocumentRef,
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
from vira_server.knowledge.embeddings import VectorIndex
from vira_server.knowledge.ranking import score
from vira_server.platform.clock import iso_now
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope

MODULE = "knowledge"
TABLES = (
    "knowledge_items",
    "knowledge_revisions",
    "memories",
    "rag_documents",
    "rag_chunks",
    "embedding_index",
)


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

    def write(self, request: KnowledgeWriteRequest) -> KnowledgeItem:
        item = KnowledgeItem(
            item_id=str(uuid.uuid4()),
            scope=request.scope,
            kind=request.kind,
            status=KnowledgeStatus.PROPOSED,
            content=request.content.strip(),
            title=str(request.metadata.get("title") or request.content.strip()[:80]),
            confidence=float(request.metadata.get("confidence", 0.5)),
            importance=float(request.metadata.get("importance", 0.0)),
            source=request.metadata.get("source", {}),
            metadata=request.metadata,
        )
        now = iso_now()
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
        self.vectors.upsert(item.item_id, "knowledge", f"{item.title} {item.content}")
        return item

    def get(self, item_id: str, user_id: int | None = None) -> KnowledgeItem | None:
        row = self.scope.fetchone(
            "SELECT * FROM knowledge_items WHERE item_id = ?",
            (item_id,),
        )
        if row is None:
            return None
        item = self._item(row)
        if user_id is not None and row["user_id"] not in (None, user_id):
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
            clauses.append("(user_id = ? OR user_id IS NULL)")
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

    def search(self, query: KnowledgeQuery) -> list[KnowledgeResult]:
        scopes = tuple(scope.value for scope in query.scopes) or (
            KnowledgeScope.PERSONAL.value,
        )
        placeholders = ", ".join("?" for _ in scopes)
        clauses = [f"scope IN ({placeholders})"]
        params: list = list(scopes)
        if query.user_id is not None:
            clauses.append("(user_id = ? OR user_id IS NULL)")
            params.append(query.user_id)
        if query.organization_id is not None:
            clauses.append("(organization_id = ? OR organization_id IS NULL)")
            params.append(query.organization_id)
        if query.kinds:
            kind_placeholders = ", ".join("?" for _ in query.kinds)
            clauses.append(f"kind IN ({kind_placeholders})")
            params.extend(kind.value for kind in query.kinds)
        params.append(max(1, min(int(query.limit) * 20, 2000)))
        rows = self.scope.fetchall(
            f"SELECT * FROM knowledge_items WHERE {' AND '.join(clauses)} "
            "ORDER BY updated_at DESC LIMIT ?",
            tuple(params),
        )
        items = [self._item(row) for row in rows]
        semantic = self.vectors.score(query.text, [item.item_id for item in items])
        results = []
        for item in items:
            lexical = score(query.text, f"{item.title} {item.content}")
            vector = semantic.get(item.item_id, 0.0)
            value = lexical + (vector * 0.5)
            if value <= 0:
                continue
            results.append(KnowledgeResult(
                item=item,
                score=value,
                origin="knowledge",
                excerpt=item.content[:240],
            ))
        results.sort(key=lambda result: (result.score, result.item.confidence), reverse=True)
        return results[: query.limit]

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

    def correct(self, item_id: str, content: str, user_id: int | None = None) -> KnowledgeItem | None:
        item = self.get(item_id, user_id)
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
        self.vectors.upsert(item_id, "knowledge", f"{item.title} {content}")
        return self.get(item_id, user_id)

    def rollback(self, item_id: str, version: int, user_id: int | None = None) -> KnowledgeItem | None:
        revisions = self.revisions(item_id)
        target = next((item for item in revisions if item.version == version), None)
        if target is None:
            return None
        return self.correct(item_id, target.content, user_id)

    def set_scope(self, item_id: str, scope: KnowledgeScope, user_id: int | None = None) -> bool:
        if self.get(item_id, user_id) is None:
            return False
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE knowledge_items SET scope = ?, updated_at = ? WHERE item_id = ?",
                (scope.value, iso_now(), item_id),
            )
            return cursor.rowcount == 1

    def mark_superseded(self, item_id: str, replacement_id: str, user_id: int | None = None) -> bool:
        item = self.get(item_id, user_id)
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
        for item_id in item_ids:
            self.vectors.delete(item_id)
        return cursor.rowcount

    def deprecate(self, item_id: str, user_id: int | None = None) -> bool:
        item = self.get(item_id, user_id)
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

    def store(self, item: MemoryItem) -> str:
        memory_id = item.memory_id or str(uuid.uuid4())
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO memories
                    (memory_id, user_id, memory_type, content, metadata, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    memory_id,
                    item.user_id,
                    item.memory_type.value,
                    item.content,
                    _json(item.metadata),
                    iso_now(),
                ),
            )
        self.vectors.upsert(memory_id, "memory", item.content)
        return memory_id

    def retrieve(self, query: str, user_id: int, limit: int = 8) -> list[MemoryItem]:
        rows = self.scope.fetchall(
            "SELECT * FROM memories WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, max(1, min(int(limit) * 20, 2000))),
        )
        items = [self._memory(row) for row in rows]
        semantic = self.vectors.score(query, [item.memory_id for item in items])
        scored = [
            (score(query, item.content) + semantic.get(item.memory_id, 0.0) * 0.5, item)
            for item in items
        ]
        scored = [(value, item) for value, item in scored if value > 0]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [item for _, item in scored[:limit]]

    def summarize(self, user_id: int, conversation_id: str = "") -> str:
        items = self.list_for_user(user_id, limit=20)
        if not items:
            return ""
        return " | ".join(item.content for item in items[:5])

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

    def compact(self, user_id: int, keep: int = 50) -> int:
        items = self.list_for_user(user_id, limit=10000)
        stale = items[keep:]
        with self.scope.transaction() as connection:
            for item in stale:
                connection.execute("DELETE FROM memories WHERE memory_id = ?", (item.memory_id,))
        return len(stale)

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
        for memory_id in memory_ids:
            self.vectors.delete(memory_id)
        return cursor.rowcount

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
        rows = self.scope.fetchall(
            "SELECT * FROM memories WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, max(1, min(int(limit), 200))),
        )
        return [self._memory(row) for row in rows]

    @staticmethod
    def _memory(row) -> MemoryItem:
        return MemoryItem(
            memory_id=row["memory_id"],
            user_id=int(row["user_id"]),
            memory_type=MemoryType(row["memory_type"]),
            content=row["content"],
            metadata=_load(row["metadata"]),
        )


class DocumentStore:
    def __init__(
        self,
        database: Database,
        registry: OwnershipRegistry,
        vectors: VectorIndex | None = None,
    ) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)
        self.vectors = vectors or VectorIndex(database, registry)

    def ingest(self, document: DocumentRef, content: str) -> DocumentRef:
        document_id = document.document_id or str(uuid.uuid4())
        ref = DocumentRef(
            document_id=document_id,
            title=document.title,
            source=document.source,
            user_id=document.user_id,
            organization_id=document.organization_id,
        )
        chunks = []
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO rag_documents
                    (document_id, user_id, organization_id, title, source,
                     content, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ref.document_id,
                    ref.user_id,
                    ref.organization_id,
                    ref.title,
                    ref.source,
                    content,
                    iso_now(),
                ),
            )
            for index, chunk in enumerate(self._chunks(content)):
                chunk_id = str(uuid.uuid4())
                connection.execute(
                    """
                    INSERT INTO rag_chunks
                        (chunk_id, document_id, chunk_index, content)
                    VALUES (?, ?, ?, ?)
                    """,
                    (chunk_id, ref.document_id, index, chunk),
                )
                chunks.append((chunk_id, chunk))
        for chunk_id, chunk in chunks:
            self.vectors.upsert(chunk_id, "chunk", chunk)
        return ref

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
            clauses.append("(d.organization_id = ? OR d.organization_id IS NULL)")
            params.append(organization_id)
        params.append(max(1, min(int(limit) * 40, 2000)))
        rows = self.scope.fetchall(
            "SELECT c.chunk_id, c.content, d.document_id, d.title, d.source "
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
            "SELECT * FROM rag_documents WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, max(1, min(int(limit), 200))),
        )
        return [
            DocumentRef(
                document_id=row["document_id"],
                title=row["title"],
                source=row["source"],
                user_id=int(row["user_id"]),
                organization_id=row["organization_id"],
            )
            for row in rows
        ]

    def count(self) -> int:
        row = self.scope.fetchone("SELECT COUNT(*) AS count FROM rag_documents")
        return int(row["count"]) if row else 0

    def reindex(self) -> int:
        rows = self.scope.fetchall("SELECT chunk_id, content FROM rag_chunks")
        for row in rows:
            self.vectors.upsert(row["chunk_id"], "chunk", row["content"])
        return len(rows)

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
        for chunk_id in chunk_ids:
            self.vectors.delete(chunk_id)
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
        for chunk_id in chunks:
            self.vectors.delete(chunk_id)
        return True

    @staticmethod
    def _chunks(content: str, size: int = 1000, overlap: int = 100) -> list[str]:
        text = (content or "").strip()
        if not text:
            return []
        if len(text) <= size:
            return [text]
        chunks = []
        start = 0
        while start < len(text):
            end = min(len(text), start + size)
            chunks.append(text[start:end])
            if end == len(text):
                break
            start = max(start + 1, end - overlap)
        return chunks
