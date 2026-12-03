# Scoped permissions and approvals — design

Status: Phase 5 implemented — sandbox operation scopes, MCP server/tool scopes, and knowledge/device/database resources; kernel event ACLs remain separate
Last updated: 2026-12-03
Related: [Permission architecture](permission-architecture.md),
[Agent approvals](agent-approvals.md),
[Tool risk policy](tool-risk-policy.md),
[Workspaces](workspaces.md),
[Sandbox execution](sandbox-execution.md)

This document defines how a permission or approval is scoped across VIRA's
agents, runs, resources, environments and components. It extends the single
`PolicyEngine` model in `permission-architecture.md` with reusable, bounded
grants.

## Problem

VIRA currently answers "may this call run?" correctly, but an approval is
mostly a property of one tool call. That does not scale when:

- a code task needs many writes inside one project folder;
- a subagent or workflow performs work on behalf of a parent run;
- a scheduled run has no interactive user;
- a sandbox, MCP server, device, database or knowledge scope needs the same
  decision;
- a user wants "allow this project folder", not "allow every workspace write";
- one component must not silently grant more than another.

The fix is not a bigger approval prompt. It is a scope model shared by every
component.

## Decisions

These are the agreed defaults for the first implementation:

| Decision | Choice |
|---|---|
| Default temporal scope | `run` |
| Default resource scope | approved folder for code writes; exact resource for everything else |
| Agent scope | requesting agent, plus explicitly selected delegated agents |
| Host vs sandbox | separate environments; a grant never crosses automatically |
| Persistent grants | explicit, revocable, policy-bounded; never override `deny` |
| Storage | separate `permission_grants` table from approval request history |
| Category approvals | never; use capability/action + resource pattern |

## Permission is a tuple, not a level

A permission grant is:

```text
principal + organization
  + agent scope
  + capability/action
  + resource scope
  + environment
  + temporal scope
  + constraints
```

Example:

```text
principal:    user:1
agent scope:  chatbot + delegated coder
capability:   filesystem.write
action:       write
resource:     workspace:/repo/flutter_gym_app/**
environment:  host_workspace
temporal:     run:403bddda...
expires:      run end or 30 minutes
constraints:  normalized path, no symlink escape
```

This grant means:

- the requesting agent may write under `flutter_gym_app`;
- on the host workspace, not in a sandbox;
- for this run only;
- delegated coding agents only if explicitly included.

It does not mean:

- write anywhere else in the workspace;
- reuse in another run;
- authorize a sandbox path;
- authorize MCP tools, database writes or device actions;
- let any other agent write there.

## Scope dimensions

### 1. Principal and organization

Every grant is bound to the user and, when present, the organization. A grant
never crosses users, organizations or devices.

### 2. Agent scope

```text
specific agent instance
  └─ agent profile/role
       └─ delegation chain
            └─ all agents in a project
```

Default: the grant applies to the requesting agent only.

A subagent may reuse a parent grant only if:

1. the child agent policy grants the capability;
2. the resource and environment match;
3. the grant explicitly includes delegated agents;
4. the delegation depth and chain are allowed.

This prevents privilege escalation through subagents.

### 3. Capability and action

Use capabilities, not tool names:

```text
filesystem.read
filesystem.write
process.inspect
process.execute
network.fetch
database.read
personal.read
memory.write
knowledge.write
agent.delegate
```

The action is the concrete operation (`read`, `write`, `execute`, `delete`,
`install`). A single multiplexed tool must not collapse different actions into
one grant.

### 4. Resource scope

Resource kinds:

```text
project:<project_id>
workspace:<path pattern>
sandbox:<sandbox_id>:<path pattern>
file:<path>
device:<device_id>
database:<catalog>/<table>
url:<scheme://host/path>
mcp:<server>/<tool>
knowledge:<scope>
memory:<scope>
agent:<agent_id>
```

Path patterns are normalized and symlink-safe. Hard path validation remains
defense-in-depth; a pattern never replaces the tool's own escape checks.

### 5. Environment

```text
host_workspace
sandbox
network
database
device
knowledge
memory
```

Host and sandbox are separate. A host workspace grant never authorizes sandbox
writes or execution, and a sandbox grant never authorizes host writes.

### 6. Temporal scope

```text
call
  └─ run
       └─ conversation
            └─ project
                 └─ persistent
```

A broader grant may be used by a narrower scope. A narrower grant can never be
used by a broader scope.

| Scope | Reusable by |
|---|---|
| `call` | only that pending call |
| `run` | identical or pattern-matching calls in that run |
| `conversation` | runs in that conversation |
| `project` | runs in that project |
| `persistent` | matching future runs until revoked |

A run-scoped grant must never leak into another run. A scheduled run can never
reuse an interactive run's grant.

### 7. Constraints

Optional bounded conditions:

- path must stay under the approved folder;
- no symlink escape;
- command prefix for shell;
- package manager allow-list;
- maximum uses;
- expiry;
- delegation depth;
- read-only vs write vs execute.

## Decision pipeline

```text
1. Hard safety
   path escape, symlink escape, shell injection, unknown tool,
   schema mismatch, sandbox escape
        -> deny, final

2. Principal role grant
        -> deny if missing

3. Agent policy grant
        -> deny if missing

4. Resource scope
        -> deny if outside

5. Environment policy
        -> deny / allow / ask

6. Risk rules
        -> allow | ask | deny

7. Matching grant lookup for `ask`
        -> use the narrowest valid grant
        -> otherwise create a pending approval

8. Execute and audit
```

Effective access:

```text
role grants
  ∩ agent grants
  ∩ resource scope
  ∩ environment policy
  ∩ temporal grant scope
```

Invariants:

- deny wins at every step;
- an approval satisfies an `ask`, never a `deny`;
- a child scope is always a subset of its parent;
- a grant cannot exceed the approver's own authority;
- no cross-user, cross-org, cross-device or cross-run leakage;
- every decision records the rule, grant and approval used.

## Agent and subagent behavior

Parent approval does not automatically authorize a child.

A delegated child may reuse a grant only when all of the following are true:

```text
child policy allows capability
resource and environment match
grant includes delegated agents
delegation chain/depth allowed
```

Otherwise the child gets its own decision and, if needed, its own approval.

Recommended UI option:

```text
[x] Include delegated coding agents
```

## Scheduled and background runs

Scheduled runs have no interactive user. They must use one of:

- a pre-approved project/workspace grant;
- a notification channel that can ask and wait;
- a deny/ask result that lets the workflow choose another path.

They can never reuse an interactive run approval.

## Component propagation

Every component receives the same context:

```python
@dataclass
class PermissionContext:
    principal_id: int
    organization_id: str | None
    device_id: str | None
    agent_id: str
    agent_role: str | None
    session_id: str | None
    conversation_id: str | None
    run_id: str | None
    parent_run_id: str | None
    project_id: str | None
    workspace_id: str | None
    sandbox_id: str | None
    delegation_chain: tuple[str, ...]
    trace_id: str
```

Components:

| Component | Enforcement |
|---|---|
| `NativeLoop` | tool visibility and approval waits |
| `ToolExecutor` | capability/action/resource decision |
| `SandboxManager` | sandbox id, operation, path |
| MCP gateway | server + tool + resource |
| `WorkflowEngine` | same context across steps |
| `ProactiveScheduler` | scheduled run scope |
| knowledge service | knowledge scopes and promotion |
| memory service | memory read/write scopes |
| device/API routes | user/device/org scope |
| event bus | publish/subscribe ACLs |
| console | request details and proposed scope |

No component-specific allow-lists. Hard safety checks remain.

## Data model

### `agent_approvals`

Immutable request and decision history:

```text
id, run_id, user_id, agent_id,
tool_name, action, fingerprint, arguments,
status, created_at, expires_at, decided_at
```

### `permission_grants`

Reusable scoped grants:

```text
id
principal_id
organization_id
agent_scope          -- agent id, role, or delegation-chain marker
capability
action
resource_kind
resource_pattern
environment
temporal_scope       -- call | run | conversation | project | persistent
scope_id             -- run_id / conversation_id / project_id
constraints_json
parent_grant_id
source_approval_id
created_by
created_at
expires_at
max_uses
used_count
revoked_at
```

Indexes:

```text
(principal_id, organization_id, capability, action, environment,
 temporal_scope, scope_id)
(agent_scope, resource_kind, revoked_at, expires_at)
```

Pattern matching runs after indexed candidate lookup.

## UI

Approval dialog shows the request and proposed scope:

```text
Approve this call?

Tool: workspace.write_file
Action: write
Resource: /repo/flutter_gym_app/pubspec.yaml
Environment: host workspace

This approval will cover:
  [ ] This call only
  [ ] This run
  [x] This run + folder: /repo/flutter_gym_app/**
  [ ] This project (persistent)

Include delegated coding agents: [x]
```

The dialog must show what is not covered, the environment, expiry and whether
delegated agents are included.

A Permissions page lists active grants with scope, agent, expiry and Revoke.

## Example

User asks for a Flutter app. The agent requests a host write to
`flutter_gym_app/pubspec.yaml`.

Chosen approval:

```text
capability:   filesystem.write
action:       write
resource:     workspace:/repo/flutter_gym_app/**
environment:  host_workspace
temporal:     run
agent:        chatbot + delegated coder
```

Outcomes:

| Operation | Result |
|---|---|
| write `flutter_gym_app/lib/main.dart` | allowed, no prompt |
| write `client/pubspec.yaml` | asks again |
| sandbox write in the same folder | separate environment; asks or follows sandbox policy |
| next run in same conversation | asks again unless conversation-scoped |
| `coder` subagent writes in the folder | allowed only when delegation was included |
| MCP GitHub issue creation | separate MCP grant |

## What not to do

- Do not approve a namespace such as `workspace` or `sandbox`.
- Do not approve a whole sandbox namespace; the file operations are already
  split into narrow `sandbox.*` tools and commands use `shell.run`.
- Do not let a run-scoped grant cross runs.
- Do not let a host grant authorize sandbox execution.
- Do not let a parent grant silently authorize a child.
- Do not let an approval override a deny.
- Do not let a component maintain its own parallel permission list.

## Rollout

### Phase 0 — implemented baseline

- Run-scoped approval reuse for the exact same tool, action and arguments.
- Run-scoped approval deduplication.
- Cross-run reuse rejected.
- Approval dialog and polling fallback in the console.

### Phase 1 — implemented: context and storage

- Add `PermissionContext` propagation.
- Add `permission_grants` migration and store helpers.
- Keep behavior unchanged behind the existing policy engine.
- Add decision audit fields for grant and approval ids.

### Phase 2 — implemented: run-scoped folder grants

- Propose a resource pattern from the pending call.
- Create a run-scoped grant on approval.
- Match folder grants in the decision pipeline.
- Add "This run + folder" and "This run + exact resource" choices.
- Keep host and sandbox separate.

### Phase 3 — implemented: broader temporal scopes

- Conversation and project grants.
- Persistent grant creation, listing, revocation and expiry.
- Admin/org policy bounds.

### Phase 4 — implemented: agents and background work

- Delegation-chain grants and explicit subagent inclusion.
- Scheduled-run grants and notification-based approval.
- Workflow step propagation.

### Phase 5 — implemented: all tool-facing components

- Sandbox operations map to distinct `read`, `write`, `execute`, `install`
  and `delete` capability/action pairs with path or command resources.
- MCP server/tool grants use `mcp:<server>/<tool>` resources.
- Knowledge, personal, device and database tools carry explicit capabilities,
  environments and resources.
- One decision path across API, chat, workflows, schedules and plugins.
- Memory service internals and kernel event publish/subscribe ACLs remain
  separate service/kernel authorities, as defined in
  [Permission architecture](permission-architecture.md).

## Acceptance

- Every tool call has exactly one decision and an explanation.
- A run grant cannot be used by another run.
- A folder grant cannot authorize an outside path.
- A host grant cannot authorize a sandbox operation.
- A child cannot use a parent grant unless delegation was explicitly included.
- A scheduled run cannot use an interactive run approval.
- A deny cannot be overridden by any grant.
- `vira policy explain` shows the grant or approval used.
- Doctor reports unreachable grants, expired grants and unknown scopes.
