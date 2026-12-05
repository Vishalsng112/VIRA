# Non-Functional Requirements

## 1. Quality attributes

| Attribute | Requirement |
|---|---|
| Performance | Fast launch, responsive navigation, bounded memory, streamed chat |
| Reliability | Recover from network loss, server restart, stream interruption and app termination |
| Security | Secure tokens, least privilege, redacted diagnostics, TLS validation |
| Privacy | Local-first cache, explicit collection consent, no hidden telemetry |
| Scalability | Feature isolation, generated contracts, pagination, bounded caches |
| Maintainability | No comments, small files, typed boundaries, code generation |
| Accessibility | Screen readers, keyboard, text scaling, contrast |
| Portability | Android, iOS/iPadOS, Linux and web from one codebase |
| Observability | Correlation IDs, structured errors, local diagnostics |
| Evolvability | Additive `/app/v1` changes and generated clients |

## 2. Performance budgets

| Metric | Budget |
|---|---|
| Cold start to interactive shell | under 2 seconds on a mid-range phone with a valid session |
| Warm start | under 800 milliseconds |
| Route transition | under 250 milliseconds |
| Scroll frame budget | under 16 milliseconds on a mid-range Android device |
| Chat first visible stream event | under 1 second after server acceptance |
| Command stream first chunk | under 500 milliseconds after job start |
| API request timeout | 30 seconds default, 120 seconds for uploads and long commands |
| Local search response | under 100 milliseconds for 50 thousand cached rows |
| Memory ceiling | under 350 MB for a conversation with 10 thousand cached messages |
| Image thumbnail size | under 256 KB per list item |
| Cache database size | default 1 GB with explicit eviction |

Streaming updates are batched by frame. Token deltas never rebuild the whole
conversation tree.

## 3. Reliability and recovery

| ID | Requirement |
|---|---|
| NFR-REL-01 | Every network call has a timeout, typed failure and bounded retry policy. |
| NFR-REL-02 | Only idempotent reads and explicitly idempotent writes retry automatically. |
| NFR-REL-03 | SSE reconnects with `Last-Event-ID` when the server supports replay; otherwise it reloads the run snapshot. |
| NFR-REL-04 | A dropped stream never duplicates messages. Message identity is the server message ID. |
| NFR-REL-05 | App termination never leaves a corrupt local database; Drift transactions are atomic. |
| NFR-REL-06 | Server restart during a run shows a recoverable interrupted state. |
| NFR-REL-07 | Endpoint failover uses exponential backoff and respects `Retry-After`. |
| NFR-REL-08 | Sync and uploads continue when the app returns to foreground. |
| NFR-REL-09 | A failed cache migration falls back to a fresh cache without deleting credentials. |
| NFR-REL-10 | Partial tool output remains visible after a stream failure. |

## 4. Security

| ID | Requirement |
|---|---|
| NFR-SEC-01 | Tokens and device credentials live only in platform secure storage. |
| NFR-SEC-02 | Logs never contain tokens, cookies, passwords, provider keys, file contents or tool arguments marked secret. |
| NFR-SEC-03 | TLS certificates are validated. Pinning is optional and configured per endpoint. |
| NFR-SEC-04 | Bearer tokens are sent only to the configured public client API base URL. |
| NFR-SEC-05 | The client never calls internal `/api/v1`, `/admin/v1` without the admin role, or generic tool execution endpoints. |
| NFR-SEC-06 | The app locks on session revocation and offers cache clearing. |
| NFR-SEC-07 | Clipboard copy for sensitive content requires explicit user action. |
| NFR-SEC-08 | Screenshot protection is enabled for approval and secret-display screens where the platform supports it. |
| NFR-SEC-09 | Deep links are validated against an allowlist of routes and parameters. |
| NFR-SEC-10 | File uploads validate size, type and server-issued limits before transfer. |
| NFR-SEC-11 | Web builds do not persist bearer tokens in `localStorage`; they use the same short-lived session policy and a secure cookie where available. |
| NFR-SEC-12 | Administrator actions require a fresh confirmation and server-side authorization. |

## 5. Privacy

| ID | Requirement |
|---|---|
| NFR-PRIV-01 | Analytics and crash reporting are opt-in and redacted. |
| NFR-PRIV-02 | No advertising identifiers, contacts, screenshots or keystrokes are collected. |
| NFR-PRIV-03 | Device collection has per-signal consent and a visible off switch. |
| NFR-PRIV-04 | Cache clearing and account deletion are complete and explained. |
| NFR-PRIV-05 | Local diagnostics are exportable only by explicit user action. |
| NFR-PRIV-06 | Content-free push payloads are preferred; visible content is built locally. |

## 6. Scalability

| ID | Requirement |
|---|---|
| NFR-SCALE-01 | Features are isolated packages with no circular dependencies. |
| NFR-SCALE-02 | Lists use cursor pagination and never load unbounded data. |
| NFR-SCALE-03 | Local caches are bounded by row count and byte size. |
| NFR-SCALE-04 | Large JSON, Markdown and file parsing runs outside the UI isolate. |
| NFR-SCALE-05 | Conversation and terminal streams use backpressure and bounded buffering. |
| NFR-SCALE-06 | API DTOs and clients are generated from the frozen OpenAPI document. |
| NFR-SCALE-07 | New features register through a module manifest without editing the shell. |
| NFR-SCALE-08 | Routes and feature modules are loaded lazily where the platform supports deferred loading. |
| NFR-SCALE-09 | State is scoped to a provider family or controller and disposed with its route. |
| NFR-SCALE-10 | Background work is cancellable and tied to application lifecycle. |

## 7. Maintainability and code quality

| ID | Requirement |
|---|---|
| NFR-MAINT-01 | No code comments. `//`, `///`, `/* */` and `TODO` are forbidden in Dart source. |
| NFR-MAINT-02 | Names, types, tests and architecture decision records carry intent instead of comments. |
| NFR-MAINT-03 | Files stay under 300 lines where practical; widgets are split by responsibility. |
| NFR-MAINT-04 | Public feature interfaces are small and documented in the design, not in code comments. |
| NFR-MAINT-05 | Static analysis is clean with the repository lint set. |
| NFR-MAINT-06 | Generated files are never edited by hand. |
| NFR-MAINT-07 | Business logic is testable without Flutter widgets. |
| NFR-MAINT-08 | API errors are mapped to typed domain failures. |
| NFR-MAINT-09 | Deprecated APIs remain additive for at least one minor release. |
| NFR-MAINT-10 | Every new dependency requires a written justification in the delivery record. |

## 8. Accessibility

| ID | Requirement |
|---|---|
| NFR-A11Y-01 | WCAG 2.1 AA contrast ratios. |
| NFR-A11Y-02 | Every control has a semantic label and focus state. |
| NFR-A11Y-03 | Text scale up to 200 percent remains usable. |
| NFR-A11Y-04 | Desktop and web support full keyboard navigation. |
| NFR-A11Y-05 | Reduced-motion preference disables non-essential animations. |
| NFR-A11Y-06 | Streaming text is announced in bounded chunks, not per token. |

## 9. Compatibility

| ID | Requirement |
|---|---|
| NFR-COMP-01 | Android 10 and newer. |
| NFR-COMP-02 | iOS and iPadOS 16 and newer. |
| NFR-COMP-03 | Linux desktop distributions with Flutter support. |
| NFR-COMP-04 | Modern Chromium, Firefox and Safari for web. |
| NFR-COMP-05 | Responsive layouts for phone, tablet, desktop and web. |
| NFR-COMP-06 | Server protocol version negotiation during bootstrap. |
| NFR-COMP-07 | Graceful feature degradation when a server capability or endpoint is missing. |

## 10. Observability

| ID | Requirement |
|---|---|
| NFR-OBS-01 | Every API response and SSE event carries a correlation ID where available. |
| NFR-OBS-02 | Errors show a user message, a typed code and an optional diagnostics detail. |
| NFR-OBS-03 | Local diagnostics record request duration, status and endpoint without content. |
| NFR-OBS-04 | Stream reconnect, retry and failover events are recorded locally. |
| NFR-OBS-05 | Crash reporting is opt-in and content-redacted. |
| NFR-OBS-06 | Build and server versions are visible in settings. |

## 11. Testing

| ID | Requirement |
|---|---|
| NFR-TEST-01 | Unit tests for every controller, repository, reducer and parser. |
| NFR-TEST-02 | Contract tests against the frozen OpenAPI document. |
| NFR-TEST-03 | Widget tests for every feature's critical states. |
| NFR-TEST-04 | Integration tests for login, chat stream, workspace command and approval flows. |
| NFR-TEST-05 | Golden tests for the design system and responsive layouts. |
| NFR-TEST-06 | A mock `/app/v1` server runs in CI and local development. |
| NFR-TEST-07 | No test depends on a live LLM, a real device or a public network. |
| NFR-TEST-08 | Streaming and retry logic is tested with deterministic fake clocks. |

## 12. API evolution

| ID | Requirement |
|---|---|
| NFR-API-01 | `/app/v1` is additive; removed fields require a new major namespace. |
| NFR-API-02 | The client tolerates unknown response fields. |
| NFR-API-03 | The client fails closed on unknown required enum values. |
| NFR-API-04 | The frozen OpenAPI document is the single source for generated DTOs. |
| NFR-API-05 | Server capability flags drive conditional UI. |
| NFR-API-06 | Admin and internal server APIs are not part of the client contract. |
