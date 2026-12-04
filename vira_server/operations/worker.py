"""Worker process for durable jobs and outbox publication."""

from __future__ import annotations

import argparse
import asyncio
import signal
import uuid

from vira_server.operations.persistence import (
    apply_migrations,
    build_ownership_registry,
)
from vira_server.operations.service import BackupService, JobService, OutboxService
from vira_server.operations.store import BackupStore, JobStore, OutboxStore
from vira_server.platform.database import Database
from vira_server.platform.runtime import PlatformRuntime
from vira_server.platform.logging import configure_logging
from vira_server.platform.settings import load_settings


async def run_worker(settings) -> None:
    configure_logging(settings.log_level, json_logs=False)
    apply_migrations(settings)
    database = Database.from_settings(settings)
    registry = build_ownership_registry()
    runtime = PlatformRuntime(settings, database=database)
    job_store = JobStore(database, registry)
    outbox_store = OutboxStore(database, registry)
    jobs = JobService(job_store)
    outbox = OutboxService(outbox_store, runtime.events)
    backups = BackupService(BackupStore(database, registry), settings)

    async def noop(payload: dict) -> None:
        return None

    async def create_backup(payload: dict) -> None:
        backups.create()
        backups.prune(settings.backup_retention_count)

    async def retention(payload: dict) -> None:
        job_store.purge_old(settings.job_retention_days)
        outbox_store.purge_old(settings.job_retention_days)

    jobs.register("noop", noop)
    jobs.register("backup.create", create_backup)
    jobs.register("maintenance.retention", retention)
    await runtime.start()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    worker_id = str(uuid.uuid4())

    def request_stop(*_args) -> None:
        loop.call_soon_threadsafe(stop.set)

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    try:
        while not stop.is_set():
            processed = await jobs.run_once(worker_id)
            await outbox.publish_pending()
            if not processed:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=0.5)
                except asyncio.TimeoutError:
                    pass
    finally:
        await runtime.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vira-server-worker")
    parser.add_argument("--config", default=None)
    args = parser.parse_args(argv)
    asyncio.run(run_worker(load_settings(args.config)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
