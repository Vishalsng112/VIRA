"""Unified shell execution for host, sandbox and project environments."""
from __future__ import annotations

import asyncio
import math
import os
import shlex
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import AliasChoices, Field

from vira.tools.packs.sandbox.manager import sandbox_manager
from vira.tools.core.contract import (
    BaseTool,
    StrictModel,
    ToolContext,
    ToolError,
    ToolPermission,
    ToolSideEffects,
)

_OUTPUT_LIMIT = 40_000
_OUTPUT_DIR = Path(tempfile.gettempdir()) / "vira-shell"
_HOST_JOBS: Dict[str, Dict[str, Any]] = {}


def _clip(value: str) -> tuple[str, bool]:
    if len(value) <= _OUTPUT_LIMIT:
        return value, False
    head = _OUTPUT_LIMIT * 3 // 4
    tail = _OUTPUT_LIMIT - head
    return value[:head] + "\n…[output truncated]…\n" + value[-tail:], True


def _output_file(job_id: str, stream: str) -> Path:
    _OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    return _OUTPUT_DIR / f"{job_id}.{stream}.log"


def _argv(command: Union[str, list[str]]) -> List[str]:
    if isinstance(command, (list, tuple)):
        return [str(item) for item in command]
    try:
        return shlex.split(str(command or ""))
    except ValueError as exc:
        raise ToolError(
            "invalid_command", f"Could not parse command: {exc}") from exc


def _resolve_workdir(root: Path, value: str) -> Path:
    candidate = (root / (value or ".")).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ToolError(
            "workdir_escape",
            "workdir must stay inside the workspace root.",
            next_steps=["Pass a relative workdir inside the workspace."],
        ) from exc
    if not candidate.is_dir():
        raise ToolError(
            "workdir_not_found",
            f"Working directory not found: {value}",
            next_steps=["Create the directory or choose an existing workdir."],
        )
    return candidate


def _use_shell(params: "ShellRunInput") -> bool:
    if params.shell is not None:
        return bool(params.shell)
    return isinstance(params.command, str)


class ShellRunInput(StrictModel):
    command: Union[str, list[str]] = Field(
        validation_alias=AliasChoices("command", "cmd", "argv"),
        description="Command string or argv list.",
    )
    environment: Literal["host", "sandbox", "project"] = Field(
        default="host",
        description=(
            "Execution environment: host (host user), project (host project "
            "toolchain) or sandbox (isolated workspace)."
        ),
    )
    workdir: str = Field(
        default=".",
        validation_alias=AliasChoices(
            "workdir", "cwd", "work_dir", "working_directory"),
        description="Working directory relative to the environment root.",
    )
    timeout_ms: int = Field(
        default=120_000, ge=1, le=43_200_000,
        description="Foreground timeout in milliseconds.",
    )
    background: bool = Field(
        default=False,
        description="Start a background job and return its job id.",
    )
    shell: Optional[bool] = Field(
        default=None,
        description=(
            "Use a shell. Defaults to true for string commands and false for "
            "argv lists."
        ),
    )
    sandbox_id: Optional[str] = Field(
        default=None,
        description="Sandbox to reuse when environment='sandbox'.",
    )


class ShellRunOutput(StrictModel):
    environment: str
    workdir: str
    command: List[str]
    exit_code: Optional[int] = None
    stdout: str = ""
    stderr: str = ""
    truncated: bool = False
    duration_ms: int = 0
    status: str = "completed"
    job_id: Optional[str] = None
    sandbox_id: Optional[str] = None
    output_ref: Optional[str] = None
    next_steps: List[str] = Field(default_factory=list)


class ShellJobInput(StrictModel):
    job_id: str = Field(min_length=1)
    action: Literal["status", "logs"] = Field(default="status")


class ShellJobOutput(StrictModel):
    job_id: str
    status: str
    environment: str = "host"
    exit_code: Optional[int] = None
    stdout: str = ""
    stderr: str = ""
    truncated: bool = False
    command: Optional[str] = None
    output_ref: Optional[str] = None


class ShellRunTool(BaseTool):
    namespace = "shell"
    name = "run"
    title = "Run a shell command"
    description = (
        "Run one command in an explicit host, project or sandbox environment."
    )
    when_to_use = (
        "Use for build, test, analysis, package, media or system commands. "
        "Choose the environment explicitly."
    )
    when_not_to_use = (
        "Do not use for file edits when a file tool is available, or for "
        "background services that need a managed lifecycle."
    )
    category = "shell"
    tags = (
        "shell", "command", "execute", "build", "test", "sandbox",
        "project", "host", "system", "disk", "process", "inspect", "git",
    )
    aliases = (
        "run", "exec", "command", "shell", "whoami", "machine",
        "hostname", "processes", "running", "uptime", "disk", "system",
        "pwd", "date", "git", "up",
    )
    side_effects = ToolSideEffects.execute
    permissions = ToolPermission(actions=["execute"])
    capabilities = ("process.execute",)
    environment = "host"
    resource_kind = "command"
    risk = "high"
    idempotent = False
    timeout_seconds = 43_200
    input_model = ShellRunInput
    output_model = ShellRunOutput

    def __init__(self, manager=None) -> None:
        self.manager = manager

    @staticmethod
    def policy_facts(arguments: Dict[str, Any]) -> Dict[str, Any]:
        environment = str((arguments or {}).get("environment") or "host")
        mapped = {
            "host": "host",
            "project": "host_project",
            "sandbox": "sandbox",
        }.get(environment, "host")
        return {
            "capabilities": ("process.execute",),
            "environment": mapped,
            "resource_kind": "command",
            "risk": "high",
        }

    async def run(self, params: ShellRunInput,
                  context: ToolContext) -> ShellRunOutput:
        if params.environment == "sandbox":
            return await self._run_sandbox(params, context)
        return await self._run_host(params, context)

    async def _run_host(self, params: ShellRunInput,
                        context: ToolContext) -> ShellRunOutput:
        root = Path(
            context.workspace_root or os.getenv("VIRA_WORKSPACE_ROOT") or "."
        ).expanduser().resolve()
        workdir = _resolve_workdir(root, params.workdir)
        shell = _use_shell(params)
        env = os.environ.copy()
        if shell:
            command = (
                params.command if isinstance(params.command, str)
                else shlex.join([str(item) for item in params.command])
            )
            argv = ["/bin/bash", "-c", command]
        else:
            argv = _argv(params.command)
        started = time.monotonic()
        job_id = f"host-{uuid.uuid4().hex}"
        stdout_path = _output_file(job_id, "stdout")
        stderr_path = _output_file(job_id, "stderr")

        if params.background:
            stdout_handle = stdout_path.open("wb")
            stderr_handle = stderr_path.open("wb")
            try:
                process = await self._spawn(
                    shell, argv, workdir, env,
                    stdout=stdout_handle, stderr=stderr_handle)
            except Exception:
                stdout_handle.close()
                stderr_handle.close()
                raise
            job = {
                "job_id": job_id,
                "environment": params.environment,
                "command": argv,
                "workdir": str(workdir),
                "status": "running",
                "exit_code": None,
                "stdout_path": str(stdout_path),
                "stderr_path": str(stderr_path),
                "started": time.monotonic(),
                "process": process,
            }
            _HOST_JOBS[job_id] = job

            async def collect() -> None:
                try:
                    await process.wait()
                    job["exit_code"] = process.returncode
                    job["status"] = (
                        "completed" if process.returncode == 0 else "failed")
                finally:
                    job["duration_ms"] = int(
                        (time.monotonic() - job["started"]) * 1000)
                    stdout_handle.close()
                    stderr_handle.close()

            asyncio.create_task(collect())
            return ShellRunOutput(
                environment=params.environment,
                workdir=str(workdir),
                command=argv,
                status="running",
                job_id=job_id,
                output_ref=str(stdout_path),
            )

        process = await self._spawn(
            shell, argv, workdir, env,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=params.timeout_ms / 1000.0,
            )
        except asyncio.TimeoutError as exc:
            process.kill()
            await process.wait()
            raise ToolError(
                "shell_timeout",
                f"Command exceeded {params.timeout_ms} ms.",
                retryable=True,
                next_steps=[
                    "Increase timeout_ms, use background=True, or run a "
                    "narrower command.",
                ],
            ) from exc
        out = stdout.decode(errors="replace")
        err = stderr.decode(errors="replace")
        stdout_path.write_text(out, encoding="utf-8")
        stderr_path.write_text(err, encoding="utf-8")
        out, out_truncated = _clip(out)
        err, err_truncated = _clip(err)
        return ShellRunOutput(
            environment=params.environment,
            workdir=str(workdir),
            command=argv,
            exit_code=process.returncode,
            stdout=out,
            stderr=err,
            truncated=out_truncated or err_truncated,
            duration_ms=int((time.monotonic() - started) * 1000),
            status="completed" if process.returncode == 0 else "failed",
            output_ref=str(stdout_path),
            next_steps=(
                [] if process.returncode == 0 else [
                    "The command ran but exited with a non-zero status.",
                    "Read stdout/stderr, fix the reported issues, and run the "
                    "same command again.",
                ]
            ),
        )

    async def _spawn(self, shell: bool, argv: List[str], workdir: Path,
                     env: Dict[str, str], *, stdout, stderr):
        if shell:
            command = argv[-1] if len(argv) >= 3 and argv[0].endswith("bash") else shlex.join(argv)
            return await asyncio.create_subprocess_shell(
                command, executable="/bin/bash", cwd=str(workdir), env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=stdout, stderr=stderr)
        return await asyncio.create_subprocess_exec(
            *argv, cwd=str(workdir), env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=stdout, stderr=stderr)

    async def _run_sandbox(self, params: ShellRunInput,
                           context: ToolContext) -> ShellRunOutput:
        from vira.tools.packs.workspace.sandbox import SandboxTool

        manager = self.manager or sandbox_manager()
        helper = SandboxTool(manager)
        agent_id = context.agent_id or "agent"
        kwargs = {
            "sandbox_id": params.sandbox_id,
            "user_id": context.user_id,
            "workspace": context.workspace_root,
            "run_id": context.run_id,
        }
        sandbox_id = await helper._sandbox_id(agent_id, kwargs)
        owner = helper._owner_kwargs(kwargs)
        shell = _use_shell(params)
        timeout_seconds = max(1, math.ceil(params.timeout_ms / 1000))
        command = params.command
        started = time.monotonic()

        if params.background:
            job = await manager.start(
                sandbox_id, command, agent_id, shell=shell,
                cwd=params.workdir, **owner)
            job_id = str(job.get("job_id") or "")
            return ShellRunOutput(
                environment="sandbox",
                workdir=params.workdir,
                command=command if isinstance(command, list) else _argv(command),
                status="running",
                job_id=job_id,
                sandbox_id=sandbox_id,
                output_ref=job_id or None,
            )

        try:
            result = await manager.execute(
                sandbox_id, command, agent_id, timeout_seconds,
                shell=shell, cwd=params.workdir, **owner)
        except TimeoutError as exc:
            raise ToolError(
                "shell_timeout",
                f"Command exceeded {params.timeout_ms} ms.",
                retryable=True,
                next_steps=[
                    "Increase timeout_ms, use background=True, or run a "
                    "narrower command.",
                ],
            ) from exc
        out, out_truncated = _clip(str(result.get("stdout") or ""))
        err, err_truncated = _clip(str(result.get("stderr") or ""))
        exit_code = result.get("exit_code")
        return ShellRunOutput(
            environment="sandbox",
            workdir=params.workdir,
            command=command if isinstance(command, list) else _argv(command),
            exit_code=exit_code,
            stdout=out,
            stderr=err,
            truncated=bool(result.get("truncated")) or out_truncated or err_truncated,
            duration_ms=int(result.get("duration_ms") or
                            (time.monotonic() - started) * 1000),
            status="completed" if exit_code == 0 else "failed",
            sandbox_id=sandbox_id,
            next_steps=(
                [] if exit_code == 0 else [
                    "The command ran but exited with a non-zero status.",
                    "Read stdout/stderr, fix the reported issues, and run the "
                    "same command again.",
                ]
            ),
        )


class ShellJobTool(BaseTool):
    namespace = "shell"
    name = "job"
    title = "Inspect a shell job"
    description = "Read the status or captured output of a background shell job."
    when_to_use = "Use after shell.run with background=true."
    when_not_to_use = "Do not use for foreground commands that already returned output."
    category = "shell"
    tags = ("shell", "job", "background", "logs", "status")
    side_effects = ToolSideEffects.read
    permissions = ToolPermission(actions=["read"])
    capabilities = ("process.inspect",)
    environment = "host"
    resource_kind = "none"
    risk = "low"
    idempotent = True
    timeout_seconds = 60
    input_model = ShellJobInput
    output_model = ShellJobOutput

    def __init__(self, manager=None) -> None:
        self.manager = manager

    async def run(self, params: ShellJobInput,
                  context: ToolContext) -> ShellJobOutput:
        job = _HOST_JOBS.get(params.job_id)
        if job is not None:
            stdout = ""
            stderr = ""
            stdout_path = Path(job["stdout_path"])
            stderr_path = Path(job["stderr_path"])
            if stdout_path.exists():
                stdout = stdout_path.read_text(errors="replace")
            if stderr_path.exists():
                stderr = stderr_path.read_text(errors="replace")
            stdout, out_truncated = _clip(stdout)
            stderr, err_truncated = _clip(stderr)
            return ShellJobOutput(
                job_id=params.job_id,
                status=str(job.get("status") or "unknown"),
                environment=str(job.get("environment") or "host"),
                exit_code=job.get("exit_code"),
                stdout=stdout,
                stderr=stderr,
                truncated=out_truncated or err_truncated,
                command=shlex.join(job.get("command") or []),
                output_ref=job.get("stdout_path"),
            )

        from vira.tools.packs.workspace.sandbox import SandboxTool

        manager = self.manager or sandbox_manager()
        helper = SandboxTool(manager)
        agent_id = context.agent_id or "agent"
        kwargs = {"user_id": context.user_id}
        owner = helper._owner_kwargs(kwargs)
        try:
            result = (
                await manager.job_logs(params.job_id, agent_id, **owner)
                if params.action == "logs"
                else await manager.job(params.job_id, agent_id, **owner)
            )
        except Exception as exc:
            raise ToolError(
                "job_not_found",
                f"Background job not found: {params.job_id}",
                next_steps=["Use the job_id returned by shell.run."],
            ) from exc
        stdout, out_truncated = _clip(str(result.get("stdout") or ""))
        stderr, err_truncated = _clip(str(result.get("stderr") or ""))
        return ShellJobOutput(
            job_id=params.job_id,
            status=str(result.get("status") or "unknown"),
            environment="sandbox",
            exit_code=result.get("exit_code"),
            stdout=stdout,
            stderr=stderr,
            truncated=bool(result.get("truncated")) or out_truncated or err_truncated,
            command=str(result.get("command") or ""),
        )


TOOLS = [ShellRunTool, ShellJobTool]
