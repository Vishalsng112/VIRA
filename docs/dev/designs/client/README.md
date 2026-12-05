# VIRA Client System Design

Status: design baseline for implementation. The v1 contract is frozen; see
[`docs/reference/client-api.md`](../../../reference/client-api.md) and
[`openapi-app-v1.json`](../../../reference/openapi-app-v1.json).

This directory replaces the older family-notes design with a client design that
matches the current VIRA Server contract. The client is a Flutter application
for Android, iOS/iPadOS, Linux and web. It talks only to the public
`/app/v1` client API and never to the server's internal `/api/v1` surface.

## Documents

| Document | Contents |
|---|---|
| [01-functional-requirements.md](01-functional-requirements.md) | Product scope, personas, complete feature requirements |
| [02-non-functional-requirements.md](02-non-functional-requirements.md) | Performance, security, offline, scalability, accessibility, testing |
| [03-api-design.md](03-api-design.md) | Public `/app/v1` API, SSE, DTOs, errors, pagination, versioning |
| [04-high-level-design.md](04-high-level-design.md) | Architecture, modules, data flow, state, caching, connectivity |
| [05-low-level-design.md](05-low-level-design.md) | Class-level design, repositories, controllers, database, SSE, retries |
| [06-flutter-code-structure.md](06-flutter-code-structure.md) | Package layout, feature template, dependency rules, code generation |
| [07-delivery-and-testing.md](07-delivery-and-testing.md) | Delivery phases, test pyramid, contract freeze, acceptance |
| [08-security-review.md](08-security-review.md) | Security checklist, controls, known gaps |

## Product scope

VIRA Client is the primary user application for a self-hosted VIRA server. It
provides:

- onboarding and secure session handling;
- chat with one or more agents, streaming runs, tool activity and approvals;
- persistent workspace development environments with files and terminal;
- knowledge and document retrieval;
- device companion status, controls, telemetry and insights;
- notifications, agent inbox and pending approvals;
- account, privacy, connection and appearance settings;
- an administrator surface for server operations.

## Non-goals for v1

- VIRA Cloud and multi-tenant SaaS;
- family notebooks, checklists and reminders from the older design, because the
  server has no corresponding public contract yet;
- real-time collaborative editing;
- public sharing links;
- offline execution of agent runs or terminal commands;
- a second admin API. Admin features use `/admin/v1` and are available only to
  users with the administrator role.

## Architectural decisions

| Decision | Choice |
|---|---|
| Public API | `/app/v1`, backend-for-frontend over application services |
| Internal API | `/api/v1`, never exposed to the public client |
| Admin API | `/admin/v1`, administrator-only |
| Auth | Bearer session token; cookie only for the bundled web console |
| Streaming | Server-Sent Events with typed event names and sequence numbers |
| State | Riverpod notifiers and providers |
| Navigation | `go_router` with typed route objects |
| API client | Generated from the frozen OpenAPI document |
| Local storage | Drift/SQLite for cache, drafts and pending operations |
| Secrets | `flutter_secure_storage` only |
| Files | Multipart upload with resumable chunk interface |
| Code comments | None. Intent is expressed by names, types, tests and ADRs |

## Scalability principles

- one feature package owns its data, domain and presentation layers;
- no cross-feature imports outside public feature interfaces;
- generated API client and DTOs, never hand-written copies;
- cursor pagination and incremental cache updates;
- lazy feature registration and route-level code splitting;
- no global singleton business objects;
- isolates for Markdown, diff, image and large-response processing;
- bounded caches with explicit eviction;
- additive API evolution inside `/app/v1`.
