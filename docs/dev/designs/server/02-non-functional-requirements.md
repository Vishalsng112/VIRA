# Non-Functional Requirements

Status: proposed

Budgets are initial engineering targets, not marketing guarantees. They are
reviewed with the benchmark and evaluation suites.

## Security and privacy

| ID | Requirement |
|---|---|
| NFR-SEC-01 | The default bind address is localhost-only. |
| NFR-SEC-02 | Secrets, tokens and credentials never appear in logs or audit payloads. |
| NFR-SEC-03 | Passwords use a memory-hard hash; session and device tokens are hashed at rest. |
| NFR-SEC-04 | Every protected action is authorized by a typed principal and policy decision. |
| NFR-SEC-05 | Destructive tools require an explicit approval or a persistent grant. |
| NFR-SEC-06 | Tool output is redacted before it is stored, streamed or audited. |
| NFR-SEC-07 | The container runs as a non-root user with a read-only application layer. |
| NFR-SEC-08 | User data export and deletion cover every module that owns user data. |
| NFR-SEC-09 | Private network addresses are rejected by outbound URL tools unless explicitly allowed. |
| NFR-SEC-10 | Audit records are append-only from the application's perspective. |

## Portability and container behavior

| ID | Requirement |
|---|---|
| NFR-PORT-01 | One OCI image supports Linux amd64 and arm64. |
| NFR-PORT-02 | macOS and Windows run the same image through an OCI-compatible runtime. |
| NFR-PORT-03 | Paths, signals, file permissions and time zones are container-safe. |
| NFR-PORT-04 | Host-only features are capability-gated and report a typed degraded mode. |
| NFR-PORT-05 | The image exposes liveness and readiness endpoints. |
| NFR-PORT-06 | SIGTERM triggers graceful shutdown with a bounded deadline. |
| NFR-PORT-07 | Persistent data lives under explicit volume roots, never in the image layer. |
| NFR-PORT-08 | Configuration comes from files, environment variables and mounted secrets. |

## Performance

| ID | Requirement |
|---|---|
| NFR-PERF-01 | Health and liveness endpoints respond within 100 ms at p95 on a 2-vCPU host. |
| NFR-PERF-02 | A cached read API responds within 250 ms at p95 on the reference host. |
| NFR-PERF-03 | Event ingestion validates and persists a batch without unbounded memory growth. |
| NFR-PERF-04 | Tool execution has per-call and per-run timeouts. |
| NFR-PERF-05 | Search returns a bounded candidate set and never streams the whole store. |
| NFR-PERF-06 | The API and worker start within 10 seconds on a warm image. |
| NFR-PERF-07 | Long-running work does not block the event loop. |

## Reliability

| ID | Requirement |
|---|---|
| NFR-REL-01 | Runs, jobs, schedules and workflow steps are durable across restart. |
| NFR-REL-02 | Writes that publish events use an outbox or equivalent atomic handoff. |
| NFR-REL-03 | Retries are bounded and idempotent where a retry is allowed. |
| NFR-REL-04 | A failed optional integration does not take down the API process. |
| NFR-REL-05 | Backups can be restored into a fresh container. |
| NFR-REL-06 | Corrupt or expired credentials fail closed. |
| NFR-REL-07 | The worker can be restarted without duplicating completed jobs. |

## Scalability

| ID | Requirement |
|---|---|
| NFR-SCL-01 | Single-node SQLite is the default and must remain simple. |
| NFR-SCL-02 | PostgreSQL mode supports multiple API and worker processes. |
| NFR-SCL-03 | Worker concurrency is configurable and bounded. |
| NFR-SCL-04 | Event subscribers have bounded queues and explicit drop policies. |
| NFR-SCL-05 | Module boundaries do not require a network hop to scale. |
| NFR-SCL-06 | Database migrations are forward-only and safe to run before startup traffic. |

## Observability

| ID | Requirement |
|---|---|
| NFR-OBS-01 | Logs are structured and include correlation and run identifiers. |
| NFR-OBS-02 | Metrics cover requests, runs, tools, events, jobs and storage. |
| NFR-OBS-03 | Health reports component state without exposing secrets. |
| NFR-OBS-04 | Audit records identify actor, action, resource and decision. |
| NFR-OBS-05 | Tracing spans can be enabled for API, tool and agent paths. |
| NFR-OBS-06 | Operational alerts identify the failing component and a safe next action. |

## Maintainability

| ID | Requirement |
|---|---|
| NFR-MNT-01 | Top-level packages have one owner and one responsibility. |
| NFR-MNT-02 | Cross-module imports use public contracts, never private modules. |
| NFR-MNT-03 | The package dependency graph is acyclic and enforced in CI. |
| NFR-MNT-04 | File and symbol names are unambiguous without their parent directory. |
| NFR-MNT-05 | No inline comments explain unclear code; code is simplified instead. |
| NFR-MNT-06 | Every public contract has a focused test. |
| NFR-MNT-07 | A feature change touches one owning module plus its contract consumers. |

## Compatibility

| ID | Requirement |
|---|---|
| NFR-COM-01 | HTTP APIs are versioned under `/api/v1` until a new major version exists. |
| NFR-COM-02 | Existing SDK and plugin imports remain stable for one release after adoption. |
| NFR-COM-03 | Database migrations preserve existing user data. |
| NFR-COM-04 | Configuration keys have documented defaults and migration paths. |
| NFR-COM-05 | Deprecated behavior has a removal date and a compatibility shim. |

## Accessibility and usability

| ID | Requirement |
|---|---|
| NFR-UX-01 | The console shell declares language, landmarks and a meaningful title. |
| NFR-UX-02 | Keyboard focus is visible and reduced-motion preferences are respected. |
| NFR-UX-03 | Error messages state the failed operation and the next safe action. |
| NFR-UX-04 | Destructive actions require confirmation and show their scope. |
| NFR-UX-05 | The first-run setup works without an external account. |

## Testing and evaluation

| ID | Requirement |
|---|---|
| NFR-TST-01 | Unit, contract, integration and end-to-end tests run in CI. |
| NFR-TST-02 | Module contracts have conformance tests. |
| NFR-TST-03 | The tool benchmark runs offline and deterministically. |
| NFR-TST-04 | The agent evaluation is model-free and repeatable. |
| NFR-TST-05 | Container smoke tests cover startup, health, shutdown and persistence. |
| NFR-TST-06 | A fresh virtual environment can run the full suite. |

## Reference host

The initial budgets target:

- 2 vCPU
- 4 GB RAM
- SSD storage
- Linux container runtime
- Ollama or an external LLM reachable over the network

Larger deployments may tune budgets without changing module boundaries.
