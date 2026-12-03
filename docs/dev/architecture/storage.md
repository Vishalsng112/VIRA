# State and storage

Status: canonical storage contract (schema version 26).

VIRA uses SQLite for a local install and PostgreSQL as an optional production
backend. Both backends must expose the same tables and columns.

## One schema path

- `vira/identity/auth/schema.py` owns the **SQLite baseline**: users, sessions, audit,
  conversations, messages, runs, definitions and outbox tables.
- `vira/identity/auth/migrations.py` owns every later change. The baseline itself is
  migration `000`; later tables and columns are numbered migrations.
- `database.init_db()` no longer creates tables directly. It prepares legacy
  session state, applies migrations and seeds event schemas.
- `vira/identity/auth/postgres_schema.sql` is the complete PostgreSQL schema. Idempotent
  `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` statements bring existing
  PostgreSQL installs forward.
- Domain stores do not own DDL. Household and notebook tables are migration
  `026`.

## Adding a schema change

1. Add a numbered migration in `vira/identity/auth/migrations.py`.
2. Update `vira/identity/auth/postgres_schema.sql` with the column/table and an idempotent
   `ALTER` when needed.
3. Do **not** edit `vira/identity/auth/schema.py` for new features; it is the frozen
   baseline.
4. Run the storage tests. They fail when SQLite, the upgraded path or
   PostgreSQL columns drift.

```bash
python3 -m pytest vira/tests/identity/test_storage_migrations.py -q
```

## Version and verification

`schema_version()` returns the highest applied migration. It is included in
`GET /api/v1/system/health` and in backup drill reports. A restore whose schema
version differs from the live database fails the drill.

```bash
python3 scripts/backup_drill.py
```

## Rules

- Migrations are forward-only; never rewrite an applied migration.
- Every new table needs an owning component, an index for its access path and
  a row in the parity test.
- Cross-user data keeps `user_id`/`organization_id` columns and foreign keys.
- Never store secrets in plain text; see the security documentation.
