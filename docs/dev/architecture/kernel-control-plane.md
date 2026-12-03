# Kernel control plane

Status: graph conformance, epochs and manifest quotas implemented.

The control plane owns component contracts and lifecycle. It does not know what
a tool, agent or route does; it validates that the component graph is legal and
then starts, drains, stops and reports components.

## Graph conformance

Before any component starts, the supervisor validates the whole registry:

| Rule | Failure |
|---|---|
| Unique capability ownership | `duplicate_capability` |
| Unique route prefix per component | `route_collision` |
| Declared requirement versions are offered | `version_mismatch` |
| Required dependencies exist | `MissingDependency` |
| Dependency graph is acyclic | `DependencyCycle` |

Version expressions are intentionally small because capability versions are
integers: `*`, `1`, `==1`, `>=1`, `<2` and comma-separated combinations such as
`>=1,<2`.

Inspect the live graph without starting anything:

```text
GET /api/v1/kernel/conformance
```

The response is `{ "ok": true|false, "findings": [...] }`. A failed check also
raises `ConformanceError` from `start_all()` / `start_component()`, so a broken
graph never partially starts.

## Lifecycle and epochs

```text
discovered -> validated -> starting -> running -> draining -> stopped
                         \-> failed -> quarantined
```

Every start or restart increments the component epoch. The epoch is exposed to
the component in `ComponentContext.epoch`, reported by
`GET /api/v1/kernel/components`, and included in supervisor health. In-flight
work from an older epoch can finish while the new instance serves new work.

## Quotas

`Manifest.quotas.max_tasks` is applied when the supervisor creates the
component's cancellation scope. The supervisor-wide `max_tasks_per_component`
is the fallback when a manifest does not declare a limit.

## Control API

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/kernel/health` | Host and component health |
| `GET /api/v1/kernel/components` | Manifests, states, epochs, health |
| `GET /api/v1/kernel/components/{id}` | One component |
| `GET /api/v1/kernel/capabilities` | Capability owners |
| `GET /api/v1/kernel/conformance` | Graph findings |
| `GET /api/v1/kernel/operations` | Desired-state operation journal |
| `POST /api/v1/kernel/operations/{id}/rollback` | Roll back an operation |

## Tests

```bash
python3 -m pytest vira/tests/platform/test_kernel_conformance.py -q
python3 -m pytest vira/tests/platform/test_kernel_supervisor.py -q
python3 -m pytest vira/tests/platform/test_sdk_conformance.py -q
```

## Next maturity work

- Event-contract compatibility is still owned by the event plane's contract
  registry rather than the component graph.
- Generic update transactions are component-owned today; a future slice can
  make `update_component()` validate and swap a new instance generically.
