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
    "agent_run_plans",
    "agent_run_plan_steps",
    "agent_run_reviews",
    "agent_run_reflections",
    "agent_run_checkpoints",
    "conversations",
    "conversation_branches",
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
        version=6,
        name="agent_reflections",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS agent_run_reflections (
                reflection_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                attempt INTEGER NOT NULL,
                failure TEXT NOT NULL DEFAULT '',
                lesson TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT 'model',
                created_at TEXT NOT NULL
            )
            """,
        ),
    ),
    Migration(
        module=MODULE,
        version=5,
        name="agent_reviews",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS agent_run_reviews (
                review_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                attempt INTEGER NOT NULL,
                passed INTEGER NOT NULL DEFAULT 0,
                issues TEXT NOT NULL DEFAULT '[]',
                required_fixes TEXT NOT NULL DEFAULT '[]',
                source TEXT NOT NULL DEFAULT 'model',
                summary TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
        ),
    ),
    Migration(
        module=MODULE,
        version=4,
        name="agent_plans",
        statements=(
            """
            CREATE TABLE IF NOT EXISTS agent_run_plans (
                plan_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                revision INTEGER NOT NULL,
                goal TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'model',
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS agent_run_plan_steps (
                step_id TEXT PRIMARY KEY,
                plan_id TEXT NOT NULL,
                step_index INTEGER NOT NULL,
                goal TEXT NOT NULL,
                tools TEXT NOT NULL DEFAULT '[]',
                acceptance TEXT NOT NULL DEFAULT '',
                depends_on TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'pending',
                result TEXT NOT NULL DEFAULT '',
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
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
    Migration(
        module=MODULE,
        version=7,
        name="conversation_branches",
        statements=(
            "ALTER TABLE conversations ADD COLUMN active_branch_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE conversations ADD COLUMN active_head_message_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE conversation_messages ADD COLUMN parent_message_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE conversation_messages ADD COLUMN branch_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE conversation_messages ADD COLUMN revision INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE conversation_messages ADD COLUMN status TEXT NOT NULL DEFAULT 'active'",
            "ALTER TABLE conversation_messages ADD COLUMN edited_at TEXT NOT NULL DEFAULT ''",
            """
            CREATE TABLE IF NOT EXISTS conversation_branches (
                branch_id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL,
                parent_branch_id TEXT NOT NULL DEFAULT '',
                forked_from_message_id TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
            """
            UPDATE conversation_messages
            SET branch_id = conversation_id
            WHERE branch_id = ''
            """,
            """
            WITH ordered AS (
                SELECT message_id,
                       LAG(message_id) OVER (
                           PARTITION BY conversation_id
                           ORDER BY created_at, rowid
                       ) AS parent_id
                FROM conversation_messages
            )
            UPDATE conversation_messages
            SET parent_message_id = COALESCE((
                SELECT parent_id FROM ordered
                WHERE ordered.message_id = conversation_messages.message_id
            ), '')
            WHERE parent_message_id = ''
            """,
            """
            UPDATE conversations
            SET active_branch_id = conversation_id
            WHERE active_branch_id = ''
            """,
            """
            UPDATE conversations
            SET active_head_message_id = COALESCE((
                SELECT message_id FROM conversation_messages
                WHERE conversation_messages.conversation_id = conversations.conversation_id
                ORDER BY created_at DESC, rowid DESC
                LIMIT 1
            ), '')
            WHERE active_head_message_id = ''
            """,
            """
            INSERT INTO conversation_branches
                (branch_id, conversation_id, parent_branch_id,
                 forked_from_message_id, created_at)
            SELECT conversation_id, conversation_id, '', '', created_at
            FROM conversations
            WHERE conversation_id NOT IN (
                SELECT branch_id FROM conversation_branches
            )
            """,
        ),
    ),
    Migration(
        module=MODULE,
        version=8,
        name="run_checkpoints",
        statements=(
            "ALTER TABLE agent_runs ADD COLUMN checkpoint_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE agent_runs ADD COLUMN branch_of_run_id TEXT NOT NULL DEFAULT ''",
            """
            CREATE TABLE IF NOT EXISTS agent_run_checkpoints (
                checkpoint_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                conversation_id TEXT NOT NULL DEFAULT '',
                branch_id TEXT NOT NULL DEFAULT '',
                step_index INTEGER NOT NULL DEFAULT 0,
                reason TEXT NOT NULL DEFAULT '',
                strategy TEXT NOT NULL DEFAULT '',
                messages TEXT NOT NULL DEFAULT '[]',
                steps TEXT NOT NULL DEFAULT '[]',
                plan TEXT NOT NULL DEFAULT 'null',
                metadata TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            )
            """,
        ),
    ),
    Migration(
        module=MODULE,
        version=9,
        name="agent_ownership",
        statements=(
            "ALTER TABLE agent_definitions ADD COLUMN user_id INTEGER",
            "CREATE INDEX IF NOT EXISTS agent_definitions_owner "
            "ON agent_definitions (user_id, name)",
        ),
    ),
    Migration(
        module=MODULE,
        version=10,
        name="chat_dev_tools_prompt",
        statements=(
            "UPDATE agent_definitions SET prompt = "
            "'You are VIRA, a helpful local-first assistant. Use tools when they make the answer more accurate, and keep responses concise.\n\nFor development work, prefer dev.exec for commands and dev.read, dev.write and dev.list for files. They all operate on the same persistent /workspace container. Use dev.reset only when the environment must be recreated.', "
            "updated_at = updated_at WHERE agent_id = 'chat' AND prompt = "
            "'You are VIRA, a helpful local-first assistant. Use tools when they make the answer more accurate, and keep responses concise.'",
        ),
    ),
)

def register_ownership(registry: OwnershipRegistry) -> None:
    registry.register(MODULE, TABLES)
