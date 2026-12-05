# AGENTS.md

Instructions for coding agents working in the VIRA repository.

## Start here

Read these in order before changing code:

1. [`docs/dev/roadmap/vira_server.md`](docs/dev/roadmap/vira_server.md) — the
   active work queue for `vira_server`.
2. [`docs/dev/designs/server/README.md`](docs/dev/designs/server/README.md) —
   the server design.
3. [`docs/project/ROADMAP.md`](docs/project/ROADMAP.md) — product phases and public positioning.
4. [`CONTRIBUTING.md`](.github/CONTRIBUTING.md) — developer workflow and repository map.
5. [`docs/dev/roadmap/client.md`](docs/dev/roadmap/client.md) for VIRA Client work.
6. [`docs/dev/migration/vira-server-cutover.md`](docs/dev/migration/vira-server-cutover.md)
   for the legacy data importer, dry-run report, dual-run procedure and
   rollback path.

The VIRA Server roadmap wins over any other engineering plan.

## What VIRA is

VIRA is a self-hosted, local-first context and tool server for AI agents. It
gives agents permissioned access to devices, memory, data and MCP tools. The
server is Python/FastAPI; `vira_client/` is the Flutter client application (VIRA Client).

```text
device/sensor -> validated event -> stored fact -> agent context -> tool call -> answer
```

The server is the policy authority. Consent, user/device scoping, approvals,
retention and audit are enforced server-side.

## Task protocol

1. Pick the lowest-numbered unblocked task in the VIRA Server roadmap.
2. Work one task per branch/PR. Do not bundle opportunistic cleanup.
3. Read the task's named files and evidence links first.
4. Add or update the focused test before or with the implementation.
5. Run the task's acceptance command, then the full server suite.
6. Update the task checkbox and the baseline snapshot only after acceptance
   passes. Never mark an untested task complete.
7. If a task needs credentials, accounts, people or hardware, mark it `[owner]`
   and move on.

Do not reopen the "Deferred research and explicit non-goals" list in
`docs/project/ROADMAP.md` unless the owner asks.

## Bug-fix protocol: root-cause ownership

This protocol is mandatory for every bug fix. Do not edit code until the
diagnosis below is complete and recorded in the task response or pull request
description. "Make the symptom disappear" is not a fix.

### Required diagnosis before editing

Record all of the following:

```text
Symptom:
Failing boundary:
First point where the invariant is violated:
Owning module / contract:
Why the fix belongs there:
Minimal change:
Files I will touch:
Files I will NOT touch:
New files needed (justify each):
Boundary test that proves the fix:
```

Then apply these rules:

1. **Fix the owner, not the observer.** Put the fix in the module that owns the
   broken contract or invariant. The module that reports an error is not
   automatically the module that should change.
2. **Never weaken validation, authorization, approval or schema checks to make
   an invalid request pass.** If the kernel or policy layer rejects a request,
   fix the producer that emitted the invalid request unless the contract itself
   is wrong.
3. **Do not add a wrapper, adapter, helper, duplicate model or new service
   unless the owning module's contract requires it.** The diagnosis must justify
   every new file and abstraction. Reuse existing contracts and types first.
4. **Do not make an isolated module depend on unrelated modules to work around
   a bug.** If a cross-module edit seems necessary, stop and explain which
   contract is wrong. If the contract is genuinely wrong, change the contract
   and all consumers together, and add a contract test.
5. **Test the real boundary.** The regression test must exercise the contract or
   integration where the bug occurred. Do not add a test that only mocks the
   broken boundary and validates the workaround.
6. **Stop when the root cause is unknown.** Do not guess, duplicate code or add
   defensive layers to hide an unexplained failure. Report what was ruled out
   and what evidence is still missing.
7. **Keep the diff minimal and local to the diagnosed owner.** Unrelated
   refactors, renames and opportunistic cleanup are not part of a bug fix.

### Worked example

A bad fix: the kernel rejects an event emitted by the Ollama integration, so the
agent loosens kernel validation or adds a wrapper that bypasses the event
contract. This hides the producer bug, weakens a shared boundary and creates a
second failure mode.

A correct fix: diagnose that the first violated invariant is in the Ollama
producer, validate and map its payload to the existing event contract, retry or
fail explicitly in the Ollama adapter, and add a test that feeds the produced
event through the real kernel contract validator. The kernel, authorizer and
event schema stay untouched.

## Typing protocol

All new and modified code must be explicitly typed. Python is dynamically
typed at runtime, so annotations and validation are the contract; do not rely on
inference for data that crosses a boundary.

Rules:

1. **Annotate every new or changed function and method** — all parameters and
   the return type. Do not add untyped helpers.
2. **Use concrete types at boundaries.** Prefer Pydantic models, dataclasses,
   `TypedDict`, enums, protocols and concrete generics (`dict[str, str]`,
   `list[ToolCall]`, `tuple[str, ...]`). Never use bare `dict`, bare `list` or
   bare `tuple` in a public contract.
3. **Avoid `Any` and `object`.** They are allowed only at a raw external
   boundary (JSON, YAML, provider payload) and the value must be validated into a
   typed model immediately. Every `Any` must be justified in the diagnosis or
   pull request.
4. **Do not let a dynamic value flow inward.** Validate/coerce it at the edge,
   then pass the typed value. Do not propagate `dict[str, Any]` through core
   modules.
5. **Annotate local variables when the type is not obvious**, especially values
   returned from persistence, HTTP, JSON or plugin boundaries. Do not leave an
   inferred `Any` in new code.
6. **Use `X | None` for nullable values** and make optionality explicit in the
   model. Do not use implicit `Optional`.
7. **No unexplained `# type: ignore`.** Fix the type or document why the ignore
   is unavoidable.
8. **Typing applies to bug fixes too.** A bug fix must not introduce new
   untyped code, even if the surrounding legacy code is untyped.

If a static type checker is configured for the repository, it must pass for
new and changed files. Do not add a checker as part of an unrelated bug fix.

## Git and release safety

- **Do not commit, push, create tags or publish releases unless the user
  explicitly asks for that action in the current request.**
- "Implement this", "do the recommended work" or "finish the task" is not
  permission to commit, push, tag or release.
- Preparing files, running tests, and writing release notes are fine; stop
  before the git/release action and report what is ready.
- If the user explicitly asks for a release, follow the release workflow and
  report the published URL and artifact list.

## Invariants

- **Qualified tool names only:** `namespace.verb`, for example
  `dev.exec`, `knowledge.search`, `database.query`.
- **One tooling layer:** the tool framework and packs live under
  `vira_server/tools/`.
- **Pydantic-first tools:** every tool declares `input_model` and
  `output_model`; JSON is the wire format.
- **No personal or secret values in tracked files:** use `example.com`, empty
  hostnames and empty keys in `config.yaml`, `.env.example` and docs.
- **Docs must match code:** do not document unbuilt capabilities as shipped.
  Mark future work as roadmap.
- **Respect user work:** never delete or overwrite unrelated local changes,
  untracked notes, `data/`, `.venv/`, `dist/` or generated client artifacts.

## Canonical commands

Run from the repository root unless noted.

| Purpose | Command |
|---|---|
| Install dev/test tools | `pip install -r requirements-dev.txt` |
| Full server suite | `python3 -m pytest vira_server/tests -q` (parallel via pytest-xdist) |
| One test module | `python3 -m pytest vira_server/tests/<area>/test_<name>.py -q` |
| Doctor | `python3 -m vira_server doctor` |
| Docs strict build | `./scripts/docs.sh build` |
| Docs preview | `./scripts/docs.sh serve` |
| Client checks | `cd vira_client && dart format --set-exit-if-changed lib test tool && flutter analyze && dart run tool/check_no_comments.dart && dart run tool/check_imports.dart && flutter test` |
| Web console build | `cd vira_server/web/frontend && npm ci && npm run build` |
| Compose validation | `docker compose --env-file .env.example -f deploy/compose.yaml config >/dev/null` |

Re-measure the test baseline before relying on any recorded number.

## Repository map

| Path | Contents |
|---|---|
| `vira_server/api/` | FastAPI app, dependencies, route plane and console shaping |
| `vira_server/api/kernel_host.py` | process composition root and kernel boot |
| `vira_server/api/routes/` | HTTP route modules grouped by domain |
| `vira_server/cli/` | doctor, setup check, config migration and policy explanation |
| `vira_server/tools/` | Pydantic tool contract, catalog, policy, registry and executor |
| `vira_server/tools/packs/` | `web`, `workspace`, `shell`, `sandbox`, `knowledge`, `database`, `vira` tool packs |
| `vira_server/agent/` | agent definitions, runtime, runs, events, schedules and subagents |
| `vira_server/agent/profiles/` | markdown profile loader and built-in definitions |
| `vira_server/core/` | errors, event schemas, component contracts and primitives |
| `vira_server/platform/` | lifecycle, settings, database, events, scheduler and observability |
| `vira_server/knowledge/` | scoped knowledge store, memory, embeddings and RAG |
| `vira_server/execution/` | Bubblewrap sandbox, workspaces and local/S3 storage |
| `vira_server/identity/` | users, sessions, principals, organizations and family households |
| `vira_server/devices/` | registration, credentials, consent, events, push, access and insights |
| `vira_server/security/` | approvals, grants, redaction and secret helpers |
| `vira_server/integrations/` | Ollama/OpenAI/Anthropic adapters, plugins and notifications |
| `vira_server/operations/` | durable jobs, outbox, backups, alerts and worker |
| `vira_server/sdk/` | stable component and plugin SDK |
| `vira_server/tests/` | pytest suite mirrored by target area with shared fixtures |
| `vira_server/web/` | web console source and built static assets |
| `vira_client/` | VIRA Client (Flutter) |
| `examples/mcp/` | copyable MCP server examples |
| `docs/` | user manual, developer manual, reference and roadmaps |
| `scripts/` | installers, reference export, release and structure tooling |

## Where to change what

- **New tool:** add it to the relevant pack in
  `vira_server/tools/packs/<domain>/` with Pydantic models and metadata;
  register it; add a contract test and a catalog entry.
- **New agent:** add a markdown profile in
  `vira_server/agent/profiles/definitions/` and focused tests.
- **New API route:** add a module under `vira_server/api/routes/` and mount it in
  the route plane; update `docs/reference/api.md` and the OpenAPI contract test.
- **Policy or approval change:** update `vira_server/security/` and the relevant
  tests together.
- **Client collector:** follow `docs/dev/roadmap/client.md` §10; update the
  capability matrix and `vira_client/README.md`.
- **Docs-only change:** keep claims tied to code or tests; run the strict docs
  build.

## Definition of done

A task is done only when:

- [ ] the root-cause ownership diagnosis is recorded and the fix matches its
      owning module/contract;
- [ ] no new wrapper, duplicate model/helper or abstraction was added without
      an explicit justification in the diagnosis;
- [ ] every new or changed function/method is fully typed and no new untyped
      `Any`, bare `dict`/`list`/`tuple` or unexplained `# type: ignore` was
      introduced;
- [ ] the focused acceptance command passes;
- [ ] `python3 -m pytest vira_server/tests -q` passes (or the only failure is a
      known, separately tracked blocker);
- [ ] docs/configuration references are updated when behaviour changes;
- [ ] the VIRA Server roadmap checkbox and evidence link are updated;
- [ ] no secret, personal hostname or generated artifact is added to git.

## Owner-only actions

Do not fake or claim completion of work that needs the owner: publishing GitHub
metadata, recruiting external testers/contributors, Apple signing credentials,
store accounts, or hardware-specific validation. Mark those `[owner]` in the
roadmap.
