# Workspace development environment migration

Status: step 1 implemented.

## Goal

Replace the confusing split between workspace, sandbox and shell with one
workspace-rooted development environment:

```text
workspace   = durable project directory
environment = isolated execution runtime bound to the workspace
exec        = one command inside that environment
```

The agent should eventually see one tool family:

```text
dev.exec
dev.read
dev.write
dev.list
dev.reset
```

`/workspace` inside the environment is the same directory as the durable
workspace root.

## Current problem

Before this migration:

- `workspace.*` operated on the workspace root;
- `sandbox.*` operated on `.sandbox/<uuid>`;
- `shell.run` created a fresh `.sandbox/<uuid>`, ran one command, then destroyed
  it.

Files written by `workspace.write` were therefore invisible to `shell.run`, and
installed packages or generated files disappeared after one command.

## Migration steps

### Step 1 — one persistent workspace-rooted environment

Status: done.

- a workspace has at most one active sandbox/environment;
- `SandboxService.create()` returns the existing active environment;
- the environment root is the workspace root, not `.sandbox/<uuid>`;
- `shell.run` no longer destroys the environment after each command;
- workspace file tools and shell commands now see the same `/workspace`;
- tests cover workspace-to-shell and shell-to-workspace visibility.

### Step 2 — container-backed environments

Status: implemented (direct runtime; broker remains a hardening step).

- `sandbox_backend: container` uses Docker/Podman and one container per
  workspace;
- the workspace is bind-mounted at `/workspace`;
- commands run as `sandbox_user` (default `1000:1000`) so files remain writable
  by the server; `PIP_USER=1` and a workspace-local home keep package installs
  usable without root;
- start, stop, command execution and cleanup are implemented;
- CPU, memory, PID and network limits are passed to the runtime;
- network access is enabled by default (`sandbox_network_enabled: true`) so
  package installation works; tighten this later with a proxy/allowlist;
- Bubblewrap remains available for host-level deployments;
- `sandbox_host_workspace_root` maps the server-side workspace prefix to the
  host path used for the bind mount when the server itself runs in a container.

Live verification: a file written through `workspace.write` was visible inside
the workspace container, and a file created by `dev` shell execution was visible
through the workspace file API.

The server container must be able to reach the container runtime socket. In this
local deployment that is `/var/run/docker.sock`; a host-side broker is still the
recommended production hardening because it avoids exposing the socket to the
server process.

### Step 3 — unified `dev.*` tools

Status: done.

- [x] add `dev.exec`, `dev.read`, `dev.write`, `dev.list`, `dev.reset`;
- [x] bind file tools and command execution to the same `/workspace`;
- [x] keep structured file tools for reliability, not a separate filesystem;
- [x] one persistent environment per workspace, reset recreates the container
      while preserving workspace files.

Evidence: `vira_server/tools/packs/dev.py`, registration in
`vira_server/tools/packs/__init__.py`, and
`tests/test_tool_packs.py::test_dev_environment_tools_share_workspace`.

### Step 4 — migrate agents and policies

Status: done.

- [x] built-in chat prompt prefers `dev.*`;
- [x] saved custom agents are normalized from `workspace.*`, `sandbox.*` and
      `shell.*` to `dev.*` on load;
- [x] duplicate mapped tools are removed;
- [x] default policy rules cover `dev.read`, `dev.write`, `dev.exec` and
      `dev.reset`;
- [x] migration v10 updates the existing default chat prompt.

Mapping:

```text
workspace.list/search/glob -> dev.list
workspace.read             -> dev.read
workspace.write            -> dev.write
shell.run/job              -> dev.exec
sandbox.list               -> dev.list
sandbox.read               -> dev.read
sandbox.write              -> dev.write
sandbox.create/stop        -> dev.reset
```

### Step 5 — remove legacy tools

Status: done.

- [x] remove `workspace.*`, `sandbox.*` and `shell.*` from the default catalog;
- [x] delete their pack modules;
- [x] remove their default policy rules;
- [x] migrate saved agents to `dev.*`;
- [x] update tests, prompts, docs and console placeholders.

The execution HTTP APIs for workspaces and sandbox jobs remain: they manage
workspace state and container jobs, not the removed agent tools.

### Step 6 — environment lifecycle

Status: done.

- [x] workspace environment record with image, network policy, status and last use;
- [x] idle stop in the worker;
- [x] reset/rebuild through `dev.reset`;
- [x] workspace snapshots and restore, with an automatic pre-restore snapshot.

New tools:

```text
dev.snapshot   create a restorable archive of /workspace
dev.restore    restore an archive; a pre-restore snapshot is created first
```

### Step 7 — integration and model evaluation

Status: done.

- [x] fake Docker SDK backend tests;
- [x] one real container integration test (skipped when Docker or the image is
      unavailable);
- [x] tool-selection dataset for all `dev.*` tools;
- [x] `python -m vira_server tool-eval` CLI;
- [x] live model result: 9/9 correct with `qwen3.5:9b`.

Tool-selection dataset:

```text
vira_server/knowledge/data/tool_queries.json
```

Live result:

```text
list-files          -> dev.list
read-file           -> dev.read
write-file          -> dev.write
run-tests           -> dev.exec
install-package     -> dev.exec
remove-build        -> dev.exec
reset-environment   -> dev.reset
snapshot-workspace  -> dev.snapshot
restore-snapshot    -> dev.restore
accuracy: 1.0
```

## Step 1 evidence

- `SandboxService.create()` reuses an active workspace environment;
- `sandboxes.root` is the workspace root;
- `shell.run` keeps the environment after the command;
- `tests/test_tool_packs.py::test_shell_and_workspace_share_one_root` proves a
  file written by `workspace.write` is readable by `shell.run`;
- `tests/test_execution_parity.py::test_bubblewrap_isolates_filesystem` proves
  files created by a command appear in the workspace root.
