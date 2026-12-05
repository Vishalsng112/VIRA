# VIRA Server — Container Feature Test Report

- **Date:** 2026-12-05
- **Tester role:** black-box QA (no application code changed)
- **Source revision:** `f5d00a52b3085d2562878a23f3132cebc874dd32` (`main`)
- **Image under test:** `vira-tester:current`, built from `deploy/Dockerfile` at that revision
- **Primary runtime:** Docker 29.9.1, server on port `18081`, SQLite, local storage
- **Secondary runtimes:**
  - `18080` — default config with no Ollama service (simulates host/remote Ollama misconfiguration)
  - `18082` — Ollama reachable, Docker socket mounted with socket group (sandbox verification)
  - `18083` — low API rate limit (`VIRA_API_RATE_LIMIT_PER_MINUTE=5`)
- **Test driver:** `270` scripted HTTP checks plus targeted manual/adversarial checks

---

## 1. Executive summary

The server container builds, boots, exposes the web console, authenticates users, and most
major modules work when their dependencies are reachable. The automated pass covered
authentication, identity, organizations, knowledge, documents, memory, workspaces, storage,
devices, tools, MCP, agents, conversations, integrations, operations, worker, rate limiting
and the `/app/v1` client API.

However, the test found **4 critical/high security or core-function defects** and a number of
framework-level gaps:

1. **Tool catalog, tool schemas and tool search are unauthenticated** while every other
   operator endpoint requires a session.
2. **A consumed approval can be re-approved and reused** — the “single-use approval” invariant
   is bypassable through the approval API.
3. **LLM fallback silently returns the `echo` provider** when the real provider is down. A user
   asking a question can receive `"Echo: ..."` instead of an error, while `/api/v1/models`
   still reports the real model as `available: true`.
4. **The default Compose deployment cannot run sandbox/`dev.exec` tools** because
   `config.yaml` selects the Docker sandbox backend but no Compose file mounts
   `/var/run/docker.sock` or grants socket access.

Additional high/medium findings:

- Host-Ollama and remote-Ollama deployments break knowledge embeddings/reranking because
  `embedding_base_url` and `reranker_base_url` are hardcoded to `http://ollama:11434` and are
  not overridable by the documented `VIRA_OLLAMA_URL` environment variable.
- Knowledge health and `vira.verify` report healthy while the embedding provider is
  unreachable; knowledge search then returns HTTP 500.
- Account lockout is in-memory only and resets on restart.
- Component health and conformance are empty/vacuous.
- The reported server version is hardcoded `0.1.0` while `VERSION` is `0.8.0-alpha.1`.
- The documented `shell.*`, `workspace.search`, `workspace.glob` and sandbox tool packs do
  not exist in the running catalog.
- `doctor` does not check Ollama, Docker, model availability or the master key, despite the
  documented behavior.
- Several provider/embedding failures become unhandled HTTP 500s instead of typed 4xx/5xx
  integration errors.

**Verdict:** usable for a happy-path local demo, **not ready for a production/default
deployment** without fixing the security, default-deployment and failure-handling issues above.

---

## 2. Feature-by-feature results

Status legend:

| Status | Meaning |
|---|---|
| `WORKS` | Feature behaved as expected in the tested configuration |
| `PARTIAL` | Core path works but a documented/required sub-behavior is missing or degraded |
| `NOT_WORKS` | Feature is broken, missing, insecure or contradicts its contract |
| `ERROR` | Request crashed / returned an unhandled 500 |
| `BLOCKED` | Could not be exercised because it needs external credentials, hardware or a destructive action |

### 2.1 Runtime, console and platform

| # | Feature | Status | Evidence / notes |
|---:|---|---|---|
| 1 | Container build from `deploy/Dockerfile` | `WORKS` | Image built successfully, runtime starts as non-root `vira` (uid 1000) |
| 2 | Server boot and migrations | `WORKS` | `/livez`, `/health`, `/api/v1/system/health` returned 200 |
| 3 | Persistence across restart | `WORKS` | Workspaces, knowledge and sessions survived container restart |
| 4 | Web console and static assets | `WORKS` | `/app`, `/app/overview`, JS/CSS and `/branding/*` returned 200 |
| 5 | OpenAPI and Swagger docs | `WORKS` | `/openapi.json` and `/docs` returned 200 |
| 6 | `docker compose config` validation | `WORKS` | `deploy/compose.yaml` and `deploy/compose.release.yaml` validate |
| 7 | API rate limiting | `WORKS` | With limit 5: requests 1–5 → 200, 6+ → 429; `/livez` exempt |
| 8 | Origin protection | `WORKS` | Cross-origin POST → 403; same-origin GET unaffected |
| 9 | Security headers | `WORKS` | `X-Content-Type-Options`, `X-Frame-Options`, CSP and referrer policy present |
| 10 | Cookie flags | `WORKS` | Session cookie is `HttpOnly`; `Secure` follows config |
| 11 | Component health details | `NOT_WORKS` | `/api/v1/system/components` and `/kernel/components` return `{}` / `[]` |
| 12 | Kernel conformance | `NOT_WORKS` | `/kernel/conformance` returns `ok: true` with zero components checked |
| 13 | Metrics/event metrics | `PARTIAL` | Metrics work but are in-memory and reset on restart; event metrics stay at zero |
| 14 | Worker process | `WORKS` | Worker leased and completed a `noop` job |
| 15 | Worker health API | `PARTIAL` | `/operations/worker/health` returns empty `worker_id`/lease data unless a worker id is supplied |

### 2.2 Authentication and identity

| # | Feature | Status | Evidence / notes |
|---:|---|---|---|
| 16 | First-admin setup | `WORKS` | `/auth/setup` created admin; second setup was rejected |
| 17 | Login/logout/me | `WORKS` | Cookie session created, revoked and recreated correctly |
| 18 | Bad-password handling | `WORKS` | Returns 401 with `auth.invalid` |
| 19 | Password change | `WORKS` | Wrong current password rejected; valid change path exists |
| 20 | Recovery code + reset | `WORKS` | Recovery code issued, password reset succeeded, new login worked |
| 21 | Revoke all sessions | `WORKS` | Existing session invalidated; re-login worked |
| 22 | Login throttling / lockout | `PARTIAL` | Lockout works, but is in-memory: after restart the same account logs in immediately |
| 23 | Admin user CRUD | `WORKS` | Create/get/update/delete/list/recovery-code tested |
| 24 | Identity audit + export | `WORKS` | Audit rows and export consistently returned |
| 25 | Organizations + membership | `WORKS` | Create/list/add member/list members verified |
| 26 | Family households + notebooks | `WORKS` | Create/list/add member/list notebooks verified |
| 27 | Account export | `WORKS` | `/account/export` returned account data |
| 28 | Account self-deletion | `BLOCKED` | Destructive; not executed against the test admin |

### 2.3 Security and policy

| # | Feature | Status | Evidence / notes |
|---:|---|---|---|
| 29 | Policy check | `WORKS` | `allow`/`deny`/`ask` decisions returned |
| 30 | Policy rule CRUD | `WORKS` | Rule create/list/delete verified |
| 31 | Grants | `WORKS` | Grant create/list/revoke verified |
| 32 | Approvals create/list/detail/approve/deny | `WORKS` | All core approval paths worked |
| 33 | Approval single-use enforcement | `NOT_WORKS` | Consumed approval can be approved again and reused (see defect S2) |
| 34 | Approval consumption during tool execution | `WORKS` | `knowledge.write` required approval and accepted it once |
| 35 | Secret storage / redaction | `BLOCKED` | No public route exercised; not validated end-to-end |

### 2.4 Knowledge, memory and documents

| # | Feature | Status | Evidence / notes |
|---:|---|---|---|
| 36 | Knowledge write/list/search | `WORKS` | With reachable Ollama embeddings, write → search returned the item |
| 37 | Knowledge correction/revisions/rollback | `WORKS` | Correction, revision list and rollback worked |
| 38 | Knowledge feedback/promote/supersede | `WORKS` | Feedback, scope promotion and supersede routes worked |
| 39 | Knowledge health API | `NOT_WORKS` | Reports `status: ok` while embeddings are 0 and provider is unreachable |
| 40 | `vira.verify` knowledge check | `NOT_WORKS` | Reports `knowledge: true` and `healthy: true` in the same broken state |
| 41 | Search when embedding provider is down | `ERROR` | `GET /knowledge/search` → HTTP 500 `EmbeddingError` (unhandled) |
| 42 | Memory create/list/summary/compact/delete | `WORKS` | All tested paths returned 200 |
| 43 | Text document ingestion | `WORKS` | JSON base64 and multipart text upload worked |
| 44 | Document reindex | `WORKS` | Returned 200 with reachable embeddings |
| 45 | PDF ingestion | `BLOCKED` | Not exercised with a real PDF fixture |
| 46 | Embedding export/import | `WORKS` | Export and import endpoints returned 200 |
| 47 | Knowledge admin overview/evaluate/inventory | `WORKS` | Admin read and evaluation endpoints returned 200 |
| 48 | Host-Ollama / remote-Ollama knowledge mode | `NOT_WORKS` | Embedding and reranker URLs stay `http://ollama:11434` (see defect D2) |

### 2.5 Execution, workspaces and storage

| # | Feature | Status | Evidence / notes |
|---:|---|---|---|
| 49 | Workspace create/list/get/delete | `WORKS` | CRUD paths returned expected objects |
| 50 | Workspace file write/read/list/search | `WORKS` | File content and search results matched |
| 51 | Workspace usage + grants | `WORKS` | Usage, grant create/list/revoke worked |
| 52 | Path traversal protection | `WORKS` | `../../etc/passwd` blocked (422) |
| 53 | Sandbox API on default Compose | `NOT_WORKS` | Create sandbox → 503; no Docker socket mounted (see defect D1) |
| 54 | Sandbox API with Docker socket access | `WORKS` | With socket group: create/write/read/list/run/job/stop succeeded |
| 55 | Default `dev.exec` / development tools | `NOT_WORKS` | Depend on sandbox; fail in default Compose |
| 56 | Local object storage | `WORKS` | Put/upload/list/metadata/download/delete/usage worked |
| 57 | S3 storage backend | `BLOCKED` | No S3 endpoint/credentials in the test environment |

### 2.6 Devices

| # | Feature | Status | Evidence / notes |
|---:|---|---|---|
| 58 | Device create/list/get/update | `WORKS` | All returned expected device records |
| 59 | Pairing create/QR/get/cancel | `WORKS` | QR payload and pairing session returned |
| 60 | Pairing claim + device credential | `WORKS` | Claim returned device and credential |
| 61 | Consent update/read | `WORKS` | Consent persisted |
| 62 | Device event ingestion | `WORKS` | Valid activity event accepted; invalid event type rejected |
| 63 | Device event schema validation | `WORKS` | Missing payload field and unknown event type rejected with reasons |
| 64 | Device commands + acknowledgement | `WORKS` | Command visible to device, ack updated status/result |
| 65 | Insights refresh/list/trend/fleet | `WORKS` | Insight, trend and fleet summaries matched ingested events |
| 66 | Device access grants | `WORKS` | Grant create/list/revoke worked |
| 67 | Push tokens | `WORKS` | Token registered/listed |
| 68 | FCM / push relay delivery | `BLOCKED` | Returns `status: unconfigured`; no credentials configured |
| 69 | Per-device ingestion rate limit | `BLOCKED` | Not load-tested to 600/min |

### 2.7 Tools and MCP

| # | Feature | Status | Evidence / notes |
|---:|---|---|---|
| 70 | Tool catalog/search/schemas/describe | `WORKS` | Returns 22 built-in tools and schemas |
| 71 | Tool endpoint authorization | `NOT_WORKS` | `/tools`, `/tools/search`, `/tools/schemas`, `/tools/{name}` are public (see defect S1) |
| 72 | Tool invoke / batch invoke | `WORKS` | Single, unknown and batch calls behaved as envelopes |
| 73 | Tool usage/calls/effects/undo | `WORKS` | Usage, call records and effect undo verified |
| 74 | Core tool pack | `WORKS` | `core.echo`, `core.now` |
| 75 | Web tool pack | `BLOCKED` | Container DNS unavailable in test; `web.browse` failed, `web.search` returned empty |
| 76 | Dev tool pack | `WORKS` | With sandbox available: `dev.read/write/list/exec/snapshot` |
| 77 | Database tool pack | `WORKS` | `tables/schema/query/examples`; write SQL rejected |
| 78 | Knowledge tool pack | `WORKS` | Search and approval-gated write |
| 79 | VIRA tool pack | `WORKS` | `vira.context/insights/chat_stats/verify` |
| 80 | Documented `shell.run` / `shell.job` tools | `NOT_WORKS` | Unknown tool; pack does not exist (see M1) |
| 81 | Documented `workspace.search` / `workspace.glob` tools | `NOT_WORKS` | Unknown tool; not implemented (see M1) |
| 82 | Documented sandbox create/stop/file tools | `NOT_WORKS` | Unknown tools; only HTTP sandbox API exists (see M1) |
| 83 | MCP server registry | `WORKS` | Create/list/delete/policies |
| 84 | MCP stdio connect + tool listing | `WORKS` | Core MCP server returned 2 tools |
| 85 | MCP external tool invocation | `WORKS` | `mcp_core.core_echo` round-trip succeeded |
| 86 | MCP HTTP transport | `BLOCKED` | No HTTP MCP server available |

### 2.8 Agents, runs and conversations

| # | Feature | Status | Evidence / notes |
|---:|---|---|---|
| 87 | Agent catalog/list/detail | `WORKS` | Built-in agents returned; detail route accepts agent name |
| 88 | Agent create/update/delete | `WORKS` | CRUD verified |
| 89 | Prompt profiles | `WORKS` | List/create/delete profile paths returned expected results |
| 90 | Agent run (non-streaming) | `WORKS` | Real Ollama run returned a result |
| 91 | Agent run SSE stream | `WORKS` | Emitted `run.started`, `context.assembled`, checkpoint and LLM events |
| 92 | Run list/detail/events/timeline/metrics/verify | `WORKS` | All returned coherent data |
| 93 | Run todos/questions/cancel/resume | `WORKS` | Create/list/cancel/resume paths returned 200 |
| 94 | Run checkpoints/branching/subagents | `BLOCKED` | Checkpoint list worked; branch/subagent paths not exercised |
| 95 | Agent schedules | `WORKS` | Create/pause/resume/run/update/delete |
| 96 | Lessons/mailbox/workflows | `WORKS` | Create/list/advance/resume/cancel verified |
| 97 | Conversation CRUD/chat/stream | `WORKS` | Echo and local Ollama paths returned messages |
| 98 | Message edit/regenerate/revert | `WORKS` | Regenerate works on assistant messages; user-message attempt correctly rejected |
| 99 | Conversation branches/fork | `WORKS` | Fork from a real message created a new conversation |
| 100 | Legacy `/api/v1/chat` and `/chat` aliases | `WORKS` | Both returned chat results |

### 2.9 Integrations

| # | Feature | Status | Evidence / notes |
|---:|---|---|---|
| 101 | Echo provider | `WORKS` | `/llm/chat` and SSE returned `Echo: ...` |
| 102 | Local Ollama provider | `WORKS` | Real `qwen3.5:9b` responses with reachable host Ollama |
| 103 | Provider/model selection | `WORKS` | Admin can list/select models and providers |
| 104 | Model availability reporting | `NOT_WORKS` | Reports `available: true` for models whose endpoint is unreachable (see D4) |
| 105 | Silent fallback when provider is down | `NOT_WORKS` | Default local chat fell back to `echo` and returned fake text (see D3) |
| 106 | `fallback: false` error contract | `ERROR` | Unhandled `ProviderError` → HTTP 500 instead of typed 502/503 |
| 107 | OpenAI-compatible provider | `BLOCKED` | No endpoint/API key |
| 108 | Anthropic provider | `BLOCKED` | No API key |
| 109 | LLM usage accounting | `WORKS` | `/llm/usage` returned provider/model totals |
| 110 | Plugin register/list/detail/enable | `PARTIAL` | Registration and error state work; no real plugin package loaded |
| 111 | Generated prompt artifact | `WORKS` | Approve + execute rendered `Hello Ada` |
| 112 | Generated tool artifact | `WORKS` | With a correct `spec.tool`, executed through the tool executor |
| 113 | Notifications create/list/read | `WORKS` | Local notification lifecycle worked |
| 114 | Notification webhook delivery | `BLOCKED` | No webhook configured; deliveries report local-only |
| 115 | Update check endpoint | `PARTIAL` | Returns current version; no update URL configured, and version is hardcoded |

### 2.10 Operations

| # | Feature | Status | Evidence / notes |
|---:|---|---|---|
| 116 | Jobs create/list/get/cancel | `WORKS` | All paths returned expected states |
| 117 | Worker job execution | `WORKS` | `noop` job moved from `queued` to `succeeded` |
| 118 | Broker status | `WORKS` | Database broker counters returned |
| 119 | Outbox enqueue/publish | `WORKS` | Agent run events were queued and published |
| 120 | Alerts list/collect/ack | `WORKS` | Alerts collected and acknowledged |
| 121 | Backups create/list/prune | `WORKS` | Backup record created and retention prune ran |
| 122 | Restore-while-running | `WORKS` | Post-backup workspace disappeared after restore; safety backup created |
| 123 | Backup encryption | `PARTIAL` | Supported via `backup_encryption_key`, but default config creates unencrypted backups |
| 124 | Maintenance retention/rollup/reindex/backup | `WORKS` | Short names `retention`, `rollup`, `reindex`, `backup` work |
| 125 | Unified search | `WORKS` | Returned knowledge results with reachable embeddings |
| 126 | Unified search when embeddings fail | `ERROR` | HTTP 500 `EmbeddingError` |

### 2.11 CLI and `/app/v1` client API

| # | Feature | Status | Evidence / notes |
|---:|---|---|---|
| 127 | CLI `doctor` | `NOT_WORKS` | Returns “all checks passed” with unreachable Ollama; does not check Docker/model/key |
| 128 | CLI `setup-check` | `WORKS` | Returns `ready` for writable paths/database |
| 129 | CLI `config-migrate` | `WORKS` | Wrote migrated YAML |
| 130 | CLI `policy-explain` | `WORKS` | Returned deny/allow decisions |
| 131 | CLI `migrate` | `BLOCKED` | No legacy database fixture |
| 132 | Client API login/refresh/bootstrap/me | `WORKS` | Bearer token flow worked |
| 133 | Client API conversations/messages | `WORKS` | Create/list/send/list worked |
| 134 | Client API workspaces/files | `WORKS` | Create/detail/write/read worked |
| 135 | Client API environment exec/start | `NOT_WORKS` | 503 on default Compose because sandbox runtime is unavailable |
| 136 | Client API knowledge/notifications/inbox/approvals/runs/account | `WORKS` | All returned 200 |
| 137 | Client API device pairing/events/commands | `WORKS` | Device credential flow and command ack verified |

---

## 3. Defects and framework-level findings

Severity: **S1/S2 = critical**, **D1–D5 = high**, **M1–M8 = medium**, **L1–L4 = low**.

### S1. Tool catalog, search and schemas are publicly readable

- **Severity:** Critical (information disclosure / inconsistent authorization)
- **Observed:** Without any cookie, `GET /api/v1/tools`, `/api/v1/tools/search`,
  `/api/v1/tools/schemas` and `/api/v1/tools/{tool_name}` return `200` and full tool metadata,
  schemas and capability names. In contrast, `/agents`, `/models`, `/mcp/servers`,
  `/knowledge/items`, `/system/info`, etc. return `401`.
- **Reproduction:**

  ```bash
  curl -sS http://127.0.0.1:18081/api/v1/tools            # 200, full catalog
  curl -sS http://127.0.0.1:18081/api/v1/tools/schemas    # 200, JSON schemas
  curl -sS http://127.0.0.1:18081/api/v1/agents           # 401
  ```

- **Code:** `vira_server/api/routes/tools.py` lines 43–78 and 164–169 do not depend on
  `current_user`.
- **Impact:** an unauthenticated network client can enumerate capabilities, argument schemas,
  tool names and internal “when to use” guidance.
- **Recommendation:** add `Depends(current_user)` (and admin checks where appropriate) to
  catalog/search/schema/describe routes, or document and intentionally expose a minimal
  unauthenticated discovery surface without internal metadata.

### S2. Consumed approval can be re-approved and reused

- **Severity:** Critical (security invariant bypass)
- **Observed sequence:**

  ```text
  1. POST /tools/knowledge.write/invoke  -> tool.approval_required, approval_id=A
  2. POST /approvals/A/approve           -> {"approved": true}
  3. POST /tools/knowledge.write/invoke  -> succeeds; approval A becomes "consumed"
  4. POST /approvals/A/approve           -> {"approved": true} again
  5. POST /tools/knowledge.write/invoke  -> succeeds again with the same approval A
  ```

- **Code:** `vira_server/security/store.py` — `approve()` calls `_set_status(id, "approved")`
  unconditionally; `consume()` only checks the current status. `_set_status` has no transition
  guard.
- **Impact:** the “single-use approval” obligation can be bypassed by any admin (or any caller
  able to call the approve route). Approval replay tests in the roadmap are not effective.
- **Recommendation:** allow `approve` only from `pending`; reject `consumed`, `denied`,
  `expired`; make `consume` an atomic compare-and-set; add a regression test that re-approves a
  consumed approval and expects failure.

### D1. Default Compose cannot run sandbox / development tools

- **Severity:** High (core advertised feature broken out of the box)
- **Observed:** `POST /api/v1/workspaces/{id}/sandboxes` → `503 execution.unavailable`:

  ```text
  container runtime is unavailable: Error while fetching server API version:
  ('Connection aborted.', FileNotFoundError(2, 'No such file or directory'))
  ```

  With `/var/run/docker.sock` mounted but without socket group access:

  ```text
  PermissionError(13, 'Permission denied')
  ```

  With the socket group added (`--group-add 972`), sandbox create/write/read/list/run/job/stop
  all worked.
- **Code/config:** `config.yaml` sets `sandbox_backend: container`, `sandbox_runtime: docker`;
  `deploy/compose.yaml`, `compose.release.yaml`, `compose.host-ollama.yaml` and
  `compose.release.host-ollama.yaml` mount no Docker socket and drop all capabilities.
- **Impact:** `/app/v1/.../environment/*`, the `dev.*` tool pack and client environment
  execution all return 503 in the recommended deployment.
- **Recommendation:** either default to Bubblewrap (and ship the required privileges) or mount
  the socket plus the correct group id, document the security trade-off, and make the
  unavailable state a startup diagnostic rather than a runtime surprise.

### D2. Host/remote Ollama deployments break knowledge embeddings

- **Severity:** High (knowledge search/write/reindex fail)
- **Observed:** With the shipped `config.yaml` and no `ollama` hostname (the host-Ollama mode),
  knowledge operations fail:

  ```text
  EmbeddingError: [Errno -2] Name or service not known
  POST /api/v1/knowledge/admin/reindex-embeddings -> 500
  POST /api/v1/rag/reindex                          -> 500
  GET  /api/v1/knowledge/search                     -> 500
  ```

- **Code/config:** `config.yaml` hardcodes
  `knowledge.embedding_base_url: http://ollama:11434` and
  `knowledge.reranker_base_url: http://ollama:11434`. Only `VIRA_OLLAMA_URL` /
  `VIRA_OLLAMA_MODEL` are mapped in `vira_server/platform/settings.py`, and those override
  only the LLM provider, not knowledge embeddings/reranking.
  `deploy/compose.release.host-ollama.yaml` has no `ollama` service.
- **Impact:** the documented “host Ollama” and “remote Ollama” modes provide working chat but
  broken knowledge.
- **Recommendation:** derive knowledge/reranker URLs from `VIRA_OLLAMA_URL` when not explicitly
  set, or add `VIRA_EMBEDDING_BASE_URL` / `VIRA_RERANKER_BASE_URL` overrides.

### D3. Silent fallback to the echo provider

- **Severity:** High (misleading answers / data integrity)
- **Observed:** With the default `local` provider unreachable:

  ```json
  {"text": "Echo: hi", "model": "qwen3.5:9b", "provider": "echo"}
  ```

  The user receives a fake echo answer; no error is surfaced. `fallback: false` instead
  produces an unhandled HTTP 500.
- **Code:** `vira_server/integrations/providers.py` — `_candidates()` appends *every*
  registered provider, including the test-only `echo` provider, when `fallback=True`.
- **Impact:** production outages and misconfiguration can produce plausible-looking but
  meaningless answers.
- **Recommendation:** exclude `echo` from automatic fallback (or require explicit opt-in);
  fail with a typed `IntegrationError` and a clear “provider unavailable” message.

### D4. Model availability is reported incorrectly

- **Severity:** High (operator confusion)
- **Observed:** With Ollama unreachable, `/api/v1/models` returned:

  ```json
  [{"name":"qwen3.5:9b","provider":"local","available":true,"default":true}]
  ```

- **Code:** `ModelInfo.available` defaults to true and `refresh_models()` leaves the configured
  model list untouched when discovery returns nothing.
- **Impact:** setup checks and the UI believe a model is usable when it is not.
- **Recommendation:** mark models unavailable when discovery/health fails; expose last-check
  time and error.

### D5. Knowledge health and verification are false-positive

- **Severity:** High (health signals cannot be trusted)
- **Observed:** With unreachable embeddings:

  ```json
  GET /api/v1/knowledge/health
  {"status":"ok","embeddings":0,"embedding_spec":{"provider":"ollama",...}}

  POST /api/v1/tools/vira.verify/invoke
  {"healthy":true,"checks":{"knowledge":true,...}}

  GET /api/v1/knowledge/search -> 500
  ```

- **Impact:** the console and `vira.verify` present a healthy system while knowledge is unusable.
- **Recommendation:** treat embedding/reranker reachability and non-zero embeddings as part of
  health; report `degraded`/`error` and let search degrade to lexical or return a typed error.

### M1. Documented tool packs are missing

- **Severity:** Medium (roadmap/README disagreement)
- **Observed:** The catalog contains `core.*`, `web.*`, `dev.*`, `database.*`, `knowledge.*`,
  `vira.*` only. The following documented tools return `tool.unknown`:

  ```text
  shell.run, shell.job, workspace.search, workspace.glob,
  sandbox.create, sandbox.stop, workspace.read
  ```

- **Docs:** README “built-in tools for web access, workspaces, shell and sandboxed execution”;
  roadmap Step 10 lists `workspace.*`, `shell.run`, `shell.job`, sandbox file/lifecycle tools.
- **Code:** `vira_server/tools/packs/` has no `shell` or `sandbox` pack; the workspace surface
  was renamed to `dev.*` and lacks search/glob.
- **Recommendation:** either implement the documented names/aliases or update the README and
  roadmap to the actual `dev.*` catalog.

### M2. Unhandled provider/embedding errors become HTTP 500

- **Severity:** Medium (API contract and operations)
- **Observed:**
  - `fallback: false` with unreachable provider → 500 plain “Internal Server Error”.
  - `POST /models/select` with unknown provider → 500.
  - Knowledge search/reindex with embedding failure → 500.
  - `vira_server/integrations/providers.py` raises `ProviderError`, not a `ViraError`.
- **Recommendation:** map provider failures to `IntegrationError`/`UnavailableError`
  (502/503), embedding failures to a typed degraded/error result, and include the correlation
  id in every response.

### M3. Component health and conformance are empty

- **Severity:** Medium (observability/safety net)
- **Observed:** `/api/v1/system/components` → `{}`, `/api/v1/kernel/components` →
  `{"components":[]}`, `/api/v1/kernel/conformance` → `ok: true` with no components.
- **Code:** all `ModuleDescriptor`s use the default `component=False` in
  `vira_server/api/composition.py`; `ModuleDescriptor.component` defaults to `False` in
  `vira_server/platform/modules.py`.
- **Impact:** component conformance currently proves nothing; degraded modules are invisible.
- **Recommendation:** register real components with health checks and require non-empty
  conformance in the acceptance test.

### M4. Hardcoded version vs repository version

- **Severity:** Medium (release/update correctness)
- **Observed:** `VERSION` is `0.8.0-alpha.1`; server reports `0.1.0` in:
  - `/api/v1/system/info`
  - `/openapi.json` FastAPI version
  - `/app/v1/account` `server_version`
  - update check `current_version`
- **Code:** `vira_server/platform/settings.py` (`server_version = "0.1.0"`),
  `vira_server/api/app.py` (`version="0.1.0"`),
  `vira_server/client_api/__init__.py` (`SERVER_VERSION = "0.1.0"`),
  `vira_server/client_api/contracts.py` defaults.
- **Recommendation:** read `VERSION` or a single generated constant; add a test that compares
  runtime version to `VERSION`.

### M5. `doctor` does not perform the documented checks

- **Severity:** Medium (troubleshooting reliability)
- **Observed:** With Ollama unreachable, `python -m vira_server doctor` returns
  `{"ok": true, "summary": "all checks passed | database=sqlite"}`.
- **Code:** `vira_server/cli/commands.py` `doctor()` only checks Python imports, writable
  directories, database health and sqlite availability.
- **Docs:** Getting-started says doctor verifies Docker, Ollama, selected model/context, port,
  Chatbot, database boundary and encryption key.
- **Recommendation:** either implement those checks or correct the documentation; return
  non-zero when a required dependency is unreachable.

### M6. Account lockout is process-local and resets on restart

- **Severity:** Medium (security durability)
- **Observed:** After 6 failed logins, correct login returned “account temporarily locked”.
  After container restart, the same correct login immediately succeeded.
- **Code:** `vira_server/identity/throttle.py` stores failures/locks in in-memory dicts.
- **Impact:** restart (or another worker process) clears lockout; multi-process deployments do
  not share lockout state.
- **Recommendation:** persist attempts/locks in the database or a shared store with expiry.

### M7. `worker /health` returns no useful worker identity by default

- **Severity:** Medium (operations visibility)
- **Observed:** With a worker actively processing jobs, `GET /operations/worker/health`
  returned `worker_id: ""`, `leases: 0`, `running: 0`, `last_lease_at: ""`.
- **Code:** route takes an optional `worker_id` query; the worker does not register or expose
  its id.
- **Recommendation:** register active workers/heartbeats, or make the endpoint summarize all
  workers when no id is supplied.

### M8. Backup encryption is opt-in but the roadmap claims encrypted backups

- **Severity:** Medium (compliance expectation)
- **Observed:** Default backup record reports `"encrypted": false` because
  `backup_encryption_key` is empty. Encryption works only when a key is configured.
- **Recommendation:** generate a default backup key or clearly document that backups are
  unencrypted unless configured.

### L1. `web.search` can silently return an empty result set

- **Severity:** Low
- **Observed:** In one run `web.search` returned `{"ok": true, "results": []}` while network
  resolution was broken; `web.browse` correctly failed. DuckDuckGo HTML scraping also depends
  on page markup and can silently produce zero results.
- **Recommendation:** surface upstream failure/blocking instead of returning an empty success;
  consider a configurable search API.

### L2. `/api/v1/client/events` and `/app/v1/client/events` disagree on `device_id`

- **Severity:** Low
- **Observed:** `/api/v1/client/events` requires `events[].device_id` even though it
  authenticates the device by credential; `/app/v1/client/events` derives it from the
  credential and works without it.
- **Recommendation:** make the internal route derive/validate `device_id` from the credential
  too, or document the difference.

### L3. Agent list omits `agent_id` while detail includes it

- **Severity:** Low
- **Observed:** `GET /agents` returns definitions with `name` but no `agent_id`;
  `GET /agents/{name}` returns `agent_id`/`id`.
- **Recommendation:** include the stable id in list responses or consistently use `name` as
  the public identifier in the OpenAPI contract.

### L4. `POST /operations/outbox/publish` ignores its JSON body

- **Severity:** Low
- **Observed:** Sending `{"event_type": "...", "payload": {...}}` returns 200 but does not
  enqueue one; the route only publishes existing pending rows.
- **Recommendation:** remove the unused body from the contract or add an explicit enqueue
  endpoint/document the semantics.

---

## 4. Missing features / hardcoded behavior summary

| Type | Finding |
|---|---|
| Missing | `shell.run`, `shell.job` tool pack |
| Missing | `workspace.search`, `workspace.glob` tools |
| Missing | Sandbox create/stop/file/lifecycle tools (HTTP API exists, tool pack does not) |
| Missing | Real component health/conformance registration |
| Missing | Durable/shared login lockout |
| Hardcoded | Server version `0.1.0` in settings, FastAPI app and client API |
| Hardcoded | Knowledge embedding/reranker base URL `http://ollama:11434` in `config.yaml`, not overridable via documented env var |
| Hardcoded | Sandbox backend `container`/`docker` while no Compose file supplies Docker socket access |
| Hardcoded/implied | Model availability defaults to `true` regardless of discovery |
| Design | `echo` provider used as an automatic LLM fallback |
| Design | Web search uses DuckDuckGo HTML scraping, no API key/fallback |
| Design | Approvals have no state-transition guard |
| Observability | Health endpoints report healthy while LLM/embedding/search are broken |

---

## 5. Things that did work well

- Clean image build and non-root runtime.
- Complete auth lifecycle (setup, login, reset, recovery, session revoke).
- Identity admin, audit and export.
- Organizations, households and notebooks.
- Knowledge/memory/document flows when Ollama is reachable.
- Workspace files, search, grants and path-traversal protection.
- Device pairing, consent, ingestion, insights, commands and acknowledgement.
- Tool invocation, approval-gated writes, effect recording/undo.
- MCP stdio connection and external tool round-trip.
- Agent runs, SSE streaming, timeline, metrics and verification.
- Conversation branches and fork.
- Durable jobs, worker execution, outbox, alerts, backups and restore-while-running.
- Client API `/app/v1` happy paths.
- Rate limiting, origin protection and security headers.

---

## 6. Reproduction notes

Representative commands used:

```bash
# Build and run the current tree
docker build -f deploy/Dockerfile -t vira-tester:current .
docker run -d --name vira-tester-server -p 127.0.0.1:18080:8000 \
  -e VIRA_CONFIG=/app/config.yaml \
  -e VIRA_DATA_DIR=/data -e VIRA_WORKSPACE_ROOT=/workspaces \
  -e VIRA_STORAGE_ROOT=/storage \
  -v /tmp/vira-tester/data:/data \
  -v /tmp/vira-tester/workspaces:/workspaces \
  -v /tmp/vira-tester/storage:/storage \
  vira-tester:current

# First admin + login
curl -sS -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"AdminPass123!"}' \
  http://127.0.0.1:18080/api/v1/auth/setup
curl -sS -c cookies.txt -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"AdminPass123!"}' \
  http://127.0.0.1:18080/api/v1/auth/login

# Public tool catalog
curl -sS http://127.0.0.1:18080/api/v1/tools

# Knowledge failure with unreachable embeddings
curl -sS -b cookies.txt 'http://127.0.0.1:18080/api/v1/knowledge/search?q=test'

# Sandbox failure in default deployment
curl -sS -b cookies.txt -X POST \
  http://127.0.0.1:18080/api/v1/workspaces/<workspace_id>/sandboxes
```

---

## 7. Suggested fix order

1. Add authentication to all tool catalog/search/schema/describe endpoints.
2. Add approval state-transition guards and an atomic consume; test replay.
3. Remove `echo` from automatic LLM fallback; return typed provider errors.
4. Fix the default sandbox story (Bubblewrap or socket + group) and add a startup diagnostic.
5. Derive knowledge/reranker URLs from the configured Ollama URL or add env overrides.
6. Make health checks truthful (LLM, embeddings, search) and degrade knowledge search.
7. Make lockout durable/shared.
8. Register real component health and make conformance non-vacuous.
9. Fix version reporting and `doctor` checks.
10. Reconcile tool-pack names with README/roadmap.

---

## 8. Artifacts

- Test driver and raw result JSON: `/tmp/vira-tester/test_driver.py`,
  `/tmp/vira-tester/results2.json`
- Server logs: `/tmp/vira-tester/server.log`, container `vira-tester-server2` logs
- No application source file was modified for this report.
