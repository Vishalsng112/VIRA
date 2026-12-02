import hashlib
import json
import os
import shutil
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from . import migrations

DEFAULT_DB_PATH = Path("data/vira.sqlite3")
LEGACY_DB_PATH = Path("data/vira.db")
DB_PATH = DEFAULT_DB_PATH
DATABASE_URL = os.environ.get("VIRA_DATABASE_URL", "")
READ_DATABASE_URL = os.environ.get("VIRA_DATABASE_READ_URL", "")


def is_postgres() -> bool:
    return DATABASE_URL.startswith(("postgres://", "postgresql://"))


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_session_id(session_id: str) -> str:
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()


def init_db() -> None:
    """Create and migrate the identity database (SQLite or PostgreSQL)."""
    if is_postgres():
        from vira.db.postgres import connect, schema_sql
        with connect(DATABASE_URL) as conn:
            conn.executescript(schema_sql())
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) "
                "VALUES (6, 'postgres_schema', ?) ON CONFLICT DO NOTHING",
                (_utc_now(),),
            )
            from vira.event_schemas import seed_schemas
            seed_schemas(conn)
            conn.commit()
        return
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH == DEFAULT_DB_PATH and LEGACY_DB_PATH.exists() and not DB_PATH.exists():
        shutil.move(str(LEGACY_DB_PATH), str(DB_PATH))
    with get_connection() as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        # Local mode: SQLite in WAL mode so API, workers and ingestion can overlap.
        conn.execute("PRAGMA journal_mode = WAL")
        existing_session_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(sessions)")
        }
        if "session_id" in existing_session_columns and "session_id_hash" not in existing_session_columns:
            conn.execute("ALTER TABLE sessions RENAME TO sessions_legacy")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                recovery_code_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'admin',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
        if "role" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'admin'")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id_hash TEXT UNIQUE NOT NULL,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TIMESTAMP NOT NULL,
                expires_at TIMESTAMP NOT NULL,
                last_seen_at TIMESTAMP NOT NULL,
                revoked_at TIMESTAMP
            )
            """
        )
        session_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(sessions)")
        }
        if "sessions_legacy" in {
            row["name"] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }:
            conn.execute(
                """
                INSERT INTO sessions
                    (session_id_hash, user_id, created_at, expires_at, last_seen_at)
                SELECT lower(hex(randomblob(32))), user_id, created_at,
                       COALESCE(expires_at, ?), COALESCE(created_at, ?)
                FROM sessions_legacy
                """,
                (_utc_now(), _utc_now()),
            )
            conn.execute("DROP TABLE sessions_legacy")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS auth_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                session_id_hash TEXT,
                action TEXT NOT NULL,
                resource TEXT,
                allowed INTEGER NOT NULL,
                correlation_id TEXT,
                details TEXT,
                created_at TIMESTAMP NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS outbox_events (
                id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                event_kind TEXT NOT NULL,
                payload TEXT NOT NULL,
                source TEXT NOT NULL,
                correlation_id TEXT NOT NULL,
                causation_id TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0,
                available_at TIMESTAMP NOT NULL,
                locked_at TIMESTAMP,
                published_at TIMESTAMP,
                last_error TEXT,
                created_at TIMESTAMP NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_outbox_pending
            ON outbox_events(status, available_at)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS event_consumptions (
                consumer_name TEXT NOT NULL,
                event_id TEXT NOT NULL,
                processed_at TIMESTAMP NOT NULL,
                PRIMARY KEY (consumer_name, event_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_definitions (
                agent_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                version TEXT NOT NULL,
                module TEXT NOT NULL,
                class_name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                capabilities TEXT NOT NULL,
                subscribed_events TEXT NOT NULL,
                config TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP NOT NULL,
                updated_at TIMESTAMP NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tool_calls (
                id TEXT PRIMARY KEY,
                tool_name TEXT NOT NULL,
                request TEXT NOT NULL,
                result TEXT,
                status TEXT NOT NULL,
                permission_allowed INTEGER NOT NULL,
                permission_action TEXT NOT NULL,
                error TEXT,
                duration_seconds REAL NOT NULL,
                correlation_id TEXT,
                agent_id TEXT,
                user_id INTEGER,
                run_id TEXT,
                created_at TIMESTAMP NOT NULL
            )
            """
        )
        # The user_id/run_id columns are added by migration 019 for existing
        # databases. Its index is created there, after the columns exist.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL DEFAULT 'New conversation',
                archived INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP NOT NULL,
                updated_at TIMESTAMP NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS incognito_conversations (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL DEFAULT 'New conversation',
                archived INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP NOT NULL,
                updated_at TIMESTAMP NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS incognito_messages (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES incognito_conversations(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                sequence_no INTEGER NOT NULL,
                correlation_id TEXT,
                run_id TEXT,
                idempotency_key TEXT,
                metadata TEXT NOT NULL DEFAULT '{}',
                created_at TIMESTAMP NOT NULL,
                UNIQUE(user_id, idempotency_key)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS incognito_runs (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES incognito_conversations(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                agent_id TEXT,
                status TEXT NOT NULL,
                input_message_id TEXT,
                result_message_id TEXT,
                error TEXT,
                correlation_id TEXT,
                created_at TIMESTAMP NOT NULL,
                updated_at TIMESTAMP NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                sequence_no INTEGER NOT NULL,
                correlation_id TEXT,
                run_id TEXT,
                idempotency_key TEXT,
                metadata TEXT NOT NULL DEFAULT '{}',
                created_at TIMESTAMP NOT NULL,
                UNIQUE(user_id, idempotency_key)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_runs (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                agent_id TEXT,
                status TEXT NOT NULL,
                input_message_id TEXT,
                result_message_id TEXT,
                error TEXT,
                correlation_id TEXT,
                created_at TIMESTAMP NOT NULL,
                updated_at TIMESTAMP NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS memories (
                id TEXT PRIMARY KEY,
                user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                agent_id TEXT,
                conversation_id TEXT,
                memory_type TEXT NOT NULL,
                content TEXT NOT NULL,
                metadata TEXT NOT NULL DEFAULT '{}',
                importance REAL NOT NULL DEFAULT 0,
                expires_at TIMESTAMP,
                created_at TIMESTAMP NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, sequence_no)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_memories_scope ON memories(user_id, agent_id, conversation_id, created_at)")
        conn.commit()
        # Versioned multi-user / multi-device migrations (see migrations.py).
        if not is_postgres():
            migrations.apply_migrations(conn)
        from vira.event_schemas import seed_schemas
        seed_schemas(conn)
        conn.commit()


@contextmanager
def get_connection() -> Iterator[Any]:
    if is_postgres():
        from vira.db.postgres import connect
        conn = connect(DATABASE_URL)
        try:
            yield conn
        finally:
            conn.close()
        return
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    try:
        yield conn
    finally:
        conn.close()


def get_read_connection() -> Iterator[Any]:
    """Read-only connection, optionally routed to a PostgreSQL replica.

    SQLite deployments and installations without ``VIRA_DATABASE_READ_URL``
    transparently use the primary connection.
    """
    url = READ_DATABASE_URL if READ_DATABASE_URL.startswith(("postgres://", "postgresql://")) else ""
    if url:
        from vira.db.postgres import connect
        conn = connect(url)
        try:
            yield conn
        finally:
            conn.close()
        return
    yield from get_connection()


@contextmanager
def transaction() -> Iterator[Any]:
    """Yield a connection inside an explicit write transaction.

    ``BEGIN IMMEDIATE`` takes the write lock up front so check-then-insert
    sequences (bootstrap-once, last-admin protection, idempotent event insert)
    are atomic.  Commits on success, rolls back on any exception.
    """
    with get_connection() as conn:
        conn.execute("BEGIN" if is_postgres() else "BEGIN IMMEDIATE")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise


class LastAdminError(RuntimeError):
    """Raised when an operation would leave the installation without an active admin."""


def get_user_by_username(username: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        return dict(row) if row else None


def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row) if row else None


def _insert_user(
    conn: sqlite3.Connection,
    username: str,
    password_hash: str,
    recovery_code_hash: str,
    role: str,
    status: str,
) -> int:
    now = _utc_now()
    cur = conn.execute(
        "INSERT INTO users (username, password_hash, recovery_code_hash, role, "
        "public_id, status, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id",
        (username, password_hash, recovery_code_hash, role, str(uuid.uuid4()), status, now),
    )
    row = cur.fetchone()
    return int(row["id"])


def create_user(
    username: str,
    password_hash: str,
    recovery_code_hash: str,
    role: str = "admin",
    status: str = "active",
) -> int:
    with transaction() as conn:
        return _insert_user(conn, username, password_hash, recovery_code_hash, role, status)


def create_first_admin(username: str, password_hash: str, recovery_code_hash: str) -> int:
    """Atomically create the bootstrap administrator (FR-ID-01)."""
    with transaction() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM users WHERE role = 'admin' AND status != 'deleted'"
        ).fetchone()
        if int(row["cnt"]) > 0:
            raise RuntimeError("Admin already exists")
        return _insert_user(conn, username, password_hash, recovery_code_hash, "admin", "active")


def get_user_by_public_id(public_id: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM users WHERE public_id = ?", (public_id,)).fetchone()
        return dict(row) if row else None


def list_users(
    limit: int = 50, after_id: int = 0, include_deleted: bool = False
) -> List[Dict[str, Any]]:
    """Cursor-paginated (by internal id) user listing, without secrets."""
    clauses = ["id > ?"]
    values: List[Any] = [after_id]
    if not include_deleted:
        clauses.append("status != 'deleted'")
    values.append(min(max(limit, 1), 200))
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT id, public_id, username, role, status, created_at, updated_at, deleted_at "
            f"FROM users WHERE {' AND '.join(clauses)} ORDER BY id LIMIT ?",
            values,
        ).fetchall()
        return [dict(row) for row in rows]


def count_active_admins(conn: Optional[sqlite3.Connection] = None) -> int:
    sql = "SELECT COUNT(*) AS cnt FROM users WHERE role = 'admin' AND status = 'active'"
    if conn is not None:
        return int(conn.execute(sql).fetchone()["cnt"])
    with get_connection() as own:
        return int(own.execute(sql).fetchone()["cnt"])


def count_admins() -> int:
    """Administrators that still exist (active or disabled, not deleted)."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM users WHERE role = 'admin' AND status != 'deleted'"
        ).fetchone()
        return int(row["cnt"]) if row else 0


def change_user_state(
    user_id: int,
    role: Optional[str] = None,
    status: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Change a user's role/status atomically with last-admin protection.

    Disabling or deleting a user revokes their sessions; deleting also revokes
    every device grant (soft delete / tombstone, FR-ID-03).
    """
    now = _utc_now()
    with transaction() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            return None
        current = dict(row)
        new_role = role or current["role"]
        new_status = status or current["status"]
        if current["status"] == "deleted" and new_status != "deleted":
            raise ValueError("Deleted users cannot be restored")
        was_active_admin = current["role"] == "admin" and current["status"] == "active"
        stays_active_admin = new_role == "admin" and new_status == "active"
        if was_active_admin and not stays_active_admin and count_active_admins(conn) <= 1:
            raise LastAdminError("Cannot remove the last active administrator")
        conn.execute(
            "UPDATE users SET role = ?, status = ?, updated_at = ?, "
            "deleted_at = CASE WHEN ? = 'deleted' THEN COALESCE(deleted_at, ?) ELSE deleted_at END "
            "WHERE id = ?",
            (new_role, new_status, now, new_status, now, user_id),
        )
        if new_status in ("disabled", "deleted") and current["status"] != new_status:
            conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (now, user_id),
            )
        if new_status == "deleted":
            conn.execute(
                "UPDATE user_device_access SET status = 'revoked', revoked_at = ? "
                "WHERE user_id = ? AND status = 'active'",
                (now, user_id),
            )
        updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(updated)


def update_password(username: str, new_hash: str) -> None:
    with get_connection() as conn:
        conn.execute(
            "UPDATE users SET password_hash = ?, updated_at = ? WHERE username = ?",
            (new_hash, _utc_now(), username),
        )
        conn.commit()


def count_users() -> int:
    with get_connection() as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
        return int(row["cnt"]) if row else 0


def get_chat_statistics(user_id: int) -> Dict[str, int]:
    """Return aggregate conversation statistics scoped to one user."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(DISTINCT c.id) AS total_chats,
                COUNT(m.id) AS total_messages
            FROM conversations c
            LEFT JOIN messages m ON m.conversation_id = c.id
            WHERE c.user_id = ?
            """,
            (user_id,),
        ).fetchone()
        return {
            "total_chats": int(row["total_chats"]) if row else 0,
            "total_messages": int(row["total_messages"]) if row else 0,
        }


def create_session(session_id: str, user_id: int, expires_at: str) -> None:
    now = _utc_now()
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO sessions
                (session_id_hash, user_id, created_at, expires_at, last_seen_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (hash_session_id(session_id), user_id, now, expires_at, now),
        )
        conn.commit()


def get_session(session_id: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT s.*, u.username, u.role, u.status AS user_status, u.public_id AS user_public_id
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.session_id_hash = ?
            """,
            (hash_session_id(session_id),),
        ).fetchone()
        return dict(row) if row else None


def touch_session(session_id: str) -> None:
    with get_connection() as conn:
        conn.execute(
            "UPDATE sessions SET last_seen_at = ? WHERE session_id_hash = ?",
            (_utc_now(), hash_session_id(session_id)),
        )
        conn.commit()


def purge_expired_sessions(now: Optional[str] = None) -> int:
    """Delete expired or revoked sessions; returns the number removed."""
    now = now or _utc_now()
    with transaction() as conn:
        cur = conn.execute(
            "DELETE FROM sessions WHERE expires_at <= ? OR revoked_at IS NOT NULL",
            (now,),
        )
        return cur.rowcount


def revoke_session(session_id: str) -> None:
    with get_connection() as conn:
        conn.execute(
            "UPDATE sessions SET revoked_at = ? WHERE session_id_hash = ? AND revoked_at IS NULL",
            (_utc_now(), hash_session_id(session_id)),
        )
        conn.commit()


def revoke_user_sessions(user_id: int) -> None:
    with get_connection() as conn:
        conn.execute(
            "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
            (_utc_now(), user_id),
        )
        conn.commit()


def record_auth_audit(
    event_type: str,
    action: str,
    allowed: bool,
    user_id: Optional[int] = None,
    session_id: Optional[str] = None,
    resource: Optional[str] = None,
    correlation_id: Optional[str] = None,
    details: Optional[str] = None,
    actor_type: str = "user",
    target: Optional[str] = None,
    device_id: Optional[str] = None,
) -> None:
    """Append an audit row.  Never pass raw secrets in ``details``."""
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO auth_audit
                (event_type, user_id, session_id_hash, action, resource, allowed,
                 correlation_id, details, created_at, actor_type, target, device_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_type,
                user_id,
                hash_session_id(session_id) if session_id else None,
                action,
                resource,
                int(allowed),
                correlation_id,
                details,
                _utc_now(),
                actor_type,
                target,
                device_id,
            ),
        )
        conn.commit()


def list_audit(limit: int = 100, before_id: Optional[int] = None) -> List[Dict[str, Any]]:
    clauses, values = [], []
    if before_id:
        clauses.append("id < ?")
        values.append(before_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    values.append(min(max(limit, 1), 500))
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM auth_audit {where} ORDER BY id DESC LIMIT ?", values
        ).fetchall()
        return [dict(row) for row in rows]


def list_audit_by_type(event_type: str, limit: int = 100) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM auth_audit WHERE event_type = ? ORDER BY id DESC LIMIT ?",
            (event_type, min(max(int(limit), 1), 500)),
        ).fetchall()
    return [dict(row) for row in rows]


def list_audit_export(limit: int = 1000, since: Optional[str] = None,
                      until: Optional[str] = None) -> List[Dict[str, Any]]:
    """Audit rows for redacted administrator export (newest first)."""
    clauses, values = [], []
    if since:
        clauses.append("created_at >= ?")
        values.append(since)
    if until:
        clauses.append("created_at <= ?")
        values.append(until)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    values.append(min(max(int(limit), 1), 5000))
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM auth_audit {where} ORDER BY id DESC LIMIT ?", values
        ).fetchall()
    return [dict(row) for row in rows]


def enqueue_outbox_event(event: Dict[str, Any]) -> None:
    """Persist a durable event before it is delivered to in-process consumers."""
    now = _utc_now()
    with get_connection() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO outbox_events
                (id, event_type, event_kind, payload, source, correlation_id,
                 causation_id, available_at, created_at, device_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event["event_id"],
                event["type"],
                event["kind"],
                json.dumps(event, default=str),
                event["source"],
                event["correlation_id"],
                event.get("causation_id"),
                now,
                now,
                event.get("device_id"),
            ),
        )
        conn.commit()


def claim_outbox_events(limit: int = 100) -> list[Dict[str, Any]]:
    """Claim pending outbox rows for publication."""
    now = _utc_now()
    stale_cutoff = (
        datetime.now(timezone.utc) - timedelta(minutes=5)
    ).isoformat()
    with get_connection() as conn:
        if is_postgres():
            conn.execute(
                "UPDATE outbox_events SET status = 'pending', locked_at = NULL "
                "WHERE status = 'processing' AND locked_at < ?",
                (stale_cutoff,),
            )
        else:
            conn.execute(
                """
                UPDATE outbox_events
                SET status = 'pending', locked_at = NULL
                WHERE status = 'processing'
                  AND julianday(locked_at) < julianday(?) - (5.0 / 1440.0)
                """,
                (now,),
            )
        rows = conn.execute(
            """
            SELECT * FROM outbox_events
            WHERE status = 'pending' AND available_at <= ?
            ORDER BY created_at
            LIMIT ?
            """,
            (now, limit),
        ).fetchall()
        events = [dict(row) for row in rows]
        for row in events:
            conn.execute(
                """
                UPDATE outbox_events
                SET status = 'processing', locked_at = ?, attempts = attempts + 1
                WHERE id = ? AND status = 'pending'
                """,
                (now, row["id"]),
            )
        conn.commit()
        return events


def mark_outbox_published(event_id: str) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE outbox_events
            SET status = 'published', published_at = ?, locked_at = NULL
            WHERE id = ?
            """,
            (_utc_now(), event_id),
        )
        conn.commit()


def mark_outbox_retry(event_id: str, error: str, retry_at: str, dead_letter: bool = False) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE outbox_events
            SET status = ?, available_at = ?, locked_at = NULL, last_error = ?
            WHERE id = ?
            """,
            ("dead_letter" if dead_letter else "pending", retry_at, error, event_id),
        )
        conn.commit()


def outbox_counts() -> Dict[str, int]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS count FROM outbox_events GROUP BY status"
        ).fetchall()
        return {row["status"]: int(row["count"]) for row in rows}


def has_event_consumption(consumer_name: str, event_id: str) -> bool:
    with get_connection() as conn:
        return conn.execute(
            "SELECT 1 FROM event_consumptions WHERE consumer_name = ? AND event_id = ?",
            (consumer_name, event_id),
        ).fetchone() is not None


def record_event_consumption(consumer_name: str, event_id: str) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO event_consumptions
                (consumer_name, event_id, processed_at)
            VALUES (?, ?, ?)
            """,
            (consumer_name, event_id, _utc_now()),
        )
        conn.commit()


def upsert_agent_definition(definition: Dict[str, Any]) -> None:
    now = _utc_now()
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO agent_definitions
                (agent_id, name, version, module, class_name, description,
                 capabilities, subscribed_events, config, enabled, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(agent_id) DO UPDATE SET
                name=excluded.name, version=excluded.version, module=excluded.module,
                class_name=excluded.class_name, description=excluded.description,
                capabilities=excluded.capabilities, subscribed_events=excluded.subscribed_events,
                config=excluded.config, enabled=excluded.enabled, updated_at=excluded.updated_at
            """,
            (
                definition["agent_id"], definition["name"], definition.get("version", "1.0.0"),
                definition["module"], definition["class_name"], definition.get("description", ""),
                json.dumps(definition.get("capabilities", []), default=str),
                json.dumps(definition.get("subscribed_events", [])),
                json.dumps(definition.get("config", {}), default=str),
                int(definition.get("enabled", True)), now, now,
            ),
        )
        conn.commit()


def set_agent_definition_enabled(agent_id: str, enabled: bool) -> bool:
    with get_connection() as conn:
        cursor = conn.execute(
            "UPDATE agent_definitions SET enabled = ?, updated_at = ? WHERE agent_id = ?",
            (int(enabled), _utc_now(), agent_id),
        )
        conn.commit()
        return cursor.rowcount == 1


def list_agent_definitions() -> list[Dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM agent_definitions ORDER BY name"
        ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["capabilities"] = json.loads(item["capabilities"])
            item["subscribed_events"] = json.loads(item["subscribed_events"])
            item["config"] = json.loads(item["config"])
            item["enabled"] = bool(item["enabled"])
            result.append(item)
        return result


def delete_agent_definition(agent_id: str) -> bool:
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM agent_definitions WHERE agent_id = ?", (agent_id,))
        conn.commit()
        return cursor.rowcount == 1


def record_tool_call(
    tool_name: str,
    request: Dict[str, Any],
    result: Any,
    status: str,
    permission_allowed: bool,
    permission_action: str,
    duration_seconds: float,
    error: Optional[str] = None,
    correlation_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    user_id: Optional[int] = None,
    run_id: Optional[str] = None,
) -> str:
    call_id = str(uuid.uuid4())
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO tool_calls
                (id, tool_name, request, result, status, permission_allowed,
                 permission_action, error, duration_seconds, correlation_id,
                 agent_id, user_id, run_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                call_id, tool_name, json.dumps(request, default=str),
                json.dumps(result, default=str) if result is not None else None,
                status, int(permission_allowed), permission_action, error,
                duration_seconds, correlation_id, agent_id, user_id, run_id,
                _utc_now(),
            ),
        )
        conn.commit()
    return call_id


def list_tool_calls(limit: int = 100) -> list[Dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM tool_calls ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(row) for row in rows]


def list_tool_calls_export(limit: int = 1000, since: Optional[str] = None,
                            until: Optional[str] = None) -> List[Dict[str, Any]]:
    clauses, values = [], []
    if since:
        clauses.append("created_at >= ?")
        values.append(since)
    if until:
        clauses.append("created_at <= ?")
        values.append(until)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    values.append(min(max(int(limit), 1), 5000))
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM tool_calls {where} ORDER BY created_at DESC LIMIT ?", values
        ).fetchall()
    return [dict(row) for row in rows]


def create_conversation(
    user_id: int,
    title: str = "New conversation",
    conversation_id: Optional[str] = None,
    incognito: bool = False,
) -> str:
    conversation_id = conversation_id or str(uuid.uuid4())
    now = _utc_now()
    with get_connection() as conn:
        conn.execute(
            f"INSERT INTO {'incognito_' if incognito else ''}conversations "
            "(id, user_id, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (conversation_id, user_id, title, now, now),
        )
        conn.commit()
    return conversation_id


def get_conversation(conversation_id: str, user_id: int) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM conversations WHERE id = ? AND user_id = ?",
            (conversation_id, user_id),
        ).fetchone()
        incognito = False
        if not row:
            row = conn.execute(
                "SELECT * FROM incognito_conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
            incognito = bool(row)
        if not row:
            return None
        item = dict(row)
        item["archived"] = bool(item["archived"])
        item["incognito"] = incognito
        return item


def list_conversations(user_id: int, limit: int = 50, offset: int = 0) -> list[Dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT *, 0 AS incognito FROM conversations WHERE user_id = ?
            UNION ALL
            SELECT *, 1 AS incognito FROM incognito_conversations WHERE user_id = ?
            ORDER BY updated_at DESC LIMIT ? OFFSET ?
            """,
            (user_id, user_id, min(max(limit, 1), 100), max(offset, 0)),
        ).fetchall()
        result = [dict(row) for row in rows]
        for item in result:
            item["archived"] = bool(item["archived"])
            item["incognito"] = bool(item["incognito"])
        return result


def update_conversation(conversation_id: str, user_id: int, title: Optional[str] = None, archived: Optional[bool] = None) -> bool:
    fields, values = [], []
    if title is not None:
        fields.append("title = ?")
        values.append(title)
    if archived is not None:
        fields.append("archived = ?")
        values.append(int(archived))
    if not fields:
        return False
    fields.append("updated_at = ?")
    values.extend([_utc_now(), conversation_id, user_id])
    with get_connection() as conn:
        cursor = conn.execute(
            f"UPDATE conversations SET {', '.join(fields)} WHERE id = ? AND user_id = ?",
            values,
        )
        if cursor.rowcount != 1:
            cursor = conn.execute(
                f"UPDATE incognito_conversations SET {', '.join(fields)} WHERE id = ? AND user_id = ?",
                values,
            )
        conn.commit()
        return cursor.rowcount == 1


def delete_conversation(conversation_id: str, user_id: int) -> bool:
    with get_connection() as conn:
        cursor = conn.execute(
            "DELETE FROM conversations WHERE id = ? AND user_id = ?",
            (conversation_id, user_id),
        )
        if cursor.rowcount != 1:
            cursor = conn.execute(
                "DELETE FROM incognito_conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            )
        conn.commit()
        return cursor.rowcount == 1


def delete_all_conversations(user_id: int) -> int:
    """Delete every regular and incognito conversation for one user."""
    with get_connection() as conn:
        regular = conn.execute(
            "SELECT COUNT(*) AS count FROM conversations WHERE user_id = ?",
            (user_id,),
        ).fetchone()["count"]
        incognito = conn.execute(
            "SELECT COUNT(*) AS count FROM incognito_conversations WHERE user_id = ?",
            (user_id,),
        ).fetchone()["count"]
        conn.execute("DELETE FROM messages WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM incognito_messages WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM agent_runs WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM conversations WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM incognito_conversations WHERE user_id = ?", (user_id,))
        conn.commit()
        return int(regular) + int(incognito)


def append_message(
    conversation_id: str,
    user_id: int,
    role: str,
    content: Any,
    correlation_id: Optional[str] = None,
    run_id: Optional[str] = None,
    idempotency_key: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    created_by_device_id: Optional[str] = None,
) -> Dict[str, Any]:
    message_id = str(uuid.uuid4())
    now = _utc_now()
    serialized = json.dumps(content, default=str) if not isinstance(content, str) else content
    with get_connection() as conn:
        existing = None
        if idempotency_key:
            existing = conn.execute(
                "SELECT * FROM messages WHERE user_id = ? AND idempotency_key = ?",
                (user_id, idempotency_key),
            ).fetchone()
        if existing:
            return dict(existing)
        owner = conn.execute(
            "SELECT 1 FROM conversations WHERE id = ? AND user_id = ?",
            (conversation_id, user_id),
        ).fetchone()
        table_prefix = ""
        if not owner:
            owner = conn.execute(
                "SELECT 1 FROM incognito_conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
            table_prefix = "incognito_" if owner else ""
        if not owner:
            raise ValueError("Conversation not found")
        sequence = conn.execute(
            f"SELECT COALESCE(MAX(sequence_no), 0) + 1 AS next_sequence FROM {table_prefix}messages WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()["next_sequence"]
        conn.execute(
            f"""
            INSERT INTO {table_prefix}messages
                (id, conversation_id, user_id, role, content, sequence_no,
                 correlation_id, run_id, idempotency_key, metadata, created_at,
                 created_by_device_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (message_id, conversation_id, user_id, role, serialized, sequence,
             correlation_id, run_id, idempotency_key, json.dumps(metadata or {}, default=str), now,
             created_by_device_id),
        )
        conn.execute(f"UPDATE {table_prefix}conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))
        conn.commit()
    return {
        "id": message_id, "conversation_id": conversation_id, "user_id": user_id,
        "role": role, "content": content, "sequence_no": sequence,
        "correlation_id": correlation_id, "run_id": run_id,
        "idempotency_key": idempotency_key, "metadata": metadata or {}, "created_at": now,
        "created_by_device_id": created_by_device_id,
    }


def get_message(message_id: str, user_id: int) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT *, 0 AS incognito FROM messages WHERE id = ? AND user_id = ? "
            "UNION ALL "
            "SELECT *, 1 AS incognito FROM incognito_messages WHERE id = ? AND user_id = ? "
            "LIMIT 1",
            (message_id, user_id, message_id, user_id),
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    try:
        item["metadata"] = json.loads(item.get("metadata") or "{}")
    except (TypeError, ValueError):
        item["metadata"] = {}
    return item


def get_message_by_idempotency(user_id: int, idempotency_key: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT *, 0 AS incognito FROM messages WHERE user_id = ? AND idempotency_key = ?
            UNION ALL
            SELECT *, 1 AS incognito FROM incognito_messages WHERE user_id = ? AND idempotency_key = ?
            LIMIT 1
            """,
            (user_id, idempotency_key, user_id, idempotency_key),
        ).fetchone()
        return dict(row) if row else None


def list_messages(
    conversation_id: str,
    user_id: int,
    limit: int = 50,
    offset: int = 0,
    after_sequence: Optional[int] = None,
) -> list[Dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT m.* FROM messages m
            JOIN conversations c ON c.id = m.conversation_id
            WHERE m.conversation_id = ? AND c.user_id = ? AND m.sequence_no > ?
            ORDER BY m.sequence_no LIMIT ? OFFSET ?
            """,
            (conversation_id, user_id, after_sequence or 0, min(max(limit, 1), 100), max(offset, 0)),
        ).fetchall()
        if not rows:
            rows = conn.execute(
                """
                SELECT m.* FROM incognito_messages m
                JOIN incognito_conversations c ON c.id = m.conversation_id
                WHERE m.conversation_id = ? AND c.user_id = ? AND m.sequence_no > ?
                ORDER BY m.sequence_no LIMIT ? OFFSET ?
                """,
                (conversation_id, user_id, after_sequence or 0, min(max(limit, 1), 100), max(offset, 0)),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            try:
                item["metadata"] = json.loads(item["metadata"])
            except json.JSONDecodeError:
                item["metadata"] = {}
            result.append(item)
        return result


def create_run(conversation_id: str, user_id: int, input_message_id: str, agent_id: Optional[str], correlation_id: str) -> str:
    run_id = str(uuid.uuid4())
    now = _utc_now()
    with get_connection() as conn:
        table_prefix = "" if conn.execute(
            "SELECT 1 FROM conversations WHERE id = ? AND user_id = ?",
            (conversation_id, user_id),
        ).fetchone() else "incognito_"
        run_table = "incognito_runs" if table_prefix else "agent_runs"
        conn.execute(
            f"""
            INSERT INTO {run_table}
                (id, conversation_id, user_id, agent_id, status, input_message_id, correlation_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?)
            """,
            (run_id, conversation_id, user_id, agent_id, input_message_id, correlation_id, now, now),
        )
        conn.commit()
    return run_id


def create_subagent_run(parent_run_id: str, conversation_id: str, user_id: int,
                        agent_id: str, correlation_id: Optional[str],
                        definition: str, depth: int) -> str:
    """Create a child run in the same (normal or incognito) run table."""
    run_id = str(uuid.uuid4())
    now = _utc_now()
    with get_connection() as conn:
        incognito = conn.execute(
            "SELECT 1 FROM incognito_conversations WHERE id = ? AND user_id = ?",
            (conversation_id, user_id),
        ).fetchone() is not None
        table = "incognito_runs" if incognito else "agent_runs"
        conn.execute(
            f"""
            INSERT INTO {table}
                (id, conversation_id, user_id, agent_id, status, input_message_id,
                 correlation_id, parent_run_id, kind, definition, depth, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'queued', NULL, ?, ?, 'subagent', ?, ?, ?, ?)
            """,
            (run_id, conversation_id, user_id, agent_id, correlation_id or run_id,
             parent_run_id, definition, int(depth), now, now),
        )
        conn.commit()
    return run_id


def set_run_result(run_id: str, status: str, result_text: Optional[str] = None,
                   error: Optional[str] = None) -> bool:
    """Finish a subagent run with its result or failure."""
    now = _utc_now()
    with transaction() as conn:
        for table in ("agent_runs", "incognito_runs"):
            cursor = conn.execute(
                f"UPDATE {table} SET status = ?, result_text = COALESCE(?, result_text), "
                "error = ?, updated_at = ? WHERE id = ?",
                (status, result_text, error, now, run_id),
            )
            if cursor.rowcount == 1:
                return True
    return False


def list_subagent_runs(parent_run_id: str, user_id: int) -> List[Dict[str, Any]]:
    columns = ("id, parent_run_id, conversation_id, user_id, agent_id, status, "
               "definition, depth, result_text, error, created_at, updated_at")
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT {columns} FROM agent_runs "
            "WHERE parent_run_id = ? AND user_id = ? "
            f"UNION ALL SELECT {columns} FROM incognito_runs "
            "WHERE parent_run_id = ? AND user_id = ? ORDER BY created_at",
            (parent_run_id, user_id, parent_run_id, user_id),
        ).fetchall()
    return [dict(row) for row in rows]


def count_active_subagents(user_id: int, parent_run_id: Optional[str] = None) -> int:
    clauses = ["user_id = ?", "kind = 'subagent'", "status IN ('queued', 'running')"]
    values: List[Any] = [user_id]
    if parent_run_id:
        clauses.append("parent_run_id = ?")
        values.append(parent_run_id)
    where = " AND ".join(clauses)
    total = 0
    with get_connection() as conn:
        for table in ("agent_runs", "incognito_runs"):
            row = conn.execute(
                f"SELECT COUNT(*) AS total FROM {table} WHERE {where}", values
            ).fetchone()
            total += int(row["total"] if row else 0)
    return total


# ------------------------------------------------------------ run todos
_TODO_STATUSES = {"pending", "in_progress", "done", "cancelled"}


def replace_run_todos(run_id: str, user_id: Optional[int],
                      items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    now = _utc_now()
    with transaction() as conn:
        conn.execute("DELETE FROM agent_run_todos WHERE run_id = ?", (run_id,))
        for index, item in enumerate(items[:20], 1):
            content = str(item.get("content") or "").strip()
            if not content:
                continue
            status = str(item.get("status") or "pending").strip().lower()
            if status not in _TODO_STATUSES:
                status = "pending"
            conn.execute(
                "INSERT INTO agent_run_todos "
                "(id, run_id, user_id, seq, content, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), run_id, user_id, index, content[:500],
                 status, now, now),
            )
    return list_run_todos(run_id, user_id)


def list_run_todos(run_id: str, user_id: Optional[int] = None) -> List[Dict[str, Any]]:
    clause = "AND user_id = ?" if user_id is not None else ""
    values: List[Any] = [run_id]
    if user_id is not None:
        values.append(user_id)
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT seq, content, status, created_at, updated_at "
            f"FROM agent_run_todos WHERE run_id = ? {clause} ORDER BY seq",
            values,
        ).fetchall()
    return [dict(row) for row in rows]


# --------------------------------------------------------- run questions
def create_question(run_id: str, user_id: Optional[int], header: str,
                    prompt: str, options: List[Any], multiple: bool,
                    ttl_seconds: int = 300) -> Dict[str, Any]:
    question_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    expires = now + timedelta(seconds=max(5, min(int(ttl_seconds), 3600)))
    with transaction() as conn:
        conn.execute(
            "INSERT INTO agent_questions "
            "(id, run_id, user_id, header, prompt, options, multiple, status, "
            " created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)",
            (question_id, run_id, user_id, str(header or "")[:120],
             str(prompt or "")[:2000],
             json.dumps(options or [], default=str)[:10000],
             1 if multiple else 0, now.isoformat(), expires.isoformat()),
        )
    return get_question(question_id) or {}


def get_question(question_id: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM agent_questions WHERE id = ?", (question_id,)
        ).fetchone()
    if row is None:
        return None
    item = dict(row)
    try:
        item["options"] = json.loads(item.get("options") or "[]")
    except ValueError:
        item["options"] = []
    item["multiple"] = bool(item.get("multiple"))
    return item


def list_questions(run_id: str, user_id: int,
                   status: Optional[str] = None) -> List[Dict[str, Any]]:
    clauses = ["run_id = ?", "user_id = ?"]
    values: List[Any] = [run_id, user_id]
    if status:
        clauses.append("status = ?")
        values.append(status)
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT id FROM agent_questions WHERE {' AND '.join(clauses)} "
            "ORDER BY created_at",
            values,
        ).fetchall()
    return [item for item in (get_question(row["id"]) for row in rows) if item]


def answer_question(question_id: str, user_id: int,
                    answer: Any) -> Optional[Dict[str, Any]]:
    now = _utc_now()
    payload = answer if isinstance(answer, str) else json.dumps(
        answer, default=str, ensure_ascii=False)
    with transaction() as conn:
        cursor = conn.execute(
            "UPDATE agent_questions SET answer = ?, status = 'answered', "
            "answered_at = ? WHERE id = ? AND user_id = ? AND status = 'pending' "
            "AND expires_at >= ?",
            (payload[:4000], now, question_id, user_id, now),
        )
        if cursor.rowcount != 1:
            return None
    return get_question(question_id)


def expire_questions() -> int:
    now = _utc_now()
    with transaction() as conn:
        cursor = conn.execute(
            "UPDATE agent_questions SET status = 'expired' "
            "WHERE status = 'pending' AND expires_at < ?",
            (now,),
        )
        return int(cursor.rowcount or 0)


def close_question(question_id: str, status: str = "expired") -> bool:
    if status not in {"expired", "cancelled"}:
        return False
    with transaction() as conn:
        cursor = conn.execute(
            "UPDATE agent_questions SET status = ? WHERE id = ? AND status = 'pending'",
            (status, question_id),
        )
        return cursor.rowcount == 1


def update_run(run_id: str, status: str, result_message_id: Optional[str] = None, error: Optional[str] = None) -> bool:
    with get_connection() as conn:
        cursor = conn.execute(
            """
            UPDATE agent_runs SET status = ?, result_message_id = COALESCE(?, result_message_id),
                error = ?, updated_at = ? WHERE id = ?
            """,
            (status, result_message_id, error, _utc_now(), run_id),
        )
        if cursor.rowcount != 1:
            cursor = conn.execute(
                """
                UPDATE incognito_runs SET status = ?, result_message_id = COALESCE(?, result_message_id),
                    error = ?, updated_at = ? WHERE id = ?
                """,
                (status, result_message_id, error, _utc_now(), run_id),
            )
        conn.commit()
        return cursor.rowcount == 1


def set_run_approval(run_id: str, approval_id: Optional[str],
                     status: Optional[str] = None) -> bool:
    """Link a run to its pending approval, or clear the link.

    ``status`` is applied in the same update so readers never see
    ``awaiting_approval`` without the approval id.
    """
    now = _utc_now()
    with transaction() as conn:
        for table in ("agent_runs", "incognito_runs"):
            sets = ["approval_id = ?", "updated_at = ?"]
            values: List[Any] = [approval_id, now]
            if status:
                sets.append("status = ?")
                values.append(status)
            values.append(run_id)
            cursor = conn.execute(
                f"UPDATE {table} SET {', '.join(sets)} WHERE id = ?", values)
            if cursor.rowcount == 1:
                return True
    return False


def list_runs(user_id: int, status: Optional[str] = None,
              limit: int = 50) -> List[Dict[str, Any]]:
    clauses = ["user_id = ?"]
    values: List[Any] = [user_id]
    if status:
        clauses.append("status = ?")
        values.append(status)
    values.append(min(max(int(limit), 1), 200))
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT id, conversation_id, user_id, agent_id, status, input_message_id, "
            f"result_message_id, error, correlation_id, created_at, updated_at "
            f"FROM agent_runs WHERE {' AND '.join(clauses)} "
            "ORDER BY created_at DESC LIMIT ?",
            values,
        ).fetchall()
    return [dict(row) for row in rows]


def mark_interrupted_runs() -> int:
    """Called once at API startup: no queued/running/awaiting run survived."""
    now = _utc_now()
    with transaction() as conn:
        changed = 0
        for table in ("agent_runs", "incognito_runs"):
            conn.execute(
                "UPDATE agent_approvals SET status = 'expired', decided_at = ? "
                "WHERE status = 'pending' AND run_id IN "
                f"(SELECT id FROM {table} WHERE status = 'awaiting_approval')",
                (now,),
            )
            cursor = conn.execute(
                f"UPDATE {table} SET status = 'failed', "
                "error = COALESCE(error, 'interrupted by server restart'), updated_at = ? "
                "WHERE status IN ('queued', 'running', 'awaiting_approval')",
                (now,),
            )
            changed += int(cursor.rowcount or 0)
        return changed


def get_run(run_id: str, user_id: int) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM agent_runs WHERE id = ? AND user_id = ?", (run_id, user_id)).fetchone()
        if not row:
            row = conn.execute(
                "SELECT * FROM incognito_runs WHERE id = ? AND user_id = ?",
                (run_id, user_id),
            ).fetchone()
        return dict(row) if row else None


def store_memory(
    user_id: Optional[int],
    content: str,
    agent_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
    memory_type: str = "long_term",
    metadata: Optional[Dict[str, Any]] = None,
    importance: float = 0.0,
    expires_at: Optional[str] = None,
    device_id: Optional[str] = None,
) -> str:
    memory_id = str(uuid.uuid4())
    with get_connection() as conn:
        if conversation_id and conn.execute(
            "SELECT 1 FROM incognito_conversations WHERE id = ? AND user_id = ?",
            (conversation_id, user_id),
        ).fetchone():
            raise ValueError("Memories cannot be stored for an incognito conversation")
        conn.execute(
            """
            INSERT INTO memories
                (id, user_id, agent_id, conversation_id, memory_type, content,
                 metadata, importance, expires_at, created_at, device_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (memory_id, user_id, agent_id, conversation_id, memory_type, content,
             json.dumps(metadata or {}, default=str), importance, expires_at, _utc_now(), device_id),
        )
        conn.commit()
    return memory_id


def mark_memories_used(memory_ids: List[str]) -> int:
    ids = [str(item) for item in (memory_ids or []) if item]
    if not ids:
        return 0
    now = _utc_now()
    placeholders = ",".join("?" for _ in ids)
    with transaction() as conn:
        cursor = conn.execute(
            f"UPDATE memories SET use_count = COALESCE(use_count, 0) + 1, "
            f"last_used_at = ? WHERE id IN ({placeholders})",
            (now, *ids),
        )
        return int(cursor.rowcount or 0)


def record_memory_feedback(memory_id: str, user_id: int, useful: bool,
                           note: Optional[str] = None) -> bool:
    with transaction() as conn:
        cursor = conn.execute(
            "UPDATE memories SET feedback = ?, feedback_note = ? "
            "WHERE id = ? AND user_id = ?",
            ("useful" if useful else "not_useful", (note or "")[:500], memory_id, user_id),
        )
        return cursor.rowcount == 1


def set_memory_muted(memory_id: str, user_id: int, muted: bool) -> bool:
    with transaction() as conn:
        cursor = conn.execute(
            "UPDATE memories SET feedback = ? WHERE id = ? AND user_id = ?",
            ("muted" if muted else None, memory_id, user_id),
        )
        return cursor.rowcount == 1


def search_memories(
    user_id: Optional[int],
    query: Optional[str] = None,
    limit: int = 10,
    agent_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
    memory_type: Optional[str] = None,
) -> list[Dict[str, Any]]:
    # System-scope memories (user_id NULL) that are tied to a device are only
    # visible to users who currently hold an active grant on that device.
    clauses = [
        "(user_id = ? OR user_id IS NULL)",
        "(expires_at IS NULL OR expires_at > ?)",
        "(device_id IS NULL OR device_id IN ("
        "SELECT device_id FROM user_device_access WHERE user_id = ? AND status = 'active'))",
        "(feedback IS NULL OR feedback != 'muted')",
    ]
    values: list[Any] = [user_id, _utc_now(), user_id]
    if query:
        clauses.append("content LIKE ?")
        values.append(f"%{query}%")
    if agent_id:
        clauses.append("(agent_id = ? OR agent_id IS NULL)")
        values.append(agent_id)
    if conversation_id:
        clauses.append("(conversation_id = ? OR conversation_id IS NULL)")
        values.append(conversation_id)
    if memory_type:
        clauses.append("memory_type = ?")
        values.append(memory_type)
    values.append(min(max(limit, 1), 100))
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM memories WHERE {' AND '.join(clauses)} "
            "ORDER BY importance DESC, created_at DESC LIMIT ?",
            values,
        ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["metadata"] = json.loads(item["metadata"])
            result.append(item)
        return result


def delete_memory(memory_id: str, user_id: int) -> bool:
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM memories WHERE id = ? AND user_id = ?", (memory_id, user_id))
        conn.commit()
        return cursor.rowcount == 1


def compact_memories(user_id: Optional[int], before: Optional[str] = None) -> int:
    with get_connection() as conn:
        cursor = conn.execute(
            """
            DELETE FROM memories
            WHERE (user_id = ? OR user_id IS NULL)
              AND expires_at IS NOT NULL AND expires_at <= ?
            """,
            (user_id, before or _utc_now()),
        )
        conn.commit()
        return cursor.rowcount
