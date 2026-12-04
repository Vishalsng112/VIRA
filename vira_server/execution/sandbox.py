"""Sandbox backends for isolated and host command execution."""

from __future__ import annotations

import resource
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from vira_server.core.contracts import UnavailableError
from vira_server.platform.settings import ServerSettings


@dataclass(frozen=True)
class BackendCommand:
    argv: list[str]
    cwd: str


class SandboxBackend:
    name = "base"

    def available(self) -> bool:
        return True

    def unavailable_reason(self) -> str:
        return ""

    def command(self, command: str, root: str) -> BackendCommand:
        raise NotImplementedError

    def limits(self, settings: ServerSettings):
        return _resource_limits(settings)


class HostBackend(SandboxBackend):
    name = "host"

    def command(self, command: str, root: str) -> BackendCommand:
        return BackendCommand(argv=["/bin/sh", "-c", command], cwd=root)


class BubblewrapBackend(SandboxBackend):
    name = "bubblewrap"

    def __init__(self, binary: str = "bwrap", network_enabled: bool = False) -> None:
        self.binary = binary
        self.network_enabled = network_enabled
        self._checked = False
        self._reason = ""

    def available(self) -> bool:
        if self._checked:
            return not self._reason
        self._checked = True
        executable = shutil.which(self.binary)
        if executable is None:
            self._reason = (
                "Bubblewrap is required for sandbox execution; install the "
                "bubblewrap package or set sandbox_backend to host"
            )
            return False
        probe = [
            executable,
            "--die-with-parent",
            "--unshare-pid",
            "--ro-bind",
            "/usr",
            "/usr",
            "--ro-bind",
            "/bin",
            "/bin",
            "--ro-bind",
            "/lib",
            "/lib",
            "--ro-bind",
            "/lib64",
            "/lib64",
            "--dev",
            "/dev",
            "--proc",
            "/proc",
            "/bin/true",
        ]
        try:
            result = subprocess.run(
                probe,
                capture_output=True,
                timeout=20,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            self._reason = f"Bubblewrap could not be started: {exc}"
            return False
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", "replace").strip()
            self._reason = f"Bubblewrap cannot create a sandbox: {detail}"
            return False
        self._reason = ""
        return True

    def unavailable_reason(self) -> str:
        self.available()
        return self._reason

    def command(self, command: str, root: str) -> BackendCommand:
        if not self.available():
            raise UnavailableError(
                self.unavailable_reason(),
                details={"backend": self.name},
            )
        argv = [
            shutil.which(self.binary) or self.binary,
            "--die-with-parent",
            "--unshare-pid",
            "--unshare-ipc",
            "--unshare-uts",
            "--new-session",
        ]
        for name in ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc", "/opt"):
            if Path(name).exists():
                argv.extend(["--ro-bind", name, name])
        argv.extend([
            "--dev",
            "/dev",
            "--proc",
            "/proc",
            "--tmpfs",
            "/tmp",
            "--dir",
            "/tmp/home",
            "--bind",
            str(Path(root).resolve()),
            "/workspace",
            "--chdir",
            "/workspace",
            "--setenv",
            "HOME",
            "/tmp/home",
            "--setenv",
            "TMPDIR",
            "/tmp",
        ])
        if not self.network_enabled:
            argv.append("--unshare-net")
        argv.extend(["--", "/bin/sh", "-c", command])
        return BackendCommand(argv=argv, cwd=root)


class UnavailableBackend(SandboxBackend):
    name = "unavailable"

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def available(self) -> bool:
        return False

    def unavailable_reason(self) -> str:
        return self.reason


def build_sandbox_backend(settings: ServerSettings) -> SandboxBackend:
    if settings.sandbox_backend == "host":
        return HostBackend()
    if settings.sandbox_backend == "bubblewrap":
        return BubblewrapBackend(
            settings.sandbox_bwrap_binary,
            network_enabled=settings.sandbox_network_enabled,
        )
    return UnavailableBackend(
        f"unknown sandbox backend: {settings.sandbox_backend}"
    )


def _active_tasks() -> int:
    try:
        with open("/proc/loadavg", encoding="utf-8") as handle:
            return int(handle.read().split()[3].split("/")[1])
    except (OSError, ValueError, IndexError):
        return 4096


def _resource_limits(settings: ServerSettings):
    def apply() -> None:
        try:
            resource.setrlimit(
                resource.RLIMIT_NPROC,
                (
                    _active_tasks() + settings.sandbox_max_processes,
                    _active_tasks() + settings.sandbox_max_processes,
                ),
            )
        except (ValueError, OSError):
            pass
        try:
            resource.setrlimit(
                resource.RLIMIT_CPU,
                (settings.sandbox_cpu_seconds, settings.sandbox_cpu_seconds),
            )
        except (ValueError, OSError):
            pass
        memory = settings.sandbox_memory_mb * 1024 * 1024
        try:
            resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        except (ValueError, OSError):
            pass
        try:
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        except (ValueError, OSError):
            pass

    return apply
