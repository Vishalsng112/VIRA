"""Module factories for the API composition root."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from vira_server.core.contracts import Health, HealthState
from vira_server.agent.runtime import AgentRuntime
from vira_server.agent.service import AgentService
from vira_server.agent.store import AgentStore
from vira_server.devices.service import DeviceService
from vira_server.execution.service import (
    LocalStorage,
    SandboxService,
    WorkspaceService,
    build_storage,
)
from vira_server.execution.store import ExecutionStore
from vira_server.devices.store import DeviceStore
from vira_server.identity.service import IdentityService
from vira_server.integrations.plugins import PluginManager
from vira_server.integrations.provider_config import ProviderConfigService
from vira_server.integrations.providers import LLMRegistry, build_provider_registry
from vira_server.integrations.service import (
    GeneratedArtifactService,
    NotificationService,
    UpdateService,
)
from vira_server.integrations.store import (
    GeneratedArtifactStore,
    LLMUsageStore,
    NotificationStore,
    PluginStore,
    UpdateStore,
)
from vira_server.identity.store import IdentityStore
from vira_server.knowledge.embeddings import VectorIndex, build_embedding_provider
from vira_server.knowledge.reranker import build_reranker
from vira_server.knowledge.service import KnowledgeService
from vira_server.knowledge.store import DocumentStore, KnowledgeStore, MemoryStore
from vira_server.operations.broker import build_broker
from vira_server.operations.maintenance import MaintenanceService
from vira_server.operations.service import (
    AlertService,
    BackupService,
    JobService,
    OutboxService,
)
from vira_server.operations.store import (
    AlertStore,
    BackupStore,
    JobStore,
    OutboxStore,
)
from vira_server.platform.container import DependencyContainer
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.settings import ServerSettings
from vira_server.security.policy import PolicyEngine
from vira_server.security.service import SecurityService
from vira_server.security.store import ApprovalStore, GrantStore, PolicyRuleStore
from vira_server.tools.executor import ToolExecutor
from vira_server.tools.packs import PackServices, build_builtin_catalog, build_builtin_registry
from vira_server.tools.mcp.manager import MCPManager
from vira_server.tools.packs.web import WebService
from vira_server.tools.policy_defaults import read_only_policy_rules
from vira_server.tools.registry import ToolCatalog, ToolRegistryImpl
from vira_server.tools.store import ToolCallStore, ToolEffectStore


def _health(check: Callable[[], object], detail: str = "") -> Health:
    try:
        check()
    except Exception as exc:
        return Health(state=HealthState.FAILED, detail=str(exc))
    return Health(state=HealthState.HEALTHY, detail=detail)


@dataclass(frozen=True)
class IdentityModule:
    store: IdentityStore
    service: IdentityService

    def health(self) -> Health:
        return _health(self.store.count_users)


@dataclass(frozen=True)
class DeviceModule:
    store: DeviceStore
    service: DeviceService

    def health(self) -> Health:
        return _health(lambda: self.service.list_devices(0))


@dataclass(frozen=True)
class ExecutionModule:
    store: ExecutionStore
    workspaces: WorkspaceService
    sandboxes: SandboxService
    storage: LocalStorage

    def health(self) -> Health:
        return _health(lambda: self.workspaces.list_for_user(0))


@dataclass(frozen=True)
class IntegrationModule:
    providers: LLMRegistry
    provider_config: ProviderConfigService
    plugins: PluginStore
    plugin_manager: PluginManager
    generated: GeneratedArtifactStore
    generated_service: GeneratedArtifactService
    notifications: NotificationStore
    notification_service: NotificationService
    updates: UpdateService
    usage: LLMUsageStore

    def health(self) -> Health:
        return _health(self.providers.models)


@dataclass(frozen=True)
class KnowledgeModule:
    store: KnowledgeStore
    memory: MemoryStore
    documents: DocumentStore
    service: KnowledgeService

    def health(self) -> Health:
        return _health(lambda: self.store.count_items(0))


@dataclass(frozen=True)
class AgentModule:
    store: AgentStore
    runtime: AgentRuntime
    service: AgentService

    def health(self) -> Health:
        return _health(self.store.list_definitions)


@dataclass(frozen=True)
class ToolModule:
    registry: ToolRegistryImpl
    catalog: ToolCatalog
    audit: ToolCallStore
    executor: ToolExecutor
    mcp: MCPManager

    def health(self) -> Health:
        return _health(self.catalog.list)


@dataclass(frozen=True)
class OperationsModule:
    jobs: JobService
    outbox: OutboxService
    outbox_store: OutboxStore
    backups: BackupService
    alerts: AlertService
    maintenance: MaintenanceService
    broker: object

    def health(self) -> Health:
        return _health(lambda: self.jobs.list(limit=1))


@dataclass(frozen=True)
class SecurityModule:
    engine: PolicyEngine
    approvals: ApprovalStore
    grants: GrantStore
    service: SecurityService

    def health(self) -> Health:
        return _health(self.service.engine_rules)


def build_identity_module(container: DependencyContainer) -> IdentityModule:
    database: Database = container.resolve("database")
    registry: OwnershipRegistry = container.resolve("ownership")
    store = IdentityStore(database, registry)
    settings = container.resolve("settings")
    return IdentityModule(
        store=store,
        service=IdentityService(
            store,
            cookie_secure=bool(getattr(settings, "auth_cookie_secure", False)),
            cookie_samesite=str(getattr(settings, "auth_cookie_samesite", "lax")),
        ),
    )


def build_device_module(container: DependencyContainer) -> DeviceModule:
    database: Database = container.resolve("database")
    registry: OwnershipRegistry = container.resolve("ownership")
    store = DeviceStore(database, registry)
    settings = container.resolve("settings")
    return DeviceModule(
        store=store,
        service=DeviceService(store, settings),
    )


def build_knowledge_module(container: DependencyContainer) -> KnowledgeModule:
    database: Database = container.resolve("database")
    registry: OwnershipRegistry = container.resolve("ownership")
    settings = container.resolve("settings")
    vectors = VectorIndex(
        database,
        registry,
        build_embedding_provider(settings),
    )
    store = KnowledgeStore(database, registry, vectors)
    memory = MemoryStore(database, registry, vectors)
    documents = DocumentStore(
        database,
        registry,
        vectors,
        chunk_tokens=settings.knowledge.chunk_tokens,
        chunk_overlap_tokens=settings.knowledge.chunk_overlap_tokens,
    )
    return KnowledgeModule(
        store=store,
        memory=memory,
        documents=documents,
        service=KnowledgeService(
            store, memory, documents, settings, build_reranker(settings)),
    )


def build_execution_module(container: DependencyContainer) -> ExecutionModule:
    database: Database = container.resolve("database")
    registry: OwnershipRegistry = container.resolve("ownership")
    settings = container.resolve("settings")
    store = ExecutionStore(database, registry)
    workspaces = WorkspaceService(store, settings)
    sandboxes = SandboxService(store, workspaces, settings)
    return ExecutionModule(
        store=store,
        workspaces=workspaces,
        sandboxes=sandboxes,
        storage=build_storage(store, settings),
    )


def build_integration_module(container: DependencyContainer) -> IntegrationModule:
    database: Database = container.resolve("database")
    registry: OwnershipRegistry = container.resolve("ownership")
    settings = container.resolve("settings")
    tools = container.resolve("module.tools")
    usage = LLMUsageStore(database, registry)
    providers = build_provider_registry(settings, usage)
    plugins = PluginStore(database, registry)
    plugin_manager = PluginManager(plugins, tools.registry)
    generated = GeneratedArtifactStore(database, registry)
    notifications = NotificationStore(database, registry)
    return IntegrationModule(
        providers=providers,
        provider_config=ProviderConfigService(settings, providers),
        plugins=plugins,
        plugin_manager=plugin_manager,
        generated=generated,
        generated_service=GeneratedArtifactService(generated, tools.executor),
        notifications=notifications,
        notification_service=NotificationService(notifications, settings),
        updates=UpdateService(UpdateStore(database, registry), settings),
        usage=usage,
    )


def build_agent_module(container: DependencyContainer) -> AgentModule:
    database: Database = container.resolve("database")
    registry: OwnershipRegistry = container.resolve("ownership")
    tools: ToolModule = container.resolve("module.tools")
    integrations: IntegrationModule = container.resolve("module.integrations")
    knowledge = container.resolve("module.knowledge")
    platform = container.resolve("platform")
    settings = container.resolve("settings")
    store = AgentStore(database, registry)
    runtime = AgentRuntime(
        store,
        tools.executor,
        provider=integrations.providers,
        metrics=platform.metrics,
        knowledge=knowledge.service,
        settings=settings,
    )
    return AgentModule(
        store=store,
        runtime=runtime,
        service=AgentService(store, runtime, settings),
    )


def build_tool_module(container: DependencyContainer) -> ToolModule:
    database: Database = container.resolve("database")
    registry: OwnershipRegistry = container.resolve("ownership")
    security: SecurityModule = container.resolve("module.security")
    platform = container.resolve("platform")
    settings = container.resolve("settings")
    knowledge_module = container.resolve("module.knowledge")
    execution_module = container.resolve("module.execution")
    device_module = container.resolve("module.devices")
    services = PackServices(
        settings=settings,
        workspaces=execution_module.workspaces,
        sandboxes=execution_module.sandboxes,
        knowledge=knowledge_module.service,
        devices=device_module.service,
        database=database,
        web=WebService(settings),
    )
    audit = ToolCallStore(database, registry)
    effects = ToolEffectStore(database, registry)
    tools = build_builtin_registry(services)
    return ToolModule(
        registry=tools,
        catalog=build_builtin_catalog(tools),
        audit=audit,
        executor=ToolExecutor(
            tools,
            security.service,
            audit,
            platform.metrics,
            timeout_seconds=settings.tool_timeout_seconds,
            effects=effects,
        ),
        mcp=MCPManager(database, registry, tools, settings),
    )


def build_operations_module(container: DependencyContainer) -> OperationsModule:
    database: Database = container.resolve("database")
    registry: OwnershipRegistry = container.resolve("ownership")
    settings = container.resolve("settings")
    platform = container.resolve("platform")
    identity = container.resolve("module.identity")
    agent = container.resolve("module.agent")
    knowledge = container.resolve("module.knowledge")
    devices = container.resolve("module.devices")
    integrations = container.resolve("module.integrations")
    job_store = JobStore(database, registry)
    outbox_store = OutboxStore(database, registry)
    backup_store = BackupStore(database, registry)
    alert_store = AlertStore(database, registry)
    jobs = JobService(job_store)

    async def purge_sessions(payload: dict) -> None:
        identity.service.purge_expired_sessions()

    async def run_due_schedules(payload: dict) -> None:
        await agent.service.run_due_schedules()

    jobs.register("identity.purge_sessions", purge_sessions)
    jobs.register("agent.run_due_schedules", run_due_schedules)
    outbox = OutboxService(outbox_store, platform.events)
    backups = BackupService(backup_store, settings)
    alerts = AlertService(
        job_store,
        outbox_store,
        alert_store,
        settings,
        backups,
        integrations.notifications,
        identity.store,
        platform.metrics,
    )
    maintenance = MaintenanceService(
        job_store,
        outbox_store,
        backups,
        alerts,
        knowledge.service,
        devices.service,
        identity.store,
        settings,
    )
    maintenance.register(jobs)
    broker = build_broker(settings, jobs)
    for service in (
        agent.service,
        knowledge.service,
        devices.service,
        identity.service,
    ):
        service.outbox = outbox
    return OperationsModule(
        jobs=jobs,
        outbox=outbox,
        outbox_store=outbox_store,
        backups=backups,
        alerts=alerts,
        maintenance=maintenance,
        broker=broker,
    )


def build_security_module(container: DependencyContainer) -> SecurityModule:
    database: Database = container.resolve("database")
    registry: OwnershipRegistry = container.resolve("ownership")
    settings: ServerSettings = container.resolve("settings")
    engine = PolicyEngine(read_only_policy_rules())
    approvals = ApprovalStore(database, registry)
    grants = GrantStore(database, registry)
    rules = PolicyRuleStore(database, registry)
    service = SecurityService(
        engine,
        approvals,
        grants,
        rules,
        approval_ttl_seconds=settings.approval_ttl_seconds,
    )
    return SecurityModule(
        engine=engine,
        approvals=approvals,
        grants=grants,
        service=service,
    )
