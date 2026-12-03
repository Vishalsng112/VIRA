# VIRA execution roadmap

Status: completed migration plan (historical)  
Last updated: 2026-12-02  
Owner: maintainers  
Audience: coding agents and contributors

This is the **task-level** roadmap. The product roadmap is
[ROADMAP.md](https://github.com/Vishalsng112/VIRA/blob/main/ROADMAP.md); the
subsystem roadmaps in this directory hold design detail. When this document and
another roadmap disagree about what to do next, **this document wins** until it
is updated.

Agents must read [`AGENTS.md`](https://github.com/Vishalsng112/VIRA/blob/main/AGENTS.md)
before changing code.

---

## Baseline snapshot

Measured on `main` (2026-12-03, after the component rewrite):

```text
python3 -m pytest vira/tests -q
718 passed, 32 warnings, 143 subtests passed in 11.12s
```

> Historical note: the P0–P3 tasks below are complete. The kernel and component
> rewrite is also complete. For the current architecture and future work, use
> [`component-integration.md`](../designs/component-integration.md), not this
> old migration backlog.

The original baseline (`432 passed, 1 failed`) was caused by the tooling
migration: a test still used the short name `sandbox` while the shipped config
and policy use `workspace.sandbox`. P0-01 fixed that, P0-02 restored local-safe
TLS defaults, and P1-01 added the qualified-name guard that prevents the class
of regression from returning.

Do not use this snapshot as proof that a future change is green. Re-run it before
and after every task.

---

## How an agent uses this roadmap

1. Work in **ID order**. Do not start a later phase while an earlier phase has an
   unblocked task.
2. Pick **one task per branch/PR**. Do not bundle unrelated cleanup.
3. Read the task's evidence links and the named files before editing.
4. Write or update the focused test **first**, then the smallest implementation.
5. Run the task's **acceptance command** and paste the result in the PR.
6. Update this file: set the task to `[x]` only when acceptance passes, and add
   the commit or PR reference.
7. If a task is blocked by an owner-only action, mark it `[owner]` and move to the
   next unblocked task. Never fake completion.

### Status legend

| Marker | Meaning |
|---|---|
| `[ ]` | Not started, available |
| `[~]` | In progress; do not start a competing task on the same files |
| `[x]` | Acceptance passed and recorded |
| `[owner]` | Requires credentials, accounts, hardware or people outside the repo |
| `[deferred]` | Explicitly not near-term |

### Task template

Every task below has the same fields:

- **Goal** — one user-visible or verifiable outcome.
- **Why** — the evidence that makes it worth doing now.
- **Files** — where to start; not an exhaustive list.
- **Steps** — the expected implementation path.
- **Acceptance** — the command or check that proves completion.
- **Depends on** — tasks that must land first.

---

## Invariants

These are not optional. A change that violates one is rejected even if tests pass.

1. **Qualified tool names only.** Tools are `namespace.verb` (`workspace.sandbox`,
   `database.query`, `vira.insights`). Do not reintroduce short names or the
   removed `vira.tools` package.
2. **Pydantic is the contract.** New tools declare `input_model` and
   `output_model`; JSON is the wire format, not the programming model.
3. **Server is the policy authority.** Consent, user/device scoping, approvals,
   retention and audit are enforced server-side, not only in the client UI.
4. **Docs must match code.** Do not document an unbuilt capability. When code and
   docs disagree, either fix the code or label the doc as a roadmap item.
5. **No personal or secret deployment values in tracked files.** Tracked config
   uses placeholders (`example.com`, empty hostnames, empty keys). Real values
   live in `.env` or the local config, both ignored.
6. **Tests are evidence.** A task is complete only when its acceptance command
   passes on the current tree. A passing unrelated suite is not evidence.
7. **Keep the scope honest.** Do not reintroduce removed experiments or unbuilt
   research as product claims.

---

## Phase P0 — Green baseline and migration truth

**Goal:** `main` is green, the shipped config works for a first local install,
and the repository no longer tells pre-migration stories.

**Exit criteria:** full server suite green; a fresh local install can log in over
HTTP; no stale tool paths in first-read docs; all five MCP domain servers have a
real stdio smoke test.

### P0-01 — Fix the sandbox approval regression

- **Status:** `[x]` (2026-12-02)
- **Goal:** The shipped approval policy and its test agree on qualified tool
  names, and the test actually asserts the destructive boundary.
- **Why:** This is the only failing test on `main`. It also hides a weaker test:
  the final `approvals.approval_reason(...)` call has no `assert`, so it cannot
  fail even when the policy is wrong.
- **Files:** `vira/tests/test_sandbox.py`, `config.yaml`,
  `vira/security/approvals.py`.
- **Steps:**
  1. Change the safe-tools assertion to `workspace.sandbox`.
  2. Call `approval_reason("workspace.sandbox", "execute", {"operation": "execute"}, config)`
     and assert it is `None`.
  3. Call `approval_reason("workspace.write_file", "execute", {"operation": "write"}, config)`
     and assert a reason is returned.
  4. Add one short comment explaining that config and tool names are qualified.
  5. Do **not** weaken `workspace.write_file` or `runtime.run` gating to make the
     test pass.
- **Acceptance:**
  ```bash
  python3 -m pytest vira/tests/test_sandbox.py -q
  python3 -m pytest vira/tests -q
  ```
  Both pass; the full suite reports `433 passed` or the then-current total.
- **Depends on:** none.

### P0-02 — Make the shipped config safe for a local first run

- **Status:** `[x]` (2026-12-02; automated session check and compose config)
- **Goal:** A user who runs `docker compose up` and opens `http://localhost:8000`
  can create an account and sign in without a TLS proxy.
- **Why:** `config.yaml` currently ships `auth.https_only: true`, while the README
  tells local users to keep it `false`. With a secure-only session cookie, the
  default local install cannot persist a session over HTTP. The same file also
  contained a maintainer-specific Cloudflare hostname and defaulted
  `access.provider` to `cloudflare`, which is not a neutral first-run default.
- **Files:** `config.yaml`, `.env.example`, `docs/user/security.md`,
  `docs/user/install/docker.md`, `docs/user/remote-access.md`,
  `vira/doctor.py`, `vira/tests/test_doctor.py`.
- **Steps:**
  1. Set the tracked default to a local-safe config: `auth.https_only: false`,
     `access.provider: auto`, blank `cloudflare.public_url` and
     `cloudflare.hostname`, with comments explaining the public-deployment
     override.
  2. Confirm the guided Cloudflare/Tailscale setup and the public-deployment docs
     set `https_only: true` when TLS is active.
  3. Add a doctor check that warns when cookies are secure-only but the configured
     access URL is plain HTTP, and when HTTPS is on but no TLS/access provider is
     configured.
  4. Add or update a doctor test for both directions.
  5. Document the mode in `.env.example`, `config.yaml` comments and the
     troubleshooting guide; environment overrides are not the source of truth
     for this setting.
- **Acceptance:**
  ```bash
  python3 -m pytest vira/tests/test_doctor.py vira/tests/test_security_hardening.py -q
  docker compose config >/dev/null
  ```
  Plus a first-run session check: create the admin, sign in over HTTP, and
  confirm `Set-Cookie` has no `Secure` flag and `/api/v1/auth/me` stays
  authenticated. A container/browser repeat remains a release check.
- **Depends on:** none.

### P0-03 — Reconcile first-read docs with the tooling migration

- **Status:** `[x]` (2026-12-02)
- **Goal:** A new contributor or agent does not follow a path that no longer
  exists.
- **Why:** The migration removed the legacy tools package, but these still
  pointed at it or at legacy names:
  - `CONTRIBUTING.md` repository map pointed at the removed path.
  - `docs/dev/plugin-sdk.md` used a short tool alias while the tool is registered
    with a qualified name.
  - `docs/roadmap.md` said the current priority was Phase 1, which is already
    complete.
  - `docs/dev/good-first-issues.md` referenced a missing test file without
    listing it as the file to create.
- **Files:** `CONTRIBUTING.md`, `docs/dev/plugin-sdk.md`, `docs/roadmap.md`,
  `docs/dev/good-first-issues.md`, `docs/dev/architecture/framework.md`,
  `mkdocs.yml`.
- **Steps:**
  1. Replace `vira/tools/` with `vira/tooling/` and list `vira/mcp/servers/`
     separately in the repository map.
  2. Change the plugin example to `tools=["acme.forecast"]` and add a sentence
     that definition tool names are qualified.
  3. Rewrite the "current priority" section of `docs/roadmap.md` to point at this
     execution roadmap and the current P0 phase.
  4. Replace the missing EventBus test path with the actual test file, or remove
     the task if the test already exists under another name.
  5. Add this page to the MkDocs roadmap navigation.
- **Acceptance:**
  ```bash
  grep -rn "vira/tools/" CONTRIBUTING.md docs README.md
  grep -rn "acme_forecast" docs examples
  ./scripts/docs.sh build
  ```
  The first two greps return no matches (except intentional historical notes),
  and the strict docs build passes.
- **Depends on:** none.

### P0-04 — Add a real MCP stdio smoke test for every domain

- **Status:** `[x]` (2026-12-02)
- **Goal:** Every shipped domain server starts as a subprocess, lists its tools,
  and completes one real call.
- **Why:** `vira/tests/test_tooling_servers.py` exercises the workspace stdio
  server end to end, but `web`, `runtime`, `database` and `vira_core` only have
  in-process coverage. A broken `python -m ...server` entrypoint would not be
  caught.
- **Files:** `vira/tests/test_tooling_servers.py`, `vira/mcp/servers/*/server.py`.
- **Steps:**
  1. Parameterize the existing stdio test over the five domains.
  2. For each server, assert the manifest name and the expected qualified tool
     list.
  3. Call one read-only tool per domain (for example `vira.context`,
     `database.tables`, `web.search` only if network is mocked, `runtime.run`
     with a safe `whoami`).
  4. Skip network-dependent calls behind the existing offline convention; do not
     make CI depend on the public internet.
- **Acceptance:**
  ```bash
  python3 -m pytest vira/tests/test_tooling_servers.py -q
  ```
- **Depends on:** none.

### P0-05 — Record this roadmap and the agent contract

- **Status:** `[x]` (2026-12-02, initial change)
- **Goal:** An agent starting in a fresh session finds the execution plan and the
  hard rules without human explanation.
- **Why:** `ROADMAP.md` is a product roadmap with almost every phase complete, so
  a fresh agent has no obvious "start here" task list.
- **Files:** `AGENTS.md`, `docs/dev/roadmap/execution.md`, `ROADMAP.md`,
  `README.md`, `mkdocs.yml`.
- **Steps:**
  1. Keep `AGENTS.md` at the repository root with the canonical commands,
     invariants and task-selection protocol.
  2. Link this page from `ROADMAP.md`, `docs/roadmap.md` and the MkDocs nav.
  3. Add one sentence to the README docs list so humans can find it too.
- **Acceptance:**
  ```bash
  test -f AGENTS.md
  grep -n "execution.md" ROADMAP.md docs/roadmap.md mkdocs.yml README.md
  ./scripts/docs.sh build
  ```
- **Depends on:** P0-03 for the docs nav edit.

---

## Phase P1 — Post-migration hardening

**Goal:** The new tooling contract is enforced by tests and CI, not only by
convention, and the next regression is caught before merge.

**Exit criteria:** every P1 task has a deterministic test; CI runs the guard
tests; full suite green; no unqualified tool name in tracked configuration.

### P1-01 — Add a qualified-tool-name guard

- **Status:** `[x]` (2026-12-02)
- **Goal:** A test fails when configuration, manifests, evaluation data or agent
  definitions use a legacy/unqualified tool name.
- **Why:** P0-01 is exactly this class of bug. Review alone did not catch it.
- **Files:** new `vira/tests/test_tooling_names.py`, `config.yaml`,
  `vira/evaluation/suites.py`, `examples/plugins/*/plugin.py`,
  `vira/agent/definitions/*.md`.
- **Steps:**
  1. Collect every tool reference from `config.yaml` (`tools.expose`,
     `tools.pinned`, `context_tools`, `security.policy`, `tool_timeouts`).
  2. Collect tool names declared by `vira/tooling/servers/*` and registered by
     examples.
  3. Assert every reference either contains a dot or is an intentional permission
     glob.
  4. Assert known legacy short names (`sandbox`, `filesystem`, `web_search`,
     `database_query`, `rag_search`, `insights`, `knowledge_search`) do not
     appear as tool references.
  5. Keep the failure message actionable: print the file, key and value.
- **Acceptance:**
  ```bash
  python3 -m pytest vira/tests/test_tooling_names.py -q
  ```
- **Depends on:** P0-01, P0-03.

### P1-02 — Tool contract conformance matrix

- **Status:** `[x]` (2026-12-02)
- **Goal:** Every registered tool proves the same contract behaviour: invalid
  input, typed error, timeout, output validation and envelope shape.
- **Why:** The contract is only real if all domain tools honour it. One migrated
  tool with a raw dict return or an uncaught exception breaks agents at runtime.
- **Files:** `vira/tests/test_tooling_contract.py`, `vira/tooling/contract.py`,
  `vira/tooling/servers/**/tools.py`.
- **Steps:**
  1. Build the registry from `vira.tooling.servers.all_tools()`.
  2. For every tool, assert `input_model`, `output_model`, non-empty title,
     description, `when_to_use`, category and tags.
  3. Invoke each tool with `{}` and assert a structured `invalid_arguments`
     envelope rather than an exception (except tools that legitimately accept no
     arguments; mark those explicitly).
  4. Add a deliberately slow test tool and assert the configured timeout produces
     a structured error.
  5. Add an output-model failure case.
- **Acceptance:**
  ```bash
  python3 -m pytest vira/tests/test_tooling_contract.py vira/tests/test_tooling_servers.py -q
  ```
- **Depends on:** P0-04.

### P1-03 — Make the plugin SDK example executable

- **Status:** `[x]` (2026-12-02)
- **Goal:** The example in `docs/dev/plugin-sdk.md` loads as a real plugin and
  its tool is discoverable and callable.
- **Why:** The doc currently registers `acme.forecast` but tells agents to allow
  `acme_forecast`. Copy-paste currently produces a broken plugin.
- **Files:** `docs/dev/plugin-sdk.md`, `vira/tests/test_examples.py`,
  `examples/plugins/hello_world/**`.
- **Steps:**
  1. Fix the example tool reference to `acme.forecast`.
  2. Add a test that builds a temporary plugin from the documented snippet and
     asserts `acme.forecast` appears in the catalog.
  3. Assert the prompt-definition tools list is also updated to the qualified
     name.
- **Acceptance:**
  ```bash
  python3 -m pytest vira/tests/test_examples.py -q
  ```
- **Depends on:** P0-03.

### P1-04 — Validate configuration and doctor coherence

- **Status:** `[x]` (2026-12-02)
- **Goal:** Invalid or contradictory configuration is caught with a fix, not a
  runtime surprise.
- **Why:** The HTTPS/cookie mismatch in P0-02 was a config-level contradiction
  that tests did not catch. Config keys also drift faster than docs.
- **Files:** `vira/doctor.py`, `vira/config.py` (or the current config loader),
  `vira/tests/test_doctor.py`, `docs/reference/configuration.md`.
- **Steps:**
  1. Add a schema or allow-list of known top-level and nested config keys.
  2. Warn on unknown keys and on contradictory combinations (secure cookies with
     HTTP, public provider with no hostname, push relay with no URL).
  3. Add doctor checks with one-line fixes.
  4. Document each check in the configuration reference.
- **Acceptance:**
  ```bash
  python3 -m vira doctor --no-docker --json
  python3 -m pytest vira/tests/test_doctor.py -q
  ```
- **Depends on:** P0-02.

### P1-05 — Docs truth CI

- **Status:** `[x]` (2026-12-02)
- **Goal:** Broken relative links, stale repository paths and removed symbols fail
  CI.
- **Why:** P0-03 found four stale references by hand. The repository deserves a
  mechanical check.
- **Files:** new `scripts/check_docs.py`, `.github/workflows/docs.yml`,
  `docs/dev/good-first-issues.md`.
- **Steps:**
  1. Scan Markdown files for relative links and fail on missing targets.
  2. Fail on known removed paths (`vira/tools/`, `vira/tools.py`) outside
     historical notes.
  3. Print every failure as `file:line: message`.
  4. Add the script to the strict docs workflow.
  5. Keep it fast and dependency-free; reuse the docs venv only if needed.
- **Acceptance:**
  ```bash
  python3 scripts/check_docs.py
  ```
- **Depends on:** P0-03.

### P1-06 — Catalog retrieval quality and regression data

- **Status:** `[x]` (2026-12-02)
- **Goal:** Tool search has a measured top-1/top-3 baseline, and changes cannot
  silently make discovery worse.
- **Why:** `ToolCatalog.search` is lexical scoring. The evaluation suite has 11
  cases, which is enough to start but not enough to protect prompt-scoped
  discovery at scale.
- **Files:** `vira/tooling/catalog.py`, `vira/evaluation/suites.py`,
  `docs/dev/benchmarks/tool-use.md`.
- **Steps:**
  1. Expand the deterministic tool-selection set to at least 40 realistic
     queries across devices, database, workspace, web, knowledge and runtime.
  2. Record top-1 and top-3 accuracy in the evaluation output.
  3. Add alias/tag cases that currently fail, then improve scoring or aliases.
  4. Do not add embeddings or network calls by default; if experimented with,
     keep them behind an explicit config flag and record the trade-off.
- **Acceptance:**
  ```bash
  python3 scripts/evaluate.py
  python3 -m pytest vira/tests/test_benchmark.py -q
  ```
- **Depends on:** P1-01.

### P1-07 — Tool execution observability and audit conformance

- **Status:** `[x]` (2026-12-02)
- **Goal:** Every tool call records qualified name, agent, user, run, duration,
  outcome and redacted arguments.
- **Why:** The platform claims auditable tool calls. After the namespace
  migration, audit rows and timelines must use the new names consistently.
- **Files:** `vira/tooling/executor.py`, `vira/security/redaction.py`,
  `vira/agent_runtime/run_store.py`, `vira/tests/test_phase5.py`,
  `vira/tests/test_security_phase3.py`.
- **Steps:**
  1. Add a table-driven test for a successful call, a denied approval, a timeout
     and a tool error.
  2. Assert the audit/timeline row uses `namespace.tool` and never the short name.
  3. Assert secret-shaped arguments are redacted.
  4. Confirm the dashboard run timeline still renders the events.
- **Acceptance:**
  ```bash
  python3 -m pytest vira/tests/test_phase5.py vira/tests/test_security_phase3.py -q
  ```
- **Depends on:** P1-02.

### P1-08 — MCP failure recovery

- **Status:** `[x]` (2026-12-02)
- **Goal:** A crashed, slow or misconfigured MCP server degrades to a clear tool
  error and recovers on the next call.
- **Why:** The platform now treats MCP as a real integration boundary, but the
  tests mostly cover the happy path.
- **Files:** `vira/tooling/mcp.py`, `vira/tooling/mcp_tool.py`,
  `vira/mcp/connection.py`, `vira/tests/test_tooling_servers.py`.
- **Steps:**
  1. Add a fake stdio server that exits mid-session.
  2. Assert the tool returns a structured error with a retry hint, not a hang.
  3. Assert reconnect works on the next invocation.
  4. Add an initialization-timeout case.
- **Acceptance:**
  ```bash
  python3 -m pytest vira/tests/test_tooling_servers.py -q
  ```
- **Depends on:** P0-04.

### P1-09 — Reconcile subsystem roadmaps with reality

- **Status:** `[x]` (2026-12-02)
- **Goal:** Checked and unchecked boxes in server/client/agent roadmaps match the
  code, so agents do not rebuild shipped features.
- **Why:** `docs/dev/roadmap/server.md` still leaves guardrails and the agent
  scheduler unchecked even though approvals and `vira/agent/proactive.py` exist.
  `ROADMAP.md` calls Phase 3 complete while the server roadmap calls the DR drill
  open.
- **Files:** `docs/dev/roadmap/server.md`, `docs/dev/roadmap/client.md`,
  `docs/dev/roadmap/agents.md`, `ROADMAP.md`.
- **Steps:**
  1. For each unchecked item, find the implementation or open an issue; update
     the checkbox and add a one-line evidence link.
  2. Move genuinely unbuilt work into P2 below.
  3. Keep the product roadmap's phases and this page's tasks consistent.
- **Acceptance:**
  ```bash
  grep -rn "\[ \]" docs/dev/roadmap ROADMAP.md
  ```
  Every remaining unchecked item is either in P2/P3 here or explicitly
  `[owner]`/`[deferred]`.
- **Depends on:** P1-01 through P1-08 (so statuses reflect tested code).

---

## Phase P2 — Product gaps (start only after P0 and P1 exit)

These are real gaps, not migration cleanup. Do not start them while P0/P1 has an
unblocked task.

### P2-01 — Insight API v2 and explainability

- **Status:** `[x]` (2026-12-02)
- **Why:** `docs/dev/roadmap/server.md` lists daily/weekly summaries, trends,
  comparisons, top apps/categories, focus, health and fleet views as open.
- **Files:** `vira/insights/`, `vira/api/routes_insights.py`,
  `client/lib/features/insights/`, `docs/reference/api.md`.
- **Acceptance:** A test creates fixture events, requests a weekly summary, and
  asserts every recommendation links to an aggregate row and a date range.
- **Depends on:** P1-06, P1-07.

### P2-02 — Insight feedback, goals and action layer

- **Status:** `[x]` (2026-12-02)
- **Why:** Feedback tables and memory feedback exist, but the user-facing insight
  feedback loop, goals/preferences and approved actions remain listed as open.
- **Files:** `vira/insights/`, `vira/api/routes_insights.py`,
  `vira/family/`, `client/lib/features/insights/`.
- **Acceptance:** A user can mark an insight useful/not useful, set a focus goal,
  and request a focus session; the action requires approval and is audited.
- **Depends on:** P2-01.

### P2-03 — Close the client notification and context gap

- **Status:** `[x]` (2026-12-02)
- **Why:** OS notification scheduling is explicitly not built; in-app reminders
  are. GNOME extension onboarding and native Windows/macOS probes are open in the
  client roadmap.
- **Files:** `client/lib/services/notifications/`, `client/linux/`,
  `client/windows/`, `client/macos/`, `docs/user/platforms.md`.
- **Acceptance:** A scheduled reminder produces an OS notification on at least
  Android and Linux, with an honest unavailable state elsewhere; no collector
  silently reports data it cannot capture.
- **Depends on:** P2-02.

### P2-04 — Operational alerting and anomaly checks

- **Status:** `[x]` (2026-12-02)
- **Why:** The server roadmap still lists alerting for credential expiry, agent
  failures and disk/database pressure, plus agent anomaly checks, as open.
  `/api/v1/ops/alerts` already covers outbox, jobs and stale devices.
- **Files:** `vira/observability.py`, `vira/jobs/`, `vira/api/routes_admin.py`,
  `docs/dev/runbooks/`.
- **Acceptance:** Each condition raises a visible alert with a runbook link; a
  test injects the condition and asserts the alert.
- **Depends on:** P1-07.

### P2-05 — Cross-user fuzzing and accessibility

- **Status:** `[x]` (2026-12-02)
- **Why:** Isolation tests exist for listed surfaces, but fuzzing ingestion/auth/
  tools and an accessibility/localization pass remain open in the server roadmap.
- **Files:** `vira/tests/test_security_phase3.py`, `vira/web/static/`,
  `docs/dev/security/threat-model.md`.
- **Acceptance:** A seeded fuzz test runs in CI without cross-user leakage; the
  dashboard passes keyboard-only and screen-reader smoke checks.
- **Depends on:** P1-08.

---

## Phase P3 — Adoption and external validation

These are **owner actions**. Agents can prepare docs, checklists and automation,
but cannot complete them.

- `[owner]` **P3-01 — Publish five external tester results.** Phase 1 asks for
  five testers, four of whom can repeat the positioning in one sentence.
- `[x]` **P3-02 — Update GitHub description and topics.** Done using the
  human-written copy in `ROADMAP.md`.
- `[owner]` **P3-03 — Recruit three external contributors with merged changes.**
- `[owner]` **P3-04 — Sign and notarize Apple builds.** Artifacts exist; signing
  needs Apple credentials.
- `[owner]` **P3-05 — Publish store listings.** Needs Play/App Store accounts.
- `[x]` **P3-06 — Keep the release cadence and changelog current.** VIRA 0.7.0
  shipped; 0.7.1 fixes the first-run database and demo issues found in the clean
  install test.

---

## Explicit non-goals

Do not spend time on these unless the owner reopens them:

- Always-on sensing by default.
- A hosted multi-tenant SaaS product.
- Full mobile parity with the server dashboard.
- Compliance certifications.
- Full UI localization.

---

## Dependency graph

```text
P0-01 ─┬─> P1-01 ─┬─> P1-06
       │          └─> P1-09
P0-02 ──> P1-04
P0-03 ─┬─> P0-05
       ├─> P1-01
       ├─> P1-03
       └─> P1-05
P0-04 ──> P1-02 ──> P1-07 ──> P2-04
       └─> P1-08 ────────────> P2-05

P1-06 ──> P2-01 ──> P2-02 ──> P2-03
P1-07 ──> P2-04
P2-01..05 ──> P2 exit ──> P3
```

---

## Phase exit checklist

### P0 exit

- [x] `python3 -m pytest vira/tests -q` is green (433 passed, 2026-12-02).
- [ ] Fresh local Docker install signs in over HTTP (automated cookie/session
      check passed 2026-12-02; container/browser repeat pending).
- [ ] No tracked config contains a real hostname or secret.
- [x] First-read docs use `vira/tooling/` and qualified tool names.
- [x] All five domain MCP servers have a stdio smoke test.
- [ ] `AGENTS.md` and this page are linked from the roadmap navigation.

### P1 exit

- [x] Qualified-tool-name guard runs in CI (`.github/workflows/tests.yml`).
- [x] Every domain tool passes the contract conformance matrix.
- [x] Plugin SDK example is executable in a test.
- [x] Config/doctor coherence checks exist.
- [x] Docs truth CI passes (`scripts/check_docs.py`).
- [x] Tool-selection baseline is recorded (43/43 top-1, 43/43 top-3).
- [x] Audit/timeline rows use qualified names and redact secrets.
- [x] MCP failure recovery is tested.
- [x] Subsystem roadmaps agree with the code; remaining open items are tracked
      as P2/P3 or explicitly `[owner]`/`[deferred]`.

### P2 exit

- [x] Insight v2 and explainability are shipped and tested.
- [x] Feedback, goals and an approval-gated action layer work end to end.
- [x] OS notifications work on at least two platforms with honest fallbacks
      (OS scheduling on Android/iOS/macOS/Windows; foreground timer on Linux/web).
- [x] Operational alerts and runbooks exist.
- [x] Fuzz and accessibility checks run in CI (`test_fuzz_isolation.py`,
      `test_accessibility.py`).

---

## Update protocol

When a task lands:

1. Set its status to `[x]` and add `(commit <sha>)` or `(PR #<n>)`.
2. Update the baseline snapshot at the top with the new full-suite result.
3. If the task changed a public claim, update `README.md` and `ROADMAP.md` in the
   same PR.
4. If the task changes architecture or a product decision, add an entry to
   `docs/dev/decision-log.md`.
5. If a new gap is discovered, add it under the correct phase instead of doing
   it opportunistically.
