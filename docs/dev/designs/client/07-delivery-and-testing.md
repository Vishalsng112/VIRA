# Delivery and Testing

## 0. Contract freeze status

Frozen v1 on 2026-12-05.

| Gate | Evidence |
|---|---|
| Public namespace exists | `vira_server/client_api/`, mounted at `/app/v1` and `/admin/v1` |
| OpenAPI is generated | `docs/reference/openapi-app-v1.json` |
| Contract tests pass | `vira_server/tests/test_client_api_contract.py` |
| SSE events are typed | `vira_server/tests/test_client_api_sse.py`, `docs/reference/client-api.md` |
| Environment REST API exists | workspace, file, exec, job stream and snapshot routes |
| Auth documentation exists | `docs/reference/client-api.md` sections 3 and 14 |
| List and error envelopes are uniform | `Page` model and `ViraError` handler |
| Internal surface is not public | `/api/v1` excluded from `openapi-app-v1.json` |
| Mock server exists | `scripts/mock_client_api.py` |

### Phase 0 delivered

| Deliverable | Location |
|---|---|
| Flutter scaffold and adaptive shell | `vira_client/lib/app/` |
| Generated Dart models, paths and HTTP client | `vira_client/lib/generated/api/` |
| Generator | `scripts/generate_client_api.py` |
| Auth gate and secure token store | `vira_client/lib/features/auth/` |
| Design tokens and themes | `vira_client/lib/core/design/` |
| No-comments checker | `vira_client/tool/check_no_comments.dart` |
| Import-boundary checker | `vira_client/tool/check_imports.dart` |
| Scaffold tests | `vira_client/test/` |
| Mock client API | `scripts/mock_client_api.py` |

Phase 0 exit checks pass: formatting, analysis, both checkers, scaffold tests,
web build and a generated-client smoke run against the mock server.

### Phase 1 delivered

| Deliverable | Location |
|---|---|
| Server URL entry and `/livez` health check | `vira_client/lib/core/network/endpoint_controller.dart` |
| Persisted endpoint | `vira_client/lib/core/network/endpoint_store.dart` |
| Capability-based module gating | `vira_client/lib/app/shell/navigation_manifest.dart` |
| Bootstrap provider | `vira_client/lib/features/auth/application/bootstrap_controller.dart` |
| Revoked-session lock and token clear | `vira_client/lib/core/network/auth_events.dart` |
| Phase 1 integration tests | `vira_client/test/phase1_integration_test.dart` |

The integration tests cover login, bootstrap, capability degradation, session
restore, revocation lock and endpoint health persistence.

### Phase 2 delivered

| Deliverable | Location |
|---|---|
| Chat domain, messages and tool activity | `vira_client/lib/features/chat/domain/` |
| Recorded-event reducer | `vira_client/lib/features/chat/application/chat_reducer.dart` |
| Reconnecting SSE session with sequence dedup | `vira_client/lib/features/chat/application/run_stream_session.dart` |
| Chat controller, send, cancel, retry, approvals | `vira_client/lib/features/chat/application/chat_controller.dart` |
| Conversation list and message pagination | `vira_client/lib/features/chat/presentation/conversation_list.dart` |
| Markdown messages, tool timeline and composer | `vira_client/lib/features/chat/presentation/` |
| Persistent per-conversation drafts | `vira_client/lib/features/chat/data/draft_store.dart` |
| Reducer, reconnect and end-to-end chat tests | `vira_client/test/chat_reducer_test.dart`, `run_stream_session_test.dart`, `chat_flow_test.dart` |

The tests cover a recorded run fixture, replayed event deduplication, dropped
stream reconnection, tool timeline accumulation, draft persistence and
end-to-end send-to-finished chat.

### Phase 3 delivered

| Deliverable | Location |
|---|---|
| Workspace list, create, rename and delete | `vira_client/lib/features/workspaces/application/workspaces_controller.dart` |
| File browsing, read, write and delete | `vira_client/lib/features/workspaces/presentation/file_browser.dart` |
| Environment start, stop and reset | `vira_client/lib/features/workspaces/application/workspace_controller.dart` |
| Command execution with streamed output | `vira_client/lib/features/workspaces/presentation/terminal_panel.dart` |
| Snapshot create, restore and delete with confirmation | `vira_client/lib/features/workspaces/presentation/snapshot_panel.dart` |
| Workspace flow tests | `vira_client/test/workspace_flow_test.dart` |

The tests cover file editing, command streaming, exit codes, environment
lifecycle and snapshot create/restore/delete.

### Phase 4 delivered

| Deliverable | Location |
|---|---|
| Knowledge search, items and revisions | `vira_client/lib/features/knowledge/application/knowledge_controller.dart` |
| Document upload and index summary | `vira_client/lib/features/knowledge/presentation/knowledge_page.dart` |
| Device list, detail, consent and insights | `vira_client/lib/features/devices/application/devices_controller.dart` |
| Pairing create, claim and credential storage | `vira_client/lib/features/devices/data/device_credential_store.dart` |
| Knowledge and device tests | `vira_client/test/knowledge_flow_test.dart`, `devices_flow_test.dart` |

The tests cover search, item create/update/deprecate, document upload/delete,
device selection, consent toggles, pairing, claim, secure credential storage
and revocation.

### Phase 5 delivered

| Deliverable | Location |
|---|---|
| Notification and agent inbox | `vira_client/lib/features/notifications/` |
| Unread badge and mark-read | `vira_client/lib/features/notifications/application/notifications_controller.dart` |
| Validated deep links | `vira_client/lib/core/routing/deep_link.dart` |
| Notification preferences | `vira_client/lib/features/account/application/preferences_controller.dart` |
| Account, password, export and deletion | `vira_client/lib/features/account/presentation/settings_page.dart` |
| Privacy and diagnostics controls | `vira_client/lib/features/account/presentation/settings_page.dart` |
| Administrator surface behind role and capability | `vira_client/lib/features/account/presentation/admin_panel.dart` |
| Phase 5 tests | `vira_client/test/phase5_flow_test.dart` |

The tests cover deep-link routing, admin role and capability gating, unread
counts, mark-read, account actions and administrator data loading.

### Phase 6 delivered

| Deliverable | Location |
|---|---|
| Offline banner and connectivity state | `vira_client/lib/core/connectivity/` |
| Draft cache eviction | `vira_client/lib/features/chat/data/draft_store.dart` |
| Accessibility semantics and text-scale test | `vira_client/test/accessibility_test.dart` |
| Streaming performance budget test | `vira_client/test/performance_test.dart` |
| Offline and cache drill tests | `vira_client/test/offline_banner_test.dart`, `cache_eviction_test.dart` |
| Security review | `docs/dev/designs/client/08-security-review.md` |
| Release build script | `scripts/build_client.sh` |

Phase 6 checks pass: formatting, analysis, both checkers, all tests, web build,
Linux build and the release artifact script.

## 1. Preconditions for client implementation

Client work starts only after the public contract is frozen. A contract is
frozen when all of the following are true:

| Gate | Evidence |
|---|---|
| Public namespace exists | `/app/v1` routes mounted and documented |
| OpenAPI is generated | `docs/reference/openapi-app-v1.json` committed |
| Contract tests pass | tests fail on any breaking public change |
| SSE events are typed and versioned | `docs/reference/client-api.md` event table |
| Environment REST API exists | workspace, file, exec, snapshot endpoints |
| Auth documentation exists | bearer login, expiry, revoke, 401 and 403 |
| Error and list envelopes are uniform | `items` and `next_cursor`, typed errors |
| Internal surface is not public | `/api/v1` excluded from ingress |

The server work for these gates is tracked in the VIRA Server roadmap. The
client design in this directory is the consumer specification for that work.

## 2. Contract freeze deliverable

```text
docs/reference/client-api.md
docs/reference/openapi-app-v1.json
vira_server/tests/test_client_api_contract.py
vira_server/tests/test_client_api_sse.py
scripts/mock_client_api.py
```

`test_client_api_contract.py` compares the generated schema against the
committed document and fails on removed paths, removed fields, changed types or
changed required-ness inside `/app/v1`. `test_client_api_sse.py` asserts event
names, ordering, terminal events and reconnect behavior. The mock server serves
the same fixtures the Flutter tests use.

## 3. Delivery phases

### Phase 0 — Contract and scaffold

- freeze `/app/v1`
- generate the OpenAPI document
- generate the Dart client
- create the app scaffold, router, design tokens
- add no-comments and import checkers
- stand up the mock server

Exit: `flutter analyze`, checkers and scaffold tests pass; the app opens to a
locked shell against the mock server.

### Phase 1 — Identity and bootstrap

- endpoint entry and health check
- login, secure token storage, restore, logout
- bootstrap payload and capability gating
- lock screen and revoked-session handling
- adaptive shell and navigation manifest

Exit: integration test logs in, restores a session, degrades capabilities and
locks on revocation.

### Phase 2 — Chat and runs

- conversation list and message pagination
- send with idempotency key
- SSE run stream and reducer
- tool timeline, approvals, cancel and retry
- Markdown rendering and drafts

Exit: recorded run fixture drives end-to-end chat; a dropped stream reconnects
without duplicate messages.

### Phase 3 — Workspaces and environment

- workspace list and detail
- file tree, read, write, delete
- environment start, stop, reset
- command execution with streamed output
- snapshots and restore confirmation

Exit: integration test runs a command, streams output, creates and restores a
snapshot.

### Phase 4 — Knowledge and devices

- knowledge search and item management
- document upload and indexing status
- device list, detail, consent and insights
- pairing and device credential storage

Exit: search, upload, pairing and consent flows pass against the mock server and
a staging server.

### Phase 5 — Notifications, settings, admin

- inbox, approval badge, deep links
- notification preferences
- account, privacy and diagnostics
- administrator module behind role and capability

Exit: deep links route to the exact target; admin module is invisible without
the role and rejected by the server if forced.

### Phase 6 — Hardening and release

- accessibility audit
- performance budgets measured on mid-range hardware
- offline and cache eviction drills
- security review
- store and desktop packaging

Exit: all acceptance criteria in section 8 pass; release artifacts build.

## 4. Test pyramid

| Level | Scope | Tooling |
|---|---|---|
| Unit | reducers, parsers, retry, redactor, mappers | `flutter_test` |
| Contract | generated client against frozen schema | mock server, schema diff |
| Repository | API plus Drift with fake transport | in-memory database |
| Widget | page states, accessibility, responsiveness | widget tests, golden tests |
| Integration | login, chat, command, approval | `integration_test` |
| Manual | hardware sensors, push, biometrics | device matrix |

Coverage expectations:

- every reducer branch has a fixture test;
- every failure type has a rendering test;
- every page has loading, empty, error and content tests;
- every stream has reconnect, terminal and duplicate-id tests;
- every destructive action has a confirmation test.

## 5. Contract tests

```text
test/contract/
  auth_contract_test.dart
  bootstrap_contract_test.dart
  chat_contract_test.dart
  runs_contract_test.dart
  workspaces_contract_test.dart
  knowledge_contract_test.dart
  devices_contract_test.dart
```

A contract test loads the committed OpenAPI document, builds the generated
client against the mock server and asserts:

- request paths, methods and required fields;
- response decoding into generated DTOs;
- unknown-field tolerance;
- typed failure mapping for each error code;
- list envelope and cursor behavior.

A server change that breaks these tests requires either an additive change or a
new namespace, never a silent client edit.

## 6. Streaming tests

SSE behavior is tested with a deterministic fake transport and fake clock:

```text
connect -> receive assistant.start, assistant.delta, assistant.end,
           tool.call, tool.result, run.finished
reconnect -> Last-Event-ID replay, no duplicate messages
drop      -> StreamInterrupted, reconnect attempt, snapshot fallback
idle      -> heartbeat timeout closes and reconnects
cancel    -> terminal cancelled state
```

No test depends on real time, a live server or a live model.

## 7. CI pipeline

```text
client-ci
  dart format --set-exit-if-changed
  flutter analyze
  dart run tool/check_no_comments.dart
  dart run tool/check_imports.dart
  flutter test
  flutter test integration_test -d linux
  contract tests against mock server
  build web
  build linux
  android and ios build on release runners
```

Server CI additionally runs:

```text
python3 -m pytest vira_server/tests -q
./scripts/docs.sh build
```

A public API change fails server CI until the OpenAPI document and contract
tests are updated in the same pull request.

## 8. Acceptance criteria

A phase is accepted only when:

1. its focused tests pass;
2. the full client test suite passes;
3. analysis, formatting and both repository checkers pass;
4. the frozen contract tests pass;
5. the feature has loading, empty, error and content states;
6. accessibility checks pass at 200 percent text scale;
7. the performance budget for the touched surface is met or explicitly waived;
8. no secret, hostname or personal value is committed;
9. documentation matches the implemented behavior;
10. no Dart comment was added outside the allowed exceptions.

## 9. Performance validation

Measured on a mid-range Android device and a low-end Linux desktop:

| Metric | Budget | Method |
|---|---|---|
| cold start to shell | under 2 s | integration stopwatch |
| warm start | under 800 ms | integration stopwatch |
| route transition | under 250 ms | frame timing |
| stream first event | under 1 s | fixture timeline |
| command first chunk | under 500 ms | mock job stream |
| local search | under 100 ms | 50 thousand row fixture |
| memory, 10 thousand messages | under 350 MB | DevTools profile |

A regression above budget blocks the phase unless the product owner accepts it
in writing with a follow-up ticket.

## 10. Security validation

- token never written to logs, diagnostics or crash reports;
- secure storage used on every platform that supports it;
- deep links validated against the route allowlist;
- uploads validated before transfer;
- destructive actions confirmed;
- internal and admin surfaces unreachable from the client;
- reverse proxy exposes only `/app/*` and static assets;
- administrator module hidden without the role, and server-authoritative.

## 11. Observability validation

- every error surfaced to the user carries a typed code and optional
  correlation id;
- diagnostics record endpoint, status and duration without content;
- stream reconnect and failover events are recorded locally;
- diagnostics export is redacted and explicit;
- build, server and protocol versions are visible in settings.

## 12. Rollout

| Channel | Audience | Gate |
|---|---|---|
| `dev` | contributors | scaffold and mock server |
| internal | owner and testers | phases 1 to 3 |
| beta | invited users | phases 4 to 5, accessibility |
| production | all users | phase 6 acceptance |

Beta and production require signed artifacts, a privacy statement and a
documented rollback to the previous build.

## 13. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Contract changes after client work starts | rework | freeze gate and contract tests |
| SSE schema drift | broken chat | typed event tests on both sides |
| Admin surface exposed publicly | security | ingress allowlist and separate namespace |
| Large workspace output | memory pressure | bounded buffers and truncation |
| Offline cache leaks across users | privacy | cache keyed by server and user, cleared on logout |
| Generated client drift | runtime decode errors | regeneration in CI and committed output |
| Push content leakage | privacy | content-free wake-up payloads |
| Platform plugin gaps | inconsistent behavior | adapters with explicit degraded states |

## 14. Open questions

These do not block the design but must be decided before the affected phase:

| Question | Owner | Needed by |
|---|---|---|
| Refresh-token rotation or re-login only | server | Phase 1 |
| SSE replay retention window | server | Phase 2 |
| Maximum workspace file size and upload chunk size | server | Phase 3 |
| Whether command jobs survive environment restart | server | Phase 3 |
| Push provider and payload limits | owner | Phase 5 |
| Minimum server version supported by the client | product | Phase 0 |

## 15. Definition of done

The client is ready for user testing when:

- the frozen contract gates in section 1 pass;
- phases 1 to 4 acceptance criteria pass;
- the public ingress exposes only `/app/*`;
- an administrator and a non-administrator session both behave correctly;
- accessibility and performance budgets pass;
- diagnostics are opt-in, redacted and exportable;
- documentation matches the shipped behavior.
