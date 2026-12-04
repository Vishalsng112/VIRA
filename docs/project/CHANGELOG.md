# Changelog

All notable changes to VIRA are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.8.0-alpha.1] - 2026-12-04

### Changed

- Unified the server and device app under one VIRA version.
- Renamed the device app from VIRA Link to VIRA Companion.
- Renamed the internal companion package, bundle identifiers and release assets.
- Added a root `VERSION` file as the source of truth for release versions.


### Fixed

- Chat streaming works over plain-HTTP LAN addresses again: the console
  generates its idempotency key with `crypto.getRandomValues` when
  `crypto.randomUUID` is unavailable outside a secure context.
- Asking for the current time no longer triggers a host-command approval.
  Read-only runtime commands are classified by request risk: `date`, `pwd`,
  `whoami` and similar run directly, while `cat`, `env`, `du` and history
  commands still require approval. This replaces the one-off `runtime.time`
  tool with a shared command policy used by both the tool and the approval gate.
- Profile agents now receive a real output-token budget (`max_tokens` in
  frontmatter, otherwise `agent_policy.profile_max_tokens`, default `8192`).
  Truncated model responses are continued or reported as a failed run instead
  of being stored as a successful mid-sentence answer.
- The supervised `ToolService` now forwards approval proposals, approvals
  persist the permission context, and runtime dynamic-action lookup supports
  the service registry. This restores folder/scoped grants and sandbox
  operation scopes in the production service path.
- Native-loop compaction no longer deletes the current user turn or its tool
  results. The forced final-answer note is treated as a synthetic instruction,
  not as a safe deletion boundary, so a long tool-heavy run cannot lose the
  task and observations before the final answer.
- Native-loop truncation now compacts old tool-call argument payloads before
  dropping completed history. Tool-call ids and names are preserved, the newest
  calls keep their arguments, and remaining recent arguments are compacted
  oldest-first only when the active turn alone exceeds the prompt budget.
- The chat window now opens a blocking approval dialog for pending tool calls,
  with redacted inputs and Approve/Reject actions; the run inspector keeps the
  same card as a persistent record. Pending approvals reload when a
  conversation is reopened, and a polling fallback catches missed stream events
  so a run cannot remain blocked without a visible decision. Stale cards are
  removed after a decision or timeout.
- Approval deduplication is now scoped to a single run. An identical tool call
  in a later run receives its own approval instead of reusing a request owned
  by the previous run, which previously made the new run's approval dialog
  disappear because its run-scoped lookup returned nothing.
- An approval can now be reused by the same exact tool, action and argument
  set within the same run until it expires. Different calls, different runs and
  expired approvals still require a fresh decision.
- Added Phase 1 of scoped permissions: a shared `PermissionContext` now
  follows user, organization, device, agent, conversation, run, project,
  workspace, sandbox and delegation scope into tool execution. The new
  `permission_grants` store records reusable capability/action/resource grants,
  and tool-call audit rows now retain approval, grant and permission-scope
  fields.
- Added Phase 2 of scoped permissions: approvals can now create run-scoped
  grants for the exact resource or its parent folder. The console shows the
  proposed coverage and lets the user choose "this run" or "this call only";
  matching grants skip repeated prompts for other files inside the approved
  folder, while host and sandbox environments remain separate.
- Added Phase 3 of scoped permissions: approvals can be granted for the current
  conversation, the current project/workspace, or persistently for a bounded
  period. Persistent grants respect `security.grants` enablement, admin and
  expiry settings. A new Permissions console page lists active, expired and
  revoked grants and allows owners or administrators to revoke them.
- Added Phase 4 of scoped permissions: grants can explicitly include delegated
  child agents; undelegated grants never authorize a subagent. Scheduled and
  workflow runs propagate permission context, never block on interactive
  approval, and create an in-app notification plus pending approval instead.
  Workflow steps now carry workflow, step, conversation, project and run
  identity into the agent runtime.
- Added Phase 5 of scoped permissions: sandbox operations now map to distinct
  read, write, execute, install and delete capabilities/actions and command or
  path resources; MCP tools use `mcp:<server>/<tool>` resources; knowledge,
  device, personal and database tools carry explicit capabilities,
  environments and resources. Policy scopes now include personal, device and
  MCP resources.

### Added

- Added a `system` knowledge scope for VIRA's server-scoped operational
  self-model and an explicit memory-kind taxonomy (`preference`, `fact`,
  `episode`, `lesson`, `task`, `summary`, `system`, plus compatibility values).
  Documented the working/episodic/knowledge layers in
  `docs/dev/architecture/memory-model.md`.
- Agent lessons are now durable `procedure` knowledge in the stable
  `agent`-role scope instead of runtime-agent-id memories. Knowledge
  deduplication now includes the owning user for per-user agent knowledge.
- Added bounded `ContextAssembler` retrieval for native agents: relevant
  episodic memories and scoped knowledge are injected as untrusted context
  before the run, with configurable character, memory and knowledge budgets.
- Implemented knowledge consolidation/promotion: duplicate writes increment
  confirmations, eligible personal/agent/org knowledge is promoted into
  `global` or explicit `system` scope, and the worker job reports candidates,
  promotions, skips and expirations.
- Added admin knowledge routes for system-scoped read/write, consolidation runs
  and the durable knowledge audit trail. Global and system promotion now
  require the administrator role; system promotion requires `system_id`.
- Defined retention/export/delete semantics by layer. Account export now
  includes agent messages; account deletion removes user-owned memory,
  knowledge and authored messages without touching global/system knowledge.
  The retention worker expires memories and mailbox messages using configured
  windows.
- Improved retrieval quality: knowledge ranking now blends semantic/lexical
  relevance with confidence, status, scope, importance, recency and usage.
  Searches mark hits as used, and user-owned knowledge accepts useful/not-useful
  and muted feedback. Memory ranking also includes access frequency.
- Added contradiction resolution to consolidation. Claim-key groups and explicit
  `conflicts_with` links compare confidence, confirmations, recency and
  importance; lower-evidence items are deprecated with `superseded_by` and a
  `knowledge.contradicted` audit event. Close calls are left for review.
- Added an admin knowledge/memory/mailbox overview API and a Knowledge console
  overview tab showing scope/status counts, most-used knowledge, contradictions,
  memory usage, mailbox states and recent audit events.
- The overview now receives live `knowledge.*` SSE events and refreshes on a
  15-second polling fallback for worker-process consolidation. A durable
  `KnowledgeEventBridge` tails the event table and forwards worker-produced
  events to the API stream without replaying history.
- Added the shipped agent catalog: deterministic `CuratorAgent` plus built-in
  `researcher`, `coder`, `analyst`, `writer` and `assistant` profiles and
  `explorer`, `reviewer`, `tester`, `summarizer`, `critic` and `planner`
  subagents. Profiles now get unique `chat.<name>` capabilities and are
  selectable through the existing chat picker.
- Added the Agents console Catalog tab and admin profile management API for
  inspecting built-ins/subagents and creating, editing, duplicating or deleting
  custom markdown profiles with live reload.
- Added a shipped read-only `plan` profile backed by a dedicated `plan` policy.
  It can inspect files, knowledge, databases and safe host commands, but cannot
  write files, use sandbox execution or mutate memory/knowledge.
- Reduced the primary catalog to `ChatAgent` and `plan`. The researcher, coder,
  analyst, writer and assistant roles are now subagent-only delegation presets;
  ChatAgent handles general work directly and delegates focused tasks with fresh
  context and narrower tools.
- Added a selectable `build` primary profile for implementation and
  verification. It uses the existing `coder` policy, prefers the sandbox for
  isolated work, and keeps host workspace writes and project commands behind
  the approval and scoped-grant system. `ChatAgent` remains the default.
- Added the `project.run` capability for approved host build, test, analysis,
  lint and formatting toolchains. It runs in a declared project and cwd,
  rejects shell operators, path escapes and unknown executables, and returns
  command, exit code, stdout and stderr.
- Added a task-neutral Build verification gate. Profiles can declare
  `verification: on_write` or `always`; runs that change work products must
  provide command, sandbox-execution or `vira.verify` evidence before finishing.
  Unverified runs are marked failed instead of succeeding with a partial answer.
- Hardened the sandbox contract: operations can be inferred from arguments,
  `run_command` aliases to `execute`, and host project paths are rejected with
  guidance to use `project.run` or a sandbox-relative path. The Build profile
  now uses `project.run` for installed host toolchains and must verify before
  claiming success.
- Made the shared tool contract tolerant for small models: JSON-encoded argv
  and list values are normalized, `project.run` accepts omitted projects,
  field aliases and a project supplied through `cwd`, and validation failures
  are retryable with the missing field, expected arguments and an example.
- Command tools now return non-zero exits as observations with captured output
  and a retry hint instead of opaque failures. The sandbox points at
  `project.run` when a host toolchain is not mounted, and verification commands
  may run again after an edit instead of being treated as repeated calls.
- Added Phase 1 of the unified shell surface: `shell.run` executes one command
  in an explicit `host`, `project` or `sandbox` environment with a relative
  `workdir`, timeout, optional shell, output reference and background jobs.
  `shell.job` reads background status and logs. Existing command tools remain
  available while profiles migrate.
- Fixed profile refresh to honor `agent_policy.profiles_dir`, so a configured
  profile directory overrides the built-in profile at the start of each run.
- Migrated the Build, coder and tester profiles to `shell.run` with an explicit
  `host`, `project` or `sandbox` environment. They no longer expose
  `runtime.run` or `project.run`.
- Split the `workspace.sandbox` mega-tool into narrow `sandbox.*` tools:
  `read`, `write`, `write_many`, `list`, `search`, `stat`, `delete`, `move`,
  `copy`, `install`, `create`, `info`, `usage`, `destroy`, `configure`,
  `archive`, `restore`, `jobs`, `job_kill` and `sandboxes`. The legacy tool is
  no longer registered; `shell.run` handles sandbox commands.
- Merged `vira.knowledge_search`, `vira.rag_search` and the write tool into the
  `knowledge` namespace: `knowledge.search` returns one ranked list over
  durable knowledge, uploaded documents and episodic memory, and
  `knowledge.write` persists durable facts. The old `vira.*` knowledge tools are
  no longer registered. The knowledge service write port was renamed to
  `knowledge.persist` to avoid colliding with the `knowledge.write` tool name.
- Gave framework-owned tools real policy identities and grants: `delegate` and
  `subagent` use `agent.delegate`, `question` uses `agent.question`, `todo`
  uses `agent.todo`, `skill` uses `skill.load`, and `tool_search` uses
  `tool.search`. `tool_search` is no longer denied before its handler runs, so
  agents can discover tools outside the initially selected set.
- Removed the legacy `runtime` and `project` domains, their MCP entrypoints and
  tool registrations. Host, project and sandbox commands all use `shell.run`;
  the command verification evidence path now reads `shell.run` output. The
  `project` policy resource and `project:*` scopes were removed.
- Added namespace-balanced tool selection and per-server instructions. Required
  tools come first, then remaining slots rotate across servers so a large
  namespace cannot crowd out the rest. The system prompt includes the selected
  servers' instructions, grouped by namespace.
- Hardened task completion: verification-enabled profiles reserve repair steps,
  repeated identical tool-call batches stop the run with `repeat`, the latest
  failed command cannot be overridden by `vira.verify`, and unverified runs keep
  the model's draft answer instead of replacing it with a generic message.
- Added configurable embedding providers (`hash`/`ollama`) with model, base URL
  and timeout settings, plus admin retrieval-health reporting for provider,
  dimensions, latency and fallback state. The Knowledge overview shows the
  live retrieval-health card.
- Added embedding inventory and safe reindex tooling. Admins can inspect vector
  model/dimension groups, enqueue the deduplicated `embeddings.reindex` worker
  job for memory/knowledge/all, and rebuild both indexes after changing the
  embedding provider. The overview includes a reindex action.
- Added embedding-index export/import and integrity auditing. The backup drill
  now validates vector JSON, dimensions, missing/orphan rows and reports an
  `embedding_ok` result; admins can run the same audit through the API.
- Vector-index exports are encrypted with the VIRA master key by default;
  imports auto-detect and decrypt them. `--no-encrypt` remains available for
  local diagnostics only.
- Durable agent-to-agent mailbox with targeted, fan-out and broadcast
  messaging, per-recipient delivery state, acknowledgements, request/reply and
  a cross-process pending-delivery poller. Messages are stored in
  `agent_messages` / `agent_message_deliveries`; see
  `docs/dev/architecture/agent-messaging.md`.
- A single `security.policy` decision point for tool calls. Rules match
  capability, action, environment, resource and command class, with ordered
  last-match-wins evaluation. Tool metadata now declares capabilities,
  environment, resource kind and risk.
- `vira/security/policy/` with canonical request/decision types, facts and an
  explain renderer.

### Changed

- Agents now have one native tool-calling engine. The legacy text-protocol
  loop, its JSON tool-call parser, the `engine: auto|text` setting and the
  fallback path are removed. Generated agents and the offline benchmark now run
  on `NativeLoop`. Providers without native tool support surface a clear error.
- Removed the dead `think`/`plan`/`act`/`reflect` agent hooks, the
  retry-on-miss nudge and hedge matching, the duplicate keyword tool prescorer,
  and the per-process chat history cache. Chat history comes from durable
  storage. Run metrics now report the native engine.
- Multi-agent orchestration now uses native `submit_plan` and `submit_review`
  tools instead of parsing JSON from planner/validator prose. The tolerant JSON
  parser, the unused `LLMProvider.tool_call`/`LLMManager.tool_call` convenience
  API and the obsolete LLM-manager tool-registry injection are gone.
- `ToolExecutor` now exposes the `tool_spec`/`tool_actions`/`version` catalog
  port, so the agent toolbox no longer reaches into a legacy registry.
- Removed legacy single-file plugin discovery and the `ViraPlugin` base class.
  Plugins now require a manifest with an explicit entrypoint and permissions;
  loose `.py` files are ignored and no plugin receives implicit permissions.
- Removed the kernel sensor bridge: `LegacyEventPublisher`, the host
  `_sensor_factories` fallback and the `event_bus`/`dispatcher` sensor
  constructors. Sensors and plugin sensors now receive the component event
  port directly and publish `(event_type, data)`.
- Removed the synthetic tool-spec fallback from `Toolbox`. A missing
  `tool_spec` port or a listed tool without a spec is now a hard error instead
  of being exposed with a placeholder description and `write` side effect.
- Refactored the sandbox tool to return typed operation results directly instead
  of wrapping a legacy MCP `CallToolResult` in JSON. Removed the legacy
  `wants_agent_id` kwarg injection from the tool executor; base tools receive
  identity through `ToolContext` only.
- Tool approvals now come from policy decisions. Approval storage only handles
  delivery and single-use consumption. The old approval classifier, workspace
  and sandbox special cases, and `safe_tools`/`destructive_tools`/`tools`/
  `unknown_tools` keys are removed.
- Role grants and agent policy grants are now mandatory: role grants are the
  maximum, and an agent policy can only narrow them. Agents select a policy with
  `policy: <name>`; the shipped default policy is deny plus explicit allows.
- Resource scopes are enforced before risk rules. Policies declare
  `scope` patterns such as `workspace:/**`, `sandbox:/**`, `url:**`, `db:*`,
  `command:*`, `tool:*` and `knowledge:*`; a path escaping the workspace is
  denied even when a rule would allow the tool.
- Tool, MCP, LLM, memory and knowledge checks now use the same policy decision
  path. MCP server allow-lists are evaluated inside the single tool decision,
  and the duplicate `SecurityManager` tool/LLM/memory/knowledge checks are
  removed.
- Added `python -m vira policy explain`, the admin effective-policy endpoint,
  `vira doctor` policy validation, and a one-shot
  `python -m vira config migrate` for older approval configs.
- `tools.allow`/`tools.deny` and markdown `permissions` are removed. Tool
  visibility uses `tools.expose`/`expose` and is not authorization.
- `workspace.sandbox` reports `execute` permissions and receives agent identity
  through `ToolContext` instead of forbidden tool arguments.


- Agents now use native tool calling by default. The model receives tool
  definitions out-of-band, returns structured calls, and can run several
  independent read-only calls in one turn. This removes the per-step JSON
  prompt and the full schema dump from the conversation, which is the main
  source of latency in the old text loop.
- Ollama, OpenAI and Anthropic providers expose `chat(messages, tools=...)`.
  Models without native tool support fall back to the existing text loop once,
  before any tool runs.
- Sub-agent definitions accept OpenCode-style `mode`, `hidden`, `steps` and
  ordered `permissions` rules in addition to `tools` and `max_steps`.
- Workspace tools gained `edit_file` (exact, uniqueness-checked replacement)
  and `glob` (path pattern matching). File read/write now preserves whitespace
  exactly.
- Tool selection now uses tags, aliases and titles from the real tool metadata
  instead of only name and description.

### Added

- Interactive tool approvals. `effect: ask` in agent permissions (and existing
  destructive-tool policies) now pause the call, show an approve/deny card in
  chat, and execute the approved call exactly once. Deny and timeout return a
  normal tool error. Runs expose `awaiting_approval` and the pending
  `approval_id`; migration 021 links runs to approvals.
- Streaming chat responses. Ollama, OpenAI and Anthropic stream text and tool
  calls; the chat UI renders tokens as they arrive and reports time-to-first
  token and tokens per second in the run trace.
- Background subagents. The `subagent` tool starts, checks, waits for or cancels
  a markdown specialist in its own durable run with fresh context, restricted
  tools and bounded concurrency/depth. Completion is shown on the parent
  timeline and as an in-app notification. Migration 022 adds the child-run
  columns.
- Summarised context compaction. Near the context limit the native loop
  replaces the oldest complete turns with a redacted summary that preserves
  decisions, paths, commands, errors and open questions, keeping the latest
  instruction and recent tool results. Failed summaries fall back to
  truncation.
- Run-scoped `todo`, `skill` and `question` tools. Todos render a live
  checklist; skills load Markdown instructions on demand; questions pause one
  run until `POST /api/v1/runs/{run_id}/questions/{id}` answers them or the
  timeout expires. Migration 023 adds the backing tables.
- Markdown agent profiles. `~/.config/vira/agents/` and `.vira/agents/` are
  discovered with nested IDs; `mode: primary` profiles appear in the chat
  picker and can be the default via `agent_policy.default_agent`. Profiles carry
  their own prompt, model, steps, tools and permission rules, refresh at the
  start of each run, and can be combined with config-defined agents through
  `profile:`.
- Native-engine evaluation suite and `scripts/benchmark.py --native`, covering
  parallel reads, ordered writes, duplicate calls, recovery, step limits,
  compaction, untrusted output and cancellation.
- Run metrics at `GET /api/v1/runs/{id}/metrics` (steps, tools, tool time, TTFT,
  tokens/sec, approvals, subagents, compactions) and cooperative cancellation
  through `POST /api/v1/runs/{id}/cancel` and the chat stop button.
- Tool output is wrapped as `<tool_output trust="untrusted">`, control tokens
  are stripped, instruction-like text raises a warning, and the system prompt
  explicitly treats tool output as data.
- `engine`, `max_parallel_tools`, `old_tool_chars`, `instructions` and
  `streaming` agent settings, documented in
  `docs/dev/architecture/agent-design.md`.

## [0.7.4] - 2026-12-02

### Fixed

- Existing databases from 0.7.2 and earlier now upgrade cleanly. The
  `tool_calls(user_id, created_at)` index is created by migration 019 after its
  columns are added, instead of during the base schema step. This fixes
  `sqlite3.OperationalError: no such column: user_id` on startup.

## [0.7.3] - 2026-12-02

### Fixed

- The setup self-test now checks that core modules are running and that the
  agent orchestrator has loaded agents and tools. This was the cause of the
  “Needs attention” banner seen when VIRA was started outside its install
  directory.
- Kernel paths for modules, plugins and checkpoints now resolve from the config
  file's directory instead of the process working directory.
- Read-only database tools now resolve a relative SQLite path from the working
  directory, matching the main database connection.
- The health banner now has a **Run the setup check** action and points users at
  the diagnostics card.

### Changed

- Troubleshooting now covers the difference between the runtime health banner
  and the first-run setup card, including the common module/orchestrator causes.
- The one-command install guide now shows the `ollama pull` command for remote
  Ollama hosts.
- The 10-minute tester path asks testers to check the health banner.

## [0.7.2] - 2026-12-02

### Added

- A **Check your setup** card on the dashboard. It runs a real tool call and
  checks the server, configuration, model, Chatbot, database boundary and
  encryption key. Exposed as `GET /api/v1/setup/self-test`.
- The one-command installers now open the dashboard when finished (or print the
  URL on a headless host), so the first thing a new user sees is the setup card.

### Changed

- `docs/user/getting-started.md` and the one-command install guide now describe
  the browser-based setup check instead of sending new users straight to the
  terminal.

## [0.7.1] - 2026-12-02

### Fixed

- Database tools now resolve a relative SQLite path from the project root, so
  `database.account_summary`, `database.query` and the five-minute demo work
  inside the Docker image.
- `scripts/demo.py` imports the current tooling validator instead of the removed
  `vira.tools` package.
- `vira doctor` now says “sign in” instead of “create the admin account” when an
  admin already exists.
- README explains that host Ollama must listen on `0.0.0.0:11434`, not only
  loopback. The demo troubleshooting table no longer references the old e4b
  default model.

## [0.7.0] - 2026-12-02

### Added

- Pydantic-first tool contract with typed input/output models, metadata,
  timeouts and structured success/error envelopes.
- Domain MCP foundation: `ToolCatalog`, `ToolRegistry`, `Toolbox`,
  `tool_search`, `tool_describe` and per-agent allow/deny/pinned policies.
- New domain servers and qualified tools for `web`, `runtime`, `workspace`,
  `database` and `vira`, with manifests and stdio entrypoints.
- Insight API v2 with daily/weekly ranges, trends, comparisons, explainable
  recommendations, feedback, focus goals and approval-gated focus actions.
- Scheduled local agent reminders in VIRA Companion, with OS scheduling on
  Android/iOS/macOS/Windows and honest foreground delivery on Linux/web.
- Operational alerts for outbox/job backlogs, credential expiry, agent failures,
  ingest anomalies, disk pressure and database size, with runbook links.
- `vira doctor` config-key, access-provider, notification-provider and TLS/cookie
  coherence checks.
- Deterministic 43-query tool-selection evaluation with top-1/top-3 metrics.
- Qualified-tool-name guard, tool contract conformance matrix, docs link checker,
  external validation kit, cross-user fuzz tests and accessibility smoke checks.

### Changed

- The shipped config is local-safe by default: `auth.https_only: false`,
  `access.provider: auto`, blank Cloudflare hostname and `push_provider: none`.
- MCP connections now have bounded initialization/operation timeouts, reconnect
  once after a crash and return a structured retryable error.
- Tool-call audit rows record qualified names, user, run, duration and redacted
  arguments/results.
- The removed `vira.tools` package is gone; agents, plugins, generated tools and
  MCP servers use the new tooling contract and qualified names exclusively.

### Fixed

- Restored the sandbox approval test to qualified tool names and made its
  destructive-tool assertion real.
- Removed stale tool paths, unqualified names and outdated claims from first-read
  documentation.
- Chat now has a skip link and the accessibility smoke checks cover language,
  headings, alt text, control names, tab order and focus styles.

## [0.6.1] - 2026-11-22

### Fixed

- The chat composer and send button now align with the message column when the
  context rail is expanded, instead of centering across the rail.
- Added symmetric scrollbar gutters so the message list and composer stay
  aligned on wide screens.

## [0.6.0] - 2026-11-22

### Added

- Security hardening for public deployments: persistent generated session secret,
  Secure cookies behind HTTPS, CSRF origin checks, CSP/HSTS/security headers,
  Cloudflare-aware rate-limit identities and disabled interactive API docs.
- One-tap QR/code pairing between the server dashboard and VIRA Companion. The
  dashboard issues a single-use code with an inline QR and copyable
  `vira://pair` link; Android scans it and Linux pastes it. Redeeming the code
  enrolls the device and issues the user session in one step.
- Pluggable remote-access providers, with automatic **Tailscale private**
  discovery. Pairing codes and QR links use the tailnet MagicDNS address when
  available, with an explicit fallback warning instead of a localhost QR.
- Guided Tailscale setup in the dashboard: install/daemon diagnostics, browser
  login URL with QR, automatic polling, and an auth-key fallback for headless
  or Docker deployments.
- **Cloudflare named tunnel is now the default remote-access provider**, requiring
  no extra app on the phone. Pairing links include a detected LAN fallback, and
  VIRA Companion now fails over between endpoints automatically.
- Guided Cloudflare setup: existing-service hostname verification, browser/QR
  login, tunnel creation, DNS routing, managed tunnel start and automatic config
  save from the dashboard.

### Fixed

- VIRA Companion chat requests now send the enrolled `device_id`, so agent answers
  use the phone/desktop telemetry instead of the server-local device.
- Scheduled agents now default to the user's most recently active client device
  when no device is specified.
- The web chat agent picker only lists agents that subscribe to `user.message`;
  task-only agents remain available through schedules.
- Platform-specific collectors now default to off when unavailable: Android
  active-window/hardware and Linux active-window/battery. Linux Wayland
  active-window limitations are documented.
- Android now has a **Focus & idle** collector backed by UsageStats screen and
  interaction events. The Overview dashboard now includes toggles for agent
  notifications and crash diagnostics alongside every available device signal.

## [1.2.1] - 2026-11-22

### Fixed

- Linux desktop builds now use Flutter 3.47.9, avoiding the Flutter 3.50
  Wayland subsurface bug that rendered the UI at the wrong size or in a corner.
- The Linux Clang 22 warning workaround is applied only when the compiler
  supports the flag, so older CI toolchains build cleanly.

### Changed

- VIRA Companion release builds are pinned to Flutter 3.47.9 with Dart 3.13.7.

## [0.5.0] - 2026-11-22

### Added

- Workspace-centric sandbox model: user-visible project directories under
  `workspace.root`, one shared default workspace per user, multiple agents
  attaching to the same workspace, per-request `workspace` selection injected
  into tool calls, `workspace.allow_user_paths`, and `/api/v1/workspaces` CRUD.
  Adds host execution mode (`execution_mode: host`) so agents use host-installed
  toolchains, plus `sandbox.extra_path` and read-only SDK mounts. Deleting one
  sandbox no longer deletes a shared workspace. See
  `docs/dev/designs/workspaces.md`.
- Reworked agent framework: one canonical `BaseAgent` with typed
  `TaskRequest`/`TaskResult`, lifecycle hooks, per-task identity, tool policy
  and helpers for LLM/tool/memory/knowledge/progress/response, plus a reusable
  `LLMAgent` layer for prompt + multi-step tool loops and delegation.
  `ChatAgent` is now a thin subclass connected to every registered local and MCP
  tool; qualified MCP tools can be called even when not preselected. Read-only
  tools now execute with their declared permission action instead of being
  rejected as `execute`. See `docs/dev/architecture/agent-design.md`.
- Paper-aligned agent architectures: `SingleAgent`,
  `IndependentAgentSystem`, `CentralizedAgentSystem`,
  `DecentralizedAgentSystem`, `HybridAgentSystem` and `AdaptiveAgentSystem`,
  with a conservative `recommend_architecture()` selector, measured
  coordination profiles, bounded workers/rounds and per-run coordination data.
  See `docs/dev/architecture/agent-architectures.md`.
- Proactive agent schedules: durable per-user daily/weekly/interval schedules,
  IANA timezones, quiet hours, atomic claiming and crash-safe locks, executed
  through the existing orchestrator and `RuntimeScheduler.run_task()`.
  APIs at `/api/v1/agent-schedules`; roadmap at `docs/dev/roadmap/agents.md`.
- Notification delivery: in-app notifications are delivered immediately and a
  webhook provider handles external delivery with retries, dedupe keys and
  worker-based delivery.
- Agent recipe catalog at `/api/v1/agent-recipes` for the five daily-use agents.
- Morning Brief agent (`morning-brief`): grounds each brief in configured tools,
  labels missing sources as unavailable, records source provenance, falls back
  deterministically when the model is down, and delivers through the proactive
  schedule/notification pipeline.
- Focus & Wellbeing Coach (`focus-coach`): morning/checkin/evening/weekly modes,
  measured insights and goals, privacy-safe weekly reports and deterministic
  fallback.
- Second Brain (`second-brain`): chat and scheduled capture, cited recall,
  non-destructive weekly consolidation and superseding corrections over
  personal knowledge. Adds `PATCH /api/v1/knowledge/items/{item_id}`.
- Structured schedule `input` payloads (migration 18) for agent modes.
- Knowledge corrections via `PATCH /api/v1/knowledge/items/{item_id}` and the
  `second-brain` `correct` mode; superseded revisions are retained.
- Chief of Staff agent (`chief-of-staff`): parallel email/calendar/task
  extraction, source-linked action items, approval-safe drafts (`sent=0`),
  preference memory and graceful connector failures.
- Household & Life Admin agent (`household`): membership-checked household
  snapshots, morning/evening plans, and a weekly meals/budget/chores fan-out.
- Read-only local office MCP connector (`examples/mcp/office_server.py`) for
  demonstrating the Chief of Staff without external credentials.
- VIRA Companion **Agent Inbox**: unread notifications, full result text, schedule
  list with next run, run-now, run history and scheduled-run timeline.
- VIRA Companion **schedule management**: agent recipe cards, create/edit, pause/
  resume, delete, timezone, quiet hours, mode selection and webhook channel.
- VIRA Companion **native agent notifications**: live NDJSON notification stream,
  local OS notifications, Settings permission flow and tap-to-open Agent Inbox.
- VIRA Companion **remote push**: optional Firebase Messaging token registration from
  dart-defines, with Android delivery while the app is closed.
- Server **push delivery channel**: device tokens sent via a configurable relay
  or directly through FCM HTTP v1 with a service account.
- Android build configuration for notifications (compileSdk 37, desugaring,
  POST_NOTIFICATIONS).
- FCM sender tests with JWT exchange and message payload validation.
- Web dashboard **Inbox** view: agent notifications, recipe shortcuts, schedule
  create/edit/pause/delete, run-now and recent run history.
- Backend recipe metadata (`schedule_modes`, `default_mode`) for client forms.
- Backend support for the client: unread notification count and
  `GET /api/v1/agent-schedules/{id}/runs/{run_id}` with a redacted timeline.
- Authorized `knowledge_list` service/runtime helper for scoped knowledge review.
- Scoped knowledge base for agents: a single `knowledge_items` store with
  `conversation`/`personal`/`agent`/`org`/`global` scopes, append-only revisions,
  deduplication, promotion policy and a `knowledge.*` event trail. Adds
  `knowledge_search`/`knowledge_write` agent tools, a `/api/v1/knowledge` API,
  merged retrieval over knowledge/documents/memories, and a
  `knowledge.consolidate` worker job stub that the future AGI consolidation
  algorithm can replace. See `docs/dev/designs/knowledge-base.md`.
- Pluggable knowledge storage: `KnowledgeStore`/`KnowledgeRepository`/
  `VectorIndex`/`KnowledgeCache` ports, a config-selected factory, an in-memory
  backend, capability flags, a TTL cache with generation-based invalidation and
  a conformance suite that runs the same contract against every backend.
- Mature sandbox execution environments: persistent per-agent/per-user
  workspaces, shell and argv execution, multi-file project creation, background
  jobs with logs/kill, pip/npm dependency installs, archives with safe restore,
  policy updates, usage/quota reporting and disk-backed recovery after restart.
- ChatAgent per-agent tool permissions (`allow`/`deny`/`pinned`) and per-tool
  timeouts; the shipped Chatbot pins the `sandbox` tool for code/build work.
- Plugin examples and MCP server examples with end-to-end tests.
- Contributor guide, decision log, release cadence and issue templates.
- Showcase page for deployment patterns and community demos.
- VIRA Companion first-run permission setup: notifications use Android's in-app
  runtime prompt, activity insights are opt-in and off by default, and Android
  Usage Access guidance adapts to sideloaded installs. Developers can run
  `vira_companion/tool/grant_android_permissions.sh` after installing a debug APK.

### Removed

- Legacy agent implementations and their examples: `AutonomousAgent`,
  `LoadMonitorAgent`, `SimpleAgent`, the duplicate
  `vira/agent_orchestration/base.py`, the unused `vira/agent/messaging.py`, the
  `think/plan/act/reflect` execution pipeline and their tests. `BaseAgent` now
  requires `execute`; `ChatAgent` is the only shipped agent.
- Unused scaffolding that had no callers and (in several cases) crashed on
  import: `vira/actions`, `vira/cognition`, `vira/content`, `vira/artifacts`,
  `vira/memory/schemas.py`, `vira/agent_runtime/context.py`, and the dead
  `AgentManager`/`Planner` pair.

### Fixed

- `/health` now returns a public minimal status without a session, so stale or
  unauthenticated dashboard tabs cannot spam 401s. Administrators still receive
  the detailed payload.
- The dashboard script is cache-busted so the updated 401 handling is loaded.
- Stale dashboard sessions no longer poll protected endpoints forever: the
  dashboard stops its refresh timer and redirects to login on the first 401.
- A revoked or expired device credential now stops the command poller and sync
  loop, clears the stale device credential and returns to sign-in with an
  actionable message instead of repeating 401s every 30 seconds.
- Cancelling services now also cancels the device command timer.
- The docs build now works on Python 3.12 by installing `setuptools` for
  `distutils`, and the agent roadmap no longer links outside the docs tree.
- Updated `mcp` to 1.30.0, `aiohttp` to 3.14.4 and `python-multipart` to
  0.0.31 to clear the `pip-audit` findings.
- `AgentMessageBus.unsubscribe()` now removes the registered callback instead of
  silently keeping the wrapper; bound methods can be unsubscribed too.
- OpenAI and Anthropic `generate_structured()` now return a parsed `dict` (and
  OpenAI `tool_call()` returns a plain `{"name", "arguments"}` dict) instead of
  raw strings or provider objects.

### Changed

- Reorganized `config.yaml` into documented sections covering every supported
  key, including sensors, plugins, security, sandbox, workspaces, knowledge,
  MCP, LLM, agents, scheduling, notifications and worker jobs.
- Server-local hardware, process, network, filesystem, idle and user-activity
  sensors are explicitly disabled. The server heartbeat remains active.
- Release tooling now uses standard product tags (`vX.Y.Z` for the server,
  `vira-companion-vX.Y.Z` for VIRA Companion), versioned asset names, generated release
  notes, verified checksums and a release manifest. Build numbers are no longer
  part of public tags or titles.
- Release workflows are linted with actionlint and yamllint.
- Default local model is now `qwen3.5:9b`, with better tool-protocol support
  than the previous default. Installers, Compose defaults, the doctor and the
  model guidance all use the same value.
- Documentation navigation now includes the platform matrix, evaluations,
  agent platform, release process and showcase.
- The shipped configuration auto-approves the isolated `sandbox` tool via
  `security.approvals.safe_tools`, so the ChatAgent can write and execute code
  without a per-call approval. Shell and host-filesystem writes remain gated.
- VIRA Companion now uses a shared responsive layout system: phone-width typography,
  padding, controls and cards are tighter; stat cards use two columns on
  phones; the navigation rail starts at tablet width instead of leaving web and
  tablet layouts in a stretched phone shell; and desktop content is capped at a
  readable width.
- Page headers no longer duplicate the mobile app-bar title, and the Insights
  focus card lays out its session total and action buttons cleanly on phones.
- The server dashboard, sign-in and chat pages now share VIRA Companion's
  indigo→violet→pink palette, aurora background and glass surfaces. The server
  dashboard keeps two KPI columns on phones, and the chat composer/sidebar were
  tightened for small screens.
- The chat workspace now lists the real registered agents with `ChatAgent`
  selected by default, adds a one-click **Clear all** action backed by
  `DELETE /conversations`, uses concrete starter prompts, replaces the footer
  links with compact Dashboard/Sign out actions, and renders the send/stop
  controls as proper SVG icons.
- Added a reusable VIRA logo set (SVG plus 32/64/128/192/512px PNGs, favicon,
  Android launcher icons and Flutter assets) and applied it across the server
  and VIRA Companion.

## [0.4.0] - 2026-11-21

### Added

- **Phase 1 positioning and proof:** README rewrite, five-minute demo, demo
  recording, security overview and reproducible demo guide.
- **Phase 2 first-run reliability:** `vira doctor`, model tier guidance, a
  tool-use benchmark, chat recovery UI (retry, switch model, trace), Stop/cancel
  support and model discovery/switching APIs.
- **Phase 3 trust evidence:** threat model, approval gates for destructive tools,
  cross-user isolation tests, CI secret/dependency scanning, backup/restore drill
  with RPO/RTO, hardened Compose services, redacted audit export and client
  diagnostics.
- **Phase 4 cross-platform client:** native macOS Apple Silicon target, macOS
  CI artifact, platform capability matrix, release checksums/notes and uninstall
  paths, opt-in diagnostics and first-run permissions UX.
- **Phase 5 agent platform:** deterministic evaluation harness with recorded
  results, approval-gated generated tools/agents, run budgets, run resume,
  redacted run timelines, memory ranking/feedback, agent quotas, new specialist
  templates and dashboard observability.
- **Phase 6 community:** three complete plugin/MCP examples with tests, release
  cadence and changelog, decision log, contributor guide, curated good-first
  issues, issue templates and a showcase page.

### Changed

- Default local model is `nemotron-3.5-bolt:e4b`; model selection is persisted and
  can be changed without restarting.
- Docker images run with all capabilities dropped, a read-only root filesystem,
  `no-new-privileges`, process limits and a small `noexec` `/tmp`.

### Security

- Approval gates for destructive shell, filesystem and sandbox calls.
- Generated artifacts require administrator approval and remain re-checked at
  execution time.
- Redacted audit export and client diagnostic uploads.
- Gitleaks and pip-audit run in CI.

## [0.3.0] and earlier

Earlier history is available in the git log and release tags.
