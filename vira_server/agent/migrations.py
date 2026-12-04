"""Owned tables and migrations for the agent module."""

from __future__ import annotations

from vira_server.platform.migrations import Migration
from vira_server.platform.ownership import OwnershipRegistry

MODULE = "agent"
TABLES = (
    "agent_definitions",
    "agent_runs",
    "agent_run_events",
    "agent_messages",
    "agent_todos",
    "agent_questions",
    "agent_schedules",
    "agent_mailbox",
    "workflows",
    "workflow_steps",
    "agent_lessons",
    "agent_prompt_versions",
    "conversations",
    "conversation_messages",
)
MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        module=MODULE,
        version=1,
        name="agent_core",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS agent_definitions (
                agent_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                prompt TEXT NOT NULL,
                mode TEXT NOT NULL DEFAULT 'subagent',
                policy TEXT NOT NULL DEFAULT 'chat',
                max_steps INTEGER NOT NULL DEFAULT 5,
                max_tokens INTEGER,
                model TEXT,
                tools TEXT NOT NULL DEFAULT '[]',
                hidden INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS agent_runs (
                run_id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                conversation_id TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL,
                input TEXT NOT NULL,
                result TEXT NOT NULL DEFAULT '',
                error TEXT NOT NULL DEFAULT '',
                cancel_requested INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS agent_run_events (
                event_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                payload TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS agent_messages (
                message_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS agent_todos (
                todo_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                content TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS agent_questions (
                question_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                header TEXT NOT NULL,
                body TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS agent_schedules (
                schedule_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                agent_id TEXT NOT NULL,
                cron TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                input TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS agent_mailbox (
                message_id TEXT PRIMARY KEY,
                sender_id TEXT NOT NULL,
                recipient_id TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS workflows (
                workflow_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                status TEXT NOT NULL,
                input TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS workflow_steps (
                step_id TEXT PRIMARY KEY,
                workflow_id TEXT NOT NULL,
                step_index INTEGER NOT NULL,
                status TEXT NOT NULL,
                payload TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            )
            """,
        ),
    ),
    Migration(
        module=MODULE,
        version=2,
        name="agent_parity",
        statements=(
            "ALTER TABLE agent_definitions ADD COLUMN strategy TEXT NOT NULL DEFAULT 'react'",
            "ALTER TABLE agent_runs ADD COLUMN parent_run_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE agent_runs ADD COLUMN depth INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE agent_schedules ADD COLUMN last_run_at TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE agent_schedules ADD COLUMN next_run_at TEXT NOT NULL DEFAULT ''",
            """
            CREATE TABLE IF NOT EXISTS agent_lessons (
                lesson_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                agent_id TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS agent_prompt_versions (
                version_id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                prompt TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
        ),
    ),
    Migration(
        module=MODULE,
        version=3,
        name="conversations",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                conversation_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS conversation_messages (
                message_id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
        ),
    ),
)


def register_ownership(registry: OwnershipRegistry) -> None:
    registry.register(MODULE, TABLES)
