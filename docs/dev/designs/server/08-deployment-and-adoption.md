# Deployment and Adoption

Status: proposed

## Container contract

One image supports all modes:

```text
vira-server:latest
  entrypoint: python
  default cmd: -m vira.api
```

| Mode | Command | Purpose |
|---|---|---|
| API | `python -m vira_server api` | HTTP, SSE, in-process modules |
| Worker | `python -m vira_server worker` | jobs, retention, backups, rollups |
| CLI | `python -m vira_server <command>` | doctor, setup check, migration |

## Image requirements

- multi-arch: `linux/amd64`, `linux/arm64`;
- non-root runtime user;
- writable paths limited to mounted volumes;
- application code mounted read-only where the runtime permits;
- no build toolchain in the final image;
- healthcheck uses the public health endpoint;
- SIGTERM triggers graceful shutdown;
- no host path is required for the default startup.

## Volumes

| Volume | Contents |
|---|---|
| `/data` | database, checkpoints, logs and runtime state |
| `/workspaces` | user workspaces |
| `/storage` | object storage backend |
| `/config` | read-only configuration and secrets |

Rules:

- images never contain user data;
- volume ownership matches the runtime UID/GID;
- backups cover `/data` and configured storage roots;
- paths are configurable and normalized at startup.

## Platform behavior

| Capability | Linux container | macOS container | Windows container |
|---|---|---|---|
| API, agents, tools | supported | supported | supported |
| SQLite | supported | supported | supported |
| PostgreSQL | supported | supported | supported |
| workspace files | supported | supported | supported |
| Bubblewrap sandbox | supported | unavailable | unavailable |
| host sensors | supported when mounted | limited | limited |
| FCM push | supported | supported | supported |

Unsupported capabilities return a typed unavailable result. They never fail
silently or fall back to unsafe host execution.

## Configuration

Configuration order:

1. defaults;
2. `config.yaml`;
3. environment variables;
4. mounted secret files.

Rules:

- secrets are never committed;
- unknown keys fail validation outside development;
- configuration is immutable after startup;
- reload requires a new process;
- all paths are container paths in deployment examples.

## Startup sequence

```text
load config -> configure logging -> open database -> run migrations
-> construct modules -> start components -> bind HTTP -> healthy
```

Shutdown:

```text
stop accepting requests -> drain runs -> stop components -> close database
```

## Health

| Endpoint | Meaning |
|---|---|
| `/livez` | process is alive |
| `/api/v1/system/health` | components and dependencies are healthy |
| `/api/v1/system/metrics` | operational metrics |

Readiness is false while migrations or required components are starting.

## Database modes

| Mode | Use case | Constraints |
|---|---|---|
| SQLite | single-node local-first default | one writer, no horizontal API scale |
| PostgreSQL | shared or larger deployment | migrations before traffic, connection pool |

Module-owned tables and migrations remain the same in both modes.

## Backup and restore

- backup includes the database and configured artifact roots;
- restore is tested into a fresh container;
- a restore never requires editing source code;
- schema migrations are applied on startup;
- backup metadata includes server version and schema version.

## Adoption path

The current tree already has the target top-level areas. Adoption is a set of
behaviour-preserving refactors, not a rewrite.

### Step 1: contracts

- add or complete `contracts.py` for each module;
- move public types out of private modules;
- add import tests for public and private boundaries.

### Step 2: composition

- keep one composition root in `vira_server/api/kernel_host.py`;
- construct module services explicitly;
- remove module-level I/O from import time.

### Step 3: persistence ownership

- inventory every table by owning module;
- remove cross-module SQL joins;
- add module repositories and migration ownership.

### Step 4: comments and naming

- remove inline comments while simplifying code;
- rename prohibited files;
- enforce the naming rules in the refactor guard.

### Step 5: container acceptance

- build multi-arch image;
- run first-run, chat, tool call and backup flows in the container;
- verify SIGTERM, health and volume persistence;
- run on Linux, macOS Docker and Windows Docker.

## Acceptance gate

Adoption is complete when:

- the module graph is acyclic and strict;
- every public operation uses a typed contract;
- no prohibited file name remains;
- no inline comments remain in application code;
- all tests pass in a fresh virtual environment;
- container smoke tests pass on the reference platforms;
- the API contract test passes;
- the documentation matches the shipped behavior.

## Non-goals

- no microservice split;
- no mandatory cloud dependency;
- no silent fallback from unsupported host features;
- no data migration that requires a second server.
