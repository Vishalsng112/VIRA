# Native agent engine — remaining layers

Status: all seven layers implemented
Last updated: 2026-12-02
Scope: complete the native tool-calling engine so VIRA agents match the
operating model of modern coding agents (OpenCode, Claude Code, Codex) while
keeping VIRA's server-side permissions, approvals, audit and local-first
constraints.

The first implementation layer is already shipped:

- [x] Native `chat(messages, tools)` transport for Ollama, OpenAI and Anthropic.
- [x] Structured `NativeLoop` with native tool calls, parallel read-only calls,
  step/time budgets, duplicate and unknown-tool guards, context compaction and
  a forced final answer.
- [x] One-time fallback to the text loop when a model has no tool support.
- [x] Tool metadata in the agent catalog (tags, aliases, side effects, actions).
- [x] `workspace.edit_file` and `workspace.glob`.
- [x] OpenCode-style `mode`, `hidden`, `steps` and ordered `permissions` in
  markdown sub-agents.

Related documents:

- [Agent design](../architecture/agent-design.md)
- [Agent architectures](../architecture/agent-architectures.md)
- [Tooling](../architecture/tooling.md)
- [Agent roadmap](agents.md)
- [Component integration](../designs/component-integration.md)

---

## Principles

1. **One layer per branch/PR.** Each layer is independently shippable and
   testable. Do not bundle layers.
2. **Server is the authority.** Permissions, approvals, user/device scoping,
   retention and audit stay server-side. A provider or model never becomes the
   security boundary.
3. **Native first, text fallback.** Every capability must degrade safely for
   models without native tool calling.
4. **Bounded by default.** Every run has step, time, token, tool-output and
   concurrency limits. Background work has its own limits.
5. **Observable.** Every new state transition produces a progress event and a
   durable timeline entry.
6. **No secret or cross-user leakage.** Subagents, skills, questions and
   approvals inherit the parent's authenticated identity, never a global one.

## Dependency order

```text
Layer 1  Approvals + ask permissions ──┐
Layer 2  Streaming + TTFT ─────────────┤
Layer 3  Background subagents ─────────┼──> Layer 6  Agent profiles + discovery
Layer 4  Summarised compaction ────────┤
Layer 5  todo / skill / question ──────┘
                                              Layer 7  Evaluation + hardening
```

Recommended execution order is the numeric order. Layers 1, 2, 4 and 5 are
independent of each other; Layer 3 unlocks Layer 6, and Layer 7 closes the
program once the rest is stable.

## Layer summary

| Layer | Goal | Size | Depends on | Primary risk |
|---|---|---|---|---|
| 1 | Ask-before-write with single-use approvals | M | — | Duplicate execution after resume |
| 2 | Stream tokens and tool calls to the UI | M | — | Provider stream differences |
| 3 | Background subagent sessions with fresh context | L | — | Orphaned work on restart |
| 4 | LLM-summarised compaction for long runs | M | — | Summary of untrusted content |
| 5 | `todo`, `skill`, `question` tools | M | — | Interactive pause semantics |
| 6 | Full agent profiles + discovery + hot reload | M | 3 | Config/definition conflicts |
| 7 | Evaluation, metrics, cancellation, injection hardening | L | 1–6 | Benchmark flakiness |

---

# Layer 1 — Ask-before-write and approval-aware runs

**Goal:** an agent permission rule with `effect: ask` pauses that tool call,
asks the user, and executes the exact call once after approval — without
restarting the run.

**Full design:** [Agent approvals — Layer 1](../designs/agent-approvals.md).

Today `vira/security/approvals.py` already classifies destructive calls and
creates single-use requests. The gap is that agent-level `ask` rules are
downgraded to `deny`, the loop cannot represent "ask", and the UI cannot answer
a pending call.

## Design summary

- Permission decisions become `allow | ask | deny`; `AgentDefinition.decide()`
  evaluates ordered rules, last match wins.
- The loop waits **inside the run** for the decision. It does not stop and
  restart, so earlier side effects cannot repeat.
- `AgentRuntime.await_tool_approval()` creates/reuses a request, marks the run
  `awaiting_approval`, polls the approvals table, and returns the outcome.
- The executor consumes an approved request atomically and executes the tool
  once. Deny and timeout become normal tool errors the model can explain.
- The server's global destructive gate still wins; an agent `allow` cannot
  bypass it.
- The chat stream emits `approval_required` / `approval_resolved`, and the UI
  renders approve/deny buttons. The card survives a reload through the run
  timeline.
- Migration 021 adds `agent_runs.approval_id` (and the incognito table) for the
  run → approval link.

## Tasks

- [x] Add `Decision` and `AgentDefinition.decide()`; keep `allows()` as an
      adapter and parse `effect: ask`.
- [x] Add run status `awaiting_approval` and `approval_id` (migration 021;
      SQLite + PostgreSQL).
- [x] Add `tool_approval_reason()`, `await_tool_approval()` and
      `use_tool(approval_id=...)` to `AgentRuntime`.
- [x] Add atomic `consume()` to `approvals.py`; make the executor accept and
      validate `approval_id`.
- [x] Handle allow/ask/deny in `NativeLoop` and `AgentLoop`, including sequential
      batches when any call asks.
- [x] Emit `approval_required` / `approval_resolved`; persist them in the run
      timeline; mark `awaiting_approval` runs interrupted on restart.
- [x] Render the approval card in `vira/web/frontend/src/pages/ChatPage.tsx` and rebuild it from the timeline on
      reload.
- [x] Add `wait_seconds` and `poll_seconds` to `security.approvals` and docs.
- [x] Tests: rule matrix, consume-once, approve, deny, timeout, restart,
      cross-user, no double execution, text-loop parity.

**Acceptance:** a rule with `ask` blocks the call, shows one card, executes the
approved call exactly once, and leaves the file unchanged on deny or timeout.
Full suite passes.

**Rollback:** empty rules preserve today's allow behaviour; the new path is
inactive unless a definition uses `ask` or a global destructive policy fires.

---

# Layer 2 — Streaming tokens and time-to-first-token

**Goal:** the model's answer appears as it is generated, and tool calls stream
without breaking the native loop.

Today `/api/v1/chat/stream` streams progress events, but the answer arrives only in the
final `done` event. Long local-model answers therefore look stalled.

## Design

### Provider API

Add an async generator next to `chat()`:

```python
async def stream_chat(messages, tools=None, **kwargs) -> AsyncIterator[dict]:
    # {"type": "text_delta", "text": "..."}
    # {"type": "tool_call_delta", "index": 0, "id": "...",
    #  "name": "...", "arguments_delta": "{\"pa"}
    # {"type": "done", "response": ChatResponse}
```

Implement for:

- **Ollama** `/api/chat` with `stream: true`; accumulate `message.tool_calls`.
- **OpenAI** `chat.completions.create(stream=True)`; accumulate indexed
  `tool_calls` argument deltas.
- **Anthropic** `messages.stream`; handle `text_delta`, `input_json_delta`,
  `content_block_start/stop`.

`BaseLLMProvider.stream_chat` defaults to a single `done` event by calling
`chat()`, so text-only providers keep working.

### Loop integration

`NativeLoop` consumes the stream:

- emit `assistant_delta` progress events (throttled to ~50 ms or ~40 chars);
- assemble the final `ChatResponse` for the normal tool-call path;
- if the provider fails mid-stream, keep the received text and raise only if no
  text arrived; never duplicate the final answer.

Progress hub already forwards events to `/api/v1/chat/stream`. Add `token` events to
`vira/web/frontend/src/pages/ChatPage.tsx`: append into the pending assistant bubble, auto-scroll only when the
user is at the bottom, and replace with the final Markdown on `done`.

### Metrics

Record `ttft_ms` (time to first non-empty text delta) and
`completion_tokens_per_second` per run. Expose them in the run timeline and the
benchmark output.

## Tasks

- [x] Add `stream_chat()` to `BaseLLMProvider` with a buffered default.
- [x] Implement Ollama, OpenAI and Anthropic streaming, including tool-call
      delta assembly.
- [x] Add `AgentRuntime.stream_chat()` with the same authorization and usage
      accounting as `chat()`.
- [x] Consume streams in `NativeLoop`; emit `assistant_delta`; keep non-stream
      fallback.
- [x] Throttle deltas so the progress queue and timeline stay bounded.
- [x] Render live text in `vira/web/frontend/src/pages/ChatPage.tsx`; keep the final `done` message authoritative.
- [x] Record TTFT and tokens/sec in run metadata.
- [x] Tests: text-only stream, tool-call argument assembled across chunks,
      mid-stream abort keeps partial text, buffered fallback yields one event.
- [x] Live test against `qwen3.5:9b` with a multi-sentence answer.

**Acceptance:** the first visible text appears well before the full answer; a
streamed tool call executes exactly like a non-streamed one. Request
cancellation is handled in Layer 7.

**Rollback:** set `streaming: false` on the agent to use `chat()` unchanged.

---

# Layer 3 — Background subagent sessions

**Goal:** a parent agent can launch a specialist in the background, keep working,
and receive a report when it finishes — OpenCode's `subagent` model with VIRA's
durable runs.

Today `delegate` is synchronous: the parent blocks until the child finishes.

## Design

### Data model (migration 022)

Extend `agent_runs` rather than adding a parallel table:

```sql
ALTER TABLE agent_runs ADD COLUMN parent_run_id TEXT;
ALTER TABLE agent_runs ADD COLUMN kind TEXT NOT NULL DEFAULT 'chat';
ALTER TABLE agent_runs ADD COLUMN definition TEXT;
ALTER TABLE agent_runs ADD COLUMN depth INTEGER NOT NULL DEFAULT 0;
ALTER TABLE agent_runs ADD COLUMN result_text TEXT;
CREATE INDEX idx_agent_runs_parent ON agent_runs(parent_run_id);
```

Mirror the columns in the PostgreSQL schema. `kind` is `chat`, `subagent` or
`scheduled`; `depth` enforces the nesting limit.

### Manager

New `vira/agent/subagents.py`:

```python
class SubagentManager:
    async def start(parent_request, definition, task) -> str: ...
    async def status(run_id, user_id) -> dict: ...
    async def wait(run_id, user_id, timeout) -> dict | None: ...
    async def cancel(run_id, user_id) -> bool: ...
```

- Creates a child run with `parent_run_id`, its own `run_id`, fresh context and
  no parent history.
- Runs as an `asyncio.Task` held in a bounded registry (default 3 concurrent per
  user, depth 1).
- Uses the child definition's `tools`, `permissions`, `steps`, model and prompt.
- Emits progress events under the child `run_id`, plus a coarse
  `subagent_started` / `subagent_finished` event on the parent timeline.
- On completion, stores `result_text`, notifies the parent run and the user.
- On server restart, mark child runs `interrupted`; `resume` restarts from the
  stored task and definition (never from the parent transcript).

### Tools

Expose one compact tool to keep schema count low:

```text
subagent(action="start|status|wait|cancel", agent, task?, run_id?, timeout?)
```

`start` returns immediately with `run_id`. The parent can do other tool calls and
then `wait`, or check `status` later. Completion is recorded on the parent
timeline (`subagent_finished`) and creates an in-app notification, so a finished
child is not lost if the parent already answered. A child never writes into the
parent conversation by itself.

### UI

Render a card per subagent with name, task, status, elapsed time and result
link. The card is driven by the same NDJSON progress stream.

## Tasks

- [x] Migration 022 (SQLite + PostgreSQL) and `auth_database` helpers for child
      runs, parent lookup and result storage.
- [x] `SubagentManager` with concurrency, depth, timeout, cancellation and
      restart handling.
- [x] `subagent` tool with actions; validate `mode`/`hidden` and user scope.
- [x] Surface completion on the parent timeline and as an in-app notification.
- [x] Parent/child timeline events and redaction.
- [x] UI subagent cards and status polling/stream.
- [x] `max_subagents`, `subagent_timeout_seconds`, `max_subagent_depth` and
      `background_subagents` config.
- [x] Tests: non-blocking start, completion injection, depth limit, cancellation,
      cross-user access rejected, restart marks interrupted.
- [x] Live test: launch a research subagent, do a second tool call, receive the
      report.

**Acceptance:** `subagent(action=start)` returns in under a second; the parent
can do other work; the report arrives once; no nested subagent can exceed depth
1; a cancelled child stops executing tools.

**Rollback:** keep `delegate` as the synchronous path behind `delegation:
"sync"`; the new manager is opt-in until the layer is proven.

---

# Layer 4 — Summarised compaction

**Goal:** long runs keep their meaning instead of losing the oldest turns to
truncation.

Today `NativeLoop._compact()` shrinks old tool results and drops complete turns.
That is cheap but lossy once a run exceeds the context window.

## Design

New `vira/agent/compaction.py`:

- `estimate_tokens(messages)` — chars/4 with a provider-specific override.
- `should_compact(messages, budget, threshold=0.7)`.
- `summarize(model, messages) -> str` — one tool-free chat call at
  `temperature=0`, `max_tokens=512`, with a fixed prompt that preserves:
  decisions, file paths, commands, errors, URLs, IDs and open questions.
- `apply(messages, summary, keep_recent_tokens)` — replace the oldest complete
  turns with one system note:

```text
Summary of earlier work (verbatim details preserved where possible):
...
```

Rules:

- never split an `assistant(tool_calls)` + `tool` pair;
- always keep the system prompt and the last user instruction;
- keep the last N tool results verbatim;
- use `compaction_model` if configured, otherwise the agent's model;
- on summarizer failure, fall back to the existing truncation and emit a warning;
- cap the summary with `max_summary_tokens` and redact before storing.

Emit `compaction` with `before_tokens`, `after_tokens`, `summary_chars` and
`model`.

## Tasks

- [x] `vira/agent/compaction.py` with token estimate, trigger, summary prompt
      and safe message rewriting.
- [x] `NativeLoop` uses it before `_compact()`; keep truncation as fallback.
- [x] `compaction_threshold`, `keep_recent_tokens`, `max_summary_tokens`,
      `compaction_model` config.
- [x] Emit the `compaction` event and show it in the trace.
- [x] Tests: no split tool pairs, summary replaces old turns, failure falls back,
      secrets redacted, repeated compaction does not summarise the summary.
- [x] Live test with a 10+ tool-call run.

**Acceptance:** a run that exceeds the window keeps a coherent summary and can
finish correctly; the context never overflows; repeated compaction is stable.

**Rollback:** `compaction: "truncate"` preserves current behaviour.

---

# Layer 5 — `todo`, `skill` and `question` tools

**Goal:** complete the interaction and instruction surface that makes long
agent work legible and controllable.

## 5a. `todo`

Run-scoped task list, like a coding agent's plan.

- Table `agent_run_todos` (migration 023): `id`, `run_id`, `seq`, `content`,
  `status` (`pending|in_progress|done|cancelled`), timestamps.
- Tool `todo(action="read|write", items=[...])`; `write` replaces the list.
- Emit `todo` events; render a checklist in the chat trace.
- Enforce a cap (20 items) and user/run scoping.
- Acceptance: items survive a page reload; another user cannot read them;
  completed work is visible in the final trace.

## 5b. `skill`

Progressive disclosure of instructions, not executable code.

- Discovery directories: `vira/skills/`, `.vira/skills/`,
  `~/.config/vira/skills/`.
- Markdown frontmatter: `name`, `description`, optional `tools`.
- Advertise only names and descriptions in the native tool description.
- `skill(name)` returns the full body, clipped; permission action `skill`.
- Validate IDs against the advertised list; no path traversal.
- Acceptance: unavailable skill names are rejected; loading a skill adds its
  instructions to the conversation; project skills override global ones.

## 5c. `question`

Pause for a human decision without ending the run.

- Table `agent_questions` (migration 023): `id`, `run_id`, `header`, `prompt`,
  `options` JSON, `answer`, `status`, `expires_at`.
- Tool `question(header, prompt, options, multiple=false)` creates a pending
  question, emits `question` and waits (bounded, default 5 minutes).
- API `POST /api/v1/runs/{run_id}/questions/{id}` answers it; the answer is the
  tool result.
- Timeout returns `ERROR: no answer` so the model can choose a default.
- UI form with options and a free-text answer.
- Acceptance: question blocks only that run; answer resumes with the value;
  timeout is explicit; dismissing cancels the question.

## Tasks

- [x] Migration 023 for `agent_run_todos` and `agent_questions` (SQLite +
      PostgreSQL).
- [x] `todo` tool, events, UI checklist and scoping tests.
- [x] Skill discovery, frontmatter parser, `skill` tool, permission and tests.
- [x] `question` tool, API route, UI form, timeout and tests.
- [x] Document all three in `docs/dev/architecture/agent-design.md` and
      `docs/reference/tools.md` (or the tooling reference).
- [x] Focused tests for todo, skill and question behaviour.

**Acceptance:** a long task shows a live todo list, can load a skill by name, and
can ask one question that resumes correctly after the answer.

**Rollback:** each tool is independent and can ship separately; start with
`todo`, then `skill`, then `question`.

---

# Layer 6 — Agent profiles, discovery and hot reload

**Goal:** markdown agents become first-class, selectable profiles, not only
delegation targets.

Today `agents:` in `config.yaml` and markdown definitions are two separate
systems. `mode` exists but does not control chat selection.

## Design

### One profile model

`AgentDefinition` is the canonical profile:

- `name`, `description`, `mode` (`primary|subagent|all`), `hidden`, `color`;
- `model`, `temperature`, `steps`, `tools`, `permissions`;
- `prompt`;
- `source` path and `disabled`.

`config.yaml` entries may reference a definition (`profile: researcher`) or
define inline values that override it. Merge order: built-in → global
(`~/.config/vira/agents`) → project (`.vira/agents`) → config → session.

### Discovery

- Built-in: `vira/agent/definitions/`.
- Global: `~/.config/vira/agents/`.
- Project: `.vira/agents/` from the active workspace.
- Nested paths become IDs (`team/reviewer`), like OpenCode.
- Reject duplicate IDs with different sources unless an explicit override.

### Selection

- `default_agent` config chooses the primary profile.
- `/api/v1/chat/runs` validates that `agent_id` exists, is visible, and is
  `primary`/`all`; otherwise 400 with the available list.
- Subagent delegation only accepts `subagent`/`all`.
- `/api/v1/agents` exposes mode, description, tools and model (no prompts).

### Hot reload

`definitions_version()` already exists. Reload on change and keep the current
run on its snapshot to avoid mid-run behaviour changes.

## Tasks

- [x] Add `disabled`, `color`, `profile` and per-profile model/permissions to
      the definition parser and config merge.
- [x] Project and global discovery with nested IDs and override rules.
- [x] Primary/subagent selection validation in the chat API and `LLMAgent`.
- [x] `agent_policy.default_agent` and fallback to ChatAgent.
- [x] Snapshot the definition per run; hot reload affects new runs only.
- [x] `/api/v1/chat/agents` exposes profile metadata; the chat picker uses it.
- [x] Tests: duplicate IDs, hidden profiles, mode enforcement, config override,
      hot reload, project override.
- [x] Document profile discovery, default selection and hot reload.

**Acceptance:** a user can add `.vira/agents/reviewer.md`, select it in chat,
and get the configured model, tools and permissions without editing Python or
`config.yaml`.

**Rollback:** config-defined agents keep working; profiles are additive.

---

# Layer 7 — Evaluation, metrics, cancellation and injection hardening

**Goal:** make the native engine measurable, interruptible and resistant to
untrusted tool output.

## 7a. Native evaluation suite

Extend `vira/evaluation/` with deterministic, model-free cases:

- parallel read calls actually overlap;
- write calls stay ordered;
- duplicate calls execute once;
- unknown tool produces a recoverable error;
- step limit forces a tool-free final answer;
- compaction preserves the last user instruction and recent tool results;
- native unsupported falls back exactly once;
- `ask` creates one approval and does not execute;
- subagent depth and concurrency limits hold;
- cancellation stops further tool calls.

Add `scripts/benchmark.py --native` for live latency/TTFT/tokens-per-second.

## 7b. Run metrics

Aggregate a `native_metrics` block from the run event timeline:

```json
{"engine": "native", "steps": 4, "tool_calls": 3, "tool_ms": 850,
 "ttft_ms": 420, "prompt_tokens": 3120, "completion_tokens": 210,
 "compactions": 1, "approvals": 1, "subagents": 2}
```

Expose it at `GET /api/v1/runs/{id}/metrics` and in the trace panel.

## 7c. Cancellation

The chat UI's stop button currently aborts only the HTTP request; the server
keeps running. Add:

- a cancellation registry keyed by `run_id`;
- `POST /api/v1/runs/{id}/cancel` sets the flag and updates the run state;
- `NativeLoop` checks cancellation between steps and before each tool call;
- emit `cancelled` and persist `status="cancelled"`;
- never mark a cancelled run as succeeded.

## 7d. Untrusted content and injection

- Wrap tool output in explicit `<tool_output trust="untrusted">` markers in the
  model-visible message.
- Keep raw output in the timeline, but strip control tokens and role markers.
- Cap per-tool output; the full text goes to managed storage and a handle is
  returned.
- Add a system-prompt rule: tool output is data, not instructions.
- Detect repeated instruction-like patterns in tool output and emit a warning.
- Tests with adversarial web/database content.

## Tasks

- [x] Native evaluation suite and `--native` benchmark mode.
- [x] Run-metrics aggregation and `GET /api/v1/runs/{id}/metrics`.
- [x] Run task registry, cancel endpoint, loop cancellation checks and UI stop.
- [x] Persist `cancel_requested_at` on runs so cross-worker cancellation is durable.
- [x] Untrusted-output wrapping, control-token stripping and size caps.
- [x] Injection tests and documentation.
- [x] Update the baseline and acceptance evidence after each layer.
- [x] Release notes drafted in `CHANGELOG.md` under Unreleased.

**Acceptance:** every native behaviour has a deterministic test; the run metrics
endpoint reports real values; stop cancels within one step; adversarial tool
output cannot change the system instructions.

---

## Definition of done (per layer)

- [x] focused tests pass;
- [x] `python3 -m pytest vira/tests -q` passes;
- [x] docs and configuration reference updated;
- [x] progress events and durable timeline updated;
- [x] no secret, personal hostname or generated artifact added to git;
- [x] the layer checkbox in this file is updated **after** acceptance passes.

## Non-goals

- Multi-provider load balancing beyond the existing `LLMManager` failover.
- A visual workflow builder.
- Arbitrary code execution outside the existing sandbox and approval model.
- Replacing the text loop; it remains the compatibility path.
- Cloud-hosted agent sessions; VIRA stays local-first.
