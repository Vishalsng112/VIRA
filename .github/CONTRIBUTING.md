# Contributing to VIRA

Thank you for helping build VIRA. Contributions are open to everyone: code,
tests, docs, examples, bug reports and design review.

VIRA is modular. You can improve one sensor, one agent, one plugin or one page
without understanding the whole runtime.

---

## Quick start

Requirements: Python 3.11+, Git, and either Ollama (recommended) or an
OpenAI/Anthropic key. Docker is only needed for the container path.

Source install:

```bash
git clone https://github.com/Vishalsng112/VIRA.git
cd VIRA

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

Tests run in parallel by default through `pytest-xdist`. Use
`python3 -m pytest vira_server/tests -q -n0` when debugging serial order.

ollama pull qwen3.5:9b
python3 -m vira_server api
```

Open <http://localhost:8000>; the first visit creates the administrator.
For Docker, GPU, native Ollama and Windows/Mac instructions, follow
[docs/user/getting-started.md](../docs/user/getting-started.md).

Before your first chat:

```bash
python3 -m vira_server doctor
```

---

## VIRA in plain language

VIRA has four layers:

1. **Server** — FastAPI, dashboard/chat, SQLite/PostgreSQL, auth, devices,
   storage, jobs and the operator UI.
2. **Kernel** — an event bus, dispatcher, scheduler, state and metrics. Sensors
   and devices publish events; agents and background jobs subscribe.
3. **Agent runtime** — a bounded reasoning loop that can call permissioned tools,
   use memory/RAG, delegate to specialists and ask for approval before
   destructive actions.
4. **VIRA Link** — the Flutter device companion that captures consent-gated
   signals, stores them in an offline outbox and syncs to the server.

Useful mental model:

```text
device/sensor -> validated event -> stored fact -> agent context -> tool call -> answer
```

The server is the policy authority. Clients propose or capture; the server
enforces consent, access, retention and approval.

---

## Repository map

| Path | What lives there |
|---|---|
| `vira_server/api/` | app bootstrap, route plane and console shaping |
| `vira_server/cli/` | doctor, setup check, config migration and policy explanation |
| `vira_server/platform/` | lifecycle, settings, database, events, scheduler and observability |
| `vira_server/sdk/` | component and plugin SDK contracts |
| `vira_server/agent/` | agent definitions, runtime, runs, profiles and schedules |
| `vira_server/knowledge/` | scoped knowledge, memory and RAG |
| `vira_server/devices/` | device registration, consent, events, push, access and insights |
| `vira_server/execution/` | sandboxes, durable workspaces and object storage |
| `vira_server/identity/` | auth, organizations and family households |
| `vira_server/tools/` | Pydantic-first tool contract, catalog, policies and packs |
| `vira_server/security/` | approvals, grants, redaction and secrets |
| `vira_server/integrations/` | LLM adapters, plugins and notifications |
| `vira_server/operations/` | durable jobs, outbox, backups, alerts and worker |
| `vira_server/evaluation/` | evaluation contracts |
| `vira_server/tests/` | pytest suite mirrored by target area |
| `vira_server/web/` | web console source and built static assets |
| `vira_client/` | VIRA Link (Flutter) |
| `vira_server/web/frontend/` | VIRA Console source (Vite + Preact) |
| `examples/mcp/` | copyable MCP server examples |
| `docs/` | user manual, developer manual, reference |
| `scripts/` | installers, OpenAPI export, release and structure tooling |

---

## Your first change in 15 minutes

Start with an open issue labelled `good first issue`. A good first task has one
outcome, one or two files and a runnable check.

A reliable pattern:

1. Reproduce or read the target code.
2. Add or update a focused test.
3. Make the smallest change.
4. Run the focused test, then the relevant suite.
5. Update docs if behaviour, config, an API route or an extension point changed.

Example focused run:

```bash
python3 -m pytest vira_server/tests/test_security_admin.py -q
cd client && flutter test
```

---

## Testing

| What | Command |
|---|---|
| Full server suite | `python3 -m pytest vira_server/tests -q` |
| Doctor | `python3 -m vira_server doctor --no-docker` |
| Client analyze/test | `cd client && flutter analyze && flutter test` |
| Web console build | `cd vira_server/web/frontend && npm ci && npm run build` |
| Docs strict build | `./scripts/docs.sh build` |

Some tests need no model or network by design. Keep new tests deterministic and
offline unless they are explicitly live benchmarks.

Known environment note: `test_load_monitor` can fail on some hosts when the
memory store is unavailable; state that in the PR rather than hiding it.

---

## Extension examples

- [`examples/mcp/notes_server.py`](../examples/mcp/notes_server.py) — a real MCP
  stdio server.
- [Plugin SDK](../docs/dev/plugin-sdk.md) — register tools, routes and plugin
  entrypoints.

---

## Adding an agent

Prompt-defined specialists are the cheapest and safest extension:

```markdown
---
name: reading_coach
description: Use when the user asks what to read next.
tools: [reading_list]
max_steps: 3
---
You are VIRA's reading coach. Use reading_list before answering and never invent
entries.
```

Drop the file in `vira_server/agent/profiles/definitions/` and add focused tests
under `vira_server/tests/`. Plugin-provided definitions are registered through
the plugin context.

---

## Adding a sensor

1. Add `vira_server/devices/sensors.py`, subclassing `BaseSensor`.
2. Publish through the validated dispatcher, not the event bus.
3. Use a `domain.entity.action` event name.
4. Add a factory registration and a `config.yaml` entry.
5. Add a unit test with a fake source.

See [the server design](../docs/dev/designs/server/README.md).

---

## Event naming rules

All events use **`domain.entity.action`**:

| Pattern | Example | Valid |
|---|---|---|
| Three-part lowercase namespace | `sensor.battery.state` | Yes |
| Agent result | `agent.my_agent.result` | Yes |
| No namespace | `batterysensor` | No |
| CamelCase | `BatteryEvent` | No |

Reserved prefixes: `kernel.*`, `agent.registered`, `agent.unregistered`,
`workflow.*`.

---

## Pull request checklist

- [ ] The change has a focused test or a documented reason it cannot.
- [ ] I ran the relevant tests and pasted the result.
- [ ] New events follow `domain.entity.action`.
- [ ] New tools declare the smallest permission set and redact secrets.
- [ ] New config keys are documented.
- [ ] Public behaviour/API/plugin changes update `docs/`.
- [ ] New docs pages are added to `mkdocs.yml` nav.
- [ ] I updated `CHANGELOG.md` under `Unreleased` for user-visible changes.
- [ ] Architecture/product changes link a [decision log](../docs/dev/decision-log.md)
      entry or proposal.
- [ ] No credentials, real device data, session transcripts or generated docs
      are committed.

---

## Review, cadence and response targets

- Weekly roadmap review; monthly metrics/release review.
- Releases target the **first Tuesday of each month**; see
  [release process](../docs/dev/releases.md).
- Security reports: private triage within **2 business days**.
- Bugs/install failures: initial response within **3 business days**.
- Good first issues/features: initial response within **5 business days**.

These are targets, not contractual SLAs.

---

## Community standards

Be respectful, assume good intent and critique the change, not the person. The
[Code of Conduct](CODE_OF_CONDUCT.md) applies in issues, pull requests,
discussions and any project space.

---

## Getting help

- Open a bug/feature issue using the templates.
- Ask in Discussions for open-ended questions.
- For security issues use private reporting from `SECURITY.md`, never a public
  issue.
- Not sure an idea fits? Open a short issue before investing time.
