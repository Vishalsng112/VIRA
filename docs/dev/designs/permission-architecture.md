# Permission architecture — leveled design

Status: all levels implemented for tool and agent authorization; the kernel event publish/subscribe ACL remains separate
Last updated: 2026-12-02
Related: [Scoped permissions and approvals](permission-scopes.md)
Scope: replace VIRA's overlapping permission mechanisms with one scalable policy
engine, one config surface and explicit legacy deletion.

## Problem

VIRA currently answers the same question in several places:

| Question | Current mechanism |
|---|---|
| May this agent see a tool? | `tools.allow` / catalog selection |
| May this agent call it? | agent `tools` + markdown `permissions` |
| May this action run? | tool `permissions.actions` |
| Is this path allowed? | workspace root / sandbox root |
| Does a human need to approve? | `security.approvals` (`safe_tools`, `destructive_tools`, `tools`, `unknown_tools`), agent `ask` rules, command policy |
| May this user/role do it? | kernel `SecurityManager` strings |
| Is this MCP tool allowed? | MCP server allow-list |
| Where does it run? | host workspace vs sandbox |

These are not the same question. Treating them as one creates conflicts, hidden
precedence and config that is hard to audit.

## Target model

> Tools represent **capabilities**. Policy evaluates **requests**.

One decision point returns `allow`, `ask` or `deny` with a reason, a rule id and
obligations. Every enforcement point consumes that decision. Nothing else
classifies risk.

```text
principal + agent + tool + action + resource + environment
                         │
                         ▼
                  PolicyEngine
                         │
          allow / ask(obligation) / deny
                         │
                         ▼
        executor / router / API / MCP / scheduler
```

Rules:

1. A hard safety boundary is never overridable.
2. A deny at any stage wins. Approval cannot turn a deny into an allow.
3. `ask` produces an obligation (`single_use_approval` for that exact request).
4. No policy source can silently grant beyond the principal's role grant.
5. Every decision is explainable: rule id, source, reason, scope.

## Five separate concepts

These must never share a config key again.

### 1. Visibility — what the model sees
- `expose` in a policy or profile.
- UX and prompt size only.
- Hiding a tool is not denying it.

### 2. Capability grant — may this agent ever do this?
- Capability names, not tool names:
  `filesystem.read`, `filesystem.write`, `process.inspect`, `process.execute`,
  `network.fetch`, `database.read`, `personal.read`, `memory.write`,
  `agent.delegate`.
- Roles grant a maximum; agent policies are a subset.
- Effective grant = role grants ∩ agent grants.

### 3. Resource scope — on what?
- Resource grammar:
  - `workspace:/src/**`
  - `sandbox:/workspace/**`
  - `device:phone-1`
  - `db:read:own`
  - `url:https://example.com/**`
- Scope is a hard boundary, not an approval.

### 4. Risk obligation — does a human need to confirm?
- A rule returns `ask` + `single_use_approval`.
- Approval is an output of policy, not a second policy system.

### 5. Environment — where does it run?
- `host_workspace`, `sandbox`, `network`, `database`.
- Sandbox is isolation, not a permission tier.

## Decision precedence

```text
1. Hard safety
   path escape, blocked command, shell injection, unknown tool,
   schema mismatch, sandbox escape
        -> deny (final)

2. Identity grant
   principal roles must include the capability
        -> deny if absent

3. Agent grant
   agent policy must include the capability
        -> deny if absent

4. Resource scope
   the specific path/url/device/row must be inside scope
        -> deny if outside

5. Risk rules
   ordered rules, last match wins, default deny
        -> allow | ask | deny

6. Obligations
   ask -> create one approval for this exact request
```

No later step can reverse an earlier deny.

## Config surface

One block:

```yaml
security:
  policy:
    default: deny

    roles:
      admin:
        grants: ["*"]
      user:
        grants:
          - filesystem.read
          - filesystem.write
          - process.inspect
          - process.execute
          - network.fetch
          - database.read
          - personal.read
          - memory.write

    policies:
      chat:
        grants:
          - filesystem.read
          - process.inspect
          - network.fetch
          - database.read
          - personal.read
          - memory.write
        expose: [web.*, knowledge.*, vira.*, database.*, workspace.read_*, runtime.run]
        rules:
          - id: workspace-read
            match: {capability: filesystem.read, resource: "workspace:/**"}
            effect: allow
          - id: host-command-safe
            match: {capability: process.inspect, command_class: safe_read}
            effect: allow
          - id: host-command-sensitive
            match: {capability: process.inspect, command_class: sensitive_read}
            effect: ask
          - id: host-command-blocked
            match: {capability: process.inspect, command_class: blocked}
            effect: deny

      coder:
        grants:
          - filesystem.read
          - filesystem.write
          - process.execute
          - process.inspect
          - network.fetch
        expose: [workspace.*, shell.run, web.*, knowledge.*, vira.*]
        rules:
          - id: sandbox-write
            match: {capability: filesystem.write, environment: sandbox}
            effect: allow
          - id: sandbox-execute
            match: {capability: process.execute, environment: sandbox}
            effect: allow
          - id: host-write
            match: {capability: filesystem.write, environment: host_workspace}
            effect: ask
          - id: host-inspect
            match: {capability: process.inspect, command_class: safe_read}
            effect: allow
```

Agent config:

```yaml
agents:
  - name: Chatbot
    policy: chat
  - name: Coder
    policy: coder
```

Markdown profile:

```yaml
---
name: coder
description: Writes and tests code.
mode: primary
policy: coder
---
You write and test code.
```

There is no `tools.allow`, no inline `permissions`, no `safe_tools`, no
`destructive_tools`, no per-tool approval map.

## Tool metadata

Every tool declares facts, not authorization:

```python
capabilities = ("filesystem.write",)
actions = ("write",)
environment = "host_workspace"
resource_kind = "path"
risk = "medium"
```

- `workspace.write_file`: `filesystem.write`, host workspace.
- `shell.run`: `process.execute`, host/project/sandbox, command classification.
- `sandbox.*`: `filesystem.read` or `filesystem.write`, sandbox; `sandbox.install`
  adds `process.execute` and `network.fetch`.
- `runtime.run`: `process.inspect`, host, command classification (legacy).
- `web.*`: `network.fetch`, network.
- `database.*`: `database.read`, database.
- `knowledge.*`: `knowledge.read` or `knowledge.write`.
- `vira.*`: `personal.read` or `verification.write`.

New tools add metadata; they do not need new approval config.

## Rules and matching

```yaml
rules:
  - id: workspace-write-approval
    match:
      capability: filesystem.write
      action: write
      environment: host_workspace
      resource: "workspace:/**"
    effect: ask
```

Match fields: `capability`, `tool` (glob), `action`, `environment`,
`resource` (glob), `command_class`, `risk`.
Unknown fields are config errors.

Ordering: **last matching rule wins**, default deny. The doctor reports
shadowed rules so ordering stays visible.

## Explainability

```bash
python -m vira_server policy-explain \
  --agent chatbot \
  --tool workspace.write_file \
  --action write \
  --path src/app.py
```

```text
Decision: ask
Reason: host workspace writes require approval
Rule: chat/workspace-write-approval
Environment: host_workspace
Resource: workspace:/src/app.py (in scope)
Grant: role=user, agent=chat (present)
Approval: single use, expires in 30m
```

Also:

- `GET /api/v1/agents/{id}/policy` returns the effective policy (admin).
- Every tool-call audit row stores `policy_id`, `decision`, `reason`.
- `vira doctor` reports duplicate ids, unreachable rules, unknown capabilities,
  missing metadata and policy/config version mismatches.

## Scalability

- Compile config once at startup into an indexed `EffectivePolicy` per role and
  agent. Runtime evaluation is O(matching rules), not a config walk.
- Cache by `(role, agent, capability, action, environment)`.
- Policy sets are immutable and versioned; hot reload swaps a version pointer.
- Rules are data, not code. Adding a capability or tool does not change the
  engine.
- Multi-tenant: principal/org/device are inputs; no global mutable decision
  state.
- Property tests: deny never becomes allow, approval never overrides deny,
  effective grants are always subsets of role grants.

## Levels

Each level is independently shippable. **Legacy code is deleted in the level
that replaces it**; no compatibility shims remain.

### Level 0 — Canonical model and config schema
- Add `vira_server/security/policy/` types: request, decision, rule, policy, resource.
- Add tool metadata fields: capabilities, environment, resource kind, risk.
- Add the `security.policy` config schema and validation.
- Add the explain renderer and tests.
- **No enforcement yet.** No legacy deleted; this is the foundation.
- Acceptance: config validates; explain can evaluate synthetic requests.

### Level 1 — Tool execution cut-over
- `PolicyEngine` evaluates every tool call at the executor.
- `allow` executes, `ask` creates an obligation/approval, `deny` returns a tool
  error.
- Delete:
  - `approval_reason()` classification in `vira_server/security/approvals.py`;
  - `_WORKSPACE_WRITE_TOOLS`, `_SANDBOX_SAFE`, `_ALWAYS_DESTRUCTIVE`;
  - `security.approvals.safe_tools`, `destructive_tools`, `tools`,
    `unknown_tools`;
  - the approval branch in `vira_server/security/command_policy.py`.
- Keep approval **delivery** settings (`ttl_minutes`, `wait_seconds`,
  `poll_seconds`) under `security.approvals`.
- Acceptance: date runs, cat asks, sandbox write/execute follows policy, writes
  outside scope deny, no duplicate classification.

### Level 2 — Identity and agent grants
- Roles grant capabilities; agent policies are subsets.
- Add `policy:` to agent config and markdown profiles.
- Delete:
  - `vira_server/tools/core/policy.py` `ToolPolicy` authorization (`allow`/`deny`);
  - `AgentDefinition.permissions` and inline markdown `permissions`;
  - `agent.tools.allow/deny` as authorization.
- Keep `expose`/pinned as visibility only.
- Migrate built-in agents and config to named policies.
- Acceptance: a role cannot exceed its grants; agent cannot exceed role; hidden
  tool is not denied; denied tool is not callable even if visible.

### Level 3 — Resource scope and environment
- Move path/url/command/device/db scope into policy resources.
- Add `environment` to tool metadata and decisions.
- Delete:
  - remaining workspace/sandbox special cases in approval code;
  - duplicate path checks in executors where the tool already validates hard
    boundaries.
- Keep hard tool validation (path escape, shell operators) as defense in depth.
- Acceptance: `workspace.write_file` on host asks, sandbox write allows, path
  escape denies, device scope enforced.

### Level 4 — Kernel, API, MCP and workflows
- Route `SecurityManager` strings through policy grants.
- MCP server tools use capabilities and resource scopes.
- API routes and scheduled runs use the same PDP.
- Delete:
  - the legacy `kernel/security_manager.py` string-permission path is removed by Phase 7;
  - MCP-specific allow-list checks that duplicate policy.
- Acceptance: one decision path across chat, API, MCP, schedules and plugins.

### Level 5 — Cleanup and operations
- Add `vira policy explain`, effective-policy endpoint and doctor checks.
- Remove legacy config keys and docs.
- Add config version and a one-shot `vira config migrate` (not a runtime
  compatibility layer).
- Acceptance: the old permission keys no longer exist in code or docs; doctor
  reports zero unknown keys; all suites pass.

## Deletion map

| Legacy | Replaced by | Deleted in |
|---|---|---|
| `security.approvals.safe_tools` | policy rules | Level 1 |
| `security.approvals.destructive_tools` | policy rules | Level 1 |
| `security.approvals.tools` | policy rules | Level 1 |
| `security.approvals.unknown_tools` | default deny + metadata | Level 1 |
| `approval_reason()` classification | `PolicyEngine` | Level 1 |
| `ToolPolicy.allow/deny` | grants + `expose` | Level 2 |
| `AgentDefinition.permissions` | `policy:` | Level 2 |
| `agents[].config.tools.allow/deny` | `policy:` | Level 2 |
| workspace/sandbox approval special cases | resource/environment rules | Level 3 |
| `SecurityManager` string permissions | role grants | Level 4 |
| MCP-specific allow-list checks | capabilities/scopes | Level 4 |
| old config keys and docs | `security.policy` | Level 5 |

## What stays

- Approval storage and single-use consumption.
- Hard tool validation: path escape, shell operators, output caps, timeouts.
- User/device/organization scoping as inputs to policy.
- Audit and redaction.
- Sandbox isolation and workspace roots.

## Acceptance for the whole program

- Every tool call produces exactly one policy decision and one explanation.
- No config key affects both visibility and authorization.
- No approval rule can override a deny.
- A new tool needs metadata, not a new permission entry.
- `vira policy explain` explains any allow/ask/deny from config.
- `vira doctor` finds unreachable rules, unknown capabilities and missing
  metadata.
- Full server suite passes after each level.
