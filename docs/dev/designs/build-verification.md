# Build verification — design

Status: implemented — completion gate, evidence and manual verification
Last updated: 2026-12-04
Related: [Project execution and sandbox paths](project-execution.md),
[Permission architecture](permission-architecture.md),
[Agent approvals](agent-approvals.md)

This document defines how Build-style agents verify work before reporting
success. It is task-completion logic, not a tool concern.

## Problem

A Build agent could write files and return a final answer without running a
test, build, analysis, media probe or source check. The run was then reported as
successful even though the requested work was incomplete.

## Contract

A profile can declare:

```yaml
verification: on_write
```

Modes:

| Mode | Required evidence |
|---|---|
| `none` | No verification requirement |
| `on_write` | If the run changed project/work products, at least one successful verification must be recorded |
| `always` | Every run needs verification evidence |

`on_write` is the shipped Build mode. A research answer with no changes does not
need a verification command. A code, document, media or other artifact change
does.

## Evidence

Verification evidence is produced by:

- a successful `shell.run` command in the project, host or sandbox environment
- a successful `vira.verify` manual verification record

Examples of manual verification:

- reading back a generated document
- checking a media file with a probe
- comparing a corrected output with the source
- checking that cited sources support a research answer

`vira.verify` records what was checked and whether it passed. It is not a
substitute for an available build/test command.

A command that exits non-zero is useful feedback, not verification evidence.
Command tools return the exit code and captured output so the agent can fix the
reported issues. The same verification command may run again after an edit;
the repeated-call guard keys command tools to the mutation state.

### Command precedence

The **latest command attempt after the last mutation** decides whether command
verification passed. If a command was attempted and the latest attempt failed,
manual evidence cannot override it; a later command must succeed. If no command
was attempted, manual `vira.verify` evidence can satisfy `on_write`.

This prevents a failed analyzer/test from being hidden by a self-authored
manual check.

## Completion gate

`NativeLoop` checks the contract before returning a final text response:

```text
model returns final text
  |
  v
evaluate verification
  |
  +-- no changes / not required -> finish
  |
  +-- required + evidence complete -> finish
  |
  +-- required + missing and budget remains
  |      append a generic verification instruction
  |      continue the loop
  |
  +-- required + missing and no budget
         finish with stopped="unverified"
```

The instruction is deliberately task-neutral:

> You made changes but have not recorded verification evidence. Verify the work
> now with an appropriate command, read-back, media probe or source check. For
> work that cannot be command-verified, call vira.verify with the checks you
> performed. Do not claim success yet.

No toolchain command is hardcoded.

## Result and status

`TaskResult` carries:

```text
stopped = final | max_steps | max_tokens | unverified | ...
verification = {required, complete, mutated, evidence, reason}
```

Chat, scheduled runs and workflow steps must treat `unverified` as failure or
incomplete:

- chat run status: `failed`
- scheduled run: `error`, with notification
- workflow step: failed, with error

A partial or unverified answer is never reported as a successful completion.

## Tool metadata

- `shell.run` is command evidence.
- `vira.verify` is manual evidence.
- Filesystem writes, shell commands and sandbox
  write/execute/install/delete mark a run as mutated.
- Read-only tools do not mark a run as mutated.

## Current limits

- `on_write` requires some verification, not a specific command.
- Exact user-requested commands (for example, a named analysis command) are
  still model-directed; a future task-intent layer can enforce an exact command.
- Manual evidence is agent-authored and audit-visible, but it is weaker than a
  successful command exit code.

## Acceptance

- a write followed by a final answer without evidence continues the run
- a write followed by `shell.run` or `vira.verify` finishes successfully
- a run with no writes does not require verification in `on_write` mode
- persistent lack of evidence returns `unverified`
- a failed latest command cannot be overridden by `vira.verify`
- repeated identical calls stop with `repeat`
- chat, schedules and workflows do not report unverified or repeated work as
  successful
