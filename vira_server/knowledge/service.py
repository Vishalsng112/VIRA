"""Knowledge, memory and document application service."""

from __future__ import annotations

import base64
import binascii

from vira_server.knowledge.contracts import (
    DocumentCreateRequest,
    DocumentFileRequest,
    DocumentRef,
    KnowledgeCreateRequest,
    KnowledgeCorrectRequest,
    KnowledgeFeedbackRequest,
    KnowledgeItem,
    KnowledgeKind,
    KnowledgePromoteRequest,
    KnowledgeQuery,
    KnowledgeResult,
    KnowledgeRevision,
    KnowledgeScope,
    KnowledgeWriteRequest,
    MemoryCreateRequest,
    MemoryItem,
)
from vira_server.knowledge.ingest import IngestionError, extract_text
from vira_server.knowledge.store import DocumentStore, KnowledgeStore, MemoryStore


class KnowledgeService:
    def __init__(
        self,
        knowledge: KnowledgeStore,
        memory: MemoryStore,
        documents: DocumentStore,
    ) -> None:
        self.knowledge = knowledge
        self.memory = memory
        self.documents = documents
        self.outbox = None

    def write(self, request: KnowledgeCreateRequest, user_id: int, organization_id: str | None = None) -> KnowledgeItem:
        item = self.knowledge.write(KnowledgeWriteRequest(
            content=request.content,
            scope=request.scope,
            kind=request.kind,
            user_id=user_id,
            organization_id=organization_id,
            metadata=request.metadata,
        ))
        if self.outbox is not None:
            self.outbox.enqueue("knowledge.item.written", {
                "item_id": item.item_id,
                "user_id": user_id,
                "scope": item.scope.value,
            })
        return item

    def search(self, query: KnowledgeQuery) -> list[KnowledgeResult]:
        results = self.knowledge.search(query)
        if query.user_id is not None and any(
            scope in (KnowledgeScope.PERSONAL, KnowledgeScope.ORGANIZATION)
            for scope in query.scopes
        ):
            for item in self.memory.retrieve(query.text, query.user_id, limit=query.limit):
                results.append(KnowledgeResult(
                    item=KnowledgeItem(
                        item_id=item.memory_id,
                        scope=KnowledgeScope.PERSONAL,
                        kind=KnowledgeKind.NOTE,
                        content=item.content,
                        title=item.content[:80],
                    ),
                    score=1.0,
                    origin="memory",
                    excerpt=item.content[:240],
                ))
            results.extend(self.documents.search(
                query.text,
                query.user_id,
                limit=query.limit,
                organization_id=query.organization_id,
            ))
        results.sort(key=lambda result: result.score, reverse=True)
        return results[: query.limit]

    def deprecate(self, item_id: str, user_id: int) -> bool:
        return self.knowledge.deprecate(item_id, user_id)

    def list_items(self, user_id: int, limit: int = 100) -> list[KnowledgeItem]:
        return self.knowledge.list_items(user_id=user_id, limit=limit)

    def count_items(self, user_id: int) -> int:
        return self.knowledge.count_items(user_id)

    def store_memory(self, request: MemoryCreateRequest, user_id: int) -> str:
        return self.memory.store(MemoryItem(
            memory_id="",
            user_id=user_id,
            memory_type=request.memory_type,
            content=request.content,
            metadata=request.metadata,
        ))

    def retrieve_memory(self, query: str, user_id: int, limit: int = 8) -> list[MemoryItem]:
        return self.memory.retrieve(query, user_id, limit=limit)

    def list_memory(self, user_id: int, limit: int = 50) -> list[MemoryItem]:
        return self.memory.list_for_user(user_id, limit=limit)

    def delete_memory(self, memory_id: str, user_id: int) -> bool:
        return self.memory.delete(memory_id, user_id)

    def ingest_document(self, request: DocumentCreateRequest, user_id: int) -> DocumentRef:
        return self.documents.ingest(
            DocumentRef(
                document_id="",
                title=request.title,
                source=request.source,
                user_id=user_id,
                organization_id=request.organization_id,
            ),
            request.content,
        )

    def ingest_document_file(self, request: DocumentFileRequest, user_id: int) -> DocumentRef:
        try:
            data = base64.b64decode(request.content_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise IngestionError("file content is not valid base64") from exc
        text = extract_text(request.filename, data)
        return self.ingest_document(
            DocumentCreateRequest(
                title=request.title or request.filename,
                content=text,
                source=request.source or request.filename,
                organization_id=request.organization_id,
            ),
            user_id,
        )

    def revisions(self, item_id: str, user_id: int) -> list[KnowledgeRevision]:
        if self.knowledge.get(item_id, user_id) is None:
            return []
        return self.knowledge.revisions(item_id)

    def correct(self, item_id: str, request: KnowledgeCorrectRequest, user_id: int) -> KnowledgeItem | None:
        return self.knowledge.correct(item_id, request.content, user_id)

    def rollback(self, item_id: str, version: int, user_id: int) -> KnowledgeItem | None:
        return self.knowledge.rollback(item_id, version, user_id)

    def record_feedback(self, item_id: str, request: KnowledgeFeedbackRequest, user_id: int) -> bool:
        if self.knowledge.get(item_id, user_id) is None:
            return False
        self.knowledge.record_feedback(
            item_id,
            user_id,
            useful=request.useful,
            muted=request.muted,
            note=request.note,
        )
        return True

    def promote(self, item_id: str, request: KnowledgePromoteRequest, user_id: int) -> bool:
        return self.knowledge.set_scope(item_id, request.target_scope, user_id)

    def supersede(self, item_id: str, replacement_id: str, user_id: int) -> bool:
        if self.knowledge.get(replacement_id, user_id) is None:
            return False
        return self.knowledge.mark_superseded(item_id, replacement_id, user_id)

    def consolidate_memory(self, user_id: int, keep: int = 50) -> dict[str, int]:
        before = self.memory.count()
        compacted = self.memory.compact(user_id, keep=max(1, keep))
        return {"compacted": compacted, "remaining": before - compacted}

    def summarize_memory(self, user_id: int, conversation_id: str = "") -> str:
        return self.memory.summarize(user_id, conversation_id)

    def reindex_documents(self) -> dict[str, int]:
        return {"chunks": self.documents.reindex()}

    def export_embeddings(self) -> dict:
        return {"vectors": self.knowledge.vectors.export()}

    def import_embeddings(self, vectors: list[dict], replace: bool = False) -> dict[str, int]:
        return {
            "imported": self.knowledge.vectors.import_vectors(vectors, replace=replace)
        }

    def health(self) -> dict:
        stats = self.knowledge.stats()
        return {
            "status": "ok",
            "knowledge": stats,
            "memories": self.memory.count(),
            "documents": self.documents.count(),
            "embeddings": self.knowledge.vectors.count(),
        }

    def list_documents(self, user_id: int, limit: int = 100) -> list[DocumentRef]:
        return self.documents.list_documents(user_id, limit=limit)

    def delete_document(self, document_id: str, user_id: int) -> bool:
        return self.documents.delete(document_id, user_id)

    def export_user_data(self, user_id: int) -> dict:
        return {
            "items": [item.model_dump() for item in self.knowledge.list_items(user_id=user_id, limit=10000)],
            "memories": [item.model_dump() for item in self.memory.list_for_user(user_id, limit=10000)],
            "documents": [item.model_dump() for item in self.documents.list_documents(user_id, limit=10000)],
        }

    def delete_user_data(self, user_id: int) -> dict[str, int]:
        return {
            "knowledge": self.knowledge.delete_user_data(user_id),
            "memories": self.memory.delete_user_data(user_id),
            "documents": self.documents.delete_user_data(user_id),
        }
