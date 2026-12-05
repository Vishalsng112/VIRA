# High-Level Design

## 1. System context

```mermaid
flowchart LR
    User[User] -->|touch, keyboard, screen reader| UI[Flutter client]
    UI -->|HTTPS JSON and SSE| AppAPI[VIRA /app/v1 client API]
    UI -->|optional content-free push| Push[Push relay]
    Push -->|wake-up| UI
    AppAPI --> Services[VIRA application services]
    Services --> Internal[internal /api/v1]
    Services --> Admin[/admin/v1]
    UI -->|local cache and drafts| Local[(Drift SQLite)]
    UI -->|tokens and device keys| Secure[(Platform secure storage)]
    UI -->|plain settings| Prefs[(Shared preferences)]
```

The client is a single Flutter application for Android, iOS/iPadOS, Linux and
web. It is a presentation and orchestration layer. It holds no authoritative
business state: every durable server fact is fetched from `/app/v1` and cached
locally for speed and offline reading. When local and server disagree, the
server wins.

The client never calls the internal tool, provider, operations or plugin
surface. The only server contract it knows is `/app/v1`, and the only
administrator contract it knows is `/admin/v1` behind an administrator role.

## 2. Architectural style

The client is a **layered, feature-modular application**.

```text
presentation   widgets, pages, controllers, view state
      |
application    use cases, orchestration, cache policy
      |
domain         entities, value objects, failures, repository interfaces
      |
data           repository implementations, API client, Drift, secure storage
```

Dependencies point downward only. A widget may depend on a controller; a
controller may depend on a use case or repository interface; a repository
implementation may depend on the generated API client and local stores. Nothing
in `domain` imports Flutter, HTTP or database code, which keeps business rules
testable without a widget tree.

Above the layers sits a small `core` package: design system, routing,
localization, logging, connectivity and shared primitives. `core` has no
feature knowledge.

## 3. Feature modules

Each product area is a feature package under `lib/features/<feature>/`:

```text
features/
  onboarding/
  auth/
  shell/
  chat/
  runs/
  approvals/
  workspaces/
  environment/
  knowledge/
  devices/
  inbox/
  notifications/
  settings/
  account/
  admin/
```

A feature owns exactly four internal layers:

```text
features/<feature>/
  data/           DTO mapping, repository implementations, local tables
  domain/         entities, repository interfaces, failures
  application/    controllers, notifiers, use cases
  presentation/   pages, widgets, route entry
  <feature>.dart  public barrel: routes and one provider entry point
```

Rules:

- a feature imports its own layers freely;
- a feature may import `core` freely;
- a feature may import another feature only through its public barrel;
- no feature imports another feature's `data`, `domain` or `application`
  internals;
- shared behavior that two features need moves to `core`, not to a third
  feature.

This makes a feature removable by deleting its directory and its two
registration lines, and addable without editing unrelated feature code.

## 4. Runtime composition

```mermaid
sequenceDiagram
    participant Main
    participant Bootstrap
    participant Auth
    participant Router
    participant Shell
    Main->>Bootstrap: load settings, secure token, endpoints
    Bootstrap->>Auth: validate token via /app/v1/auth/me
    alt token valid
        Auth-->>Bootstrap: user, roles
        Bootstrap->>Bootstrap: GET /app/v1/bootstrap
        Bootstrap-->>Router: ready session
        Router->>Shell: open requested deep link or home
    else token missing or invalid
        Auth-->>Bootstrap: unauthenticated
        Bootstrap-->>Router: locked
        Router->>Router: open onboarding
    end
```

Startup is deterministic and has explicit states:

```text
starting -> unauthenticated -> authenticating -> bootstrapping -> ready
                                                              -> degraded
                                                              -> locked
```

`degraded` means the session is valid but one or more capabilities or endpoints
failed. The app opens, marks the affected features unavailable and offers retry.
`locked` means the token was revoked or the user was disabled; cached content is
readable only after the lock screen is passed.

The composition root is `lib/bootstrap/`. It constructs the dependency graph
once and provides it to the widget tree. There are no mutable global singletons
for business objects; only platform plugins that require it use a singleton
adapter.

## 5. Navigation and shell

Navigation uses `go_router` with typed routes. Routes are data, not strings:

```text
/onboarding
/lock
/chat
/chat/:conversationId
/runs/:runId
/approvals
/workspaces
/workspaces/:workspaceId
/workspaces/:workspaceId/files
/workspaces/:workspaceId/terminal
/knowledge
/devices
/devices/:deviceId
/inbox
/settings
/admin
```

The responsive shell has three presentations:

| Width | Presentation |
|---|---|
| under 600 | bottom navigation with five primary destinations |
| 600 to 1024 | navigation rail with labels |
| over 1024 | extended rail plus optional detail pane |

The shell is generated from a module manifest. A module declares its id, label,
icon, route, capability requirement and role requirement. Adding a module adds a
navigation entry; removing it removes the entry. The manifest is the only place
that knows the set of top-level destinations.

Deep links are parsed into typed route objects, validated against an allowlist
of paths and parameter types, and rejected if they target a capability the
current session does not have.

## 6. State management

State is held by Riverpod providers and notifiers.

```text
sessionProvider              current user, roles, token state
bootstrapProvider            capabilities, agents, workspaces, models
endpointProvider             ordered endpoints and health
connectivityProvider         online, offline, degraded
feature providers            scoped to a route or feature
```

Rules:

- server state lives in `AsyncNotifier`-style providers keyed by identity;
- transient UI state lives in `StateNotifier` or local widget state;
- no provider holds another provider's mutable state;
- providers are disposed with their route family unless explicitly app-scoped;
- a notifier exposes immutable state and one method per intent;
- streaming state is a reducer over typed events, not ad-hoc mutation.

The chat reducer is the clearest example:

```text
ChatState
  messages: ordered list keyed by server message id
  activeRunId: String?
  streamState: idle | connecting | streaming | reconnecting | finished | failed
  pendingApproval: Approval?

apply(event):
  assistant.start   -> insert or open assistant message
  assistant.delta   -> append text to open message
  tool.call         -> append timeline entry
  tool.result       -> complete matching timeline entry
  approval.required -> set pendingApproval
  run.finished      -> close stream, reconcile final message
  run.failed        -> close stream, mark failure
```

Reducers make streaming deterministic and testable with recorded event fixtures.

## 7. Data flow

### 7.1 Authenticated request

```text
page -> controller -> repository -> generated ApiClient
     -> auth interceptor adds bearer token
     -> endpoint selector picks a healthy base URL
     -> retry policy wraps idempotent reads
     -> JSON decoded into generated DTO
     -> DTO mapped to domain entity
     -> repository caches entity
     -> controller emits new state
     -> page rebuilds
```

### 7.2 Streaming chat

```text
page -> ChatController.send(text)
     -> repository.sendMessage(idempotencyKey)
     <- message_id, run_id, stream_url
     -> StreamRepository.open(run_id)
     -> SseParser emits typed RunEvent
     -> ChatReducer folds events into ChatState
     -> page renders progressively
     -> terminal event closes the subscription
```

If the stream drops, the client reconnects with `Last-Event-ID` while the
server supports replay; otherwise it reloads `GET /app/v1/runs/{id}` and resumes
from the snapshot. Terminal state always wins over buffered partial state.

### 7.3 Workspace command

```text
page -> TerminalController.run(command)
     -> EnvironmentRepository.exec(...)
     <- job_id
     -> StreamRepository.openJob(job_id)
     -> SseParser emits stdout, stderr, done
     -> TerminalState accumulates bounded output
     -> done closes stream and records exit code
```

Output is buffered with a hard byte ceiling. When the ceiling is reached the
client keeps the head and tail, marks the transcript truncated and continues to
consume terminal events.

### 7.4 Offline read and replay

```text
read:   repository returns cached entity immediately, refreshes in background
write:  repository always calls the server; on transport failure it reports a
        typed offline failure and does not silently pretend success
queue:  only actions explicitly designed as idempotent and queued are persisted
```

Offline mode is a read cache and draft store, not a distributed database. The
client never invents server ids and never replays a mutating call that the
server might have already committed unless the call carries an idempotency key.

## 8. Local persistence

| Store | Technology | Contents | Lifetime |
|---|---|---|---|
| Secure storage | `flutter_secure_storage` | bearer token, device credential, TLS pin | until logout or revoke |
| Cache database | Drift/SQLite | conversations, messages, runs, workspaces, knowledge, devices | bounded, evictable |
| Preferences | `shared_preferences` | theme, text scale, endpoint list, feature toggles | until reset |
| Drafts | Drift/SQLite | unsent messages, note edits, command history | per conversation, bounded |
| Diagnostics | Drift/SQLite | redacted request metadata and errors | opt-in, bounded, exportable |

The cache database is keyed by `(server_id, user_id, entity_id)` so switching
servers or users never leaks one account's cache into another. Signing out
clears volatile caches and keeps only what the user explicitly chose to keep.

## 9. Connectivity and endpoint selection

The client supports multiple base URLs per server, for example LAN, VPN and
public tunnel. The endpoint selector:

1. orders endpoints by last known success and configured priority;
2. probes with a short timeout in parallel on cold start;
3. pins the first healthy endpoint for the session;
4. fails over on transport errors and `5xx`, never on `4xx` business errors;
5. applies exponential backoff with jitter and honors `Retry-After`.

Connectivity states are `online`, `degraded`, `offline`. The UI reflects the
state globally and per feature. No screen renders a blank failure when cached
data exists; it shows stale content with an explicit stale marker.

## 10. Error handling

Every failure is mapped to a typed domain failure before it reaches a widget:

```text
AuthRequired        -> lock screen
AuthForbidden       -> permission message
ValidationFailure   -> field errors
NotFound            -> empty state
Conflict            -> reconcile and retry prompt
RateLimited         -> countdown from Retry-After
ServerUnavailable   -> retry with backoff
StreamInterrupted   -> reconnect or reload snapshot
CapabilityMissing   -> feature disabled state
UploadTooLarge      -> pre-flight rejection
```

Widgets never inspect HTTP status codes or raw error strings. They switch on the
domain failure type and produce localized messages. Technical detail is
available only in diagnostics.

## 11. Design system and responsiveness

The design system is a `core/design` package:

```text
design/
  tokens/        color, spacing, radius, typography, elevation
  components/    buttons, inputs, cards, sheets, empty states, skeletons
  motion/        durations, curves, reduced-motion policy
  layout/        breakpoints, adaptive scaffolds
```

Rules:

- features use design-system components, not raw Material widgets for shared
  surfaces;
- colors and spacing come from tokens, never from literals in widgets;
- every screen has loading, empty, error and content states;
- every screen is verified at phone, tablet and desktop widths;
- text scale to 200 percent is part of the visual test matrix;
- light and dark themes are both first-class.

## 12. Security boundary

```mermaid
flowchart TB
    subgraph Public
        Client[Flutter client]
    end
    subgraph ClientAPI[/app/v1]
        Authz[server authorization]
    end
    subgraph Internal
        Tools[/api/v1/tools]
        Ops[/api/v1/operations]
        Providers[/api/v1/llm]
        Admin[/admin/v1]
    end
    Client -->|bearer token| ClientAPI
    Client -->|admin role only| Admin
    Client -. never .-> Tools
    Client -. never .-> Ops
    Client -. never .-> Providers
```

Client-side checks are user-experience guards only. The server enforces every
authorization decision. The client hides administrator modules from non-admins
but assumes the server will reject unauthorized calls regardless.

Tokens live only in secure storage. Web builds avoid long-lived tokens in
`localStorage`. Diagnostics never record request bodies, tool arguments, file
contents or credentials.

## 13. Scalability

Scalability here means the client stays maintainable and fast as the server
grows, not that it serves many tenants.

| Pressure | Response |
|---|---|
| More endpoints | frozen OpenAPI, generated client, contract tests |
| More features | feature packages, manifest registration, no shell edits |
| More data | cursor pagination, bounded caches, incremental updates |
| More stream volume | reducers, batched rebuilds, bounded buffers |
| More platforms | adaptive layout, platform adapters behind interfaces |
| More contributors | dependency guardrails, one public barrel per feature |
| More releases | additive API evolution, capability flags, feature gating |

No list endpoint is loaded unbounded. No cache grows without eviction. No
feature reaches into another feature's internals. No hand-written DTO survives
when the OpenAPI contract can generate it.

## 14. Architectural invariants

The following are non-negotiable and are checked in review and CI:

1. The client calls only `/app/v1` and, for administrators, `/admin/v1`.
2. `domain` has no Flutter, HTTP or database dependency.
3. Features import other features only through their public barrel.
4. DTOs and the API client are generated from the frozen OpenAPI document.
5. Every network call has a timeout, a typed failure and a retry policy.
6. Every stream has a terminal state and a reconnect strategy.
7. Every screen has loading, empty, error and content states.
8. Every cache is scoped by server and user and has an eviction policy.
9. No source comment is used to compensate for an unclear name or type.
10. Secrets never appear in logs, analytics, diagnostics exports or source.

## 15. Document map

| Concern | Document |
|---|---|
| Requirements | [01-functional-requirements.md](01-functional-requirements.md), [02-non-functional-requirements.md](02-non-functional-requirements.md) |
| API contract | [03-api-design.md](03-api-design.md) |
| Class-level design | [05-low-level-design.md](05-low-level-design.md) |
| Package layout | [06-flutter-code-structure.md](06-flutter-code-structure.md) |
| Delivery and tests | [07-delivery-and-testing.md](07-delivery-and-testing.md) |
