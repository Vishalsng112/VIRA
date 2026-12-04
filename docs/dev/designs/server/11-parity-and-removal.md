# Parity And Legacy Removal

Status: complete — compatibility release validation pending

`vira_server` is the only server package. The legacy `vira` package has been
removed, and `vira_server` has no imports from it.

## Removal record

- Steps 1-15 of the VIRA Server roadmap completed.
- SQLite and PostgreSQL importers, dry-run reporting and rollback tests exist in
  `vira_server/cli/migration.py` and `vira_server/tests/test_migration_cutover.py`.
- The API, CLI, worker and web console run from `vira_server`.
- Docker builds use the root `deploy/Dockerfile` with `CMD ["python", "-m",
  "vira_server", "api"]`.
- `deploy/compose.yaml` runs the worker as `python -m vira_server worker`.
- The legacy test suite, package and migration-era documentation were removed on
  explicit owner instruction.

## Remaining release gates

These are owner actions and do not block development:

- publish the compatibility release and tag;
- validate Linux amd64/arm64, macOS Docker and Windows Docker;
- attach migration and rollback notes to the release.

## Rollback

Rollback uses the pre-import database backup and the previous container image.
The importer never modifies the source database.

## Non-goals

- keeping a permanent compatibility package after the release window;
- mixing legacy and new modules in one process.
