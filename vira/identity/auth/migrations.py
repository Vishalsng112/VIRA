"""Explicit, versioned schema migrations (VIRA multi-device design, section 6.3).

``database.init_db`` still creates the legacy baseline tables with
``CREATE TABLE IF NOT EXISTS``.  Everything introduced by the multi-user /
multi-device design is applied here, exactly once, and recorded in
``schema_migrations``.  The module is stdlib-only and independent of
``database`` so it can be unit-tested against any sqlite3 connection.
"""
import hashlib
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Callable, List, Set, Tuple

from vira.identity.auth.schema import BASELINE_SCHEMA


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _columns(conn: sqlite3.Connection, table: str) -> Set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone() is not None


def _add_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    if _table_exists(conn, table) and column not in _columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


# --------------------------------------------------------------------------- #
# 000 - canonical baseline (users, conversations, runs, messages, audit)
# --------------------------------------------------------------------------- #
def _m000_baseline(conn: sqlite3.Connection) -> None:
    conn.executescript(BASELINE_SCHEMA)


# --------------------------------------------------------------------------- #
# 001 - users: public_id, lifecycle status
# --------------------------------------------------------------------------- #
def _m001_users(conn: sqlite3.Connection) -> None:
    _add_column(conn, "users", "public_id", "TEXT")
    _add_column(conn, "users", "status", "TEXT NOT NULL DEFAULT 'active'")
    _add_column(conn, "users", "deleted_at", "TIMESTAMP")
    _add_column(conn, "users", "updated_at", "TIMESTAMP")
    rows = conn.execute("SELECT id FROM users WHERE public_id IS NULL").fetchall()
    for row in rows:
        conn.execute("UPDATE users SET public_id = ? WHERE id = ?", (str(uuid.uuid4()), row[0]))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_public_id_uq ON users(public_id)")


# --------------------------------------------------------------------------- #
# 002 - devices, credentials, user-device access, event provenance
# --------------------------------------------------------------------------- #
def _m002_devices(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS devices (
            id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            platform TEXT NOT NULL,
            device_type TEXT NOT NULL,
            os_version TEXT,
            client_version TEXT,
            capabilities TEXT NOT NULL DEFAULT '[]',
            capability_status TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'active', 'revoked', 'retired')),
            is_server_local INTEGER NOT NULL DEFAULT 0,
            created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMP NOT NULL,
            updated_at TIMESTAMP NOT NULL,
            last_seen_at TIMESTAMP,
            last_event_at TIMESTAMP,
            revoked_at TIMESTAMP,
            ingest_error_count INTEGER NOT NULL DEFAULT 0,
            last_accepted_sequence INTEGER,
            queue_backlog INTEGER
        )
        """
    )
    # At most one device represents the VIRA server installation itself.
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS devices_server_local_uq "
        "ON devices(is_server_local) WHERE is_server_local = 1"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS devices_by_status ON devices(status, created_at)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS device_credentials (
            id TEXT PRIMARY KEY,
            device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            credential_hash TEXT NOT NULL,
            scopes TEXT NOT NULL,
            created_at TIMESTAMP NOT NULL,
            expires_at TIMESTAMP,
            revoked_at TIMESTAMP,
            last_used_at TIMESTAMP,
            rotated_from TEXT
        )
        """
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS devices_credentials_hash_uq "
        "ON device_credentials(credential_hash)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS device_credentials_by_device "
        "ON device_credentials(device_id, revoked_at)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_device_access (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            access_role TEXT NOT NULL CHECK (access_role IN ('owner', 'operator', 'viewer')),
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked')),
            granted_at TIMESTAMP NOT NULL,
            granted_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            revoked_at TIMESTAMP,
            PRIMARY KEY (user_id, device_id)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS user_device_access_by_user "
        "ON user_device_access(user_id, status, device_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS user_device_access_by_device "
        "ON user_device_access(device_id, status, user_id)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS device_events (
            event_id TEXT PRIMARY KEY,
            device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            source_component TEXT NOT NULL,
            source_instance_id TEXT,
            event_type TEXT NOT NULL,
            event_class TEXT NOT NULL,
            schema_version INTEGER NOT NULL,
            device_sequence INTEGER,
            occurred_at TIMESTAMP NOT NULL,
            received_at TIMESTAMP NOT NULL,
            correlation_id TEXT NOT NULL,
            causation_id TEXT,
            payload TEXT,
            payload_hash TEXT NOT NULL,
            expires_at TIMESTAMP
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS device_events_by_device_time "
        "ON device_events(device_id, occurred_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS device_events_by_actor_time "
        "ON device_events(actor_user_id, occurred_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS device_events_by_type_time "
        "ON device_events(event_type, received_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS device_events_by_expiry ON device_events(expires_at)"
    )
    # Latest snapshot per device/event type: lets high-volume telemetry be
    # queried without keeping every raw payload (FR-EVT-09).
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS device_latest_state (
            device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            event_type TEXT NOT NULL,
            event_id TEXT NOT NULL,
            occurred_at TIMESTAMP NOT NULL,
            received_at TIMESTAMP NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY (device_id, event_type)
        )
        """
    )


# --------------------------------------------------------------------------- #
# 003 - provenance columns on existing tables
# --------------------------------------------------------------------------- #
def _m003_provenance_columns(conn: sqlite3.Connection) -> None:
    _add_column(conn, "messages", "created_by_device_id", "TEXT REFERENCES devices(id) ON DELETE SET NULL")
    _add_column(conn, "incognito_messages", "created_by_device_id", "TEXT")
    _add_column(conn, "memories", "device_id", "TEXT")
    _add_column(conn, "outbox_events", "device_id", "TEXT")
    _add_column(conn, "auth_audit", "actor_type", "TEXT NOT NULL DEFAULT 'user'")
    _add_column(conn, "auth_audit", "target", "TEXT")
    _add_column(conn, "auth_audit", "device_id", "TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_created ON auth_audit(created_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_memories_device ON memories(device_id)")


def _m004_jobs_and_rollups(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            payload TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'running', 'done', 'failed', 'dead')),
            priority INTEGER NOT NULL DEFAULT 0,
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 5,
            available_at TIMESTAMP NOT NULL,
            locked_at TIMESTAMP,
            locked_by TEXT,
            last_error TEXT,
            dedupe_key TEXT,
            created_at TIMESTAMP NOT NULL,
            updated_at TIMESTAMP NOT NULL,
            completed_at TIMESTAMP
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_ready ON jobs(status, available_at, priority)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_kind ON jobs(kind, status)")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_dedupe_active "
        "ON jobs(dedupe_key) WHERE dedupe_key IS NOT NULL AND status IN ('pending','running')"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS insight_daily (
            device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            day TEXT NOT NULL,
            app_ms INTEGER NOT NULL DEFAULT 0,
            screen_ms INTEGER NOT NULL DEFAULT 0,
            unlocks INTEGER NOT NULL DEFAULT 0,
            focus_ms INTEGER NOT NULL DEFAULT 0,
            distraction_ms INTEGER NOT NULL DEFAULT 0,
            focus_sessions INTEGER NOT NULL DEFAULT 0,
            focus_score INTEGER NOT NULL DEFAULT 0,
            top_apps TEXT NOT NULL DEFAULT '[]',
            categories TEXT NOT NULL DEFAULT '[]',
            warnings TEXT NOT NULL DEFAULT '[]',
            updated_at TIMESTAMP NOT NULL,
            PRIMARY KEY (device_id, day)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_insight_daily_day ON insight_daily(day)")


def _m005_consent_schemas_commands_pairing(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS device_consents (
            device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            collector TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            purpose TEXT NOT NULL DEFAULT 'device_insights',
            retention_hours INTEGER,
            updated_at TEXT NOT NULL,
            updated_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            revoked_at TEXT,
            PRIMARY KEY (device_id, collector)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_consents_device ON device_consents(device_id)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS event_schemas (
            event_type TEXT NOT NULL,
            version INTEGER NOT NULL,
            schema_json TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            PRIMARY KEY (event_type, version)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS device_commands (
            id TEXT PRIMARY KEY,
            device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            kind TEXT NOT NULL,
            payload TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'pending',
            created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            delivered_at TEXT,
            completed_at TEXT,
            expires_at TEXT,
            result TEXT
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_commands_device_status ON device_commands(device_id, status, created_at)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS device_pairing_codes (
            code_hash TEXT PRIMARY KEY,
            created_by_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            used_at TEXT,
            device_id TEXT REFERENCES devices(id) ON DELETE SET NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_notifications (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            device_id TEXT REFERENCES devices(id) ON DELETE SET NULL,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            body TEXT NOT NULL DEFAULT '',
            data TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            delivered_at TEXT,
            read_at TEXT
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_notifications_user ON user_notifications(user_id, status, created_at)")


def _m006_push_tokens(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS device_push_tokens (
            device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
            platform TEXT NOT NULL,
            token TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (device_id, token)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_push_tokens_device ON device_push_tokens(device_id)")


def _m007_agent_run_events(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_run_events (
            id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            event_type TEXT NOT NULL,
            data TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            UNIQUE(run_id, seq)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_run_events_run ON agent_run_events(run_id, seq)")


def _m008_durable_workflows(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS workflows (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            context TEXT NOT NULL DEFAULT '{}',
            created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            error TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_workflows_user ON workflows(created_by_user_id, created_at)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS workflow_steps (
            workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
            id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            name TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            input TEXT NOT NULL DEFAULT '{}',
            depends_on TEXT NOT NULL DEFAULT '[]',
            retry_policy TEXT,
            compensation TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            result TEXT,
            error TEXT,
            started_at TEXT,
            completed_at TEXT,
            PRIMARY KEY (workflow_id, id)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_workflow_steps_status ON workflow_steps(workflow_id, status)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS workflow_events (
            id TEXT PRIMARY KEY,
            workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
            step_id TEXT,
            event_type TEXT NOT NULL,
            data TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_workflow_events ON workflow_events(workflow_id, created_at)")


def _m009_rag_vectors(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS memory_embeddings (
            memory_id TEXT PRIMARY KEY REFERENCES memories(id) ON DELETE CASCADE,
            user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
            model TEXT NOT NULL,
            dims INTEGER NOT NULL,
            vector TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_memory_embeddings_user ON memory_embeddings(user_id)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS rag_documents (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'manual',
            metadata TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_documents_user ON rag_documents(user_id, created_at)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS rag_chunks (
            id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL REFERENCES rag_documents(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            chunk_index INTEGER NOT NULL,
            content TEXT NOT NULL,
            metadata TEXT NOT NULL DEFAULT '{}',
            model TEXT NOT NULL,
            dims INTEGER NOT NULL,
            vector TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_chunks_user ON rag_chunks(user_id, document_id)")


def _m010_p4_ecosystem(conn: sqlite3.Connection) -> None:
    # --- plugins -----------------------------------------------------------
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS plugins (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            version TEXT NOT NULL,
            api_version TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            author TEXT NOT NULL DEFAULT '',
            entrypoint TEXT,
            manifest TEXT NOT NULL,
            permissions TEXT NOT NULL DEFAULT '[]',
            status TEXT NOT NULL DEFAULT 'discovered',
            enabled INTEGER NOT NULL DEFAULT 1,
            error TEXT,
            installed_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS plugin_storage (
            plugin_id TEXT NOT NULL,
            key TEXT NOT NULL,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (plugin_id, key)
        )
        """
    )
    # --- MCP marketplace / allow-list -------------------------------------
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mcp_servers (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            description TEXT NOT NULL DEFAULT '',
            transport TEXT NOT NULL DEFAULT 'stdio',
            command TEXT,
            args TEXT NOT NULL DEFAULT '[]',
            url TEXT,
            env TEXT NOT NULL DEFAULT '{}',
            permissions TEXT NOT NULL DEFAULT '["read","execute"]',
            allowed_tools TEXT NOT NULL DEFAULT '[]',
            denied_tools TEXT NOT NULL DEFAULT '[]',
            categories TEXT NOT NULL DEFAULT '[]',
            version TEXT NOT NULL DEFAULT '1.0.0',
            source TEXT NOT NULL DEFAULT 'manual',
            enabled INTEGER NOT NULL DEFAULT 1,
            created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS mcp_policies (
            id TEXT PRIMARY KEY,
            server_id TEXT NOT NULL REFERENCES mcp_servers(id) ON DELETE CASCADE,
            subject_type TEXT NOT NULL,
            subject_id TEXT NOT NULL,
            allowed INTEGER NOT NULL DEFAULT 1,
            allowed_tools TEXT NOT NULL DEFAULT '[]',
            denied_tools TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            UNIQUE(server_id, subject_type, subject_id)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_mcp_policies_subject ON mcp_policies(subject_type, subject_id)")
    # --- organizations / teams -------------------------------------------
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS organizations (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            slug TEXT NOT NULL UNIQUE,
            owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS organization_members (
            organization_id TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role TEXT NOT NULL DEFAULT 'member',
            created_at TEXT NOT NULL,
            PRIMARY KEY (organization_id, user_id)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_members_user ON organization_members(user_id)")
    _add_column(conn, "workflows", "organization_id", "TEXT")
    _add_column(conn, "rag_documents", "organization_id", "TEXT")
    # --- object storage ---------------------------------------------------
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS objects (
            id TEXT PRIMARY KEY,
            user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            organization_id TEXT REFERENCES organizations(id) ON DELETE SET NULL,
            object_key TEXT NOT NULL,
            content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
            size_bytes INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            storage_backend TEXT NOT NULL,
            storage_key TEXT NOT NULL,
            metadata TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_objects_user ON objects(user_id, created_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_objects_org ON objects(organization_id, created_at)")
    # --- cost / quota accounting -----------------------------------------
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS llm_usage (
            id TEXT PRIMARY KEY,
            user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            organization_id TEXT,
            agent_id TEXT,
            provider TEXT NOT NULL DEFAULT 'unknown',
            model TEXT NOT NULL DEFAULT 'unknown',
            prompt_tokens INTEGER NOT NULL DEFAULT 0,
            completion_tokens INTEGER NOT NULL DEFAULT 0,
            total_tokens INTEGER NOT NULL DEFAULT 0,
            cost_usd REAL NOT NULL DEFAULT 0,
            latency_ms REAL NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_llm_usage_user ON llm_usage(user_id, created_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_llm_usage_org ON llm_usage(organization_id, created_at)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS llm_quotas (
            id TEXT PRIMARY KEY,
            scope TEXT NOT NULL,
            subject_id TEXT NOT NULL,
            period TEXT NOT NULL DEFAULT 'month',
            token_limit INTEGER,
            cost_limit_usd REAL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(scope, subject_id, period)
        )
        """
    )
    # --- update channel ---------------------------------------------------
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS update_releases (
            id TEXT PRIMARY KEY,
            product TEXT NOT NULL,
            channel TEXT NOT NULL DEFAULT 'stable',
            version TEXT NOT NULL,
            min_version TEXT,
            notes TEXT NOT NULL DEFAULT '',
            url TEXT NOT NULL DEFAULT '',
            checksum TEXT,
            published_at TEXT NOT NULL,
            created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            UNIQUE(product, channel, version)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_updates_lookup ON update_releases(product, channel, published_at)")


def _m013_generated_artifacts(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS generated_artifacts (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL CHECK (kind IN ('tool', 'agent')),
            name TEXT NOT NULL,
            version TEXT NOT NULL DEFAULT '1.0.0',
            description TEXT NOT NULL DEFAULT '',
            spec TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'approved', 'rejected', 'enabled', 'disabled')),
            checksum TEXT NOT NULL,
            created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            approved_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            approved_at TEXT,
            enabled_at TEXT,
            rejection_reason TEXT,
            UNIQUE(kind, name, version)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_generated_status "
        "ON generated_artifacts(kind, status, updated_at)"
    )


def _m014_memory_feedback(conn: sqlite3.Connection) -> None:
    _add_column(conn, "memories", "last_used_at", "TEXT")
    _add_column(conn, "memories", "use_count", "INTEGER NOT NULL DEFAULT 0")
    _add_column(conn, "memories", "feedback", "TEXT")
    _add_column(conn, "memories", "feedback_note", "TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_memories_feedback "
        "ON memories(user_id, feedback, created_at)"
    )


def _m012_agent_approvals(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_approvals (
            id TEXT PRIMARY KEY,
            run_id TEXT,
            user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            agent_id TEXT,
            tool_name TEXT NOT NULL,
            action TEXT NOT NULL DEFAULT 'execute',
            fingerprint TEXT NOT NULL,
            arguments TEXT NOT NULL DEFAULT '{}',
            reason TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'approved', 'denied', 'expired')),
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            decided_at TEXT,
            decided_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            decision_note TEXT,
            consumed_at TEXT
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_approvals_user_status "
        "ON agent_approvals(user_id, status, created_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_approvals_match "
        "ON agent_approvals(user_id, tool_name, fingerprint, status)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_approvals_run ON agent_approvals(run_id)"
    )


def _m011_device_installation(conn: sqlite3.Connection) -> None:
    _add_column(conn, "devices", "installation_id", "TEXT")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS devices_installation_uq "
        "ON devices(created_by_user_id, installation_id) "
        "WHERE installation_id IS NOT NULL"
    )


def _m015_knowledge_base(conn: sqlite3.Connection) -> None:
    """Scoped, append-only knowledge base for agents and the future AGI KB."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_items (
            id TEXT PRIMARY KEY,
            user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
            organization_id TEXT,
            scope TEXT NOT NULL
                CHECK (scope IN ('conversation', 'personal', 'agent', 'org', 'global')),
            scope_id TEXT,
            agent_role TEXT,
            kind TEXT NOT NULL DEFAULT 'fact'
                CHECK (kind IN ('fact', 'preference', 'procedure', 'observation', 'document')),
            content TEXT NOT NULL,
            summary TEXT,
            metadata TEXT NOT NULL DEFAULT '{}',
            source TEXT NOT NULL DEFAULT '{}',
            tags TEXT NOT NULL DEFAULT '[]',
            confidence REAL NOT NULL DEFAULT 0.5,
            importance REAL NOT NULL DEFAULT 0.0,
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'candidate', 'verified', 'promoted', 'deprecated')),
            revision INTEGER NOT NULL DEFAULT 1,
            supersedes TEXT,
            superseded_by TEXT,
            valid_from TIMESTAMP,
            valid_until TIMESTAMP,
            expires_at TIMESTAMP,
            content_hash TEXT NOT NULL,
            created_at TIMESTAMP NOT NULL,
            updated_at TIMESTAMP NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_knowledge_scope "
        "ON knowledge_items(scope, scope_id, status, created_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_knowledge_user "
        "ON knowledge_items(user_id, updated_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_knowledge_org "
        "ON knowledge_items(organization_id, updated_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_knowledge_hash "
        "ON knowledge_items(content_hash)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_chunks (
            id TEXT PRIMARY KEY,
            item_id TEXT NOT NULL REFERENCES knowledge_items(id) ON DELETE CASCADE,
            chunk_index INTEGER NOT NULL,
            content TEXT NOT NULL,
            model TEXT NOT NULL,
            dims INTEGER NOT NULL,
            vector TEXT NOT NULL,
            created_at TIMESTAMP NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_item "
        "ON knowledge_chunks(item_id, chunk_index)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_events (
            id TEXT PRIMARY KEY,
            item_id TEXT,
            event TEXT NOT NULL,
            actor TEXT,
            agent_role TEXT,
            data TEXT NOT NULL DEFAULT '{}',
            created_at TIMESTAMP NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_knowledge_events_item "
        "ON knowledge_events(item_id, created_at)"
    )


def _m016_workspaces(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS workspaces (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            path TEXT NOT NULL,
            owner_user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
            organization_id TEXT,
            execution_mode TEXT NOT NULL DEFAULT 'bubblewrap',
            metadata TEXT NOT NULL DEFAULT '{}',
            created_at TIMESTAMP NOT NULL,
            updated_at TIMESTAMP NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_workspaces_owner "
        "ON workspaces(owner_user_id, updated_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_workspaces_path ON workspaces(path)"
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_workspaces_name "
        "ON workspaces(owner_user_id, name)"
    )


# --------------------------------------------------------------------------- #
# 017 - proactive agent schedules and notification delivery
# --------------------------------------------------------------------------- #
def _m017_agent_schedules(conn: sqlite3.Connection) -> None:
    _add_column(conn, "user_notifications", "channel", "TEXT NOT NULL DEFAULT 'inapp'")
    _add_column(conn, "user_notifications", "dedupe_key", "TEXT")
    _add_column(conn, "user_notifications", "attempts", "INTEGER NOT NULL DEFAULT 0")
    _add_column(conn, "user_notifications", "last_error", "TEXT")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS user_notifications_dedupe "
        "ON user_notifications(user_id, dedupe_key) WHERE dedupe_key IS NOT NULL"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_schedules (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            organization_id TEXT,
            agent_id TEXT NOT NULL,
            name TEXT NOT NULL,
            message TEXT NOT NULL,
            schedule_type TEXT NOT NULL
                CHECK (schedule_type IN ('daily', 'weekly', 'interval')),
            time_of_day TEXT,
            weekday INTEGER,
            interval_minutes INTEGER,
            timezone TEXT NOT NULL DEFAULT 'UTC',
            quiet_hours_start TEXT,
            quiet_hours_end TEXT,
            channels TEXT NOT NULL DEFAULT '["inapp"]',
            task_profile TEXT NOT NULL DEFAULT '{}',
            enabled INTEGER NOT NULL DEFAULT 1,
            next_run_at TEXT,
            last_run_at TEXT,
            last_error TEXT,
            locked_until TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_schedules_due "
        "ON agent_schedules(enabled, next_run_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_schedules_user "
        "ON agent_schedules(user_id, enabled, created_at)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_schedule_runs (
            id TEXT PRIMARY KEY,
            schedule_id TEXT NOT NULL REFERENCES agent_schedules(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            agent_id TEXT,
            run_id TEXT,
            scheduled_for TEXT,
            status TEXT NOT NULL,
            result TEXT,
            error TEXT,
            notification_id TEXT,
            started_at TEXT,
            completed_at TEXT
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_schedule_runs_schedule "
        "ON agent_schedule_runs(schedule_id, started_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_schedule_runs_user "
        "ON agent_schedule_runs(user_id, started_at)"
    )


# --------------------------------------------------------------------------- #
# 018 - structured input for scheduled agent runs
# --------------------------------------------------------------------------- #
def _m018_schedule_input(conn: sqlite3.Connection) -> None:
    _add_column(conn, "agent_schedules", "input", "TEXT NOT NULL DEFAULT '{}'")


# --------------------------------------------------------------------------- #
# 019 - attributable tool-call audit rows
# --------------------------------------------------------------------------- #
def _m019_tool_call_context(conn: sqlite3.Connection) -> None:
    _add_column(conn, "tool_calls", "user_id", "INTEGER")
    _add_column(conn, "tool_calls", "run_id", "TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_tool_calls_user_created "
        "ON tool_calls(user_id, created_at)"
    )


# --------------------------------------------------------------------------- #
# 020 - insight feedback, goals and approval-gated actions
# --------------------------------------------------------------------------- #
def _m020_insight_feedback_goals_actions(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS insight_feedback (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            device_id TEXT,
            recommendation_id TEXT NOT NULL,
            useful INTEGER NOT NULL,
            muted INTEGER NOT NULL DEFAULT 0,
            note TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_insight_feedback_user "
        "ON insight_feedback(user_id, device_id, created_at)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS insight_goals (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            device_id TEXT,
            kind TEXT NOT NULL DEFAULT 'focus',
            target_minutes INTEGER,
            daily_limit_minutes INTEGER,
            focus_windows TEXT NOT NULL DEFAULT '[]',
            quiet_hours TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_insight_goals_user "
        "ON insight_goals(user_id, device_id, updated_at)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS insight_actions (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            device_id TEXT NOT NULL,
            action TEXT NOT NULL,
            payload TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL,
            approval_id TEXT,
            command_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_insight_actions_user "
        "ON insight_actions(user_id, device_id, created_at)"
    )


# --------------------------------------------------------------------------- #
# 021 - link a run to its pending agent approval
# --------------------------------------------------------------------------- #
def _m021_run_approval_link(conn: sqlite3.Connection) -> None:
    _add_column(conn, "agent_runs", "approval_id", "TEXT")
    _add_column(conn, "incognito_runs", "approval_id", "TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_runs_approval "
        "ON agent_runs(approval_id)"
    )


# --------------------------------------------------------------------------- #
# 022 - background subagent runs
# --------------------------------------------------------------------------- #
def _m022_subagent_runs(conn: sqlite3.Connection) -> None:
    for table in ("agent_runs", "incognito_runs"):
        _add_column(conn, table, "parent_run_id", "TEXT")
        _add_column(conn, table, "kind", "TEXT NOT NULL DEFAULT 'chat'")
        _add_column(conn, table, "definition", "TEXT")
        _add_column(conn, table, "depth", "INTEGER NOT NULL DEFAULT 0")
        _add_column(conn, table, "result_text", "TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_runs_parent "
        "ON agent_runs(parent_run_id, created_at)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_incognito_runs_parent "
        "ON incognito_runs(parent_run_id, created_at)"
    )


# --------------------------------------------------------------------------- #
# 023 - run todos and interactive questions
# --------------------------------------------------------------------------- #
def _m023_run_todos_and_questions(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_run_todos (
            id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
            seq INTEGER NOT NULL,
            content TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'in_progress', 'done', 'cancelled')),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(run_id, seq)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_run_todos_run "
        "ON agent_run_todos(run_id, seq)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_questions (
            id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
            header TEXT NOT NULL DEFAULT '',
            prompt TEXT NOT NULL,
            options TEXT NOT NULL DEFAULT '[]',
            multiple INTEGER NOT NULL DEFAULT 0,
            answer TEXT,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'answered', 'expired', 'cancelled')),
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            answered_at TEXT
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_questions_run "
        "ON agent_questions(run_id, status, created_at)"
    )


def _m024_prompt_versions(conn: sqlite3.Connection) -> None:
    """Immutable agent definition snapshots for prompt history and rollback."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS prompt_versions (
            agent_id TEXT NOT NULL,
            revision INTEGER NOT NULL,
            version TEXT NOT NULL,
            checksum TEXT NOT NULL,
            payload TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'save',
            created_by_user_id INTEGER,
            created_at TEXT NOT NULL,
            PRIMARY KEY (agent_id, revision)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_prompt_versions_agent "
        "ON prompt_versions(agent_id, revision DESC)"
    )


def _m025_run_cancel_requests(conn: sqlite3.Connection) -> None:
    """Durable run cancellation that any worker process can observe."""
    _add_column(conn, "agent_runs", "cancel_requested_at", "TEXT")
    _add_column(conn, "incognito_runs", "cancel_requested_at", "TEXT")


def _m026_family_household(conn: sqlite3.Connection) -> None:
    """Household, notebook and shared-list tables previously owned by the store."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS households (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS household_members (
            household_id TEXT NOT NULL REFERENCES households(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK(role IN ('admin','adult','child','guest')),
            created_at TEXT NOT NULL,
            PRIMARY KEY(household_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS notebooks (
            id TEXT PRIMARY KEY, household_id TEXT NOT NULL REFERENCES households(id),
            owner_user_id INTEGER NOT NULL REFERENCES users(id), title TEXT NOT NULL,
            visibility TEXT NOT NULL DEFAULT 'household',
            version INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL, deleted_at TEXT
        );
        CREATE TABLE IF NOT EXISTS family_notes (
            id TEXT PRIMARY KEY, household_id TEXT NOT NULL REFERENCES households(id),
            notebook_id TEXT NOT NULL REFERENCES notebooks(id),
            author_user_id INTEGER NOT NULL REFERENCES users(id),
            kind TEXT NOT NULL DEFAULT 'note',
            title TEXT NOT NULL, body_md TEXT NOT NULL DEFAULT '',
            pinned INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL, updated_by INTEGER NOT NULL,
            deleted_at TEXT
        );
        CREATE TABLE IF NOT EXISTS checklist_items (
            id TEXT PRIMARY KEY, household_id TEXT NOT NULL REFERENCES households(id),
            note_id TEXT NOT NULL REFERENCES family_notes(id), text TEXT NOT NULL,
            done INTEGER NOT NULL DEFAULT 0, position TEXT NOT NULL DEFAULT 'a0',
            assignee_user_id INTEGER, version INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL, updated_by INTEGER NOT NULL, deleted_at TEXT
        );
        CREATE TABLE IF NOT EXISTS reminders (
            id TEXT PRIMARY KEY, household_id TEXT NOT NULL REFERENCES households(id),
            created_by_user_id INTEGER NOT NULL, assignee_user_id INTEGER,
            title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', due_at TEXT NOT NULL,
            timezone TEXT NOT NULL DEFAULT 'UTC', rrule TEXT, urgent INTEGER NOT NULL DEFAULT 0,
            note_id TEXT, item_id TEXT, status TEXT NOT NULL DEFAULT 'active',
            version INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL,
            updated_by INTEGER NOT NULL, deleted_at TEXT
        );
        CREATE TABLE IF NOT EXISTS sync_op_receipts (
            household_id TEXT NOT NULL, user_id INTEGER NOT NULL, op_id TEXT NOT NULL,
            status TEXT NOT NULL, version INTEGER, result_json TEXT NOT NULL,
            created_at TEXT NOT NULL, PRIMARY KEY (household_id, user_id, op_id)
        );
        CREATE TABLE IF NOT EXISTS family_changes (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, household_id TEXT NOT NULL,
            entity_type TEXT NOT NULL, entity_id TEXT NOT NULL, op TEXT NOT NULL,
            version INTEGER NOT NULL, data TEXT, changed_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS family_changes_household_seq
            ON family_changes(household_id, seq);
        """
    )
    for name, ddl in (
        ("notebook_id", "TEXT"),
        ("author_user_id", "INTEGER"),
        ("kind", "TEXT NOT NULL DEFAULT 'note'"),
    ):
        _add_column(conn, "family_notes", name, ddl)
    legacy = conn.execute(
        "SELECT id, household_id FROM family_notes WHERE notebook_id IS NULL"
    ).fetchall()
    for row in legacy:
        notebook = conn.execute(
            "SELECT id FROM notebooks WHERE household_id=? LIMIT 1",
            (row["household_id"],),
        ).fetchone()
        if not notebook:
            owner = conn.execute(
                "SELECT user_id FROM household_members WHERE household_id=? LIMIT 1",
                (row["household_id"],),
            ).fetchone()
            if owner:
                notebook_id = str(uuid.uuid4())
                now = _utc_now()
                conn.execute(
                    "INSERT INTO notebooks VALUES (?, ?, ?, ?, 'household', 1, ?, ?, NULL)",
                    (notebook_id, row["household_id"], owner["user_id"],
                     "Family", now, now),
                )
                notebook = {"id": notebook_id}
        if notebook:
            conn.execute(
                "UPDATE family_notes SET notebook_id=?, "
                "author_user_id=COALESCE(author_user_id, updated_by) WHERE id=?",
                (notebook["id"], row["id"]),
            )


def _m027_agent_mailbox(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS agent_messages (
            message_id TEXT PRIMARY KEY,
            type TEXT NOT NULL,
            data TEXT NOT NULL DEFAULT 'null',
            sender_agent_id TEXT,
            correlation_id TEXT,
            reply_to TEXT,
            target_agent_ids TEXT NOT NULL DEFAULT '[]',
            broadcast INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            expires_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_agent_messages_created
            ON agent_messages(created_at);
        CREATE INDEX IF NOT EXISTS idx_agent_messages_correlation
            ON agent_messages(correlation_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_agent_messages_reply
            ON agent_messages(reply_to, created_at);

        CREATE TABLE IF NOT EXISTS agent_message_deliveries (
            delivery_id TEXT PRIMARY KEY,
            message_id TEXT NOT NULL REFERENCES agent_messages(message_id) ON DELETE CASCADE,
            recipient_agent_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'delivered', 'acked', 'failed', 'expired')),
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT,
            created_at TEXT NOT NULL,
            delivered_at TEXT,
            acked_at TEXT,
            UNIQUE(message_id, recipient_agent_id)
        );
        CREATE INDEX IF NOT EXISTS idx_agent_deliveries_recipient
            ON agent_message_deliveries(recipient_agent_id, status, created_at);
        CREATE INDEX IF NOT EXISTS idx_agent_deliveries_message
            ON agent_message_deliveries(message_id);
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_agent_deliveries_status "
        "ON agent_message_deliveries(status, created_at)"
    )


def _m028_knowledge_system_scope(conn: sqlite3.Connection) -> None:
    """Allow the ``system`` scope on knowledge items (SQLite table rebuild)."""
    columns = [
        "id", "user_id", "organization_id", "scope", "scope_id", "agent_role",
        "kind", "content", "summary", "metadata", "source", "tags",
        "confidence", "importance", "status", "revision", "supersedes",
        "superseded_by", "valid_from", "valid_until", "expires_at",
        "content_hash", "created_at", "updated_at",
    ]
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("DROP TABLE IF EXISTS knowledge_items_new")
    conn.execute(
        """
        CREATE TABLE knowledge_items_new (
            id TEXT PRIMARY KEY,
            user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
            organization_id TEXT,
            scope TEXT NOT NULL
                CHECK (scope IN ('conversation', 'personal', 'agent', 'org', 'system', 'global')),
            scope_id TEXT,
            agent_role TEXT,
            kind TEXT NOT NULL DEFAULT 'fact'
                CHECK (kind IN ('fact', 'preference', 'procedure', 'observation', 'document')),
            content TEXT NOT NULL,
            summary TEXT,
            metadata TEXT NOT NULL DEFAULT '{}',
            source TEXT NOT NULL DEFAULT '{}',
            tags TEXT NOT NULL DEFAULT '[]',
            confidence REAL NOT NULL DEFAULT 0.5,
            importance REAL NOT NULL DEFAULT 0.0,
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'candidate', 'verified', 'promoted', 'deprecated')),
            revision INTEGER NOT NULL DEFAULT 1,
            supersedes TEXT,
            superseded_by TEXT,
            valid_from TIMESTAMP,
            valid_until TIMESTAMP,
            expires_at TIMESTAMP,
            content_hash TEXT NOT NULL,
            created_at TIMESTAMP NOT NULL,
            updated_at TIMESTAMP NOT NULL
        )
        """
    )
    names = ", ".join(columns)
    conn.execute(
        f"INSERT INTO knowledge_items_new ({names}) "
        f"SELECT {names} FROM knowledge_items")
    conn.execute("DROP TABLE knowledge_items")
    conn.execute("ALTER TABLE knowledge_items_new RENAME TO knowledge_items")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_knowledge_scope "
        "ON knowledge_items(scope, scope_id, status, created_at)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_knowledge_user "
        "ON knowledge_items(user_id, updated_at)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_knowledge_org "
        "ON knowledge_items(organization_id, updated_at)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_knowledge_hash "
        "ON knowledge_items(content_hash)")
    conn.execute("PRAGMA foreign_keys = ON")


def _m029_rehash_agent_knowledge(conn: sqlite3.Connection) -> None:
    """Include user_id in agent-scope knowledge deduplication hashes."""
    normalize = re.compile(r"\s+")
    rows = conn.execute(
        "SELECT id, content, scope, scope_id, agent_role, user_id "
        "FROM knowledge_items").fetchall()
    for row in rows:
        normalized = normalize.sub(" ", (row[1] or "").strip().lower())
        seed = "\x1f".join([
            normalized, row[2] or "", row[3] or "", row[4] or "",
            "" if row[5] is None else str(row[5]),
        ])
        digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
        conn.execute(
            "UPDATE knowledge_items SET content_hash = ? WHERE id = ?",
            (digest, row[0]))


def _m030_agent_message_provenance(conn: sqlite3.Connection) -> None:
    _add_column(conn, "agent_messages", "actor_user_id", "INTEGER")
    _add_column(conn, "agent_messages", "device_id", "TEXT")


def _m031_knowledge_usage_feedback(conn: sqlite3.Connection) -> None:
    _add_column(conn, "knowledge_items", "use_count", "INTEGER NOT NULL DEFAULT 0")
    _add_column(conn, "knowledge_items", "last_used_at", "TIMESTAMP")
    _add_column(conn, "knowledge_items", "feedback", "TEXT")


def _m032_permission_scopes(conn: sqlite3.Connection) -> None:
    """Scoped permission grants and decision audit fields."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS permission_grants (
            id TEXT PRIMARY KEY,
            principal_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            organization_id TEXT,
            agent_scope TEXT NOT NULL DEFAULT '*',
            capability TEXT NOT NULL,
            action TEXT NOT NULL,
            resource_kind TEXT NOT NULL DEFAULT 'path',
            resource_pattern TEXT NOT NULL,
            environment TEXT NOT NULL DEFAULT 'host_workspace',
            temporal_scope TEXT NOT NULL DEFAULT 'run'
                CHECK (temporal_scope IN
                       ('call', 'run', 'conversation', 'project', 'persistent')),
            scope_id TEXT,
            constraints TEXT NOT NULL DEFAULT '{}',
            parent_grant_id TEXT,
            source_approval_id TEXT,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT,
            max_uses INTEGER,
            used_count INTEGER NOT NULL DEFAULT 0,
            revoked_at TEXT
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_permission_grants_principal "
        "ON permission_grants(principal_id, organization_id, capability, "
        "action, environment, temporal_scope, scope_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_permission_grants_agent "
        "ON permission_grants(agent_scope, resource_kind, revoked_at, expires_at)"
    )
    _add_column(conn, "tool_calls", "approval_id", "TEXT")
    _add_column(conn, "tool_calls", "grant_id", "TEXT")
    _add_column(conn, "tool_calls", "permission_scope", "TEXT")


def _m033_approval_grant_proposal(conn: sqlite3.Connection) -> None:
    """Link approvals to reusable grants and store the proposed scope."""
    _add_column(conn, "agent_approvals", "proposal",
                "TEXT NOT NULL DEFAULT '{}'")
    _add_column(conn, "agent_approvals", "grant_id", "TEXT")


def _m034_approval_context(conn: sqlite3.Connection) -> None:
    """Store the permission context needed for broader grant scopes."""
    _add_column(conn, "agent_approvals", "context",
                "TEXT NOT NULL DEFAULT '{}'")


def _m035_grant_delegate(conn: sqlite3.Connection) -> None:
    """Allow a grant to cover explicitly delegated child agents."""
    _add_column(conn, "permission_grants", "delegate",
                "INTEGER NOT NULL DEFAULT 0")


def _m036_agent_module_paths(conn: sqlite3.Connection) -> None:
    """Rewrite persisted agent modules to the consolidated agent package."""
    if not _table_exists(conn, "agent_definitions"):
        return
    rewrites = (
        ("vira.agent.Agents.", "vira.agent.builtin."),
        ("vira.agent_runtime.", "vira.agent.runtime."),
        ("vira.agent_orchestration.", "vira.agent.orchestration."),
    )
    for old, new in rewrites:
        conn.execute(
            "UPDATE agent_definitions SET module = REPLACE(module, ?, ?) "
            "WHERE module LIKE ?",
            (old, new, f"{old}%"),
        )


MIGRATIONS: List[Tuple[int, str, Callable[[sqlite3.Connection], None]]] = [
    (0, "baseline_schema", _m000_baseline),
    (1, "users_public_id_and_status", _m001_users),
    (2, "devices_credentials_access_events", _m002_devices),
    (3, "provenance_columns", _m003_provenance_columns),
    (4, "durable_jobs_and_daily_rollups", _m004_jobs_and_rollups),
    (5, "consent_schemas_commands_pairing", _m005_consent_schemas_commands_pairing),
    (6, "push_tokens", _m006_push_tokens),
    (7, "agent_run_events", _m007_agent_run_events),
    (8, "durable_workflows", _m008_durable_workflows),
    (9, "rag_vectors", _m009_rag_vectors),
    (10, "p4_ecosystem", _m010_p4_ecosystem),
    (11, "device_installation_identity", _m011_device_installation),
    (12, "agent_approvals", _m012_agent_approvals),
    (13, "generated_artifacts", _m013_generated_artifacts),
    (14, "memory_feedback", _m014_memory_feedback),
    (15, "knowledge_base", _m015_knowledge_base),
    (16, "workspaces", _m016_workspaces),
    (17, "agent_schedules_and_notification_delivery", _m017_agent_schedules),
    (18, "agent_schedule_input", _m018_schedule_input),
    (19, "tool_call_context", _m019_tool_call_context),
    (20, "insight_feedback_goals_actions", _m020_insight_feedback_goals_actions),
    (21, "run_approval_link", _m021_run_approval_link),
    (22, "subagent_runs", _m022_subagent_runs),
    (23, "run_todos_and_questions", _m023_run_todos_and_questions),
    (24, "prompt_versions", _m024_prompt_versions),
    (25, "run_cancel_requests", _m025_run_cancel_requests),
    (26, "family_household", _m026_family_household),
    (27, "agent_mailbox", _m027_agent_mailbox),
    (28, "knowledge_system_scope", _m028_knowledge_system_scope),
    (29, "rehash_agent_knowledge", _m029_rehash_agent_knowledge),
    (30, "agent_message_provenance", _m030_agent_message_provenance),
    (31, "knowledge_usage_feedback", _m031_knowledge_usage_feedback),
    (32, "permission_scopes", _m032_permission_scopes),
    (33, "approval_grant_proposal", _m033_approval_grant_proposal),
    (34, "approval_context", _m034_approval_context),
    (35, "grant_delegate", _m035_grant_delegate),
    (36, "agent_module_paths", _m036_agent_module_paths),
]


def apply_migrations(conn: sqlite3.Connection,
                     through: int | None = None) -> List[int]:
    """Apply pending migrations in order; return the versions applied.

    ``through`` is used by schema tests to build an older database and then
    prove that upgrading it matches a fresh install.
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TIMESTAMP NOT NULL
        )
        """
    )
    done = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
    applied: List[int] = []
    for version, name, fn in MIGRATIONS:
        if through is not None and version > through:
            break
        if version in done:
            continue
        fn(conn)
        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
            (version, name, _utc_now()),
        )
        conn.commit()
        applied.append(version)
    return applied
