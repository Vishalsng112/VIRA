"""Operational alerts with runbook links.

The endpoint stays a pure read: it inspects outbox/job/device/credential/run
state plus host pressure and returns actionable alerts. Thresholds are small,
documented constants so tests can inject conditions deterministically.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from vira.identity.auth import database
from vira.devices.core import store as device_store
from vira.operations.jobs import queue as jobs

RUNBOOK = "docs/dev/runbooks/alerting.md"
RUNBOOK_BASE = (
    "https://github.com/Vishalsng112/VIRA/blob/main/docs/dev/runbooks/alerting.md"
)

OUTBOX_PENDING_WARN = 1000
JOBS_PENDING_WARN = 100
AGENT_FAILURES_WARN = 3
INGEST_ERRORS_WARN = 5
QUEUE_BACKLOG_WARN = 1000
CREDENTIAL_WARN_DAYS = 7
DISK_WARN_PERCENT = 85
DISK_ERROR_PERCENT = 95
DB_WARN_BYTES = 1024 ** 3
DB_ERROR_BYTES = 5 * 1024 ** 3


def _anchor(identifier: str) -> Dict[str, str]:
    return {"runbook": RUNBOOK, "runbook_url": f"{RUNBOOK_BASE}#{identifier}"}


def _alert(identifier: str, level: str, kind: str, message: str, *,
           metric: str, value: Any, threshold: Any, detail: Optional[str] = None) -> Dict[str, Any]:
    return {
        "id": identifier,
        "level": level,
        "kind": kind,
        "message": message,
        "detail": detail,
        "metric": metric,
        "value": value,
        "threshold": threshold,
        **_anchor(identifier),
    }


def _check(name: str, status: str, value: Any, threshold: Any,
           detail: Optional[str] = None) -> Dict[str, Any]:
    return {
        "name": name,
        "status": status,
        "value": value,
        "threshold": threshold,
        "detail": detail,
    }


def _disk_percent() -> Optional[float]:
    try:
        import psutil

        return float(psutil.disk_usage(str(Path(database.DB_PATH).parent)).percent)
    except Exception:
        return None


def _db_size_bytes() -> Optional[int]:
    if database.is_postgres():
        return None
    try:
        return int(Path(database.DB_PATH).stat().st_size)
    except OSError:
        return None


def collect_alerts(*, disk_percent: Optional[float] = None,
                   db_size_bytes: Optional[int] = None,
                   now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    now_iso = now.isoformat()
    alerts: List[Dict[str, Any]] = []
    checks: List[Dict[str, Any]] = []

    outbox = database.outbox_counts()
    job_stats = jobs.stats()
    health = device_store.health_summary()
    devices = health.get("devices", [])

    dead = int(outbox.get("dead_letter", 0))
    pending = int(outbox.get("pending", 0))
    checks.append(_check("outbox_dead_letter", "error" if dead else "ok",
                         dead, 0))
    checks.append(_check("outbox_pending", "warn" if pending > OUTBOX_PENDING_WARN else "ok",
                         pending, OUTBOX_PENDING_WARN))
    if dead:
        alerts.append(_alert(
            "outbox_dead_letter", "error", "outbox",
            f"{dead} dead-letter event(s)", metric="outbox.dead_letter",
            value=dead, threshold=0,
            detail="Events that exhausted retries; inspect and requeue or discard.",
        ))
    if pending > OUTBOX_PENDING_WARN:
        alerts.append(_alert(
            "outbox_pending", "warning", "outbox",
            f"{pending} pending outbox event(s)", metric="outbox.pending",
            value=pending, threshold=OUTBOX_PENDING_WARN,
        ))

    dead_jobs = int(job_stats.get("dead", 0))
    pending_jobs = int(job_stats.get("pending", 0))
    failed_jobs = int(job_stats.get("failed", 0))
    checks.append(_check("jobs_dead", "error" if dead_jobs else "ok",
                         dead_jobs, 0))
    checks.append(_check("jobs_pending", "warn" if pending_jobs > JOBS_PENDING_WARN else "ok",
                         pending_jobs, JOBS_PENDING_WARN))
    if dead_jobs:
        alerts.append(_alert(
            "jobs_dead", "error", "jobs", f"{dead_jobs} dead job(s)",
            metric="jobs.dead", value=dead_jobs, threshold=0,
        ))
    if pending_jobs > JOBS_PENDING_WARN:
        alerts.append(_alert(
            "jobs_pending", "warning", "jobs",
            f"{pending_jobs} pending job(s)", metric="jobs.pending",
            value=pending_jobs, threshold=JOBS_PENDING_WARN,
        ))
    if failed_jobs:
        alerts.append(_alert(
            "jobs_failed", "warning", "jobs",
            f"{failed_jobs} failed job(s) awaiting retry", metric="jobs.failed",
            value=failed_jobs, threshold=1,
        ))

    stale = [item for item in devices
             if item.get("status") == "active" and not item.get("last_seen_at")]
    checks.append(_check("devices_stale", "warn" if stale else "ok",
                         len(stale), 0))
    if stale:
        alerts.append(_alert(
            "devices_stale", "warning", "devices",
            f"{len(stale)} active device(s) never seen", metric="devices.stale",
            value=len(stale), threshold=0,
            detail="Check pairing, network reachability and client credentials.",
        ))

    with database.get_connection() as conn:
        credentials = conn.execute(
            "SELECT device_id, expires_at FROM device_credentials "
            "WHERE revoked_at IS NULL AND expires_at IS NOT NULL"
        ).fetchall()
        cutoff = (now - timedelta(hours=24)).isoformat()
        agent_failures = int(conn.execute(
            "SELECT COUNT(*) AS c FROM agent_runs "
            "WHERE status = 'failed' AND created_at >= ?",
            (cutoff,),
        ).fetchone()["c"])

    expired = [row for row in credentials if str(row["expires_at"]) <= now_iso]
    warn_until = (now + timedelta(days=CREDENTIAL_WARN_DAYS)).isoformat()
    expiring = [
        row for row in credentials
        if now_iso < str(row["expires_at"]) <= warn_until
    ]
    checks.append(_check("credentials_expired", "error" if expired else "ok",
                         len(expired), 0))
    checks.append(_check("credentials_expiring", "warn" if expiring else "ok",
                         len(expiring), 0))
    if expired:
        alerts.append(_alert(
            "credentials_expired", "error", "credentials",
            f"{len(expired)} device credential(s) expired",
            metric="credentials.expired", value=len(expired), threshold=0,
        ))
    if expiring:
        alerts.append(_alert(
            "credentials_expiring", "warning", "credentials",
            f"{len(expiring)} credential(s) expire within {CREDENTIAL_WARN_DAYS} days",
            metric="credentials.expiring", value=len(expiring),
            threshold=CREDENTIAL_WARN_DAYS,
        ))

    checks.append(_check(
        "agent_failures_24h",
        "warn" if agent_failures >= AGENT_FAILURES_WARN else "ok",
        agent_failures, AGENT_FAILURES_WARN,
    ))
    if agent_failures >= AGENT_FAILURES_WARN:
        alerts.append(_alert(
            "agent_failures_24h", "warning", "agents",
            f"{agent_failures} failed agent run(s) in the last 24 hours",
            metric="agent_runs.failed_24h", value=agent_failures,
            threshold=AGENT_FAILURES_WARN,
        ))

    ingest_anomalies = [
        item for item in devices
        if int(item.get("ingest_error_count") or 0) >= INGEST_ERRORS_WARN
        or int(item.get("queue_backlog") or 0) >= QUEUE_BACKLOG_WARN
    ]
    checks.append(_check(
        "ingest_anomalies", "warn" if ingest_anomalies else "ok",
        len(ingest_anomalies), 0,
    ))
    if ingest_anomalies:
        alerts.append(_alert(
            "ingest_anomalies", "warning", "ingest",
            f"{len(ingest_anomalies)} device(s) show ingest anomalies",
            metric="devices.ingest_anomalies", value=len(ingest_anomalies),
            threshold=0,
            detail="High ingest errors or queue backlog; inspect client logs and consent.",
        ))

    disk = _disk_percent() if disk_percent is None else disk_percent
    disk_status = (
        "error" if disk is not None and disk >= DISK_ERROR_PERCENT
        else "warn" if disk is not None and disk >= DISK_WARN_PERCENT
        else "ok"
    )
    checks.append(_check("disk_pressure", disk_status, disk, DISK_WARN_PERCENT))
    if disk is not None and disk >= DISK_WARN_PERCENT:
        alerts.append(_alert(
            "disk_pressure",
            "error" if disk >= DISK_ERROR_PERCENT else "warning",
            "disk", f"Disk is {disk:.0f}% full",
            metric="disk.percent", value=disk,
            threshold=DISK_ERROR_PERCENT if disk >= DISK_ERROR_PERCENT else DISK_WARN_PERCENT,
        ))

    size = _db_size_bytes() if db_size_bytes is None else db_size_bytes
    size_status = (
        "error" if size is not None and size >= DB_ERROR_BYTES
        else "warn" if size is not None and size >= DB_WARN_BYTES
        else "ok"
    )
    checks.append(_check("database_size", size_status, size, DB_WARN_BYTES))
    if size is not None and size >= DB_WARN_BYTES:
        alerts.append(_alert(
            "database_size",
            "error" if size >= DB_ERROR_BYTES else "warning",
            "database", f"Database file is {size / (1024 ** 3):.1f} GB",
            metric="database.size_bytes", value=size,
            threshold=DB_ERROR_BYTES if size >= DB_ERROR_BYTES else DB_WARN_BYTES,
        ))

    summary = {"error": 0, "warning": 0, "info": 0}
    for alert in alerts:
        summary[alert["level"]] = summary.get(alert["level"], 0) + 1
    return {
        "generated_at": now_iso,
        "status": "error" if summary["error"] else "warning" if summary["warning"] else "ok",
        "summary": summary,
        "alerts": alerts,
        "checks": checks,
        "counts": outbox,
        "jobs": job_stats,
    }
