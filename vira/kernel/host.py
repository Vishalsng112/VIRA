"""Application host: composes the supervisor, event plane and platform services.

This replaces the old monolithic kernel. The host owns process lifecycle and
wiring only; modules, sensors and tools run as supervised components or
platform services.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from loguru import logger

from vira.auth import database
from vira.devices import (
    DeviceService,
    EventIngestionService,
    EventPolicy,
    LocalDeviceDispatcher,
    LocalDeviceManager,
)
from vira.devices import store as device_store
from vira.kernel.controller import KernelController
from vira.kernel.events import ContractRegistry, Event, EventBus
from vira.kernel.integration import tool_providers
from vira.kernel.lifecycle import State
from vira.kernel.manifest import Manifest
from vira.kernel.policy import AllowAllEventAuthorizer, KernelPolicy
from vira.kernel.supervisor import ComponentSupervisor
from vira.platform.config import ConfigManager
from vira.platform.context import ContextManager
from vira.platform.metrics import MetricsManager
from vira.platform.outbox import OutboxPublisher
from vira.plugins.manager import PluginManager
from vira.platform.scheduler import Scheduler
from vira.platform.state import StateManager
from vira.security.policy import Principal


class HostSecurity:
    """Small security facade for diagnostics and module dependency checks."""

    def __init__(self) -> None:
        self._deny_rules: set = set()
        self._permissions = {
            "event.publish.*",
            "event.subscribe.*",
            "kernel.component.*",
        }

    def list_permissions(self) -> List[str]:
        return sorted(self._permissions)

    def can_publish_event(self, event_type: str, source: str = "") -> bool:
        return f"event.publish.{event_type}" not in self._deny_rules

    def can_execute_command(self, command_type: str,
                            source: str = "") -> bool:
        return True

    def can_subscribe_event(self, event_type: str) -> bool:
        return True


class HostDispatcher:
    """Single publish path: policy/contracts, durable outbox and metrics."""

    def __init__(self, bus: EventBus, metrics: Optional[MetricsManager] = None,
                 security: Optional[HostSecurity] = None) -> None:
        self.event_bus = bus
        self._metrics = metrics
        self._security = security or HostSecurity()
        self._pipeline = None

    async def publish(self, event: Event) -> int:
        durable = bool(getattr(event, "durable", False))
        if durable:
            database.enqueue_outbox_event(event.dict())
        count = await self.event_bus.publish(event)
        if durable and count:
            database.mark_outbox_published(event.event_id)
        if self._metrics:
            self._metrics.record_event_published(event.type, event.source)
        return count

    async def publish_dict(self, event_type: str, data: Any = None,
                           source: str = "kernel") -> int:
        return await self.publish(Event(type=event_type, data=data,
                                        source=source))


class KernelHost:
    """Process host for VIRA."""

    _sensor_factories: Dict[str, Callable] = {}

    @classmethod
    def register_sensor(cls, name: str, factory: Callable) -> None:
        cls._sensor_factories[name] = factory

    def __init__(self, config_path: Optional[str] = None):
        self.config_manager = ConfigManager(config_path)
        self.security_manager = HostSecurity()
        self.metrics_manager = MetricsManager()
        self.context_manager = ContextManager()
        self.scheduler = Scheduler()
        self.state_manager: Optional[StateManager] = None
        self.event_bus = EventBus(
            contracts=ContractRegistry(require_contracts=False),
            queue_size=10000,
            authorizer=AllowAllEventAuthorizer(),
        )
        self.dispatcher = HostDispatcher(
            self.event_bus, self.metrics_manager, self.security_manager)
        self.outbox_publisher = OutboxPublisher(self.event_bus)
        self.supervisor = ComponentSupervisor()
        self.controller = KernelController(self.supervisor)

        self.plugin_manager: Optional[PluginManager] = None
        self.device_service: Optional[DeviceService] = None
        self.ingestion_service: Optional[EventIngestionService] = None
        self.local_device: Optional[LocalDeviceManager] = None
        self.local_dispatcher: Optional[LocalDeviceDispatcher] = None
        self.agent_service: Optional[Any] = None
        self.tool_service: Optional[Any] = None
        self.memory_service: Optional[Any] = None
        self.knowledge_service: Optional[Any] = None
        self.insights_service: Optional[Any] = None
        self.workflow_service: Optional[Any] = None
        self.job_service: Optional[Any] = None
        self.route_plane: List[Any] = []
        self._tool_provider_ids: List[str] = []

        self._maintenance_task: Optional[asyncio.Task] = None
        self._sensors: List[Any] = []
        self._running = False
        self._state = "INIT"
        self._register_builtin_sensors()

    # ---------------------------------------------------------------- setup
    def _register_builtin_sensors(self) -> None:
        from vira.sensors.filesystem_sensor import FileSystemSensor
        from vira.sensors.hardware_sensor import HardwareSensor
        from vira.sensors.network_sensor import NetworkSensor
        from vira.sensors.process_sensor import ProcessSensor
        from vira.sensors.user_activity_sensor import UserActivitySensor
        from vira.sensors.wayland_idle_sensor import WaylandIdleSensor

        self.register_sensor("hardware_sensor", lambda cfg, eb, disp, mm: HardwareSensor(
            interval=cfg.get("interval", 5.0), event_bus=eb, dispatcher=disp))
        self.register_sensor("process_sensor", lambda cfg, eb, disp, mm: ProcessSensor(
            interval=cfg.get("interval", 10.0), event_bus=eb, dispatcher=disp))
        self.register_sensor("network_sensor", lambda cfg, eb, disp, mm: NetworkSensor(
            interval=cfg.get("interval", 5.0), event_bus=eb, dispatcher=disp))
        self.register_sensor("user_activity_sensor", lambda cfg, eb, disp, mm: UserActivitySensor(
            interval=cfg.get("interval", 10.0), event_bus=eb, dispatcher=disp,
            include_content=cfg.get("include_content", False),
            max_content_chars=cfg.get("max_content_chars", 0)))
        self.register_sensor("wayland_idle_sensor", lambda cfg, eb, disp, mm: WaylandIdleSensor(
            interval=cfg.get("interval", 5.0),
            idle_threshold_seconds=cfg.get("idle_threshold_seconds", 60),
            event_bus=eb, dispatcher=disp))
        self.register_sensor("filesystem_sensor", lambda cfg, eb, disp, mm: FileSystemSensor(
            watch_path=cfg.get("watch_path"), event_bus=eb, dispatcher=disp,
            metrics_manager=mm, recursive=cfg.get("recursive", True),
            event_types=cfg.get("event_types"),
            include_patterns=cfg.get("include_patterns", ["*.pdf", "*.docx", "*.txt", "*.jpg", "*.png"]),
            ignore_patterns=cfg.get("ignore_patterns", [])))

    def _resolve_path(self, value: str) -> str:
        path = Path(str(value))
        if path.is_absolute():
            return str(path)
        return str((self.config_manager.base_dir / path).resolve())

    def _policy(self) -> KernelPolicy:
        return KernelPolicy(
            self.config_manager.get("security.policy", {}) or {},
            default_policy="kernel",
            default_roles=("system",),
        )

    def _register_core_modules(self) -> None:
        from vira.insights.component import insights_component
        from vira.knowledge.component import knowledge_component
        from vira.memory.component import memory_component
        from vira.rag.component import rag_component
        from vira.tooling.service import ToolService

        self.tool_service = ToolService(
            approval_config=self.config_manager.get(
                "security.approvals", {}) or {},
            policy_config=self.config_manager.get(
                "security.policy", {}) or {},
        )
        from vira.agent.service import AgentService

        self.supervisor.register(self.tool_service)
        self.knowledge_service = knowledge_component(
            self.config_manager.get("knowledge", {}) or {})
        self.memory_service = memory_component()
        self.insights_service = insights_component()
        self.supervisor.register(self.knowledge_service)
        self.supervisor.register(self.memory_service)
        self.supervisor.register(self.insights_service)
        self._tool_provider_ids = []
        for provider in tool_providers(self.tool_service.registry):
            self.supervisor.register(provider)
            self._tool_provider_ids.append(provider.manifest.id)

        self.agent_service = AgentService(
            config_manager=self.config_manager,
            supervisor=self.supervisor,
            event_bus=self.event_bus,
            tool_service=self.tool_service,
            memory_service=self.memory_service,
            context_manager=self.context_manager,
        )
        self.supervisor.register(self.agent_service)
        from vira.agent_orchestration.workflow_component import workflow_component
        from vira.jobs.component import job_component

        self.workflow_service = workflow_component(self.agent_service)
        self.job_service = job_component()
        self.supervisor.register(self.workflow_service)
        self.supervisor.register(self.job_service)

        from vira.kernel.system_services import HealthService, LoggerService

        health = HealthService(self.event_bus)
        logger_service = LoggerService(self.event_bus)
        self.supervisor.register(health)
        self.supervisor.register(logger_service)
        self.supervisor.register(rag_component())

    # ----------------------------------------------------------------- boot
    async def boot(self) -> None:
        logger.info("=== VIRA Kernel Booting ===")
        self._state = "LOADING_CONFIG"
        await self.config_manager.initialize()
        database.init_db()
        logger.info("✓ Configuration loaded")

        policy = self._policy()
        self.event_bus._authorizer = policy
        self.dispatcher = HostDispatcher(
            self.event_bus, self.metrics_manager, self.security_manager)
        self.outbox_publisher = OutboxPublisher(self.event_bus)

        checkpoint_dir = self._resolve_path(
            self.config_manager.get("kernel.checkpoint_dir", "./data/checkpoints"))
        self.state_manager = StateManager(checkpoint_dir)

        self._state = "STARTING_PLATFORM"
        await self.event_bus.start()
        await self.state_manager.start()
        await self.scheduler.start()
        await self.metrics_manager.start()
        await self.context_manager.start()

        self._init_device_platform()

        self._state = "LOADING_CORE_MODULES"
        if self.agent_service is None:
            self._register_core_modules()
        # Tools must be ready before the orchestrator loads agents.
        await self.supervisor.start_component("service.tool")
        for provider_id in self._tool_provider_ids:
            await self.supervisor.start_component(provider_id)
        await self.supervisor.start_all(allow_running=True)
        logger.info("✓ Core modules started")

        self._state = "LOADING_PLUGINS"
        plugins_dir = self._resolve_path(
            self.config_manager.get("kernel.plugins_dir", "./vira/plugins"))
        self.plugin_manager = PluginManager(
            plugins_dir, kernel=self, config=self.config_manager)
        await self.plugin_manager.load_plugins()
        logger.info("✓ Plugins loaded")

        self._state = "STARTING_API"
        from vira.api.route_plane import build_route_plane
        self.route_plane = build_route_plane(self)
        for provider in self.route_plane:
            self.supervisor.register(provider)
            try:
                await self.supervisor.start_component(provider.manifest.id)
            except Exception as exc:
                logger.error("Failed to start route provider {}: {}",
                             provider.manifest.id, exc)
        logger.info("✓ API route providers started")

        self._state = "STARTING_SENSORS"
        for sensor_cfg in self.config_manager.get("sensors", []) or []:
            if sensor_cfg.get("enabled", False):
                await self._start_sensor(sensor_cfg)
        for sensor_cfg in self.plugin_manager.pending_sensors():
            await self._start_sensor(sensor_cfg)
        logger.info("✓ Sensors started")

        await self.outbox_publisher.start()
        self._maintenance_task = asyncio.create_task(self._device_maintenance())

        self._state = "RUNNING"
        self._running = True
        logger.info("=== VIRA Kernel Running ===")
        await self.dispatcher.publish(Event(
            type="kernel.ready", data={"state": self._state}, source="kernel"))

    # ------------------------------------------------------------ devices
    def _init_device_platform(self) -> None:
        cfg = self.config_manager.get
        from vira.devices.component import device_component, ingestion_component

        event_policy = EventPolicy.from_config(cfg("devices.event_policy", {}))
        ttl = cfg("devices.credential_ttl_days", 365)
        self.device_service = device_component(
            event_policy, credential_ttl_days=int(ttl) if ttl else None)
        self.ingestion_service = ingestion_component(
            event_policy,
            dispatch=self._dispatch_device_envelope,
            kick_outbox=self.outbox_publisher.publish_pending,
        )
        self.supervisor.register(self.device_service)
        self.supervisor.register(self.ingestion_service)
        self.local_device = LocalDeviceManager(
            display_name=cfg("devices.local.display_name"),
            share_with_all_users=bool(
                cfg("devices.local.share_with_all_users", False)),
        )
        device_id = self.local_device.ensure()
        self.local_dispatcher = LocalDeviceDispatcher(
            self.local_device, self.ingestion_service)
        logger.info("✓ Server registered as endpoint device {}", device_id)

    async def _dispatch_device_envelope(self, envelope: Dict[str, Any]) -> None:
        payload = self.ingestion_service.to_event_dict(envelope)
        event = Event.from_dict(payload)
        await self.event_bus.publish(event)
        self.metrics_manager.record_event_published(event.type, event.source)

    async def _device_maintenance(self) -> None:
        ticks = 0
        while True:
            try:
                await asyncio.to_thread(
                    self.local_device.heartbeat,
                    sorted(s.name for s in self._sensors),
                )
                await asyncio.to_thread(self.local_device.sync_access)
                if ticks % 20 == 0:
                    purged = await asyncio.to_thread(device_store.purge_expired)
                    if purged:
                        logger.info("Purged {} expired device events", purged)
                ticks += 1
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.error("Device maintenance failed: {}", exc)
            await asyncio.sleep(30)

    async def _start_sensor(self, sensor_config: Dict[str, Any]) -> None:
        sensor_name = sensor_config.get("name")
        if not sensor_name:
            logger.error("Sensor config missing 'name'")
            return
        try:
            from vira.kernel.integration import builtin_sensor_component
            component = builtin_sensor_component(
                sensor_config,
                publisher=self.local_dispatcher or self.dispatcher,
            )
            self.supervisor.register(component)
            await self.supervisor.start_component(component.manifest.id)
            if component.sensor is not None:
                self._sensors.append(component.sensor)
            logger.info("Sensor component started: {}", sensor_name)
            return
        except ValueError:
            pass  # plugin-provided sensor
        except Exception as exc:
            logger.error("Failed to start sensor {}: {}", sensor_name, exc)
            return

        factory = self._sensor_factories.get(sensor_name)
        if not factory:
            logger.warning("Unknown sensor: {}", sensor_name)
            return
        try:
            sensor = factory(
                sensor_config, self.event_bus,
                self.local_dispatcher or self.dispatcher,
                self.metrics_manager,
            )
            await sensor.start()
            self._sensors.append(sensor)
            logger.info("Sensor started: {}", sensor_name)
        except Exception as exc:
            logger.error("Failed to start sensor {}: {}", sensor_name, exc)

    # ---------------------------------------------------------------- stop
    async def shutdown(self) -> None:
        logger.info("=== Shutting down VIRA Kernel ===")
        self._running = False
        self._state = "SHUTDOWN"

        if self._maintenance_task:
            self._maintenance_task.cancel()
            try:
                await self._maintenance_task
            except asyncio.CancelledError:
                pass
            self._maintenance_task = None

        for sensor in self._sensors:
            try:
                await sensor.stop()
            except Exception as exc:
                logger.error("Error stopping sensor: {}", exc)
        self._sensors.clear()

        if self.plugin_manager:
            await self.plugin_manager.stop_all()

        try:
            await self.supervisor.stop_all()
        except Exception as exc:
            logger.error("Error stopping components: {}", exc)

        await self.scheduler.stop()
        if self.state_manager:
            await self.state_manager.stop()
        await self.context_manager.stop()
        await self.metrics_manager.stop()
        await self.outbox_publisher.stop()
        await self.event_bus.stop()
        logger.info("=== VIRA Kernel Shutdown Complete ===")

    async def reload(self) -> None:
        await self.shutdown()
        self.supervisor = ComponentSupervisor()
        self.controller = KernelController(self.supervisor)
        self.agent_service = None
        self.workflow_service = None
        self.job_service = None
        self.route_plane = []
        self._state = "INIT"
        await self.boot()

    # -------------------------------------------------------------- status
    def get_state(self) -> str:
        return self._state

    def is_running(self) -> bool:
        return self._running

    async def health_check(self) -> Dict[str, Any]:
        components = self.supervisor.health()
        modules = [
            {"name": cid, **data} for cid, data in components.items()
        ]
        orchestrator_status = None
        if self.agent_service and hasattr(self.agent_service, "get_status"):
            orchestrator_status = await self.agent_service.get_status()
        return {
            "kernel_state": self._state,
            "running": self._running,
            "schema_version": database.schema_version(),
            "services": sorted(self.supervisor.states()),
            "modules": modules,
            "scheduled_tasks": self.scheduler.list_tasks() if self.scheduler else [],
            "event_bus": {
                "subscribers": self.event_bus.subscriber_count,
                "pending_events": self.event_bus.pending_events(),
                "capacity": self.event_bus.max_queue_size,
            },
            "dispatcher": {"pipeline_stages": 0},
            "context_manager": {"size": len(self.context_manager._current_context)},
            "sensors": [sensor.health() for sensor in self._sensors],
            "outbox": database.outbox_counts(),
            "devices": {
                "server_device_id": self.local_device.device_id
                if self.local_device else None,
                "by_status": device_store.health_summary()["by_status"],
            },
            "AgentService": orchestrator_status,
        }
