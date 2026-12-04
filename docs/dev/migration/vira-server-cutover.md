# VIRA Server migration and cutover

This document covers the final migration from the legacy `vira` package to
`vira_server`. The legacy package remains installed until the compatibility
window closes.

## Importer

The importer lives in `vira_server/cli/migration.py` and supports legacy SQLite
files and PostgreSQL DSNs as sources.

Dry run:

```bash
python -m vira_server migrate --source data/vira.sqlite3 --config config.yaml --dry-run --report migration-report.json
```

Apply:

```bash
python -m vira_server migrate --source data/vira.sqlite3 --config config.yaml --report migration-report.json
```

PostgreSQL examples:

```bash
python -m vira_server migrate --source postgresql://user:pass@host/vira --config config.yaml --report migration-report.json
```

The report lists every table with:

- `source`
- `target`
- `source_rows`
- `imported_rows`
- `status`
- `detail`

Missing source tables are reported as `missing`. Failed table copies are
reported as `failed`, and the CLI exits non-zero.

## Mapped data

The importer maps:

- users, sessions and auth audit
- organizations, members, households, household members and notebooks
- devices, device events and device consents
- knowledge items, documents and chunks
- conversations, messages, runs and run events
- workspaces and storage object metadata
- LLM usage
- generated artifacts
- plugins and MCP servers
- notifications

Migrated device credentials are placeholders. Devices must re-pair after the
cutover, and the importer records this as a warning.

## Dual-run procedure

1. Copy the legacy database and application data to a staging host.
2. Run the importer with `--dry-run` and confirm the row-count report.
3. Run the importer without `--dry-run`.
4. Start the legacy server against the copied database and the new server
   against the imported database.
5. Compare representative API responses for identity, devices, knowledge,
   conversations and notifications.
6. Keep the legacy server read-only while the comparison runs.

## Rollback

Use the existing operations backup API before importing:

```bash
curl -X POST "$VIRA_URL/api/v1/operations/backups"
```

If the imported server fails validation, restore the pre-import backup:

```bash
curl -X POST "$VIRA_URL/api/v1/operations/backups/$BACKUP_ID/restore-live"
```

The automated rollback test is
`vira_server/tests/test_migration_cutover.py::MigrationCutoverTests::test_backup_rollback_restores_pre_import_state`.

## Container command

The new image already starts the new server:

```dockerfile
CMD ["python", "-m", "vira_server", "api"]
```

## Compatibility release

Publishing the compatibility release and tagging it are owner-only actions. The
release must contain both packages, keep `vira.sdk` and plugin import paths
stable, and keep `vira_server` as the default server. Remove the legacy package
only after the compatibility window and the platform validation gates in
`AGENTS.md` complete.
