# Agent approvals — Layer 1 design

Status: superseded by permission-architecture.md (historical design)
Last updated: 2026-12-02
Parent: [Native agent engine roadmap](../roadmap/agent-engine.md)
Scope: `effect: ask` in agent definitions, interactive approval waits, and
single-use execution of approved tool calls.

---

## 1. Goal

A markdown agent can say "ask before writing":

```yaml
permissions:
  - action: "*"
    resource: "*"
    effect: allow
  - action: write
    resource: "src/**"
    effect: ask
```

When the model requests `workspace.write_file` for `src/app.py`, the run must:

1. stop *that tool call* before it executes;
2. show the user a card with the tool, action, reason and redacted arguments;
3. continue the same run after the decision;
4. execute the exact approved call **once** if approved;
5. return a normal tool error to the model if denied or timed out, so it can
   explain the outcome or choose another approach.

> Historical note: the classifier described here has been replaced by the
> single PolicyEngine in `permission-architecture.md`. Approval storage and
> single-use consumption remain; `approval_reason()` no longer exists.

## 2. What already exists

`vira/security/approvals.py` already has:

- `approval_reason()` — classifies a call as destructive;
- `request_approval()` — creates a pending request with a fingerprint,
  redacted arguments, TTL, `run_id`, `agent_id` and `user_id`;
- `decide()` — approve or deny, with audit logging in the route;
- `find_approved()` — consumes one matching approved request;
- `agent_approvals` in SQLite and PostgreSQL.

`vira/tooling/executor.py` checks `approval_reason()` and returns
`APPROVAL_REQUIRED: ...` as a tool result when no approved request exists.

The gaps are:

1. `effect: ask` is parsed but downgraded to `deny`.
2. The loop has a boolean `authorize` hook; it cannot represent "ask".
3. The executor creates an approval but returns a text result; the loop does
   not wait, so the model receives an error string instead of an interaction.
4. A run has no `awaiting_approval` state or `approval_id` link.
5. The chat UI has no approval card.

## 3. Key decision: wait in-process, do not restart the run

Two designs were considered.

| Design | Behaviour | Problem |
|---|---|---|
| Stop the run, then resume | Loop stops with `stopped=approval`; client approves and calls `/runs/{id}/resume` | `resume` creates a new run and re-executes earlier tools; side effects repeat. Rehydrating the native message list is a larger problem. |
| **Wait inside the run** | The tool call awaits the decision; the run stays alive | Requires a bounded wait and a reconnect story, but no duplicated work |

**Chosen:** wait inside the run. This matches the interactive permission prompt
used by coding agents and avoids re-running side effects.

Consequences:

- The chat stream stays open while waiting. `/api/v1/chat/stream` already keeps its
  runner task alive if the browser disconnects.
- If the server restarts, the run cannot be resumed in Layer 1. It is marked
  `interrupted`, the pending approval is expired, and the user retries. Durable
  same-run resume belongs to Layer 3.
- The wait is bounded (`approval_wait_seconds`, default 150). After the timeout
  the tool returns an error and the agent finishes normally.

## 4. Decision model

Replace the boolean with a three-state value.

```python
class Decision(str, Enum):
    allow = "allow"
    ask = "ask"
    deny = "deny"
```

`AgentDefinition.decide(action, resource)`:

- no rules → `allow` (inherit the parent policy);
- evaluate every matching rule, last match wins;
- `effect` is `allow`, `ask` or `deny`;
- unmatched actions with at least one rule → `deny`;
- `allows()` stays as `decide(...) is Decision.allow` for compatibility.

`LLMAgent._permission_decision()` maps a tool call to actions exactly as today:

- qualified tool name and short name;
- the tool's declared `actions` (`read`/`write`/`execute`);
- the tool's `side_effects`;
- resource from `path`, `url`, `command` or `query`, else `*`.

The loops normalise a boolean hook to `allow`/`deny` so third-party callbacks
keep working.

The **canonical action** for a call uses the same preference order as
`Toolbox`: `execute`, then `write`, then `read`. That action is passed to the
approval request, the fingerprint, and the executor, so the consumption check
matches exactly.

## 5. Combined decision

The loop combines three sources, in this order:

```text
agent rule deny                       -> deny
server destructive policy             -> ask (reason from approvals.py)
agent rule ask                        -> ask (reason = "agent rule requires approval")
agent rule allow / no rule            -> allow
```

A global destructive policy cannot be overridden by `allow`. This preserves the
current safety boundary: `runtime.run`, workspace writes and unsafe sandbox
operations still ask even if a definition says `allow`.

## 6. Run and approval lifecycle

### State machine

```text
queued
  └─> running
        ├─ tool allowed ───────────────> running
        ├─ tool denied (agent rule) ───> running (error result to model)
        ├─ tool asks
        │     ├─ approved ──> execute once ──> running
        │     ├─ denied ────> error result ──> running
        │     └─ timeout ───> error result ──> running
        └─ final answer ───────────────> succeeded
```

`awaiting_approval` is a *run display state* while a call is waiting. The loop
returns to `running` as soon as the decision arrives. A run never ends in
`awaiting_approval` in Layer 1.

### Approval states

`agent_approvals` already supports `pending → approved|denied|expired` and
`consumed_at`. Layer 1 uses it unchanged except for an explicit consumption
helper.

```text
pending ──approve──> approved ──consume──> (consumed_at set)
   │                    │
   └──deny─────────────> denied
   └──ttl elapsed──────> expired
```

## 7. Data model

Migration **021** adds one nullable column to both run tables:

```sql
ALTER TABLE agent_runs ADD COLUMN approval_id TEXT;
ALTER TABLE incognito_runs ADD COLUMN approval_id TEXT;
CREATE INDEX IF NOT EXISTS idx_agent_runs_approval ON agent_runs(approval_id);
```

The `agent_approvals` row is the source of truth; `approval_id` is a pointer for
the run API and the UI. PostgreSQL gets the same columns in
`vira/db/postgres_schema.sql`, plus idempotent `ALTER TABLE ... ADD COLUMN IF NOT
EXISTS` for existing installations.

No new approval table is needed.

### Helpers

- `auth_database.set_run_approval(run_id, approval_id, status=None)` — updates
  the normal or incognito run; never crosses users.
- `auth_database.get_run_by_approval(approval_id)` — for the timeline card.
- `approvals.consume(approval_id, user_id, tool, action, arguments)` — atomic
  single-use consumption with fingerprint and ownership checks.
- `mark_interrupted_runs()` includes `awaiting_approval`; on restart it sets
  `failed`, expires the linked pending approval and records why.

## 8. Runtime API

`AgentRuntime` gains:

```python
async def tool_approval_reason(tool_name, action, arguments) -> str | None:
    """Global policy reason, independent of agent rules."""

async def await_tool_approval(
    tool_name, action, arguments, *, reason, agent_id=None,
) -> ApprovalOutcome:
    """Create or reuse a request, mark the run, wait, return the decision."""

async def use_tool(..., approval_id=None):
    """Pass the approved request to the executor for one-time consumption."""
```

`ApprovalOutcome`:

```python
@dataclass
class ApprovalOutcome:
    status: str            # approved | denied | expired | cancelled
    approval_id: str
    reason: str
```

### Waiting

- Create or reuse the pending request with `request_approval()`.
- Set run status `awaiting_approval` and `approval_id`.
- Poll `approvals.get_request()` every `poll_seconds` (default 0.25), up to
  `approval_wait_seconds` (default 150). Polling works across processes and
  workers; no in-process event bus is required.
- On decision, clear `approval_id` and set status back to `running`.
- On timeout, return `expired`; the loop turns it into a tool error.
- If the run is cancelled, return `cancelled`.

Polling rather than an `asyncio.Event` is deliberate: the approval API may be
served by another worker, and the extra 250 ms is irrelevant next to a human
decision.

## 9. Executor change

`ToolExecutor.execute(..., approval_id=None)`:

```text
if approval_id:
    approved = approvals.consume(approval_id, caller, record_name,
                                 required_action, arguments_without_ids)
    if not approved:
        return text_result("APPROVAL_INVALID: ...", is_error=True)
    skip the approval_reason gate and execute
```

The current path (no `approval_id`) is unchanged, so direct API and MCP callers
keep working.

Consumption is atomic: `UPDATE ... WHERE id=? AND status='approved' AND
consumed_at IS NULL AND expires_at>=? AND fingerprint=? AND user_id=?`.
A second execution with the same id fails with `APPROVAL_INVALID`.

## 10. Loop integration

### NativeLoop

```text
for each tool call:
    decision = authorize(name, params)          # allow | ask | deny
    if deny:
        tool message = permission denied
        continue

    reason = runtime.tool_approval_reason(...)  # server gate
    if decision is ask or reason:
        outcome = await runtime.await_tool_approval(
            name, action, params, reason=reason or "agent rule requires approval")
        if outcome.status != "approved":
            tool message = "ERROR: approval {status}: {reason}"
            continue
        approval_id = outcome.approval_id
    execute(name, params, approval_id=approval_id)
```

The assistant message already contains the `tool_call_id`; the loop appends the
approval result as the matching tool message. The model sees a normal tool
result and continues.

Emit:

- `approval_required` — id, tool, action, reason, args preview, expires_at;
- `approval_resolved` — id, status, decided_by (display only).

Do not emit arguments that redaction removes.

### AgentLoop (text fallback)

The same flow in `_run_tool_inner`, using the shared decision helper. The text
protocol continues unchanged otherwise.

### Parallel calls

`ask` is treated as unsafe: a batch containing an approval request runs
sequentially, so earlier safe calls are not lost and the approved call stays
ordered. Read-only batches without an ask still run concurrently.

### End-to-end example

```text
agent: workspace.read_file("src/app.py")        -> allowed, executes
agent: workspace.write_file("src/app.py", ...)  -> rule says ask
  loop -> request_approval()                    -> apr_123, pending
  loop -> run status = awaiting_approval
  loop -> emit approval_required(apr_123)
  user -> POST /approvals/apr_123 {approved: true}
  loop -> outcome approved
  loop -> run status = running
  loop -> emit approval_resolved(apr_123, approved)
  loop -> use_tool(..., approval_id=apr_123)
  executor -> consume(apr_123) atomically, write file once
  loop -> tool message "Wrote src/app.py"
agent: final answer
```

A second write in the same run creates a second request. A repeated identical
write reuses the pending request (existing `request_approval` behaviour) but
still needs its own decision after consumption.


## 11. HTTP and events

### Progress stream

`/api/v1/chat/stream` already forwards hub events. Add:

```json
{"type": "approval_required", "approval_id": "apr_...",
 "run_id": "run_...", "tool": "workspace.write_file", "action": "write",
 "reason": "agent rule requires approval",
 "arguments": {"path": "src/app.py"}, "expires_at": "..."}
```

and

```json
{"type": "approval_resolved", "approval_id": "apr_...",
 "status": "approved", "note": null}
```

The events are also appended to `agent_run_events`, so the card survives a
reload via `GET /api/v1/runs/{id}/timeline`.

### Existing endpoints

- `GET /api/v1/approvals?run_id=...` — pending requests for the caller.
- `POST /api/v1/approvals/{approval_id}` — `{approved, note}`.

Both already enforce ownership and audit the decision. No new endpoint is
required.

### Non-streaming `/chat`

`_submit_chat` waits for the response future with a 200 s timeout. The default
approval wait is 150 s so a non-streaming request can still complete after a
decision. If no decision arrives, the tool times out and the agent answers with
the timeout text.

Clients that expect long human delays should use `/api/v1/chat/stream` or poll
`/api/v1/approvals`.

## 12. Chat UI

`vira/web/frontend/src/pages/ChatPage.tsx` already receives every NDJSON event and stores it in
the live trace. Add an approval renderer:

- on `approval_required`, render a card in the pending assistant bubble:
  tool, action, reason, path/command preview, countdown, **Approve** and
  **Deny**;
- disable both buttons after one click;
- `POST /api/v1/approvals/{id}` with the decision and optional note;
- on success, mark the card approved/denied; the loop continues automatically
  and the normal trace events follow;
- on page reload, rebuild pending cards from the run timeline;
- approvals are never auto-approved and never approved by pressing Enter.

The card must state that approval is single-use and expires.

## 13. Configuration

Add to `security.approvals` in `config.yaml` and the configuration reference:

```yaml
security:
  approvals:
    enabled: true          # existing
    ttl_minutes: 30        # existing
    wait_seconds: 150      # new: how long a tool call waits
    poll_seconds: 0.25     # new: decision polling interval
```

No agent config is required: only definitions that declare `effect: ask`
trigger the interactive path. Existing destructive tools still ask through the
global policy.

## 14. Security notes

- The approval is bound to `(user_id, tool_name, action, arguments fingerprint)`.
- Framework-injected arguments (`user_id`, `device_id`, `tool_name`,
  `required_action`) are excluded before fingerprinting, matching the executor.
- Arguments stored in the approval row are redacted; the UI never shows more
  than the redacted preview.
- A non-admin can only decide their own approvals; admins can decide any and the
  action is audited.
- Denial and timeout are normal tool errors. The model may explain them, but it
  cannot re-run the call without a new approval.
- Agent `allow` cannot override the global destructive gate.
- The loop never trusts a model-supplied approval id. It only uses the id
  returned by `await_tool_approval`.

## 15. Tests

### Unit

- `Decision` last-match-wins; unmatched with rules → deny.
- `effect: ask` parses; `allows()` compatibility.
- `_permission_decision` maps read/write/execute and resources.
- `consume()` succeeds once, then fails; wrong user, wrong fingerprint, expired
  and denied all fail.
- `set_run_approval` handles normal and incognito runs and never crosses users.

### Loop

- Native: allow executes without an approval.
- Native: ask emits `approval_required`, waits, executes once, emits
  `approval_resolved`, and returns a normal answer.
- Native: denied returns an error tool message; the model can answer.
- Native: timeout returns an error tool message.
- Native: a batch with an ask runs sequentially; read-only batches still run in
  parallel.
- Text loop has the same behaviour.
- Parallel or repeated calls cannot consume one approval twice.

### API

- Approve/deny requires ownership; admin override is allowed and audited.
- Deciding twice returns 409.
- Expired requests cannot be approved.
- `/runs/{id}/timeline` contains the approval events.
- Restart marks `awaiting_approval` as failed and expires the request.

### Manual

- Slow write tool: card appears, approve, file is written once.
- Deny: file is unchanged; answer says it was denied.
- Reload the page while pending: the card is still there.
- Stop the server while pending: run becomes failed; no write happens.

**Acceptance:** all of the above pass, plus the full suite
(`python3 -m pytest vira/tests -q`).

## 16. File change map

| Area | File |
|---|---|
| Decision model | `vira/agent/definitions.py`, `vira/agent/llm_agent.py` |
| Loops | `vira/agent/native_loop.py`, `vira/agent/loop.py` |
| Runtime | `vira/agent_runtime/runtime.py` |
| Executor | `vira/tooling/executor.py` |
| Approvals | `vira/security/approvals.py` |
| Runs/schema | `vira/auth/database.py`, `vira/auth/migrations.py`, `vira/db/postgres_schema.sql` |
| API | `vira/api/routes_approvals.py` (if a run filter is needed), `vira/api/app.py` |
| UI | `vira/web/frontend/src/pages/ChatPage.tsx`, `vira/web/static/style.css` |
| Config/docs | `config.yaml`, `docs/reference/configuration.md`, `docs/user/security.md` |
| Tests | `vira/tests/test_agent_approvals.py`, extend loop/chat tests |

## 17. Out of scope

- Durable same-run resume after a server restart (Layer 3).
- Approval for background subagents (Layer 3; they inherit this mechanism).
- A general policy editor UI.
- Approval of model-generated plans before execution.
