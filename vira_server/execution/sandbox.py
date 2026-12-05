"""Sandbox backends for isolated command execution."""

from __future__ import annotations

import resource
import shutil
import socket
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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

    def command(
        self,
        command: str,
        root: str,
        container_id: str = "",
    ) -> BackendCommand:
        raise NotImplementedError

    def prepare(self, sandbox_id: str, root: str, settings: ServerSettings) -> str:
        return ""

    def cleanup(self, container_id: str) -> None:
        return None

    def alive(self, container_id: str) -> bool:
        return True

    def limits(self, settings: ServerSettings):
        return _resource_limits(settings)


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
                "bubblewrap package"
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

    def command(
        self,
        command: str,
        root: str,
        container_id: str = "",
    ) -> BackendCommand:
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


class ContainerBackend(SandboxBackend):
    name = "container"

    def __init__(
        self,
        runtime: str = "docker",
        image: str = "python:3.12-slim",
        network_enabled: bool = False,
        user: str = "1000:1000",
    ) -> None:
        self.runtime = runtime
        self.image = image
        self.network_enabled = network_enabled
        self.user = user
        self._checked = False
        self._reason = ""

    def _client(self):
        try:
            import docker
        except ImportError as exc:
            raise UnavailableError(
                "the Docker SDK is required for container sandboxes"
            ) from exc
        try:
            return docker.from_env()
        except Exception as exc:
            raise UnavailableError(
                f"container runtime is unavailable: {exc}"
            ) from exc

    def available(self) -> bool:
        if self._checked:
            return not self._reason
        self._checked = True
        try:
            client = self._client()
            client.ping()
        except Exception as exc:
            self._reason = f"container runtime is unavailable: {exc}"
            return False
        self._reason = ""
        return True

    def unavailable_reason(self) -> str:
        self.available()
        return self._reason

    def _host_path(
        self,
        client: Any,
        path: Path,
        settings: ServerSettings,
    ) -> Path:
        source_root = Path(settings.workspace_root).resolve()
        try:
            relative = path.relative_to(source_root)
        except ValueError:
            return path
        if settings.sandbox_host_workspace_root:
            return (
                Path(settings.sandbox_host_workspace_root).resolve()
                / relative
            )
        mounts: list[Any] = []
        try:
            container = client.containers.get(socket.gethostname())
            mounts = list(container.attrs.get("Mounts") or [])
        except Exception:
            try:
                for container in client.containers.list():
                    mounts.extend(container.attrs.get("Mounts") or [])
            except Exception:
                return path
        for mount in mounts:
            if not isinstance(mount, dict):
                continue
            if str(mount.get("Destination") or "") != str(source_root):
                continue
            source = str(mount.get("Source") or "")
            if source:
                return Path(source) / relative
        return path

    def prepare(self, sandbox_id: str, root: str, settings: ServerSettings) -> str:
        if not self.available():
            raise UnavailableError(
                self.unavailable_reason(),
                details={"backend": self.name},
            )
        client = self._client()
        name = f"vira-{sandbox_id[:12]}"
        host_root = self._host_path(
            client, Path(root).resolve(), settings
        )
        home = Path(root).resolve() / ".home"
        home.mkdir(parents=True, exist_ok=True)
        try:
            container = client.containers.run(
                self.image,
                ["sleep", "infinity"],
                detach=True,
                name=name,
                user=self.user or None,
                environment={
                    "PIP_USER": "1",
                    "HOME": "/workspace/.home",
                    "PATH": "/workspace/.home/.local/bin:/usr/local/bin:/usr/bin:/bin",
                },
                volumes={
                    str(host_root): {
                        "bind": "/workspace",
                        "mode": "rw",
                    },
                },
                working_dir="/workspace",
                network_mode="bridge" if self.network_enabled else "none",
                mem_limit=f"{settings.sandbox_memory_mb}m",
                nano_cpus=2_000_000_000,
                pids_limit=512,
                auto_remove=False,
            )
        except Exception as exc:
            raise UnavailableError(
                f"container could not be started: {exc}",
                details={"backend": self.name},
            ) from exc
        return container.id

    def alive(self, container_id: str) -> bool:
        if not container_id:
            return False
        try:
            container = self._client().containers.get(container_id)
            return container.status in {"created", "running"}
        except Exception:
            return False

    def cleanup(self, container_id: str) -> None:
        if not container_id:
            return
        try:
            client = self._client()
            client.containers.get(container_id).remove(force=True)
        except Exception:
            pass

    def execute(
        self,
        command: str,
        container_id: str,
        timeout: float,
        max_bytes: int,
        sink,
    ) -> tuple[str, int, bool]:
        client = self._client()
        container = client.containers.get(container_id)
        exec_id = client.api.exec_create(
            container.id,
            ["/bin/sh", "-lc", command],
            workdir="/workspace",
            tty=False,
        )["Id"]
        stream = client.api.exec_start(exec_id, stream=True)
        output = bytearray()
        truncated = False
        for chunk in stream:
            if not chunk:
                continue
            room = max_bytes - len(output)
            if room > 0:
                allowed = chunk[:room]
                output.extend(allowed)
                if allowed:
                    sink(allowed.decode("utf-8", "replace"))
            if len(chunk) > max(0, room):
                truncated = True
        exit_code = client.api.exec_inspect(exec_id).get("ExitCode")
        return (
            output.decode("utf-8", "replace"),
            0 if exit_code is None else int(exit_code),
            truncated,
        )

    def command(
        self,
        command: str,
        root: str,
        container_id: str = "",
    ) -> BackendCommand:
        raise NotImplementedError("container backend uses execute()")


class UnavailableBackend(SandboxBackend):
    name = "unavailable"

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def available(self) -> bool:
        return False

    def unavailable_reason(self) -> str:
        return self.reason


def build_sandbox_backend(settings: ServerSettings) -> SandboxBackend:
    if settings.sandbox_backend == "bubblewrap":
        return BubblewrapBackend(
            settings.sandbox_bwrap_binary,
            network_enabled=settings.sandbox_network_enabled,
        )
    if settings.sandbox_backend == "container":
        return ContainerBackend(
            runtime=settings.sandbox_runtime,
            image=settings.sandbox_image,
            network_enabled=settings.sandbox_network_enabled,
            user=settings.sandbox_user,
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
