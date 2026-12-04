# Tool capability and command-risk policy

Status: historical — `runtime.run` removed; `shell.run` is the unified tool
Last updated: 2026-12-04
Scope: replace per-command tools and tool-name approval gates with one
capability-oriented command tool plus request-level risk classification.

## Why the `runtime.time` patch was wrong

Adding `runtime.time` answered the immediate question but encoded the wrong
model:

- It creates one tool per command (`time`, then `ls`, `pwd`, `whoami`, `df`,
  `git_status`, ...), which is combinatorial and unmaintainable.
- It duplicates `runtime.run`, so the model has two ways to do the same thing.
- It moves policy into tool existence: the question "is this safe?" becomes
  "did someone add a tool for it?" instead of "what does this call do?".
- It does not generalise to `date -u`, `date +%Z`, `git status`, `ls src`, or any
  argument variation.
- It adds permanent surface area to every prompt, every catalog and every
  evaluation for a trivial fact.

The real defect is narrower: **approval was decided by tool name
(`runtime.run` is always destructive), not by the actual command.**

## Principle

> Tools represent **capabilities**. Policy evaluates **requests**.

A command is not safe because of its name. `cat` can read a project file or a
private key; `git` can inspect or publish; `date` is harmless. The capability is
"run a read-only host command"; the request is the argv, working directory and
environment. Approval belongs to the request.

Corollary: do not add a tool for `time`, `ls`, `pwd`, `whoami`, `df`, `uptime`
or any other command. Add a tool only for a new **capability or permission
boundary**.

## Capability map

| Capability | Tool | Boundary |
|---|---|---|
| Host read-only inspection | `runtime.run` | No shell, allowlisted argv, host cwd, output cap |
| Workspace file operations | `workspace.read_file`, `write_file`, `edit_file`, `glob`, `list_directory`, `search_files` | Workspace root only |
| Isolated builds/tests/arbitrary code | `workspace.sandbox` | Bubblewrap/host workspace, operation policy, approvals |
| Web | `web.search`, `web.browse`, `web.research` | Network |
| Data | `database.*` | Read-only SQL / role gate |
| Personal context | `vira.*` | User/device scoping |

Time is **host state**, not a new capability: it belongs to `runtime.run` (or to
the turn's environment context). It does not need a tool of its own.

Sandbox is not a replacement for host inspection. Starting an isolated
environment to read the host clock is unnecessary overhead and the wrong
security context. `runtime.run` is the correct capability for `date`, `pwd`,
`whoami`, `uptime` and similar read-only state.

## Correct decision flow

```text
model tool call
   │
   ├─ tool validation (hard safety: argv, shell operators, cwd, output, timeout)
   │
   ├─ command policy classification
   │     safe_read       -> allow
   │     workspace_read  -> allow only under the workspace root
   │     sensitive_read  -> ask (approval with reason)
   │     blocked         -> reject before execution
   │
   ├─ approval (single-use, existing subsystem)
   │
   └─ execution + audit(risk class, decision, redacted argv)
```

Two layers must agree:

1. **Tool validation** — rejects what must never run through this path:
   shell operators, chaining, redirects, substitutions, non-allowlisted
   executables, writes, network commands.
2. **Risk policy** — decides whether an allowed request is safe, sensitive or
   blocked, and whether it needs a human decision.

Both use one shared classifier so they cannot drift.

## Command classifier

New module: `vira_server/security/command_policy.py`.

```python
@dataclass(frozen=True)
class CommandRisk:
    level: str          # safe_read | workspace_read | sensitive_read | blocked
    reason: str
    categories: tuple[str, ...]
```

Inputs: `argv`, `cwd`, `workspace_root`, config. It never executes anything.

### Default classification

| Class | Examples | Approval |
|---|---|---|
| `safe_read` | `date`, `date -u`, `pwd`, `whoami`, `id`, `uname`, `uptime`, `df`, `free`, `ps` (without env modifiers) | No |
| `workspace_read` | `ls`, `stat`, `wc`, `find` with all paths inside the workspace | No |
| `sensitive_read` | `cat`, `head`, `tail`, `env`, `find` outside the workspace, `du`, `git show/log/diff`, `ps` with env modifiers | Yes |
| `blocked` | any write/delete/install/network command, shell operator, chained command, path escape | Never executed |

Argument rules matter:

- `ls`/`find` paths are resolved and must stay inside `workspace_root` for the
  safe class; otherwise `sensitive_read` or `blocked`.
- `cat`/`head`/`tail` are `sensitive_read` even inside the workspace, because
  workspace files can contain `.env` or credentials. A future path allowlist can
  lower this, but the default is ask.
- `env` is always `sensitive_read`; it commonly contains tokens.
- `git` is limited to read-only subcommands. `status`/`branch` can be safe;
  `show`/`log`/`diff` are `sensitive_read`; `push`, `commit`, `reset` are
  blocked by `runtime.run` and belong to the sandbox with approval.
- Unknown executables are `blocked`.

Policy is configurable:

```yaml
security:
  approvals:
    command_policy:
      safe: [date, pwd, whoami, id, uname, uptime, df, free]
      workspace_safe: [ls, stat, wc, find]
      sensitive: [cat, head, tail, env, du, git]
      blocked: []
```

Code defaults apply when the config is absent. Config can widen or narrow the
lists, but not bypass the hard tool validator.

## Integration

### `runtime.run`

- Keeps its current hard validation (no shell, allowlist, timeout, output cap).
- Calls `classify_command()` before execution; a `blocked` result raises a tool
  error.
- Passes the classification to the audit record and, optionally, the result
  metadata.
- Does **not** add command-specific tools.

### Policy integration

- Command classification is a fact in `vira_server/security/policy/facts.py`.
- `RuntimeRunTool` validates and reports the class.
- Policy rules match `command_class`:
  - `safe_read` / `workspace_read` → no approval;
  - `sensitive_read` → approval with the classifier's reason;
  - `blocked` → the tool rejects before the approval stage.
- All other tools keep their current policy.

### Prompt context

The turn already carries the current local time in the environment block. That
handles "what time is it?" without any tool call in the common case. If the
model still calls `runtime.run date`, it is classified `safe_read` and runs
without approval.

## Non-goals

- No `runtime.time`, `runtime.ls`, `runtime.pwd`, `runtime.whoami` or similar.
- No shell by default; pipelines and chaining stay blocked.
- No relaxation of sandbox or workspace boundaries.
- No model-controlled policy. The classifier is server-side.

## Migration plan

1. Remove `runtime.time` and its test/table changes; keep the environment time
   line (that is context, not a tool).
2. Add `vira_server/security/command_policy.py` with the classification table and
   focused tests.
3. Make `RuntimeRunTool` and `approvals.approval_reason()` share it.
4. Add config defaults and docs.
5. Add evaluation cases:
   - `date`/`pwd`/`whoami` → no approval;
   - `cat`/`env`/`git show` → approval;
   - `rm`, pipes, redirects, path escapes → rejected.
6. Re-run "What is time now?" against the real model; assert either a direct
   context answer or `runtime.run date` with no approval.

## Acceptance

- A user asking for the time gets an answer without an approval card.
- `date`, `pwd`, `whoami`, `id`, `uname`, `uptime`, `df` run without approval.
- `cat`, `head`, `tail`, `env`, `du`, `git show/log/diff` require approval.
- Writes, deletes, installs, network commands, shell operators and chaining are
  rejected before execution.
- The tool catalog does not grow by one entry per command.
- Audit records include the risk class and reason.

## Open decision

Whether `ls`/`stat`/`wc` inside the workspace should be fully safe or
sensitive. Default here is safe only inside the workspace root; adjust the
config if you prefer stricter behaviour.
