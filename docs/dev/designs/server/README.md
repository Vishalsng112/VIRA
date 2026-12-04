# VIRA Server Redesign

Status: proposed
Audience: server contributors, maintainers and integrators
Scope: the Python server, its public API, storage, runtime, SDK and container deployment

This is a fresh target design, not a description of the current implementation.
Nothing in this folder is shipped until the corresponding code and tests exist.

## Why redesign

The repository has completed a structural rebase and a consolidation pass, but
the server still carries historical naming, mixed responsibilities and too many
small modules with overlapping roles. A contributor cannot reliably answer:

- which module owns a capability;
- which layer may call which other layer;
- where a new feature belongs;
- which file is the public contract and which file is an implementation detail.

This design fixes those questions before more code is added.

## Architecture in one paragraph

VIRA Server is a **modular monolith**. One Python process runs the API, kernel,
agents, tools, knowledge, devices and operations modules. Modules communicate
through explicit in-process contracts, never through each other's database
tables or private modules. The same container image can run the API, the worker
or a one-shot CLI command. SQLite is the default local store; PostgreSQL is the
optional shared store. The server is local-first: user data, credentials,
memory and audit stay on the operator's machine unless the operator configures
an external service.

## Document map

| Document | Purpose |
|---|---|
| [Functional requirements](01-functional-requirements.md) | actors, capabilities and user journeys |
| [Non-functional requirements](02-non-functional-requirements.md) | security, portability, reliability and performance budgets |
| [High-level design](03-high-level-design.md) | module boundaries, runtime topology and primary flows |
| [Components](04-components.md) | ownership and contracts for every server module |
| [Low-level design](05-low-level-design.md) | internal module structure and implementation rules |
| [API design](06-api-design.md) | HTTP conventions, resource groups and compatibility |
| [Naming and code rules](07-naming-and-code-rules.md) | package, file, symbol and comment policy |
| [Deployment and adoption](08-deployment-and-adoption.md) | container contract, configuration and migration path |

## Core principles

1. **One deployable unit.** The server is a single modular monolith, not a
   microservice fleet.
2. **One owner per capability.** A module owns its data, policies and public
   contracts. Other modules use the contract, not the implementation.
3. **Explicit dependency direction.** Imports follow the order in the high-level
   design. A lower layer never imports a higher layer.
4. **In-process boundaries.** Cross-module calls are typed Python calls or
   events. Module boundaries do not become HTTP calls inside the server.
5. **Container first.** Every supported platform is reached through the same
   OCI image. Host-specific capabilities degrade explicitly, never silently.
6. **Local first.** The default deployment must work offline with a local
   database, local files and no cloud account.
7. **Readable code.** Names carry meaning. A new contributor should find the
   owner module without searching the whole repository.
8. **No comment-driven architecture.** Code is made clear by naming,
   decomposition and typed contracts. Comments are not used to explain unclear
   code.

## Assumptions

- The primary runtime is Linux containers on amd64 and arm64.
- macOS and Windows run the same container through Docker Desktop or an
  equivalent OCI runtime.
- SQLite is the single-node default. PostgreSQL is used for shared or larger
  deployments.
- The API, worker and CLI use the same image and configuration loader.
- Host-only features such as Bubblewrap are optional capabilities with a
  documented degraded mode.
- Existing public SDK paths remain stable for one release after adoption.

## Non-goals

- No microservices, service mesh or distributed transactions.
- No public API rewrite without a versioned migration.
- No hosted account system.
- No feature delivery in this design phase.
- No claim that the current tree already matches every target rule.
