"""Workspace, sandbox and object storage services."""

from __future__ import annotations

import asyncio
import fnmatch
import os
import shutil
import tarfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from vira_server.core.contracts import (
    ForbiddenError,
    NotFoundError,
    UnavailableError,
    ValidationError,
)
from vira_server.execution.contracts import (
    SandboxJob,
    SandboxJobStatus,
    SandboxRef,
    StorageObject,
    StorageUsage,
    WorkspaceCreateRequest,
    WorkspaceFileContent,
    WorkspaceFileEntry,
    WorkspaceGrant,
    WorkspaceRef,
    WorkspaceSearchResult,
    WorkspaceSnapshot,
    WorkspaceUsage,
)
from vira_server.execution.sandbox import build_sandbox_backend
from vira_server.execution.store import ExecutionStore
from vira_server.platform.settings import ServerSettings

_SKIP_DIRECTORIES = {
    ".git", ".sandbox", ".venv", "node_modules", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache",
}


def _safe_child(root: Path, relative: str) -> Path:
    base = root.resolve()
    target = (base / relative).resolve()
    if target != base and base not in target.parents:
        raise ValidationError("path escapes the configured root")
    return target


@dataclass
class _JobHandle:
    queue: asyncio.Queue = field(default_factory=asyncio.Queue)
    process: asyncio.subprocess.Process | None = None
    task: asyncio.Task | None = None
    cancelled: bool = False


class WorkspaceService:
    def __init__(self, store: ExecutionStore, settings: ServerSettings) -> None:
        self.store = store
        self.settings = settings

    def create(self, request: WorkspaceCreateRequest) -> WorkspaceRef:
        name = request.name.strip()
        if not name:
            raise ValidationError("workspace name is required")
        workspace_id = uuid.uuid4().hex
        root = _safe_child(
            self.settings.workspace_root / str(request.user_id),
            workspace_id,
        )
        root.mkdir(parents=True, exist_ok=True)
        return self.store.create_workspace(
            request.user_id,
            name,
            str(root),
            request.organization_id,
        )

    def get(self, workspace_id: str, user_id: int, write: bool = False) -> WorkspaceRef:
        workspace = self.store.get_workspace_any(workspace_id)
        if workspace is None:
            raise NotFoundError("workspace not found")
        if workspace.user_id == user_id:
            return workspace
        grant = self.store.get_grant(workspace_id, user_id)
        if grant is None:
            raise NotFoundError("workspace not found")
        if write and grant.role != "write":
            raise ForbiddenError("workspace write access is required")
        return workspace

    def list_for_user(self, user_id: int) -> list[WorkspaceRef]:
        return self.store.list_workspaces(user_id)

    def rename(
        self,
        workspace_id: str,
        user_id: int,
        name: str,
    ) -> WorkspaceRef:
        value = name.strip()
        if not value:
            raise ValidationError("name is required")
        self.get(workspace_id, user_id, write=True)
        renamed = self.store.rename_workspace(workspace_id, user_id, value)
        if renamed is None:
            raise NotFoundError("workspace not found")
        return renamed

    def delete(self, workspace_id: str, user_id: int) -> bool:
        workspace = self.get(workspace_id, user_id, write=True)
        root = Path(workspace.root).resolve()
        base = Path(self.settings.workspace_root).resolve()
        if root == base or base not in root.parents:
            raise ValidationError("workspace root is outside the managed area")
        if not self.store.delete_workspace(workspace_id, user_id):
            return False
        shutil.rmtree(root, ignore_errors=True)
        return True

    def grant(
        self,
        workspace_id: str,
        owner_user_id: int,
        user_id: int,
        role: str,
    ) -> WorkspaceGrant:
        workspace = self.store.get_workspace_any(workspace_id)
        if workspace is None:
            raise NotFoundError("workspace not found")
        if workspace.user_id != owner_user_id:
            raise ForbiddenError("workspace owner required")
        if role not in {"read", "write"}:
            raise ValidationError("role must be read or write")
        if user_id == owner_user_id:
            raise ValidationError("owner already has full access")
        return self.store.add_grant(workspace_id, user_id, role)

    def list_grants(self, workspace_id: str, owner_user_id: int) -> list[WorkspaceGrant]:
        workspace = self.store.get_workspace_any(workspace_id)
        if workspace is None:
            raise NotFoundError("workspace not found")
        if workspace.user_id != owner_user_id:
            raise ForbiddenError("workspace owner required")
        return self.store.list_grants(workspace_id)

    def revoke_grant(self, workspace_id: str, owner_user_id: int, grant_id: str) -> bool:
        workspace = self.store.get_workspace_any(workspace_id)
        if workspace is None:
            raise NotFoundError("workspace not found")
        if workspace.user_id != owner_user_id:
            raise ForbiddenError("workspace owner required")
        return self.store.delete_grant(grant_id, workspace_id)

    def resolve(self, workspace_id: str, user_id: int, relative: str, write: bool = False) -> Path:
        workspace = self.get(workspace_id, user_id, write=write)
        return _safe_child(Path(workspace.root), relative)

    def list_files(
        self,
        workspace_id: str,
        user_id: int,
        relative: str = "",
        limit: int = 500,
    ) -> list[WorkspaceFileEntry]:
        workspace = self.get(workspace_id, user_id)
        root = Path(workspace.root).resolve()
        target = _safe_child(root, relative)
        if not target.exists():
            raise NotFoundError("path not found")
        entries: list[WorkspaceFileEntry] = []
        if target.is_file():
            entries.append(_entry(root, target))
            return entries
        for current, directories, files in os.walk(target, followlinks=False):
            directories[:] = [
                name for name in directories if name not in _SKIP_DIRECTORIES
            ]
            for name in sorted(directories):
                path = Path(current) / name
                entries.append(_entry(root, path))
            for name in sorted(files):
                entries.append(_entry(root, Path(current) / name))
            if len(entries) >= limit:
                break
        return entries[:limit]

    def read_file(
        self,
        workspace_id: str,
        user_id: int,
        relative: str,
        max_bytes: int | None = None,
    ) -> WorkspaceFileContent:
        path = self.resolve(workspace_id, user_id, relative)
        if not path.is_file():
            raise NotFoundError("file not found")
        limit = max_bytes or self.settings.workspace_max_file_bytes
        size = path.stat().st_size
        data = path.read_bytes()[:limit]
        return WorkspaceFileContent(
            path=relative,
            content=data.decode("utf-8", "replace"),
            size=size,
            truncated=size > limit,
        )

    def _snapshot_dir(self):
        path = self.settings.data_dir / "workspace_snapshots"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def snapshot(
        self,
        workspace_id: str,
        user_id: int,
        label: str = "",
    ) -> WorkspaceSnapshot:
        workspace = self.get(workspace_id, user_id, write=True)
        root = Path(workspace.root).resolve()
        name = f"{workspace_id}-{uuid.uuid4().hex}"
        archive = shutil.make_archive(
            str(self._snapshot_dir() / name), "gztar", root_dir=str(root))
        return self.store.create_snapshot(
            workspace_id, user_id, label or "manual", archive)

    def list_snapshots(self, workspace_id: str, user_id: int) -> list[WorkspaceSnapshot]:
        self.get(workspace_id, user_id)
        return self.store.list_snapshots(workspace_id, user_id)

    def restore_snapshot(self, snapshot_id: str, user_id: int) -> bool:
        snapshot = self.store.get_snapshot(snapshot_id, user_id)
        if snapshot is None:
            return False
        workspace = self.get(snapshot.workspace_id, user_id, write=True)
        source = Path(snapshot.path)
        if not source.is_file():
            return False
        self.snapshot(snapshot.workspace_id, user_id, "pre-restore")
        root = Path(workspace.root).resolve()
        with tarfile.open(source, "r:gz") as archive:
            for member in archive.getmembers():
                target = (root / member.name).resolve()
                if target != root and root not in target.parents:
                    raise ValidationError("snapshot contains an unsafe path")
            archive.extractall(root)
        return True

    def delete_snapshot(self, snapshot_id: str, user_id: int) -> bool:
        snapshot = self.store.get_snapshot(snapshot_id, user_id)
        if snapshot is None:
            return False
        Path(snapshot.path).unlink(missing_ok=True)
        return self.store.delete_snapshot(snapshot_id, user_id)

    def usage(self, workspace_id: str, user_id: int) -> WorkspaceUsage:
        workspace = self.get(workspace_id, user_id)
        root = Path(workspace.root).resolve()
        total = 0
        files = 0
        for current, directories, names in os.walk(root, followlinks=False):
            directories[:] = [
                name for name in directories if name not in _SKIP_DIRECTORIES
            ]
            for name in names:
                try:
                    total += (Path(current) / name).stat().st_size
                    files += 1
                except OSError:
                    continue
        quota = self.settings.workspace_quota_bytes
        return WorkspaceUsage(
            files=files,
            bytes=total,
            quota=quota,
            percent=round((total / quota) * 100, 1) if quota else 0,
        )

    def write_file(
        self,
        workspace_id: str,
        user_id: int,
        relative: str,
        content: str,
    ) -> WorkspaceFileContent:
        if not relative.strip():
            raise ValidationError("path is required")
        data = content.encode("utf-8")
        if len(data) > self.settings.workspace_max_file_bytes:
            raise ValidationError("file exceeds the configured size limit")
        usage = self.usage(workspace_id, user_id)
        path = self.resolve(workspace_id, user_id, relative, write=True)
        existing = path.stat().st_size if path.exists() and path.is_file() else 0
        if usage.bytes - existing + len(data) > usage.quota:
            raise ValidationError("workspace quota exceeded")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return WorkspaceFileContent(path=relative, content=content, size=len(data))

    def delete_file(self, workspace_id: str, user_id: int, relative: str) -> bool:
        path = self.resolve(workspace_id, user_id, relative, write=True)
        if not path.exists() or path.is_dir():
            return False
        path.unlink()
        return True

    def search(
        self,
        workspace_id: str,
        user_id: int,
        query: str,
        limit: int = 50,
    ) -> list[WorkspaceSearchResult]:
        workspace = self.get(workspace_id, user_id)
        root = Path(workspace.root).resolve()
        needle = (query or "").strip().lower()
        if not needle:
            raise ValidationError("search query is required")
        results: list[WorkspaceSearchResult] = []
        for current, directories, files in os.walk(root, followlinks=False):
            directories[:] = [
                name for name in directories if name not in _SKIP_DIRECTORIES
            ]
            for name in sorted(files):
                path = Path(current) / name
                if path.is_symlink():
                    continue
                relative = path.relative_to(root).as_posix()
                if fnmatch.fnmatch(relative.lower(), f"*{needle}*"):
                    results.append(WorkspaceSearchResult(
                        path=relative,
                        kind="filename",
                    ))
                if len(results) >= limit:
                    return results[:limit]
                try:
                    if path.stat().st_size > self.settings.workspace_max_file_bytes:
                        continue
                    text = path.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                for number, line in enumerate(text.splitlines(), start=1):
                    if needle in line.lower():
                        results.append(WorkspaceSearchResult(
                            path=relative,
                            line=number,
                            text=line[:400],
                            kind="content",
                        ))
                        if len(results) >= limit:
                            return results[:limit]
        return results


class SandboxService:
    def __init__(
        self,
        store: ExecutionStore,
        workspaces: WorkspaceService,
        settings: ServerSettings | None = None,
    ) -> None:
        self.store = store
        self.workspaces = workspaces
        self.settings = settings or ServerSettings()
        self.backend = build_sandbox_backend(self.settings)
        self._jobs: dict[str, _JobHandle] = {}

    def create(self, workspace_id: str, user_id: int) -> SandboxRef:
        if not self.backend.available():
            raise UnavailableError(
                self.backend.unavailable_reason(),
                details={"backend": self.backend.name},
            )
        workspace = self.workspaces.get(workspace_id, user_id, write=True)
        existing = self.store.get_active_sandbox(workspace_id, user_id)
        if existing is not None:
            container_id = existing.get("container_id") or ""
            if container_id and not self.backend.alive(container_id):
                self.store.update_sandbox_status(
                    existing["sandbox_id"], "stopped")
                existing = None
            elif not container_id:
                container_id = self.backend.prepare(
                    existing["sandbox_id"], existing["root"], self.settings)
                if container_id:
                    self.store.set_sandbox_container(
                        existing["sandbox_id"], container_id)
            if existing is not None:
                return SandboxRef(
                    sandbox_id=existing["sandbox_id"],
                    workspace_id=existing["workspace_id"],
                    status=existing["status"],
                )
        root = Path(workspace.root).resolve()
        root.mkdir(parents=True, exist_ok=True)
        sandbox = self.store.create_sandbox(
            workspace_id,
            user_id,
            str(root),
            image=self.settings.sandbox_image,
            network_policy=(
                "on" if self.settings.sandbox_network_enabled else "off"
            ),
        )
        container_id = self.backend.prepare(
            sandbox.sandbox_id, str(root), self.settings)
        if container_id:
            self.store.set_sandbox_container(sandbox.sandbox_id, container_id)
        self.store.update_sandbox_status(sandbox.sandbox_id, "ready")
        return sandbox

    async def run(self, sandbox_id: str, command: str, user_id: int | None = None) -> SandboxJob:
        job = await self.start(sandbox_id, command, user_id)
        handle = self._jobs.get(job.job_id)
        if handle is not None and handle.task is not None:
            await handle.task
        return self.store.get_job(job.job_id) or job

    async def start(
        self,
        sandbox_id: str,
        command: str,
        user_id: int | None = None,
    ) -> SandboxJob:
        sandbox = self._sandbox(sandbox_id, user_id)
        self.store.touch_sandbox(sandbox_id)
        if not command.strip():
            raise ValidationError("command is required")
        if not self.backend.available():
            raise UnavailableError(
                self.backend.unavailable_reason(),
                details={"backend": self.backend.name},
            )
        job = self.store.create_job(sandbox_id, command)
        job.status = SandboxJobStatus.RUNNING
        self.store.update_job(job)
        handle = _JobHandle()
        self._jobs[job.job_id] = handle
        handle.task = asyncio.create_task(self._execute(job, sandbox, handle))
        return job

    async def _execute(self, job: SandboxJob, sandbox: dict, handle: _JobHandle) -> None:
        process = None
        timeout = self.settings.sandbox_timeout_seconds
        try:
            if self.backend.name == "container":
                def sink(text: str) -> None:
                    handle.queue.put_nowait(text)

                output, exit_code, truncated = await asyncio.wait_for(
                    asyncio.to_thread(
                        self.backend.execute,
                        job.command,
                        sandbox.get("container_id") or "",
                        timeout,
                        self.settings.sandbox_max_output_bytes,
                        sink,
                    ),
                    timeout=timeout,
                )
                job.output = output
                job.exit_code = exit_code
                job.truncated = truncated
                if handle.cancelled:
                    job.status = SandboxJobStatus.CANCELLED
                elif exit_code == 0:
                    job.status = SandboxJobStatus.SUCCEEDED
                else:
                    job.status = SandboxJobStatus.FAILED
                return
            backend = self.backend.command(
                job.command,
                sandbox["root"],
                sandbox.get("container_id") or "",
            )
            process = await asyncio.create_subprocess_exec(
                *backend.argv,
                cwd=backend.cwd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                preexec_fn=self.backend.limits(self.settings),
            )
            handle.process = process

            async def pump() -> int:
                buffer = bytearray()
                while True:
                    chunk = await process.stdout.read(4096)
                    if not chunk:
                        break
                    room = self.settings.sandbox_max_output_bytes - len(buffer)
                    if room > 0:
                        allowed = chunk[:room]
                        buffer.extend(allowed)
                    else:
                        allowed = b""
                    if len(chunk) > len(allowed):
                        job.truncated = True
                    job.output = buffer.decode("utf-8", "replace")
                    self.store.update_job(job)
                    if allowed:
                        handle.queue.put_nowait(allowed.decode("utf-8", "replace"))
                return await process.wait()

            returncode = await asyncio.wait_for(pump(), timeout=timeout)
            job.exit_code = returncode
            if handle.cancelled:
                job.status = SandboxJobStatus.CANCELLED
            elif returncode == 0:
                job.status = SandboxJobStatus.SUCCEEDED
            else:
                job.status = SandboxJobStatus.FAILED
        except asyncio.TimeoutError:
            if process is not None:
                process.kill()
                await process.wait()
            if self.backend.name == "container":
                self.backend.cleanup(sandbox.get("container_id") or "")
            job.output = (job.output + "\ncommand timed out").strip()
            job.status = SandboxJobStatus.FAILED
        except asyncio.CancelledError:
            if process is not None:
                process.kill()
                await process.wait()
            job.status = SandboxJobStatus.CANCELLED
        except Exception as exc:
            job.output = str(exc)
            job.status = SandboxJobStatus.FAILED
        finally:
            self.store.update_job(job)
            handle.queue.put_nowait(None)

    async def cancel(self, job_id: str, user_id: int | None = None) -> bool:
        job = self._owned_job(job_id, user_id)
        if job.status in {
            SandboxJobStatus.SUCCEEDED,
            SandboxJobStatus.FAILED,
            SandboxJobStatus.CANCELLED,
        }:
            return False
        handle = self._jobs.get(job_id)
        if handle is None or handle.process is None:
            return False
        handle.cancelled = True
        handle.process.kill()
        return True

    async def stream(self, job_id: str, user_id: int | None = None):
        job = self._owned_job(job_id, user_id)
        handle = self._jobs.get(job_id)
        if handle is None:
            if job.output:
                yield job.output
            return
        while True:
            chunk = await handle.queue.get()
            if chunk is None:
                break
            yield chunk

    def job(self, job_id: str, user_id: int | None = None) -> SandboxJob:
        return self._owned_job(job_id, user_id)

    def stop(self, sandbox_id: str, user_id: int | None = None) -> bool:
        sandbox = self._sandbox(sandbox_id, user_id)
        self.backend.cleanup(sandbox.get("container_id") or "")
        return self.store.update_sandbox_status(sandbox_id, "stopped")

    def reset(self, sandbox_id: str, user_id: int) -> SandboxRef:
        sandbox = self._sandbox(sandbox_id, user_id)
        workspace_id = sandbox["workspace_id"]
        self.stop(sandbox_id, user_id)
        return self.create(workspace_id, user_id)

    def stop_idle(self, idle_seconds: int) -> int:
        stopped = 0
        for sandbox in self.store.list_idle_sandboxes(idle_seconds):
            self.backend.cleanup(sandbox.get("container_id") or "")
            if self.store.update_sandbox_status(
                sandbox["sandbox_id"], "stopped"
            ):
                stopped += 1
        return stopped

    def list_files(
        self,
        sandbox_id: str,
        user_id: int,
        relative: str = "",
        limit: int = 500,
    ) -> list[WorkspaceFileEntry]:
        sandbox = self._sandbox(sandbox_id, user_id)
        root = Path(sandbox["root"]).resolve()
        target = _safe_child(root, relative)
        if not target.exists():
            raise NotFoundError("path not found")
        entries: list[WorkspaceFileEntry] = []
        if target.is_file():
            return [_entry(root, target)]
        for current, directories, files in os.walk(target, followlinks=False):
            directories[:] = [
                name for name in directories if name not in _SKIP_DIRECTORIES
            ]
            for name in sorted(directories):
                entries.append(_entry(root, Path(current) / name))
            for name in sorted(files):
                entries.append(_entry(root, Path(current) / name))
            if len(entries) >= limit:
                break
        return entries[:limit]

    def read_file(
        self,
        sandbox_id: str,
        user_id: int,
        relative: str,
        max_bytes: int | None = None,
    ) -> WorkspaceFileContent:
        path = self._sandbox_path(sandbox_id, user_id, relative)
        if not path.is_file():
            raise NotFoundError("file not found")
        limit = max_bytes or self.settings.workspace_max_file_bytes
        size = path.stat().st_size
        data = path.read_bytes()[:limit]
        return WorkspaceFileContent(
            path=relative,
            content=data.decode("utf-8", "replace"),
            size=size,
            truncated=size > limit,
        )

    def write_file(
        self,
        sandbox_id: str,
        user_id: int,
        relative: str,
        content: str,
    ) -> WorkspaceFileContent:
        if not relative.strip():
            raise ValidationError("path is required")
        data = content.encode("utf-8")
        if len(data) > self.settings.workspace_max_file_bytes:
            raise ValidationError("file exceeds the configured size limit")
        path = self._sandbox_path(sandbox_id, user_id, relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return WorkspaceFileContent(path=relative, content=content, size=len(data))

    def delete_file(self, sandbox_id: str, user_id: int, relative: str) -> bool:
        path = self._sandbox_path(sandbox_id, user_id, relative)
        if not path.exists() or path.is_dir():
            return False
        path.unlink()
        return True

    def _sandbox_path(self, sandbox_id: str, user_id: int, relative: str) -> Path:
        sandbox = self._sandbox(sandbox_id, user_id)
        return _safe_child(Path(sandbox["root"]), relative)

    def _sandbox(self, sandbox_id: str, user_id: int | None) -> dict:
        if user_id is None:
            raise ForbiddenError("user scope is required")
        sandbox = self.store.get_sandbox(sandbox_id, user_id)
        if sandbox is None:
            raise NotFoundError("sandbox not found")
        return sandbox

    def _owned_job(self, job_id: str, user_id: int | None) -> SandboxJob:
        job = self.store.get_job(job_id)
        if job is None:
            raise NotFoundError("job not found")
        self._sandbox(job.sandbox_id, user_id)
        return job


class LocalStorage:
    def __init__(self, store: ExecutionStore, settings: ServerSettings) -> None:
        self.store = store
        self.settings = settings
        self.root = settings.storage_root

    def _path(self, user_id: int | None, object_id: str) -> Path:
        owner = str(user_id) if user_id is not None else "shared"
        return _safe_child(self.root / owner, object_id)

    def usage(self, user_id: int | None = None) -> StorageUsage:
        count, size = self.store.usage_bytes(user_id)
        quota = self.settings.storage_user_quota_bytes
        return StorageUsage(
            objects=count,
            bytes=size,
            quota=quota,
            percent=round((size / quota) * 100, 1) if quota else 0,
        )

    def _check_quota(self, user_id: int | None, length: int) -> None:
        usage = self.usage(user_id)
        if usage.bytes + length > usage.quota:
            raise ValidationError("storage quota exceeded")

    def put(
        self,
        key: str,
        data: bytes,
        content_type: str,
        user_id: int | None = None,
    ) -> StorageObject:
        safe_key = key.strip().lstrip("/")
        if not safe_key:
            raise ValidationError("object key is required")
        self._check_quota(user_id, len(data))
        object_id = uuid.uuid4().hex
        path = self._path(user_id, object_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return self.store.create_object(
            user_id,
            safe_key,
            str(path),
            len(data),
            content_type,
        )

    def read(self, object_id: str, user_id: int | None = None) -> bytes:
        row = self.store.get_object(object_id, user_id)
        if row is None:
            raise NotFoundError("object not found")
        return Path(row["path"]).read_bytes()

    def delete(self, object_id: str, user_id: int | None = None) -> bool:
        row = self.store.get_object(object_id, user_id)
        if row is None:
            return False
        Path(row["path"]).unlink(missing_ok=True)
        return self.store.delete_object(object_id, user_id)

    def list_objects(self, user_id: int | None = None, limit: int = 100) -> list[StorageObject]:
        return self.store.list_objects(user_id, limit)

    def metadata(self, object_id: str, user_id: int | None = None) -> StorageObject:
        row = self.store.get_object(object_id, user_id)
        if row is None:
            raise NotFoundError("object not found")
        return _storage_object(row)

    def health(self) -> dict:
        return {
            "backend": "local",
            "status": "ok",
            "root": str(self.root),
        }


class S3Storage:
    def __init__(self, store: ExecutionStore, settings: ServerSettings) -> None:
        self.store = store
        self.settings = settings
        self._client = None

    def _s3(self):
        if self._client is not None:
            return self._client
        try:
            import boto3
        except ImportError as exc:
            raise UnavailableError("S3 storage requires boto3") from exc
        self._client = boto3.client(
            "s3",
            endpoint_url=self.settings.s3_endpoint or None,
            aws_access_key_id=self.settings.s3_access_key or None,
            aws_secret_access_key=self.settings.s3_secret_key or None,
        )
        return self._client

    def validate(self) -> dict:
        bucket = self.settings.s3_bucket
        if not bucket:
            raise ValidationError("s3_bucket is required")
        self._s3().head_bucket(Bucket=bucket)
        return {
            "backend": "s3",
            "status": "ok",
            "bucket": bucket,
            "endpoint": self.settings.s3_endpoint or "aws",
        }

    def usage(self, user_id: int | None = None) -> StorageUsage:
        count, size = self.store.usage_bytes(user_id)
        quota = self.settings.storage_user_quota_bytes
        return StorageUsage(
            objects=count,
            bytes=size,
            quota=quota,
            percent=round((size / quota) * 100, 1) if quota else 0,
        )

    def _check_quota(self, user_id: int | None, length: int) -> None:
        usage = self.usage(user_id)
        if usage.bytes + length > usage.quota:
            raise ValidationError("storage quota exceeded")

    def put(
        self,
        key: str,
        data: bytes,
        content_type: str,
        user_id: int | None = None,
    ) -> StorageObject:
        bucket = self.settings.s3_bucket
        if not bucket:
            raise ValidationError("s3_bucket is required")
        safe_key = key.strip().lstrip("/")
        if not safe_key:
            raise ValidationError("object key is required")
        self._check_quota(user_id, len(data))
        object_id = uuid.uuid4().hex
        s3_key = f"{user_id if user_id is not None else 'shared'}/{object_id}/{safe_key}"
        self._s3().put_object(
            Bucket=bucket,
            Key=s3_key,
            Body=data,
            ContentType=content_type,
        )
        return self.store.create_object(
            user_id,
            safe_key,
            f"s3://{bucket}/{s3_key}",
            len(data),
            content_type,
        )

    def read(self, object_id: str, user_id: int | None = None) -> bytes:
        row = self.store.get_object(object_id, user_id)
        if row is None:
            raise NotFoundError("object not found")
        key = row["path"].split(f"s3://{self.settings.s3_bucket}/", 1)[-1]
        response = self._s3().get_object(
            Bucket=self.settings.s3_bucket,
            Key=key,
        )
        return response["Body"].read()

    def delete(self, object_id: str, user_id: int | None = None) -> bool:
        row = self.store.get_object(object_id, user_id)
        if row is None:
            return False
        key = row["path"].split(f"s3://{self.settings.s3_bucket}/", 1)[-1]
        self._s3().delete_object(Bucket=self.settings.s3_bucket, Key=key)
        return self.store.delete_object(object_id, user_id)

    def list_objects(self, user_id: int | None = None, limit: int = 100) -> list[StorageObject]:
        return self.store.list_objects(user_id, limit)

    def metadata(self, object_id: str, user_id: int | None = None) -> StorageObject:
        row = self.store.get_object(object_id, user_id)
        if row is None:
            raise NotFoundError("object not found")
        return _storage_object(row)

    def health(self) -> dict:
        try:
            return self.validate()
        except Exception as exc:
            return {
                "backend": "s3",
                "status": "error",
                "detail": str(exc),
            }


def _entry(root: Path, path: Path) -> WorkspaceFileEntry:
    return WorkspaceFileEntry(
        path=path.relative_to(root).as_posix(),
        name=path.name,
        kind="dir" if path.is_dir() else "file",
        size=0 if path.is_dir() else path.stat().st_size,
    )


def _storage_object(row: dict) -> StorageObject:
    return StorageObject(
        object_id=row["object_id"],
        key=row["key"],
        size=int(row["size"]),
        content_type=row["content_type"],
        user_id=row["user_id"],
    )


def build_storage(store: ExecutionStore, settings: ServerSettings):
    if settings.storage_backend == "s3":
        return S3Storage(store, settings)
    return LocalStorage(store, settings)
