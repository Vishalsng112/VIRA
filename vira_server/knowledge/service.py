"""Knowledge, memory and document application service."""

from __future__ import annotations

import base64
import binascii
import time

from vira_server.core.contracts import ForbiddenError
from vira_server.platform.clock import iso_after
from vira_server.knowledge.contracts import (
    DocumentCreateRequest,
    DocumentFileRequest,
    DocumentRef,
    KnowledgeCorrectRequest,
    KnowledgeCreateRequest,
    KnowledgeEvaluationRequest,
    KnowledgeEvent,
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
    MemoryType,
)
from vira_server.knowledge.evaluation import run_cases
from vira_server.knowledge.ingest import IngestionError, extract_document
from vira_server.knowledge.policy import (
    KnowledgeAccess,
    can_mutate,
    can_promote,
    can_write,
)
from vira_server.knowledge.store import DocumentStore, KnowledgeStore, MemoryStore


class KnowledgeService:
    def __init__(
        self,
        knowledge: KnowledgeStore,
        memory: MemoryStore,
        documents: DocumentStore,
        settings=None,
        reranker=None,
    ) -> None:
        self.knowledge = knowledge
        self.memory = memory
        self.documents = documents
        self.settings = settings
        self.reranker = reranker
        self.outbox = None
        self.jobs = None
        self.summarizer = None
        self.metrics = None

    def attach_metrics(self, metrics) -> None:
        self.metrics = metrics

    def attach_summarizer(self, summarizer) -> None:
        self.summarizer = summarizer

    def attach_reranker(self, reranker) -> None:
        self.reranker = reranker

    def attach_jobs(self, jobs, outbox=None) -> None:
        self.jobs = jobs
        if outbox is not None:
            self.outbox = outbox

        async def embed_document(payload: dict) -> None:
            self.documents.embed_document(str(payload.get("document_id") or ""))

        async def embed_object(payload: dict) -> None:
            self._embed_object(
                str(payload.get("object_type") or ""),
                str(payload.get("object_id") or ""),
            )

        async def compact_memory(payload: dict) -> None:
            self.compact_all()

        jobs.register("knowledge.embed_document", embed_document)
        jobs.register("knowledge.embed_object", embed_object)
        jobs.register("knowledge.compact_memory", compact_memory)

    def _embed_object(self, object_type: str, object_id: str) -> None:
        if object_type == "knowledge":
            self.knowledge.embed_item(object_id)
        elif object_type == "memory":
            self.memory.embed_item(object_id)
        elif object_type == "document":
            self.documents.embed_document(object_id)

    def _embed_or_enqueue(self, object_type: str, object_id: str) -> None:
        try:
            self._embed_object(object_type, object_id)
        except Exception:
            if self.jobs is None:
                raise
            self.jobs.enqueue("knowledge.embed_object", {
                "object_type": object_type,
                "object_id": object_id,
            })

    def write(
        self,
        request: KnowledgeCreateRequest,
        user_id: int,
        organization_id: str | None = None,
        is_admin: bool = False,
    ) -> KnowledgeItem:
        access = KnowledgeAccess(
            user_id=user_id,
            organization_id=organization_id,
            is_admin=is_admin,
        )
        if not can_write(access, request.scope, organization_id):
            raise ForbiddenError("not allowed to write this knowledge scope")
        target_organization = (
            organization_id
            if request.scope.value == "org"
            else None
        )
        item = self.knowledge.write(KnowledgeWriteRequest(
            content=request.content,
            scope=request.scope,
            kind=request.kind,
            user_id=user_id,
            organization_id=target_organization,
            metadata=request.metadata,
        ), embed=False)
        self._embed_or_enqueue("knowledge", item.item_id)
        self.knowledge.record_event(item.item_id, "knowledge.written", user_id, {
            "scope": item.scope.value,
            "kind": item.kind.value,
            "organization_id": item.organization_id,
        })
        if self.outbox is not None:
            self.outbox.enqueue("knowledge.item.written", {
                "item_id": item.item_id,
                "user_id": user_id,
                "scope": item.scope.value,
            })
        return item

    @staticmethod
    def _fuse(rankings: list[tuple[float, list[KnowledgeResult]]], k: int = 60) -> list[KnowledgeResult]:
        scores: dict[str, float] = {}
        results: dict[str, KnowledgeResult] = {}
        for weight, ranking in rankings:
            for rank, result in enumerate(ranking, 1):
                item_id = result.item.item_id
                scores[item_id] = scores.get(item_id, 0.0) + weight / (k + rank)
                results.setdefault(item_id, result)
        fused = [
            result.model_copy(update={"score": scores[item_id]})
            for item_id, result in results.items()
        ]
        fused.sort(key=lambda result: result.score, reverse=True)
        return fused

    def search(self, query: KnowledgeQuery) -> list[KnowledgeResult]:
        started = time.perf_counter()
        results = self._search(query)
        if self.metrics is not None:
            elapsed = (time.perf_counter() - started) * 1000
            self.metrics.increment("knowledge.search")
            self.metrics.set("knowledge.search.last_latency_ms", elapsed)
            if not results:
                self.metrics.increment("knowledge.search.zero")
        return results

    def _search(self, query: KnowledgeQuery) -> list[KnowledgeResult]:
        candidate_limit = min(50, max(int(query.limit) * 3, int(query.limit)))
        candidates = query.model_copy(update={"limit": candidate_limit})
        rankings: list[tuple[float, list[KnowledgeResult]]] = [
            (1.0, self.knowledge.search(candidates)),
        ]
        if query.user_id is not None and any(
            scope in (KnowledgeScope.PERSONAL, KnowledgeScope.ORGANIZATION)
            for scope in query.scopes
        ):
            memories = []
            for item in self.memory.retrieve(
                query.text, query.user_id, limit=candidate_limit
            ):
                memories.append(KnowledgeResult(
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
            rankings.append((0.85, memories))
            rankings.append((0.9, self.documents.search(
                query.text,
                query.user_id,
                limit=candidate_limit,
                organization_id=query.organization_id,
            )))
        fused = self._fuse(rankings)
        if self.reranker is not None:
            fused = self.reranker.rerank(query.text, fused)
        return fused[: query.limit]

    def deprecate(
        self,
        item_id: str,
        user_id: int,
        organization_id: str | None = None,
        is_admin: bool = False,
    ) -> bool:
        access = KnowledgeAccess(user_id, organization_id, is_admin)
        item = self.knowledge.get(item_id, user_id, organization_id, is_admin)
        if item is None or not can_mutate(item, access):
            return False
        result = self.knowledge.deprecate(item_id, user_id, organization_id, is_admin)
        if result:
            self.knowledge.record_event(item_id, "knowledge.deprecated", user_id)
        return result

    def list_items(self, user_id: int, limit: int = 100) -> list[KnowledgeItem]:
        return self.knowledge.list_items(user_id=user_id, limit=limit)

    def count_items(self, user_id: int) -> int:
        return self.knowledge.count_items(user_id)

    def store_memory(self, request: MemoryCreateRequest, user_id: int) -> str:
        memory_id = self.memory.store(MemoryItem(
            memory_id="",
            user_id=user_id,
            memory_type=request.memory_type,
            content=request.content,
            agent_id=request.agent_id,
            conversation_id=request.conversation_id,
            run_id=request.run_id,
            importance=request.importance,
            expires_at=request.expires_at,
            metadata=request.metadata,
        ), embed=False)
        self._embed_or_enqueue("memory", memory_id)
        return memory_id

    def retrieve_memory(self, query: str, user_id: int, limit: int = 8) -> list[MemoryItem]:
        return self.memory.retrieve(query, user_id, limit=limit)

    def list_memory(self, user_id: int, limit: int = 50) -> list[MemoryItem]:
        return self.memory.list_for_user(user_id, limit=limit)

    def delete_memory(self, memory_id: str, user_id: int) -> bool:
        return self.memory.delete(memory_id, user_id)

    def ingest_document(
        self,
        request: DocumentCreateRequest,
        user_id: int,
        pages: list[str] | None = None,
    ) -> DocumentRef:
        ref = self.documents.ingest(
            DocumentRef(
                document_id="",
                title=request.title,
                source=request.source,
                user_id=user_id,
                organization_id=request.organization_id,
            ),
            request.content,
            pages,
        )
        if self.jobs is not None:
            self.jobs.enqueue("knowledge.embed_document", {
                "document_id": ref.document_id,
            })
        else:
            self.documents.embed_document(ref.document_id)
        return ref

    def max_upload_bytes(self) -> int:
        return int(getattr(
            getattr(self.settings, "knowledge", None),
            "max_upload_bytes",
            20_000_000,
        ))

    def ingest_document_bytes(
        self,
        filename: str,
        data: bytes,
        user_id: int,
        title: str = "",
        source: str = "",
        organization_id: str | None = None,
    ) -> DocumentRef:
        limit = self.max_upload_bytes()
        if len(data) > limit:
            raise IngestionError(f"file exceeds the {limit} byte upload limit")
        extracted = extract_document(filename, data)
        return self.ingest_document(
            DocumentCreateRequest(
                title=title or filename,
                content=extracted.text,
                source=source or filename,
                organization_id=organization_id,
            ),
            user_id,
            extracted.pages,
        )

    def ingest_document_file(self, request: DocumentFileRequest, user_id: int) -> DocumentRef:
        try:
            data = base64.b64decode(request.content_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise IngestionError("file content is not valid base64") from exc
        return self.ingest_document_bytes(
            request.filename,
            data,
            user_id,
            title=request.title,
            source=request.source,
            organization_id=request.organization_id,
        )

    def revisions(
        self,
        item_id: str,
        user_id: int,
        organization_id: str | None = None,
        is_admin: bool = False,
    ) -> list[KnowledgeRevision]:
        if self.knowledge.get(item_id, user_id, organization_id, is_admin) is None:
            return []
        return self.knowledge.revisions(item_id)

    def correct(
        self,
        item_id: str,
        request: KnowledgeCorrectRequest,
        user_id: int,
        organization_id: str | None = None,
        is_admin: bool = False,
    ) -> KnowledgeItem | None:
        access = KnowledgeAccess(user_id, organization_id, is_admin)
        item = self.knowledge.get(item_id, user_id, organization_id, is_admin)
        if item is None or not can_mutate(item, access):
            return None
        corrected = self.knowledge.correct(
            item_id, request.content, user_id, organization_id, is_admin,
            embed=False)
        if corrected is not None:
            self._embed_or_enqueue("knowledge", item_id)
            self.knowledge.record_event(item_id, "knowledge.corrected", user_id, {
                "note": request.note,
            })
        return corrected

    def rollback(
        self,
        item_id: str,
        version: int,
        user_id: int,
        organization_id: str | None = None,
        is_admin: bool = False,
    ) -> KnowledgeItem | None:
        access = KnowledgeAccess(user_id, organization_id, is_admin)
        item = self.knowledge.get(item_id, user_id, organization_id, is_admin)
        if item is None or not can_mutate(item, access):
            return None
        rolled = self.knowledge.rollback(
            item_id, version, user_id, organization_id, is_admin)
        if rolled is not None:
            self.knowledge.record_event(item_id, "knowledge.rolled_back", user_id, {
                "version": version,
            })
        return rolled

    def record_feedback(
        self,
        item_id: str,
        request: KnowledgeFeedbackRequest,
        user_id: int,
        organization_id: str | None = None,
        is_admin: bool = False,
    ) -> bool:
        access = KnowledgeAccess(user_id, organization_id, is_admin)
        item = self.knowledge.get(item_id, user_id, organization_id, is_admin)
        if item is None or not can_mutate(item, access):
            return False
        self.knowledge.record_feedback(
            item_id,
            user_id,
            useful=request.useful,
            muted=request.muted,
            note=request.note,
        )
        self.knowledge.record_event(item_id, "knowledge.feedback", user_id, {
            "useful": request.useful,
            "muted": request.muted,
        })
        return True

    def promote(
        self,
        item_id: str,
        request: KnowledgePromoteRequest,
        user_id: int,
        organization_id: str | None = None,
        is_admin: bool = False,
    ) -> bool:
        access = KnowledgeAccess(user_id, organization_id, is_admin)
        item = self.knowledge.get(item_id, user_id, organization_id, is_admin)
        if item is None or not can_promote(
            item, access, request.target_scope, organization_id
        ):
            return False
        target_organization = (
            organization_id
            if request.target_scope.value == "org"
            else None
        )
        promoted = self.knowledge.set_scope(
            item_id,
            request.target_scope,
            user_id,
            organization_id,
            is_admin,
            target_organization,
        )
        if promoted:
            self.knowledge.record_event(item_id, "knowledge.promoted", user_id, {
                "from_scope": item.scope.value,
                "to_scope": request.target_scope.value,
                "organization_id": target_organization,
            })
        return promoted

    def supersede(
        self,
        item_id: str,
        replacement_id: str,
        user_id: int,
        organization_id: str | None = None,
        is_admin: bool = False,
    ) -> bool:
        access = KnowledgeAccess(user_id, organization_id, is_admin)
        item = self.knowledge.get(item_id, user_id, organization_id, is_admin)
        replacement = self.knowledge.get(
            replacement_id, user_id, organization_id, is_admin)
        if item is None or replacement is None or not can_mutate(item, access):
            return False
        result = self.knowledge.mark_superseded(
            item_id, replacement_id, user_id, organization_id, is_admin)
        if result:
            self.knowledge.record_event(item_id, "knowledge.superseded", user_id, {
                "replacement_id": replacement_id,
            })
        return result

    def compact_all(self) -> int:
        keep = int(getattr(
            getattr(self.settings, "knowledge", None),
            "memory_compaction_keep",
            50,
        ))
        threshold = float(getattr(
            getattr(self.settings, "knowledge", None),
            "memory_dedup_threshold",
            0.94,
        ))
        return self.memory.compact_all(keep=keep, threshold=threshold)

    def consolidate_memory(self, user_id: int, keep: int = 50) -> dict[str, int]:
        before = self.memory.count()
        threshold = float(getattr(
            getattr(self.settings, "knowledge", None),
            "memory_dedup_threshold",
            0.94,
        ))
        compacted = self.memory.compact(
            user_id, keep=max(1, keep), threshold=threshold)
        return {"compacted": compacted, "remaining": before - compacted}

    def summarize_memory(self, user_id: int, conversation_id: str = "") -> str:
        return self.memory.summarize(user_id, conversation_id)

    async def summarize_memory_async(
        self,
        user_id: int,
        conversation_id: str = "",
    ) -> str:
        fallback = self.memory.summarize(user_id, conversation_id)
        if self.summarizer is None:
            return fallback
        items = self.memory.list_for_user(user_id, limit=20)
        if not items:
            return ""
        lines = [
            f"- {item.memory_type.value}: {item.content}"
            for item in items
        ]
        content = "\n".join(lines)[:6000]
        system = (
            "Summarize the user's memories into a concise set of durable facts "
            "and preferences. Keep only information that is useful in future "
            "conversations."
        )
        try:
            summary = await self.summarizer(system, content)
        except Exception:
            return fallback
        return str(summary).strip() or fallback

    def capture_run(self, run, message: str, organization_id: str | None = None) -> str | None:
        if not run.user_id or run.parent_run_id or not run.result.strip():
            return None
        content = f"User: {message.strip()}\nAssistant: {run.result.strip()}"
        ttl_days = int(getattr(
            getattr(self.settings, "knowledge", None),
            "episode_ttl_days",
            30,
        ))
        expires_at = iso_after(ttl_days * 86400) if ttl_days > 0 else ""
        return self.memory.store(MemoryItem(
            memory_id="",
            user_id=run.user_id,
            memory_type=MemoryType.EPISODE,
            content=content,
            agent_id=run.agent_id,
            conversation_id=run.conversation_id,
            run_id=run.run_id,
            importance=0.3,
            expires_at=expires_at,
            metadata={"organization_id": organization_id or ""},
        ))

    def reindex_documents(self, is_admin: bool = False) -> dict[str, int]:
        if not is_admin:
            raise ForbiddenError("administrator role required")
        return {"chunks": self.documents.reindex()}

    def reindex_all(self, is_admin: bool = False) -> dict[str, int]:
        if not is_admin:
            raise ForbiddenError("administrator role required")
        return {
            "knowledge": self.knowledge.reindex_vectors(),
            "lexical": self.knowledge.reindex_lexical(),
            "memories": self.memory.reindex_vectors(),
            "chunks": self.documents.reindex(),
        }

    def embedding_inventory(self, is_admin: bool = False) -> dict:
        if not is_admin:
            raise ForbiddenError("administrator role required")
        inventory = self.knowledge.vectors.inventory()
        jobs = []
        if self.jobs is not None:
            jobs = [
                job.model_dump(mode="json")
                for job in self.jobs.list(limit=20)
                if job.type in {"knowledge.embed_document", "knowledge.reindex"}
            ]
        inventory["jobs"] = jobs
        if self.metrics is not None:
            self.metrics.set(
                "knowledge.embeddings.stale", inventory["stale_vectors"])
            self.metrics.set(
                "knowledge.embeddings.orphans",
                sum(inventory["orphans"].values()),
            )
        inventory["reranker"] = {
            "enabled": self.reranker is not None,
            "model": str(getattr(self.reranker, "model", "") or ""),
        }
        return inventory

    def evaluate(
        self,
        request: KnowledgeEvaluationRequest,
        user_id: int,
        is_admin: bool = False,
    ) -> dict:
        if not is_admin:
            raise ForbiddenError("administrator role required")
        metrics = run_cases(
            self,
            request.cases,
            user_id,
            organization_id=request.organization_id,
            k=request.k,
        )
        evaluation_id = self.knowledge.save_evaluation(metrics, user_id)
        if self.metrics is not None:
            self.metrics.set("knowledge.eval.recall_at_k", metrics["recall_at_k"])
            self.metrics.set("knowledge.eval.mrr", metrics["mrr"])
            self.metrics.set(
                "knowledge.eval.false_positive_rate",
                metrics["false_positive_rate"],
            )
            self.metrics.set(
                "knowledge.eval.latency_p95_ms",
                metrics["latency_p95_ms"],
            )
        return {"evaluation_id": evaluation_id, **metrics}

    def list_evaluations(
        self,
        is_admin: bool = False,
        limit: int = 20,
    ) -> list[dict]:
        if not is_admin:
            raise ForbiddenError("administrator role required")
        return self.knowledge.list_evaluations(limit)

    def retrieval_health(self, is_admin: bool = False) -> dict:
        if not is_admin:
            raise ForbiddenError("administrator role required")
        return self.knowledge.vectors.health()

    def export_embeddings(self, is_admin: bool = False) -> dict:
        if not is_admin:
            raise ForbiddenError("administrator role required")
        return {"vectors": self.knowledge.vectors.export()}

    def import_embeddings(
        self,
        vectors: list[dict],
        replace: bool = False,
        is_admin: bool = False,
    ) -> dict[str, int]:
        if not is_admin:
            raise ForbiddenError("administrator role required")
        return {
            "imported": self.knowledge.vectors.import_vectors(vectors, replace=replace)
        }

    def health(self) -> dict:
        stats = self.knowledge.stats()
        vector_health: dict[str, object] = self.knowledge.vectors.health()
        healthy: bool = bool(vector_health.get("healthy"))
        return {
            "status": "ok" if healthy else "degraded",
            "healthy": healthy,
            "knowledge": stats,
            "memories": self.memory.count(),
            "documents": self.documents.count(),
            "embeddings": int(vector_health.get("embeddings") or 0),
            "embedding_spec": self.knowledge.vectors.spec(),
            "embedding_health": vector_health,
        }

    def list_documents(self, user_id: int, limit: int = 100) -> list[DocumentRef]:
        return self.documents.list_documents(user_id, limit=limit)

    def delete_document(self, document_id: str, user_id: int) -> bool:
        return self.documents.delete(document_id, user_id)

    def events(
        self,
        item_id: str,
        user_id: int,
        organization_id: str | None = None,
        is_admin: bool = False,
        limit: int = 100,
    ) -> list[dict]:
        if self.knowledge.get(item_id, user_id, organization_id, is_admin) is None:
            return []
        return self.knowledge.events(item_id, limit)

    def recent_events(self, limit: int = 100) -> list[KnowledgeEvent]:
        return self.knowledge.recent_events(limit)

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
