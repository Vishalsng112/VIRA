# VIRA agent design (v2)

Agent code is split into four layers.  Developers should only need the top
layer for most agents and the middle layer for LLM/tool agents.

| Layer | File | Responsibility |
|---|---|---|
| `BaseAgent` | `vira/agent/base_agent.py` | lifecycle, task contract, per-task identity, tool/memory/knowledge/progress/response helpers, safe concurrency |
| `LLMAgent` | `vira/agent/llm_agent.py` | prompt construction, tool selection, specialist delegation, lesson learning |
| `NativeLoop` | `vira/agent/native_loop.py` | structured chat loop with native tool calls, parallel safe calls, compaction and guards |
| `ChatAgent` | `vira/agent/builtin/chat_agent.py` | chat event mapping, conversation history, `agent.response` emission |

Supporting pieces:

| Piece | File | What it does |
|---|---|---|
| Native loop | `vira/agent/native_loop.py` | Structured messages, native function schemas, parallel read-only calls, step/time budgets, duplicate and unknown-tool guards, context compaction |
| Provider chat | `vira/integrations/llm/{base,ollama,openai,anthropic}.py` | `chat(messages, tools)` returning text **and** structured `tool_calls`; `NativeToolsUnavailable` when a model has no tool support |
| Prompt assembly | `vira/agent/prompt.py` | Stable system prompt: environment facts, operating rules, per-server instructions for the selected tools, optional instruction files. Tool schemas are **not** duplicated here |
| Tool policy + discovery | `vira/agent/tooling/toolbox.py` | allow/deny/pinned globs, local **and** qualified MCP tools, catalog selection, correct permission action and side-effect metadata per tool |
| Shared result types | `vira/agent/loop_result.py` | `LoopResult`, `Step` and tool-result text extraction used by the native loop and lesson learning |
| Sub-agents | `vira/agent/profiles/definitions/*.md` | One markdown file per specialist: `mode`, `steps`, `tools`, `permissions`, `hidden`, model and prompt. Delegation runs a fresh context |
| Self-improvement | `vira/agent/lessons.py` | Failed/recovered tool calls become per-user `procedure` knowledge in the stable agent-role scope, recalled into the next prompt. No extra LLM call |

## Why the engine is native

The earlier design used a text protocol: every step rebuilt one large prompt
containing all selected tool schemas and a scratchpad, and the model had to
reply with JSON such as `{"tool": "...", "params": {...}}`. It then ran one
tool per reply and started again. Native tool calling removes those costs:

| Cost | Text protocol | Native tool calling |
|---|---|---|
| Input tokens per step | Grows with every tool schema and observation pasted into the prompt | Only the new assistant/tool messages are appended |
| Model work | Must emit valid JSON as prose, then a second pass writes the answer | Returns a structured call; the provider constrains the format |
| Per-step latency | Full prompt prefill each turn | Stable prefix and message list, better KV-cache reuse |
| Concurrency | One call per reply, always sequential | Several independent calls in one assistant turn |

OpenCode's design avoids those costs by sending tools out-of-band, keeping a
message list with explicit `assistant` and `tool` roles, running independent
calls together, and giving sub-agents a fresh context. VIRA follows the same
principles while keeping its own safety model (server-side permissions,
approvals, audit, user/device scoping). The text loop has been removed; there is
one engine.

## Native engine

`NativeLoop` runs every agent that has tools:

1. Build `[system, ...history, user]` once.
2. Send the selected tool schemas as native function definitions.
3. If the assistant returns `tool_calls`, append that assistant message and one
   `tool` message per call, then continue.
4. Read-only and network calls in the same turn run concurrently (default 4).
   Write and execute calls stay sequential.
5. Stop on a plain-text answer, or force a final tool-free answer at the step
   budget.
6. Keep the prompt inside `max_prompt_chars`: older tool results shrink first,
   then the oldest complete turns are dropped at a user-message boundary.

Guards protect small local models:

- unknown tool -> error result so the model can choose a valid one;
- identical call in one run -> rejected without re-executing side effects;
- tool exception/timeout -> error observation, not a crashed run;
- repeated failure -> the model sees the error and can change approach;
- hard step, wall-clock and tool-output budgets.

### Provider support

`vira/integrations/llm/contracts.py` provides `chat(messages, tools=...)` and a `ChatResponse`
with `tool_calls`. Ollama, OpenAI and Anthropic implement it natively. A
provider that cannot accept native tools raises `NativeToolsUnavailable`; the
run surfaces that error instead of switching to a second protocol.

### Streaming

Providers also expose `stream_chat()`, which yields `text_delta`,
`tool_call_delta` and one final `done` event carrying the assembled
`ChatResponse`. The loop emits throttled `assistant_delta` progress events and
keeps the final response authoritative; a broken stream keeps the partial text
instead of losing it. Set `streaming: false` on an agent to use the buffered
`chat()` path.

### Observability, cancellation and untrusted data

Every progress event carries its `run_id`. `GET /api/v1/runs/{id}/metrics`
aggregates durable events into steps, tool count/time, TTFT, tokens/sec,
approvals, subagents and compactions. `POST /api/v1/runs/{id}/cancel` writes a
durable `cancel_requested_at` flag on the run (with a local cache for speed), so
any worker process observes it; both loops stop before the next tool call and
return `stopped="cancelled"`. Subagent cancellation uses the same flag. The chat
stop button uses the endpoint.

Tool results are wrapped in `<tool_output tool="..." trust="untrusted">`,
control tokens are stripped, and instruction-like output emits a warning. The
system prompt explicitly says tool output is data, not instructions.

### Context compaction

When a run approaches `max_prompt_chars`, `vira/agent/compaction.py` replaces
the oldest complete turns with a model-written summary. It never summarises the
previous summary, never splits an assistant/tool pair, keeps the latest user
instruction, its tool results and the recent tail, redacts secrets from the
summary, and falls back to truncation if the summariser fails. The synthetic
final-answer note is never treated as a compaction boundary. A `compaction`
event records the before/after token estimate.

Truncation is budget-driven and ordered from least to most destructive: clip
old tool-result bodies, replace old tool-call argument payloads with a bounded
marker while keeping the newest calls intact, drop completed history before the
current instruction, then compact the remaining recent call arguments oldest
first. Tool-call ids and function names are preserved, so assistant/tool pairs
stay valid. Small arguments are left unchanged rather than expanded.

### Provider-safe tool names

Qualified VIRA names contain dots (`workspace.read_file`), which OpenAI-style
function names reject. `ToolNameMap` converts them to reversible wire names
(`workspace__read_file`) and maps them back before execution. Logs and progress
events always use the real qualified name.

## Tools and permissions

Every tool already declares Pydantic input/output models, side effects and
permission actions. The loop uses those declarations:

- `side_effects` decides whether a batch may run concurrently;
- `actions` (`read`/`write`/`execute`) map onto the agent's permission rules;
- `workspace.edit_file` performs an exact, uniqueness-checked replacement;
- `workspace.glob` finds paths by pattern; `workspace.search_files` searches
  contents; `workspace.read_file` returns exact text.

Markdown sub-agents may declare ordered OpenCode-style rules. The last matching
rule wins, and an unmatched action is denied when any rules are present:

```yaml
name: writer
description: Writes and edits source files.
mode: primary
policy: coder
expose: [workspace.read_file, workspace.write_file, workspace.edit_file]
```

`policy` names a grant/rule set in `security.policy`. The tool call pauses only
when that policy returns `ask`; approval is a single-use obligation. `expose` is
visibility only and never authorization. See
[Permission architecture](../designs/permission-architecture.md).

### Framework tools

Every LLM agent can receive three run-scoped tools:

| Tool | Behaviour |
|---|---|
| `todo` | Read or replace a 20-item checklist for the current run. Writes a `todo` progress event and renders a live checklist. |
| `skill` | Load the full instructions for a Markdown skill from `vira/skills/`, `~/.config/vira/skills/`, the workspace `.vira/skills/`, or configured `skills_dirs`. Only names/descriptions are advertised. |
| `question` | Ask one question with optional choices, emit a `question` event, wait for `POST /api/v1/runs/{run_id}/questions/{id}`, and return the answer or a timeout error. |

All three are disabled independently with `todos: false`, `skills: false` or
`questions: false`. They use the run's user/identity and never cross users.
`question` waits at most `question_timeout_seconds` (default 300).


## Agent profiles

Markdown definitions can be delegated specialists **or** selectable chat
profiles. A profile file uses the normal frontmatter and body:

```yaml
---
name: writer
description: Writes and edits project files.
mode: primary
model: qwen3.5:9b
max_tokens: 8192
policy: coder
verification: on_write
expose: [workspace.read_file, workspace.write_file, workspace.edit_file,
         workspace.glob, workspace.search_files]
---
You are a careful implementation partner. Read before editing and run tests.
```

Discovery order (later overrides earlier): built-in
`vira/agent/profiles/definitions/`, `~/.config/vira/agents/`, the workspace
`.vira/agents/`, the current `.vira/agents/`, then configured extra
directories. Nested paths become IDs (`team/reviewer`). `hidden: true` keeps a
profile out of the picker, `disabled: true` removes it, and `color` is display
metadata.

`verification` controls the completion gate: `none`, `on_write` or `always`.
`on_write` requires successful evidence after a run changes project files.
Evidence may come from a build/test/analysis toolchain, a successful sandbox
execution, or `vira.verify` for checks that are not command-based.

`mode` controls selection: `primary` appears in chat, `subagent` is
delegation-only, `all` is both. `agent_policy.default_agent` chooses the
no-target chat profile. Profiles without `max_tokens` use
`agent_policy.profile_max_tokens` (default `8192`); explicit frontmatter values
are bounded to `256..131072`. Profile prompts, models, policy, visibility,
steps and output budgets refresh at the start of each run; new profile files
appear when the chat picker reloads `/api/v1/chat/agents` (no restart).

Administrators can manage custom profiles from the Agents console **Catalog**
tab or through:

```text
GET    /api/v1/agents/catalog
POST   /api/v1/agents/profiles
DELETE /api/v1/agents/profiles/{name}
```

Custom files are written under `agent_policy.profiles_dir`
(default `~/.config/vira/agents`). Built-in profiles are read-only in the UI but
can be duplicated as templates. Saving or deleting a profile triggers live
reconciliation: new/changed primary profiles are added or hot-swapped, stale
profiles are unregistered, and subagent definitions refresh on the next run.

## System prompt

`vira/agent/prompt.py` keeps the system message short and stable: the agent's
own prompt, the working directory, date, platform/model, a few tool-use rules,
and optionally configured instruction files (`instructions: [...]`). Tool
schemas are never pasted into it; they travel in the native `tools` field.


## Write a task agent

```python
from vira.agent import BaseAgent


class InboxAgent(BaseAgent):
    name = "inbox"
    role = "inbox"                 # stable knowledge scope, not the runtime id

    async def setup(self):
        self._seen = set()

    async def execute(self, request):
        # request.message / request.input / request.user_id / request.run_id
        self.emit_progress("status", label="Reading inbox")
        items = await self.call_tool("database_query", query="select * from ...")
        return {"response": f"found {len(items)} items"}
```

`run_task`/`handle` normalise the return value into a `TaskResult`, attach
identity in context variables (so concurrent users never leak into each other)
and run the error hook on failure.

## Chat-facing agents

`ConversationalAgent` owns the `user.message` -> `agent.response` protocol and
routing. Conversation history comes from the chat API and durable storage.
Subclass it for a chat-selectable specialist:

```python
class MyChatAgent(ConversationalAgent):
    role = "my-specialist"
    is_default_agent = False       # only answers an explicit agent_id
    default_system_prompt = "..."
```

The API includes `agent_id` in the event and validates it; without a target,
only the default `ChatAgent` answers. This prevents duplicate replies when
several chat agents are registered.

## Shipped agent catalog

| Agent / profile | Selection | Purpose |
|---|---|---|
| `ChatAgent` | default, `agent_id: chatbot` | general assistant |
| `build` | `profile:build` | implementation, tests and verification |
| `plan` | `profile:plan` | read-only exploration and implementation planning |
| `CuratorAgent` | `agent_id: curator`, schedule/run explicitly | deterministic consolidation, contradiction resolution and promotion |
| `researcher` | subagent only | web/RAG research with citations |
| `coder` | subagent only | inspect, edit, run and test code |
| `analyst` | subagent only | structured data and database analysis |
| `writer` | subagent only | drafting, rewriting and summaries |
| `assistant` | subagent only | personal planning, notes and device context |

Additional reusable subagents: `explorer`, `reviewer`, `tester`, `summarizer`,
`critic` and `planner`.

The optional roles are delegation prompts, not top-level chat agents. A user can
select `ChatAgent`, `build` or `plan`; `ChatAgent` can delegate a focused task to a
role with fresh context and narrower tools. Profiles are markdown definitions
using the same native loop, not separate agent classes. Tool access is decided
by `policy`; `expose` only controls what is visible. Add your own by extending
`BaseAgent`/`LLMAgent`/`ConversationalAgent` or dropping a markdown file into the
agent directories.

### Workspaces and host tools

The durable unit is a user-visible **workspace**; agent sandboxes attach to it.
All agents for a user share the default workspace, and several agents can attach
to the same project without sharing a process namespace. A chat request may pass
`workspace: "<name-or-absolute-path>"`, which is injected into every `sandbox`
tool call for that run.

Host-installed tools are available in two ways:

* `workspace.default_execution_mode: host` (or per-workspace `execution_mode`)
  runs commands in the workspace with the host `PATH`;
* `sandbox.readonly_mounts` + `sandbox.extra_path` keep bubblewrap isolation and
  expose host tool directories read-only.

See `docs/dev/designs/workspaces.md`.


## Write an LLM agent

```python
from vira.agent import LLMAgent


class Researcher(LLMAgent):
    role = "researcher"

    def __init__(self, runtime, **config):
        config.setdefault("system_prompt", "Research carefully and cite sources.")
        config.setdefault("tools", {"allow": ["web", "web_*", "rag_search"]})
        super().__init__(runtime, **config)
```

Set `delegation: true` to expose markdown specialists as a `delegate` tool.
`background_subagents: true` (default) also exposes `subagent`, with
`action=start|status|wait|cancel`. A child gets its own durable run, fresh
context, restricted tools and a bounded timeout; the parent continues while it
works. Completion is recorded on the parent timeline and as an in-app
notification. Depth defaults to 1, so children cannot fan out further.

## Helpers available on every agent

| Helper | Purpose |
|---|---|
| `call_llm` / `ask_llm` | LLM call with task identity and usage accounting |
| `call_tool` | Execute a tool with the declared permission action; injects the caller for local tools and only declared args for MCP tools |
| `recall` / `remember` | Episodic memory |
| `knowledge_search` / `knowledge_write` | Scoped knowledge base |
| `emit_progress` | Streaming + durable run timeline |
| `respond` | Emit the agent's response event to the requesting user |
| `send_event` / `request_event` | Send a durable message or wait for a reply |
| `agent_inbox` / `ack_message` | Inspect and acknowledge durable messages |

See [Agent messaging](agent-messaging.md) for targeting, broadcast,
request/reply and delivery guarantees, and
[Memory, knowledge and context](memory-model.md) for the boundary between
working context, episodic memory and scoped knowledge.

## Rules

* There is exactly one shipped chat agent: `ChatAgent`, connected to the chat
  webpage. Every other agent is written by extending `BaseAgent` (or `LLMAgent`)
  and registering it in `config.yaml`.
* `execute` is the single required method. `initialize` rejects a class that does
  not implement it, so a half-written agent fails at startup instead of silently
  doing nothing.
* Choose a coordination topology from `vira/agent/architectures.py`:
  `SingleAgent` (default), `IndependentAgentSystem`, `CentralizedAgentSystem`,
  `DecentralizedAgentSystem`, `HybridAgentSystem` or `AdaptiveAgentSystem`.
  The selection rules and the evidence behind them are in
  [Agent architectures](agent-architectures.md).
* There is one `BaseAgent` implementation. The old orchestration copy and the
  example/sensor agents were removed; scheduler, router, workflows and plugins
  all use `vira.agent.base_agent.BaseAgent`.
* `AgentScheduler` owns per-agent serial queues, re-entrant concurrent runs and
  epoch-scoped drain. Every direct `run_task`/`run_agent` task and every
  re-entrant event task is tracked, so cancellation and pending counts cannot
  miss work that has been submitted but has not started yet.
* `ChatAgent` keeps its public config (`policy`, `tools.expose/pinned`,
  `tool_timeouts`, `delegation`, `history_limit`) and its `user.message` ->
  `agent.response` contract.

Tuning for small contexts: lower `max_prompt_chars`, `max_tool_chars`,
`max_steps` in `config.yaml`. Native-specific knobs:

| Key | Default | Effect |
|---|---|---|
| `max_parallel_tools` | `4` | Concurrent read-only/network calls per turn |
| `max_output_continuations` | `2` | Retries after a provider reports truncated output |
| `streaming` | `true` | Stream text/tool deltas to the chat UI |
| `background_subagents` | `true` | Expose the `subagent` tool |
| `max_subagents` | `3` | Concurrent children per user |
| `subagent_timeout_seconds` | `300` | Child wall-clock limit |
| `max_subagent_depth` | `1` | Nesting limit for child agents |
| `compaction` | `true` | Summarise old turns near the context limit |
| `compaction_threshold` | `0.7` | Fraction of `max_prompt_chars` that triggers it |
| `keep_recent_tokens` | `1200` | Recent context kept verbatim |
| `max_summary_tokens` | `512` | Summary size cap |
| `compaction_model` | agent model | Optional cheaper summariser |
| `todos` | `true` | Expose the run-scoped `todo` tool |
| `skills` | `true` | Discover and expose Markdown skills |
| `skills_dirs` | `[]` | Extra skill directories |
| `questions` | `true` | Expose the interactive `question` tool |
| `question_timeout_seconds` | `300` | How long a question waits |
| `old_tool_chars` | `600` | Size older tool results shrink to before turns are dropped |
| `keep_recent_tools` | `2` | Recent tool results and call arguments kept unclipped |
| `context_assembly` | `true` | Retrieve memories/knowledge into the system prompt |
| `context_max_chars` | `3200` | Hard cap for the retrieved context block |
| `context_memory_limit` | `6` | Episodic memories retrieved per run |
| `context_knowledge_limit` | `6` | Knowledge items retrieved per run |
| `context_include_global` | `true` | Include curated global knowledge |
| `context_include_system` | `false` | Include server-scoped system knowledge |
| `context_system_id` | `knowledge.system_id` | Server id for system knowledge |
| `instructions` | `[]` | Extra instruction files added to the system prompt |

Agents require a provider that supports native tool calling. If a local model
cannot emit structured calls, choose a different model rather than a second
agent engine.

## Versioned prompts and rollback

Definition snapshots are stored in `prompt_versions`; the live row stays in
`agent_definitions`. Saving an unchanged definition is a no-op. Administrators
can inspect history and activate a revision:

```text
GET  /api/v1/agents/{agent_id}/versions
GET  /api/v1/agents/{agent_id}/versions/{revision}
PUT  /api/v1/agents/{agent_id}
POST /api/v1/agents/{agent_id}/versions/{revision}/activate
```

Activation writes the historical payload back to the live definition and asks
`AgentService.reload_agent()` to swap the component through the supervised agent
plane; in-flight runs finish on their previous epoch. The dashboard Agents view
lists revisions, shows a prompt/config diff against the live definition and
offers a confirm-to-restore action. Set
`agent_policy.load_persisted_agents: true` so saved definitions and rollbacks
are loaded at boot; persisted definitions then take precedence over a
`config.yaml` agent with the same identity. The feature is isolated in
`vira/agent/versioning.py` and `vira/api/routes/agent_versions.py`, so it can be
removed by deleting those files, the dashboard panel and the
`route.agent_versions` route-provider entry.

The engine layers — approvals, streaming, background subagents, summarised
compaction, `todo`/`skill`/`question`, profiles, evaluation and hardening — are
documented with their evidence in the
[agent engine roadmap](../roadmap/agent-engine.md).

