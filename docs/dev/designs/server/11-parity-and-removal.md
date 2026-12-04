# Parity And Legacy Removal

Status: Step 14 hardening

The new implementation lives in `vira_server`. The legacy `vira` package remains
the default server until parity gates pass. Both packages must not be mixed at
runtime.

## Current parity

| Area | New implementation | Legacy `vira` | Removal blocker |
|---|---|---|---|
| Core contracts | present | present | none |
| Platform runtime | lifecycle, events, state, scheduler, health | richer process integration | port remaining platform services |
| Identity | setup, login, sessions, organizations, households | admin lifecycle, recovery, broader routes | port admin and recovery flows |
| Knowledge | lexical search, memory, RAG, revisions | embeddings, consolidation, broader API | port embeddings and consolidation |
| Devices | registration, consent, ingestion, commands, rollups | sensors, FCM, access providers, richer insights | port platform collectors and delivery |
| Tools | Pydantic registry, executor, policy, audit, Echo/Now | larger pack catalogue and MCP | port MCP and remaining packs |
| Agent | definitions, runs, events, cancellation, resume, schedules, subagents | broader native loop and profiles | port profile loading and tool schemas |
| Integrations | Echo, OpenAI-compatible, Ollama, plugins, generated, notifications | live plugin manager and delivery | port plugin loading and live provider validation |
| Execution | workspace, process sandbox, local/S3 storage | Bubblewrap isolation and richer file tools | port OS-level sandbox and file API |
| Operations | jobs, leases, outbox, backups, alerts, worker | full retention and operational UI | port maintenance and UI integration |
| API | versioned contract snapshot | broader legacy surface | complete route parity |
| CLI | health and mode dispatcher | doctor, setup check, migration | port CLI commands |
| SDK | stable contracts | current plugin SDK | keep paths stable during replacement |
| Web | no new assets | current console | reuse assets after API parity |

## Hardening evidence

- API path snapshot: `vira_server/tests/contracts/api_paths.json`
- Worker lease recovery: `test_expired_lease_is_reclaimed`
- Backup restore boot: `test_restored_database_boots`
- Container modes: API, CLI and worker
- Multi-platform image build: amd64 and arm64
- Live OpenAI-compatible, S3 and Bubblewrap tests are environment-gated and skip
  when credentials or host capabilities are absent

## Removal gates

Do not remove `vira` until all gates pass:

1. API route snapshot covers every route used by the web client and Flutter app.
2. Identity admin, recovery and organization flows pass parity tests.
3. Knowledge embeddings, consolidation and document APIs pass parity tests.
4. Device collectors, access providers and push delivery pass parity tests.
5. Tool packs and MCP servers pass contract tests.
6. Agent profiles, real provider execution and schedules pass end-to-end tests.
7. Plugin loading and generated artifact execution pass approval tests.
8. Bubblewrap and S3 backends pass live environment tests.
9. Worker crash recovery, outbox retry and backup restore pass container tests.
10. The complete container image passes Linux amd64, Linux arm64, macOS Docker
    and Windows Docker smoke tests.

## Replacement sequence

1. Run the full legacy and new test suites.
2. Build and publish a release candidate image from `vira_server`.
3. Run the old and new servers against copies of the same data.
4. Compare API responses and persisted state.
5. Switch the default Docker command to `python -m vira_server api`.
6. Keep the legacy package for one release behind an explicit image tag.
7. Remove `vira` only after the compatibility window closes.
8. Keep `vira.sdk` and plugin import paths stable through the removal window.

## Rollback

The old image tag and `vira` package remain deployable until the compatibility
window closes. Database restore is tested before removal.

## Non-goals

- no big-bang removal
- no mixed runtime imports
- no data migration without a restore test
- no public SDK break during the replacement release
