"""Owned tables and migrations for the knowledge module."""

from __future__ import annotations

from vira_server.platform.migrations import Migration
from vira_server.platform.ownership import OwnershipRegistry

MODULE = "knowledge"
TABLES = (
    "knowledge_items",
    "knowledge_revisions",
    "memories",
    "rag_documents",
    "rag_chunks",
    "embedding_index",
    "knowledge_feedback",
    "knowledge_events",
    "knowledge_fts",
)
MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        module=MODULE,
        version=1,
        name="knowledge_core",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS knowledge_items (
                item_id TEXT PRIMARY KEY,
                user_id INTEGER,
                organization_id TEXT,
                scope TEXT NOT NULL,
                kind TEXT NOT NULL,
                status TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL,
                confidence REAL NOT NULL DEFAULT 0.5,
                importance REAL NOT NULL DEFAULT 0,
                source TEXT NOT NULL DEFAULT '{}',
                metadata TEXT NOT NULL DEFAULT '{}',
                use_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS knowledge_revisions (
                revision_id TEXT PRIMARY KEY,
                item_id TEXT NOT NULL,
                content TEXT NOT NULL,
                version INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS memories (
                memory_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                memory_type TEXT NOT NULL,
                content TEXT NOT NULL,
                metadata TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS rag_documents (
                document_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                organization_id TEXT,
                title TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS rag_chunks (
                chunk_id TEXT PRIMARY KEY,
                document_id TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                content TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS embedding_index (
                item_id TEXT PRIMARY KEY,
                object_type TEXT NOT NULL,
                vector TEXT NOT NULL
            )
            """,
        ),
    ),
    Migration(
        module=MODULE,
        version=2,
        name="knowledge_feedback",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS knowledge_feedback (
                feedback_id TEXT PRIMARY KEY,
                item_id TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                useful INTEGER NOT NULL DEFAULT 1,
                muted INTEGER NOT NULL DEFAULT 0,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
        ),
    ),
    Migration(
        module=MODULE,
        version=3,
        name="knowledge_events",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS knowledge_events (
                event_id TEXT PRIMARY KEY,
                item_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                actor_user_id INTEGER,
                payload TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS knowledge_events_item "
            "ON knowledge_events (item_id, created_at)",
        ),
    ),
    Migration(
        module=MODULE,
        version=4,
        name="embedding_metadata",
        statements=(
            "ALTER TABLE embedding_index ADD COLUMN model TEXT NOT NULL DEFAULT 'hash-128'",
            "ALTER TABLE embedding_index ADD COLUMN dimensions INTEGER NOT NULL DEFAULT 128",
            "ALTER TABLE embedding_index ADD COLUMN provider TEXT NOT NULL DEFAULT 'hash'",
        ),
    ),
    Migration(
        module=MODULE,
        version=5,
        name="vector_blobs_and_indexes",
        statements=(
            "ALTER TABLE embedding_index ADD COLUMN vector_blob BYTEA",
            "ALTER TABLE embedding_index ADD COLUMN norm REAL NOT NULL DEFAULT 0",
            "CREATE INDEX IF NOT EXISTS knowledge_items_owner "
            "ON knowledge_items (user_id, scope, status, updated_at)",
            "CREATE INDEX IF NOT EXISTS knowledge_items_org "
            "ON knowledge_items (organization_id, scope, status, updated_at)",
            "CREATE INDEX IF NOT EXISTS knowledge_items_kind "
            "ON knowledge_items (kind)",
            "CREATE INDEX IF NOT EXISTS knowledge_revisions_item "
            "ON knowledge_revisions (item_id, version)",
            "CREATE INDEX IF NOT EXISTS knowledge_feedback_item "
            "ON knowledge_feedback (item_id, user_id, muted)",
            "CREATE INDEX IF NOT EXISTS memories_user_created "
            "ON memories (user_id, created_at)",
            "CREATE INDEX IF NOT EXISTS rag_documents_user_created "
            "ON rag_documents (user_id, created_at)",
            "CREATE INDEX IF NOT EXISTS rag_chunks_document "
            "ON rag_chunks (document_id, chunk_index)",
            "CREATE INDEX IF NOT EXISTS embedding_index_object "
            "ON embedding_index (object_type, model, dimensions)",
        ),
    ),
    Migration(
        module=MODULE,
        version=6,
        name="knowledge_last_used_at",
        statements=(
            "ALTER TABLE knowledge_items ADD COLUMN last_used_at TEXT",
        ),
    ),
    Migration(
        module=MODULE,
        version=7,
        name="document_versions_and_chunk_metadata",
        statements=(
            "ALTER TABLE rag_documents ADD COLUMN content_hash TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE rag_documents ADD COLUMN version INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE rag_documents ADD COLUMN metadata TEXT NOT NULL DEFAULT '{}'",
            "ALTER TABLE rag_documents ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE rag_documents ADD COLUMN chunk_count INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE rag_chunks ADD COLUMN heading TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE rag_chunks ADD COLUMN page INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE rag_chunks ADD COLUMN token_count INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE rag_chunks ADD COLUMN content_hash TEXT NOT NULL DEFAULT ''",
            "CREATE INDEX IF NOT EXISTS rag_documents_hash "
            "ON rag_documents (user_id, content_hash)",
            "CREATE INDEX IF NOT EXISTS rag_chunks_document "
            "ON rag_chunks (document_id, chunk_index)",
        ),
    ),
    Migration(
        module=MODULE,
        version=8,
        name="memory_lifecycle",
        statements=(
            "ALTER TABLE memories ADD COLUMN agent_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE memories ADD COLUMN conversation_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE memories ADD COLUMN run_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE memories ADD COLUMN content_hash TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE memories ADD COLUMN canonical_key TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE memories ADD COLUMN importance REAL NOT NULL DEFAULT 0",
            "ALTER TABLE memories ADD COLUMN use_count INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE memories ADD COLUMN last_accessed_at TEXT",
            "ALTER TABLE memories ADD COLUMN expires_at TEXT",
            "ALTER TABLE memories ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''",
            "CREATE INDEX IF NOT EXISTS memories_user_type "
            "ON memories (user_id, memory_type, created_at)",
            "CREATE INDEX IF NOT EXISTS memories_expiry "
            "ON memories (user_id, expires_at)",
            "CREATE INDEX IF NOT EXISTS memories_hash "
            "ON memories (user_id, content_hash)",
        ),
    ),
    Migration(
        module=MODULE,
        version=9,
        name="retrieval_evaluation",
        statements=(
            "ALTER TABLE embedding_index ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''",
            """
            CREATE TABLE IF NOT EXISTS knowledge_evaluations (
                evaluation_id TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                dimensions INTEGER NOT NULL,
                k INTEGER NOT NULL,
                cases INTEGER NOT NULL,
                metrics TEXT NOT NULL,
                created_by INTEGER,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS knowledge_evaluations_created "
            "ON knowledge_evaluations (created_at)",
        ),
    ),
)


def register_ownership(registry: OwnershipRegistry) -> None:
    registry.register(MODULE, TABLES)
