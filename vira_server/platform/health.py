"""Health aggregation for platform components and database."""

from __future__ import annotations

from vira_server.core.contracts import Health, HealthState, StrictModel
from vira_server.platform.database import Database
from vira_server.platform.lifecycle import ComponentSupervisor
from vira_server.platform.metrics import MetricsService


class HealthReport(StrictModel):
    state: HealthState
    components: dict[str, Health] = {}
    database: bool = True
    detail: str = ""
    details: dict = {}


class HealthService:
    def __init__(
        self,
        supervisor: ComponentSupervisor,
        database: Database | None = None,
        state=None,
        scheduler=None,
        events=None,
        metrics: MetricsService | None = None,
    ) -> None:
        self.supervisor = supervisor
        self.database = database
        self.state = state
        self.scheduler = scheduler
        self.events = events
        self.metrics = metrics

    def report(self) -> HealthReport:
        components = self.supervisor.health()
        database_ok = self.database.health() if self.database is not None else True
        states = [health.state for health in components.values()]
        if not database_ok or HealthState.FAILED in states:
            state = HealthState.FAILED
        elif HealthState.DEGRADED in states or HealthState.UNKNOWN in states:
            state = HealthState.DEGRADED
        elif not components and self.database is None:
            state = HealthState.UNKNOWN
        else:
            state = HealthState.HEALTHY
        details = {}
        if self.scheduler is not None:
            details["scheduler_pending"] = len(self.scheduler.pending())
        if self.events is not None:
            details["events"] = vars(self.events.metrics())
        if self.metrics is not None:
            details["metrics"] = self.metrics.snapshot()
        return HealthReport(
            state=state,
            components=components,
            database=database_ok,
            detail="" if state is HealthState.HEALTHY else "one or more checks failed",
            details=details,
        )
