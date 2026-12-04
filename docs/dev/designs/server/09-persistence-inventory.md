# Persistence Inventory

Status: Step 3 scaffold

Every table has exactly one owning module. A module may create, migrate and
query its own tables. Other modules use the owning module's public service.

## Ownership

| Module | Tables |
|---|---|
| `platform` | `schema_migrations` |
| `identity` | `users`, `sessions`, `auth_audit`, `organizations`, `organization_members`, `households`, `household_members`, `notebooks` |
| `security` | `approvals`, `grants`, `policy_rules` |
| `knowledge` | `knowledge_items`, `knowledge_revisions`, `memories`, `rag_documents`, `rag_chunks`, `embedding_index` |
| `execution` | `workspaces`, `sandboxes`, `sandbox_jobs`, `storage_objects` |
| `devices` | `devices`, `device_events`, `device_consents`, `device_commands`, `push_tokens`, `insight_rollups` |
| `tools` | `tool_calls`, `mcp_servers` |
| `integrations` | `plugin_registry`, `generated_artifacts`, `llm_usage`, `notifications`, `update_metadata` |
| `agent` | `agent_definitions`, `agent_runs`, `agent_run_events`, `agent_messages`, `agent_todos`, `agent_questions`, `agent_schedules`, `agent_mailbox`, `workflows`, `workflow_steps` |
| `operations` | `jobs`, `job_leases`, `outbox_events`, `alerts`, `backup_records` |
| `evaluation` | none |
| `api` | none |
| `cli` | none |

## Rules

- A repository is bound to one module and a tuple of owned tables.
- `RepositoryScope` rejects access to a table owned by another module.
- A module never writes another module's table.
- Cross-module references use opaque IDs and public service calls.
- Cross-module SQL joins are prohibited.
- A migration belongs to exactly one module.
- Migration versions are monotonic within a module.
- The runner records `(module, version)` in `schema_migrations`.
- A failed migration transaction is not recorded.
- SQLite and PostgreSQL use the same module migrations.
- `schema_migrations` is owned by `platform` and created by the runner.

## Database modes

| Mode | Default | Use |
|---|---|---|
| SQLite | yes | single-node local-first deployment |
| PostgreSQL | no | shared or horizontally scaled deployment |

The database URL is loaded from `ServerSettings.database_url`. When empty, the
server uses `data_dir/vira-server.sqlite3`.

## Module migration scaffold

Each data-owning module exposes:

```text
vira_server/<module>/migrations.py
  MODULE
  TABLES
  MIGRATIONS
  register_ownership(registry)
```

`identity`, `security`, `knowledge`, `devices`, `tools`, `agent`,
`integrations`, `execution` and `operations` now have concrete migrations. The
`platform` migration history table and all data-owning modules are in place.

## Verification

`vira_server/tests/test_persistence.py` covers:

- transaction commit and rollback
- migration application and idempotency
- failed migration rollback
- table ownership and duplicate ownership
- cross-module repository rejection
- unique table inventory
- SQLite database creation from settings
