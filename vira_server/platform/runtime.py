"""Platform runtime composition for events, state, scheduling and health."""

from __future__ import annotations

from vira_server.platform import migrations as platform_migrations
from vira_server.platform.database import Database
from vira_server.platform.events import ContractRegistry, EventAuditLog, EventBus
from vira_server.platform.health import HealthReport, HealthService
from vira_server.platform.journal import JournalStore, LifecycleJournal
from vira_server.platform.lifecycle import ComponentSupervisor
from vira_server.platform.metrics import MetricsService
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.registry import ComponentRegistry
from vira_server.platform.scheduler import AsyncScheduler, SchedulerStore
from vira_server.platform.settings import ServerSettings
from vira_server.platform.state import DurableStateStore


class PlatformRuntime:
    def __init__(
        self,
        settings: ServerSettings,
        database: Database | None = None,
    ) -> None:
        self.settings = settings
        self.database = database or Database.from_settings(settings)
        self.ownership = OwnershipRegistry()
        platform_migrations.register_ownership(self.ownership)
        self.registry = ComponentRegistry()
        self.journal = LifecycleJournal(JournalStore(self.database, self.ownership))
        self.components = ComponentSupervisor(self.registry, self.journal)
        self.event_audit = EventAuditLog()
        self.events = EventBus(
            contracts=ContractRegistry(require_contracts=True),
            audit=self.event_audit,
        )
        self.state = DurableStateStore(self.database, self.ownership)
        self.scheduler = AsyncScheduler(
            handler=self._noop_job,
            store=SchedulerStore(self.database, self.ownership),
        )
        self.metrics = MetricsService()
        self.health_service = HealthService(
            self.components,
            self.database,
            state=self.state,
            scheduler=self.scheduler,
            events=self.events,
            metrics=self.metrics,
        )

    async def _noop_job(self, job_id: str, payload: dict) -> None:
        return None

    async def start(self) -> None:
        await self.scheduler.restore()
        await self.components.start_all()

    async def stop(self) -> None:
        self.scheduler.close()
        await self.components.stop_all()

    def health(self) -> HealthReport:
        return self.health_service.report()
