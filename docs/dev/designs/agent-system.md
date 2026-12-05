# Agent System

This document defines the phased design for a scalable agent runtime. The
existing runtime stays as the execution authority; strategies become composable
phases around one shared run context.

## Principles

- One runtime, one tool executor, one policy and audit path.
- Strategies compose phases instead of duplicating the model/tool loop.
- Plans, reviews and reflections are persisted and inspectable.
- Agents cannot rewrite their own instructions.
- Every phase consumes the same run budget and reports the same events.
- Existing strategy names remain compatible while the internals evolve.

## Phase 1 — Extract the run context

Status: complete.

Goal: move model calls, tool calls, event recording, compaction and cancellation
behind a `RunContext` without changing behaviour.

Files:

```text
vira_server/agent/run_context.py
vira_server/agent/runtime.py
vira_server/agent/context.py
vira_server/agent/contracts.py
```

Acceptance:

```bash
python3 -m pytest vira_server/tests/test_agents.py vira_server/tests/test_agent_parity.py -q
python3 -m pytest vira_server/tests -q
```

## Phase 2 — Strategy protocol and registry

Status: complete.

Goal: make `direct`, `react`, `plan_execute` and `review` independent strategy
classes registered by name.

Files:

```text
vira_server/agent/strategies/
vira_server/agent/strategies.py
vira_server/agent/service.py
```

Acceptance:

- strategy names and profile frontmatter remain compatible;
- no runtime branching on strategy strings;
- strategy selection is testable in isolation.

## Phase 3 — Structured planning

Status: complete.

Goal: replace the heuristic plan with a validated model-generated plan and
bounded replanning.

Files:

```text
vira_server/agent/planner.py
vira_server/agent/strategies/plan_execute.py
vira_server/agent/store.py
vira_server/agent/migrations.py
```

Acceptance:

- plans use a strict Pydantic schema;
- invalid model output falls back to a deterministic plan;
- steps execute in dependency order;
- failures can trigger one bounded replan;
- plan revisions are persisted and exposed in run events.

## Phase 4 — Real review

Status: complete.

Goal: verify a run with a separate reviewer call and a bounded repair attempt.

Files:

```text
vira_server/agent/reviewer.py
vira_server/agent/strategies/review.py
```

Acceptance:

- reviewer returns structured pass/fail findings;
- one repair attempt is attempted when budget remains;
- failed reviews are persisted and visible in the timeline.

## Phase 5 — Reflection

Status: complete.

Goal: convert failures into run-scoped corrections without mutating prompts.

Files:

```text
vira_server/agent/reflection.py
vira_server/agent/strategies/reflexion.py
```

Acceptance:

- failure produces a reflection bounded to the run;
- the retry receives the reflection;
- `AgentDefinition.prompt` is never changed.

## Phase 6 — Supervisor

Status: complete.

Goal: route multi-domain work to existing subagents and merge bounded results.

Files:

```text
vira_server/agent/selector.py
vira_server/agent/strategies/supervisor.py
```

Acceptance:

- routing uses definitions, descriptions and available tools;
- existing subagent depth and child limits are enforced;
- results are merged with explicit provenance;
- the shared executor and policy path are unchanged.

## Phase 7 — Strategy evaluation

Status: complete.

Goal: measure each strategy against deterministic cases.

Files:

```text
vira_server/evaluation/strategies.py
vira_server/tests/test_agent_strategies.py
scripts/evaluate.py
```

Metrics:

- success rate;
- steps and tool calls;
- tool failures;
- retries;
- review pass rate;
- latency;
- token and cost usage.

The deterministic suite runs every registered strategy through the real runtime,
tool executor and policy path. `scripts/evaluate.py` renders Markdown or JSON
and can write results under `docs/dev/evaluations/`.

## Selection algorithm

Status: complete.

Files:

```text
vira_server/agent/selection.py
vira_server/agent/runtime.py
vira_server/agent/store.py
vira_server/agent/service.py
```

Explicit strategy wins. Otherwise `auto` evaluates:

- tool need;
- task complexity;
- risk;
- domain count;
- attachments;
- previous failure;
- remaining budget.

Default order:

```text
direct -> react -> plan_execute + review -> reflexion -> supervisor
```

Runtime escalation:

```text
tool failure -> reflexion retry
plan failure -> one replan
review failure -> one targeted repair
budget exhausted or repeated tool call -> final no-tool summary, partial result
```

Automatic decisions are recorded as `run.strategy` events with the selected
strategy, source, reason and all evaluated signals. Previous-conversation
failure is read from run history before each run starts.

## Conversation graph

Status: complete.

Goal: make conversation history branch-aware so editing, reverting, regeneration
and forks can be implemented without rewriting the runtime.

Files:

```text
vira_server/agent/contracts.py
vira_server/agent/migrations.py
vira_server/agent/store.py
vira_server/agent/service.py
vira_server/agent/run_context.py
```

The conversation model now stores:

- branch ids and parent-branch links;
- an active branch and active head message per conversation;
- `parent_message_id`, `branch_id`, `revision`, `status` and `edited_at` on
  messages;
- immutable message revisions when a message is edited.

Store operations now cover message-path lookup, edits, reverts, branch
activation, regeneration and conversation forks. Chat runs receive the active
branch history through `TaskRequest.history`, so the runtime model context
matches the selected conversation branch.

The console exposes message editing, revert-to-message, response regeneration,
branch switching and message/conversation forks. Regeneration creates an
assistant sibling branch without duplicating the user message.

## Phase D — Run checkpoints

Status: complete.

Goal: capture run state at each model/tool/plan step and support branching from a
checkpoint without mutating the original run.

Files:

```text
vira_server/agent/contracts.py
vira_server/agent/migrations.py
vira_server/agent/store.py
vira_server/agent/run_context.py
vira_server/agent/service.py
vira_server/api/routes/agents.py
vira_server/web/frontend/src/pages/RunsPage.tsx
```

Checkpoints store the current messages, tool steps, plan and strategy metadata.
Runs record checkpoints at context preparation, model responses, tool batches,
plan steps and terminal states.

Branching creates a sibling run linked through `checkpoint_id` and
`branch_of_run_id`, reuses the checkpoint message history, and applies a new
instruction. The origin run remains unchanged.

The Runs console lists checkpoints and can start a branched run from any
checkpoint.

## Phase E — Tool effects

Status: complete.

Goal: record side effects, undo reversible changes and expose irreversible work
instead of pretending every tool action can be rolled back.

Files:

```text
vira_server/tools/contracts.py
vira_server/tools/migrations.py
vira_server/tools/store.py
vira_server/tools/executor.py
vira_server/tools/tool.py
vira_server/tools/packs/workspace.py
vira_server/api/routes/tools.py
vira_server/web/frontend/src/pages/RunsPage.tsx
```

Every tool whose metadata declares a non-read action writes a `tool_effects`
row containing the run, tool, target, workspace, before/after state and
reversibility.

Workspace writes capture the previous file content and can be undone exactly.
Shell and external effects are recorded as irreversible. The Runs console lists
effects and offers Undo only for reversible entries.
