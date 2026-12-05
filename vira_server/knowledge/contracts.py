"""Knowledge, memory and document retrieval contracts."""

from __future__ import annotations

from enum import Enum
from typing import Any, Protocol, runtime_checkable

from vira_server.core.contracts import StrictModel


class KnowledgeScope(str, Enum):
    PERSONAL = "personal"
    CONVERSATION = "conversation"
    AGENT = "agent"
    ORGANIZATION = "org"
    GLOBAL = "global"
    SYSTEM = "system"


class KnowledgeKind(str, Enum):
    NOTE = "note"
    FACT = "fact"
    DECISION = "decision"
    PREFERENCE = "preference"
    PROCEDURE = "procedure"
    LESSON = "lesson"


class KnowledgeStatus(str, Enum):
    PROPOSED = "proposed"
    VERIFIED = "verified"
    DEPRECATED = "deprecated"


class KnowledgeItem(StrictModel):
    item_id: str
    scope: KnowledgeScope
    kind: KnowledgeKind
    status: KnowledgeStatus = KnowledgeStatus.PROPOSED
    content: str
    title: str = ""
    confidence: float = 0.5
    importance: float = 0.0
    user_id: int | None = None
    organization_id: str | None = None
    use_count: int = 0
    created_at: str = ""
    updated_at: str = ""
    last_used_at: str = ""
    source: dict[str, Any] = {}
    metadata: dict[str, Any] = {}


class KnowledgeEvent(StrictModel):
    event_id: str
    item_id: str
    event_type: str
    actor_user_id: int | None = None
    payload: dict[str, Any] = {}
    created_at: str = ""


class KnowledgeQuery(StrictModel):
    text: str
    scopes: tuple[KnowledgeScope, ...]
    user_id: int | None = None
    organization_id: str | None = None
    is_admin: bool = False
    limit: int = 8
    kinds: tuple[KnowledgeKind, ...] = ()


class KnowledgeResult(StrictModel):
    item: KnowledgeItem
    score: float
    origin: str = "knowledge"
    excerpt: str = ""


class KnowledgeRevision(StrictModel):
    revision_id: str
    item_id: str
    content: str
    version: int
    created_at: str = ""


class KnowledgeFeedback(StrictModel):
    feedback_id: str
    item_id: str
    user_id: int
    useful: bool = True
    muted: bool = False
    note: str = ""
    created_at: str = ""


class MemoryType(str, Enum):
    LONG_TERM = "long_term"
    SHORT_TERM = "short_term"
    PREFERENCE = "preference"
    FACT = "fact"
    EPISODE = "episode"
    LESSON = "lesson"
    TASK = "task"
    SUMMARY = "summary"
    SYSTEM = "system"


class MemoryItem(StrictModel):
    memory_id: str
    user_id: int
    memory_type: MemoryType
    content: str
    agent_id: str = ""
    conversation_id: str = ""
    run_id: str = ""
    importance: float = 0.0
    use_count: int = 0
    created_at: str = ""
    last_accessed_at: str = ""
    expires_at: str = ""
    metadata: dict[str, Any] = {}


class DocumentRef(StrictModel):
    document_id: str
    title: str
    source: str
    user_id: int
    organization_id: str | None = None
    version: int = 1
    content_hash: str = ""
    chunk_count: int = 0


class KnowledgeWriteRequest(StrictModel):
    content: str
    scope: KnowledgeScope
    kind: KnowledgeKind
    user_id: int
    agent_role: str | None = None
    organization_id: str | None = None
    metadata: dict[str, Any] = {}


class KnowledgeSearchRequest(StrictModel):
    text: str
    scopes: tuple[KnowledgeScope, ...] = (KnowledgeScope.PERSONAL,)
    limit: int = 8
    kinds: tuple[KnowledgeKind, ...] = ()
    organization_id: str | None = None


class KnowledgeCreateRequest(StrictModel):
    content: str
    scope: KnowledgeScope = KnowledgeScope.PERSONAL
    kind: KnowledgeKind = KnowledgeKind.NOTE
    organization_id: str | None = None
    metadata: dict[str, Any] = {}


class MemoryCreateRequest(StrictModel):
    content: str
    memory_type: MemoryType = MemoryType.FACT
    importance: float = 0.0
    agent_id: str = ""
    conversation_id: str = ""
    run_id: str = ""
    expires_at: str = ""
    metadata: dict[str, Any] = {}


class DocumentCreateRequest(StrictModel):
    title: str
    content: str
    source: str = ""
    organization_id: str | None = None


class DocumentFileRequest(StrictModel):
    filename: str
    content_base64: str
    title: str = ""
    source: str = ""
    organization_id: str | None = None


class KnowledgeCorrectRequest(StrictModel):
    content: str
    note: str = ""


class KnowledgeFeedbackRequest(StrictModel):
    useful: bool = True
    muted: bool = False
    note: str = ""


class KnowledgePromoteRequest(StrictModel):
    target_scope: KnowledgeScope


class KnowledgeEvaluationCase(StrictModel):
    query_id: str = ""
    text: str
    expected_item_ids: list[str] = []
    scopes: tuple[KnowledgeScope, ...] = (KnowledgeScope.PERSONAL,)
    kinds: tuple[KnowledgeKind, ...] = ()


class KnowledgeEvaluationRequest(StrictModel):
    cases: list[KnowledgeEvaluationCase]
    k: int = 8
    organization_id: str | None = None


class EmbeddingImportRequest(StrictModel):
    vectors: list[dict[str, Any]] = []
    replace: bool = False


@runtime_checkable
class KnowledgeService(Protocol):
    async def search(self, query: KnowledgeQuery) -> list[KnowledgeResult]: ...

    async def write(self, request: KnowledgeWriteRequest) -> KnowledgeItem: ...

    def deprecate(self, item_id: str, user_id: int) -> bool: ...


@runtime_checkable
class MemoryService(Protocol):
    async def store(self, item: MemoryItem) -> str: ...

    async def retrieve(self, query: str, user_id: int, limit: int = 8) -> list[MemoryItem]: ...

    async def summarize(self, user_id: int, conversation_id: str) -> str: ...


@runtime_checkable
class DocumentService(Protocol):
    async def ingest(self, document: DocumentRef, content: str) -> DocumentRef: ...

    async def search(self, query: str, user_id: int, limit: int = 8) -> list[KnowledgeResult]: ...

    def delete(self, document_id: str, user_id: int) -> bool: ...
