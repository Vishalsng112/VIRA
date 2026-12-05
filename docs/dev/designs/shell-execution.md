Status: historical — superseded by the unified `dev.*` tools.

# Unified shell execution — design

Status: Phase 6 implemented — legacy `runtime` and `project` servers removed
Last updated: 2026-12-04
Related: [Project execution and sandbox paths](project-execution.md),
[Build verification](build-verification.md),
[Tool risk policy](tool-risk-policy.md)

This document defines the first phase of the unified shell design. It replaces
the three-command-tool split (`runtime.run`, `project.run` and sandbox
`execute`) with one explicit shell surface:

```text
shell.run
shell.job
```

The existing tools remain available while profiles migrate, but they are no
longer the intended command surface.

## Why

The previous split made the model choose between three overlapping tools:

- `runtime.run` was a narrow, read-only host inspector;
- `project.run` was a host project toolchain runner;
- `workspace.sandbox` mixed file operations, package installs, execution and
  background jobs behind one large `operation` enum.

The model had to decide which environment a command belonged to and which tool
owned it. Small models repeatedly chose the wrong one, passed a project as
`cwd`, or fell back to the sandbox for host toolchains.

The unified design follows the same principle used by OpenCode's tool surface:
one verb per tool, with the environment explicit.

## `shell.run`

Input:

```text
command        string or argv list
environment    host | project | sandbox
workdir        relative to the environment root
timeout_ms     foreground timeout
background     start a managed job and return its job id
shell          use a shell; defaults to true for string commands
sandbox_id     reuse a sandbox when environment=sandbox
```

Behavior:

- `host` runs in the host user environment with the workspace as root.
- `project` runs in the host environment and is policy-classified as a host
  project command.
- `sandbox` runs inside the isolated sandbox workspace through the existing
  `SandboxManager`.
- `workdir` is resolved inside the selected environment and never escapes it.
- String commands use a shell by default; argv lists run without a shell.
- Foreground commands return exit code, stdout, stderr, duration and an output
  reference. Output is clipped with the full text retained in a temporary file.
- Background commands return a job id. `shell.job` reads status or logs.
- Non-zero exits are observations with a retry hint, not opaque tool failures.

## `shell.job`

Input:

```text
job_id
action: status | logs
```

It reads host jobs from the in-process job registry and sandbox jobs from the
shared `SandboxManager`.

## Policy

`shell.run` maps its environment to the policy environment:

| Tool environment | Policy environment |
|---|---|
| `host` | `host` |
| `project` | `host_project` |
| `sandbox` | `sandbox` |

The capability is `process.execute`; the resource is the command. Existing
project and sandbox rules continue to apply. A host shell command is `ask` by
default.

`shell.job` uses `process.inspect` and is allowed for status and logs.

## Current limits

- `runtime.run`, `project.run` and `workspace.sandbox` are no longer
  registered. Their responsibilities live in `shell.run` and `sandbox.*`.
- The legacy `SandboxTool` class remains only as the internal dispatcher for
  the narrow sandbox tools and migration tests.
- `shell.job` supports status and logs; `sandbox.job_kill` stops a sandbox job.
- Host background jobs are in-process and do not survive a server restart.
- Host file operations are `workspace.*`; sandbox file operations are
  `sandbox.*`.

## Acceptance

- `shell.run` runs host, project and sandbox commands with an explicit
  environment.
- `workdir` escapes are rejected.
- Shell pipelines work for string commands.
- Background jobs return a job id and `shell.job` returns status/logs.
- Non-zero exits are returned as observations with output and retry guidance.
- The shell domain is registered in the MCP server list and tool catalog.
- Build, coder and tester expose `shell.run` and no longer expose
  `runtime.run`, `project.run` or `workspace.sandbox`.
- `runtime.run`, `project.run` and `workspace.sandbox` are absent from the live
  registry; `shell.run` and `sandbox.*` are present.
