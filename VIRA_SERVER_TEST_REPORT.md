# VIRA Server — Container Verification Report

- **Date:** 2026-12-05
- **Status:** Re-verified on a clean container at `5fdc329`; original verified pass retained below
- **Base commit for the latest re-verification:** `5fdc329` (`fix: resolve whitebox audit findings`)
- **Image:** `vira-bb:5fdc329`, built from `deploy/Dockerfile`
- **Runtime:** Docker 29.9.1, host networking, host Ollama, Docker socket mounted for sandbox execution
- **Database:** fresh SQLite volumes
- **Black-box driver:** `347` checks total (`299` baseline + `21` deep + `27` targeted boundary checks)
- **Result:** **347 WORKS, 0 NOT_WORKS, 0 ERROR**

---

## 1. Executive summary

All **19 defects** from the original findings report were fixed, tested, and re-checked on a clean
container.

The original critical/high findings are resolved:

- tool catalog/search/schema/describe routes require authentication;
- consumed approvals cannot be re-approved or reused;
- database, workspace and sandbox file APIs work together through the Docker sandbox;
- host/remote Ollama deploys can move chat, embeddings and reranking together;
- provider outages fail with typed errors instead of fake echo answers or plain 500s;
- knowledge health and `vira.verify` no longer report a false healthy state;
- login lockout, worker heartbeats and backups are durable;
- server version comes from `VERSION`;
- component health and conformance are populated and non-vacuous;
- docs match the unified `dev.*` tool surface.

The default Compose deployment now mounts `/var/run/docker.sock` with an explicit
`VIRA_DOCKER_GID`. The container sandbox resolves the server’s workspace volume through Docker
self-inspection, so `dev.write` and `dev.exec` see the same files. This was verified explicitly:

```text
dev.write  -> shared.txt = SHARED-MARKER
dev.exec   -> cat /workspace/shared.txt = SHARED-MARKER
```

**Security trade-off:** Docker socket access is effectively host control. The docs now state this
explicitly. Removing the socket still leaves the rest of the server working; sandbox/`dev.*` return a
typed `503`.

### Second deep pass found and fixed one more bug

The second pass exercised the `/app/v1` workspace environment path, which was not covered by the
baseline suite. `environment/exec` could not see a file written through the client workspace API
because mount resolution relied on the container hostname. Under host networking the hostname is the
host machine name, not a container id, so the workspace host path was not resolved. The sandbox now
falls back to listing Docker containers and matching the configured `/workspaces` mount destination.
Verified:

```text
client workspace write -> debug.txt = DEBUG-MARKER
environment exec       -> cat /workspace/debug.txt = DEBUG-MARKER
```

### Re-verification at `5fdc329`

A fresh image and fresh SQLite/workspace/storage volumes were used. Results:

```text
baseline feature suite:          299 WORKS, 0 failures
deep feature suite:               21 WORKS, 0 failures
targeted remediation boundaries:  27 WORKS, 0 failures
total:                           347 WORKS
```

The baseline `/docs` check was updated to the intended default `404`; `/openapi.json` remains
available. The targeted suite verified:

- interactive docs disabled by default;
- non-admin grant creation, client model selection and MCP configuration access denied;
- organization knowledge read/write/promote denied to non-members across canonical, compatibility,
  global-search, client and tool paths;
- private agent reads scoped to owner/admin;
- admin tool audit includes other users' calls;
- 30-minute default approval TTL;
- unified 422/404 error envelopes with matching correlation IDs;
- last-admin self-deletion rejected;
- user deletion cascade and non-reused user IDs.

Six earlier whitebox findings remain outside this pass: public health/metrics projection (WB-10),
security documentation/control drift (WB-16), authentication audit coverage (WB-18), configuration
reference validation (WB-19), console health contract (WB-24), and scheduled session cleanup (WB-26).

---

## 2. Verification matrix

| Area | Status | Evidence |
|---|---|---|
| Container build and boot | **WORKS** | Fresh image booted and passed health checks |
| Public health/livez/console | **WORKS** | `/livez`, `/health`, web shell, OpenAPI; interactive docs disabled by default |
| Authentication and recovery | **WORKS** | Setup, login, logout, password change/reset, revoke sessions |
| Durable login lockout | **WORKS** | Lockout survives a fresh `IdentityService`/store restart |
| Identity admin and audit | **WORKS** | User CRUD, recovery codes, audit list/export |
| Organizations, households, notebooks | **WORKS** | Create/list/member flows |
| Security policy, grants, approvals | **WORKS** | Policy decisions, grants, approval lifecycle and replay rejection |
| Knowledge write/search/health | **WORKS** | Real Ollama embeddings, degraded state and typed 503 on failure |
| Knowledge corrections/revisions | **WORKS** | Correct, revise, rollback, promote, feedback, supersede/delete |
| Memory and document ingestion | **WORKS** | Memory CRUD/summary/compact, text and multipart upload, reindex |
| Embedding export/import | **WORKS** | Export and import endpoints |
| Workspace files and search | **WORKS** | Write/read/list/search/grants/path traversal protection |
| Sandbox and `dev.*` execution | **WORKS** | Create/run/stop, file sharing with host workspace, snapshot |
| Client workspace environment | **WORKS** | Start, write, exec, snapshot, stop; exec sees workspace file |
| Organization-scoped knowledge | **WORKS** | Write and search within an organization scope |
| Account deletion | **WORKS** | Disposable user export/delete; login blocked; user absent |
| Local storage | **WORKS** | Put/upload/list/metadata/download/delete/usage |
| Devices | **WORKS** | Pairing/claim, consent, events, commands/ack, insights/trend/fleet/access |
| Tools | **WORKS** | Auth boundary, catalog/search/schema/describe/invoke/batch/usage/effects |
| MCP | **WORKS** | Registry, stdio connect, policies, external tool round-trip |
| Agents and runs | **WORKS** | Definitions, real LLM run, SSE, events/timeline/metrics/verify/todos/questions |
| Schedules, lessons, mailbox, workflows | **WORKS** | Create/pause/resume/run/advance/cancel |
| Conversations | **WORKS** | CRUD, chat, stream, messages, edit/regenerate/revert, branches/fork |
| LLM providers | **WORKS** | Echo and local Ollama, fallback truthfulness, typed provider errors |
| Generated artifacts | **WORKS** | Prompt and tool artifacts approve/execute |
| Plugins/notifications/updates | **WORKS** | Register/list/error state, notification lifecycle, update check |
| Operations | **WORKS** | Jobs, worker heartbeat, broker, outbox, alerts, backups, restore-live |
| Backup encryption | **WORKS** | Default encrypted backup, generated key, restore |
| Client API `/app/v1` | **WORKS** | Auth, bootstrap, conversations, workspaces, knowledge, devices, account |
| CLI | **WORKS** | Doctor, setup-check, config-migrate, policy-explain |
| Version reporting | **WORKS** | Runtime matches `VERSION` (`0.8.0-alpha.1`) |
| Component health/conformance | **WORKS** | 9 components, non-empty conformance |
| Compose variants | **WORKS** | All four validate with `docker compose config` |

---

## 3. Resolved defect list

| ID | Original finding | Resolution | Verification |
|---|---|---|---|
| S1 | Tool catalog/search/schema were public | Added session auth to all catalog/describe routes | Unauthenticated requests now return 401 |
| S2 | Consumed approval could be re-approved | Atomic legal state transitions; consumed/denied cannot re-approve | Replay test passes |
| D1 | Default Compose could not run sandbox | Socket mount + GID + host workspace path resolution | `dev.exec` reads `dev.write` output |
| D2 | Host/remote Ollama broke knowledge | Removed hardcoded knowledge URL; inherit local Ollama; added env overrides | Knowledge env/derivation tests pass |
| D3 | Silent echo fallback | Echo excluded from automatic fallback | Down provider raises typed error |
| D4 | Models falsely reported available | Ollama availability comes from discovery | Unreachable model reports unavailable |
| D5 | Knowledge health was false-positive | Real embedding probe drives status/verify | Degraded provider returns degraded/false |
| M1 | Docs advertised retired tools | Docs now use `dev.*`; historical designs marked superseded | Tool-pack contract test |
| M2 | Provider/embedding errors were plain 500s | `ProviderError` → 502 integration; `EmbeddingError` → 503 knowledge | Boundary tests pass |
| M3 | Component health/conformance empty | 9 module components + real conformance validation | Non-empty components, conformance passes |
| M4 | Runtime version hardcoded | Single `VERSION` reader used by settings, app and client API | Version tests pass |
| M5 | Doctor missed Ollama/Docker/model | Added LLM/model/context and sandbox runtime checks | Failure test returns non-zero |
| M6 | Lockout reset on restart | Durable `login_attempts` table | Restart lockout test passes |
| M7 | Worker health had no identity | Durable worker heartbeats + aggregate health | Active/stale worker tests pass |
| M8 | Backups unencrypted by default | Generated persistent key, encrypted by default | Encrypted create/restore test passes |
| L1 | `web.search` silent empty | Fail closed on unexpected empty page | Tool failure test passes |
| L2 | Client event routes disagreed on `device_id` | Shared typed input model; credential always wins | Both routes and spoof test pass |
| L3 | Agent list omitted `agent_id` | Computed stable `agent_id` field | List/detail parity test passes |
| L4 | Outbox publish ignored body | Body is rejected with typed validation error | API test passes |

---

## 4. Black-box run summary

The clean verification pass produced:

```text
baseline: 299 WORKS, 0 NOT_WORKS, 0 ERROR
deep:      21 WORKS, 0 NOT_WORKS, 0 ERROR
total:    320 WORKS
```

The deep pass included real worker heartbeat/job processing, client workspace environment
start/exec/snapshot/stop, organization-scoped knowledge, account deletion, and backup restore-live.

Feature groups covered:

- public health and console;
- authentication, recovery and durable lockout;
- system/kernel health, metrics and conformance;
- identity admin, audit, organizations, family;
- policy, grants and approvals;
- knowledge, memory, documents, embeddings;
- workspaces, sandbox, storage;
- devices, pairing, events, commands, insights;
- tools, MCP;
- agents, runs, schedules, lessons, mailbox, workflows;
- conversations and streaming;
- LLM, plugins, generated artifacts, notifications, updates;
- jobs, worker, broker, outbox, alerts, backups;
- unified search;
- client API `/app/v1`.

---

## 5. Remaining external / gated validation

These were not part of this clean pass because they need external credentials, hardware or a
destructive action:

- OpenAI-compatible and Anthropic live provider calls;
- FCM and push-relay delivery;
- S3 storage live validation;
- PDF ingestion with a real PDF fixture;
- MCP over streamable HTTP (stdio was verified);
- multi-architecture Docker validation (linux/amd64, linux/arm64, macOS, Windows);
- full account self-deletion;
- multi-worker scale-out under load;
- public web search/browse against a live network.

Mark these as `[owner]` or gated integration checks when publishing.

---

## 6. Reproduce

```bash
# Build current image
docker build -f deploy/Dockerfile -t vira-tester:verified .

# Run with host networking, host Ollama and Docker sandbox access
SOCK_GID=$(stat -c '%g' /var/run/docker.sock)
docker run -d --name vira-verify-server \
  --network host \
  --group-add "$SOCK_GID" \
  -e VIRA_CONFIG=/app/config.yaml \
  -e VIRA_API_HOST=127.0.0.1 \
  -e VIRA_API_PORT=18090 \
  -e VIRA_DATA_DIR=/data \
  -e VIRA_WORKSPACE_ROOT=/workspaces \
  -e VIRA_STORAGE_ROOT=/storage \
  -e VIRA_SESSION_SECRET=tester-secret-not-production \
  -v /tmp/vira-tester/config-verified-host.yaml:/app/config.yaml:ro \
  -v vira-verify-data:/data \
  -v vira-verify-ws:/workspaces \
  -v vira-verify-storage:/storage \
  -v /var/run/docker.sock:/var/run/docker.sock \
  vira-tester:verified

# First admin, then the black-box suite
curl -sS -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"AdminPass123!"}' \
  http://127.0.0.1:18090/api/v1/auth/setup

VIRA_TEST_BASE=http://127.0.0.1:18090 python3 test_driver.py
```

---

## 7. Artifacts

- Baseline results: `/tmp/vira-tester/results-verified-2.json`
- Deep results: `/tmp/vira-tester/extra-results.json`
- Drivers: `/tmp/vira-tester/test_driver.py`, `/tmp/vira-tester/test_driver_extra.py`
- Containers: `vira-verify-server`, `vira-verify-worker`
- Image: `vira-tester:verified`
