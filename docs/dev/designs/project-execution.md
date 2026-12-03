# Project execution and sandbox path contract — design

Status: historical — `project.run` removed; Build/coder use `shell.run`
Last updated: 2026-12-04
Related: [Scoped permissions and approvals](permission-scopes.md),
[Tool risk policy](tool-risk-policy.md),
[Sandbox execution](sandbox-execution.md)

This document defines how agents run installed host toolchains against a host
project, and how the sandbox distinguishes host paths from sandbox paths.

## Problem

Build agents need to run project toolchains such as:

```bash
cd <project>
<installed build/test/analyze toolchain>
```

The previous options were both unsuitable:

- `runtime.run` is a read-only command inspector and blocks unknown
  toolchain executables.
- `workspace.sandbox` runs in an isolated workspace that does not contain the
  host project or the host toolchain/SDK by default.

The sandbox also accepted host-looking absolute paths by interpreting them
inside the sandbox, which made the agent believe it was inspecting the host
project.

## Project execution capability

New tool:

```text
project.run
```

Input:

```text
project        project directory relative to the workspace root (default ".")
command        argv list, JSON argv string, or shell-free string
cwd            working directory relative to the project (default ".")
timeout_seconds
```

Small models do not always use the exact field names or types. The contract is
tolerant by design:

- `project` defaults to the workspace root; when omitted, `cwd` may name the
  project directory
- `project` accepts `project`, `project_dir`, `directory`, `dir` and `path`
- `cwd` accepts `cwd`, `workdir`, `work_dir` and `working_directory`
- `command` accepts `command`, `cmd` and `argv`
- a JSON-encoded argv string such as `"[\"flutter\", \"analyze\"]"` is
  normalized to an argv list

Properties:

```text
capability:  process.execute
environment: host_project
resource:    project:<project>
risk:        high
approval:    ask
```

Behavior:

- resolves the project and cwd inside the configured workspace root
- rejects path escapes
- runs with no shell, pipes, redirects or substitutions
- allows only executables in the configured project toolchain allowlist
- uses a minimal environment (`PATH`, `HOME`, toolchain caches and SDK roots)
- returns command, project, cwd, exit code, stdout and stderr
- treats a non-zero exit as an observation, not an opaque tool failure; the
  output includes the exit code, captured output and a retry hint
- records the command and result in the normal tool audit
- is approval-gated by the `host_project` policy rule

`project.run` is a capability boundary, not one tool per command. Do not add
one tool for every toolchain command.

## Tool contract ergonomics

The framework, not the profile prompt, absorbs common small-model mistakes:

- validation failures return `invalid_arguments` with `retryable=true`, the
  missing or unknown fields, the expected argument list and an example
- JSON-encoded list or object values are decoded when the target field accepts
  that shape; literal string fields are left untouched
- command tools return their output and exit code as a normal observation, so
  an analyzer or test failure is actionable feedback instead of a dead end
- the sandbox explains a missing host toolchain and points at `project.run`
- identical verification commands may run again after a successful edit; the
  repeated-call guard is keyed to the mutation state for command tools

These are generic contract rules. They apply to every tool, not only Build.

## Sandbox path contract

The sandbox has two distinct roots:

```text
host workspace root
sandbox workspace root
```

Rules:

- sandbox `path` arguments are relative to the sandbox workspace
- host paths under the configured workspace root are rejected with
  `host_path_not_mounted`
- the error tells the agent to use a sandbox-relative path or `project.run`
- sandbox operations can be inferred when `operation` is omitted:
  - `command` → `execute`
  - `content` + `path` → `write`
  - `files` → `write_many`
  - `packages` → `install`
  - `path` alone → `list`
- aliases such as `run_command` map to `execute`
- invalid operations return the valid operation list

## Build behavior

This tool contract is superseded for the command surface by
[Unified shell execution](shell-execution.md). `build`, `coder` and `tester`
now expose `shell.run` with `environment=project` for host-installed
toolchains and `environment=sandbox` for isolated execution. `project.run` and
`runtime.run` have been removed from the live registry.

- never claim a test or analysis passed without a successful exit code
- say exactly what failed when the toolchain is unavailable

## Current limits

- `project.run` uses a fixed toolchain allowlist; operator-defined allowlists
  are a future extension.
- Project identity is currently the project path. A durable project/workspace
  id can replace it later.
- Sandbox project binding and read-only SDK mounts remain valid future options
  for isolated builds, but are not required for host toolchain execution.

## Acceptance

- `project.run` can execute an allowlisted toolchain command in a host project after approval.
- project and cwd escapes are rejected.
- shell operators and unknown executables are rejected.
- `workspace.sandbox` with a host project path returns a clear
  `host_path_not_mounted` error.
- sandbox operation inference and aliases work.
- Build uses `shell.run` (`environment=project`) and does not claim
  unverified success.
