"""Expose existing sensors through the component contract."""
from __future__ import annotations

import inspect
from typing import Any, Callable, Iterable, Mapping, Optional, Tuple

from vira.core.component import ComponentContext, Health
from vira.platform.events import ContractRegistry, EventContract
from vira.core.component_manifest import Manifest
from vira.devices.sensors.base_sensor import BaseSensor

SensorFactory = Callable[[Mapping[str, Any], Any], BaseSensor]


def sensor_manifest(name: str, event_types: Iterable[str], *,
                    component_id: Optional[str] = None,
                    version: str = "1.0.0",
                    config_schema: Optional[Mapping[str, Any]] = None) -> Manifest:
    events = tuple(dict.fromkeys(str(item) for item in event_types))
    for event_type in events:
        if "." not in event_type:
            raise ValueError(f"event type must be qualified: {event_type!r}")
    identifier = component_id or f"sensor.{name}"
    return Manifest(
        id=identifier,
        kind="sensor",
        version=version,
        provides=(f"sensor.{name}",),
        permissions=("sensor.read",),
        config_schema=dict(config_schema or {}),
        produces_events=events,
    )


class SensorComponent:
    """Run one sensor under the supervisor.

    The sensor keeps its own polling/watchdog loop and publishes through the
    component event port.
    """

    def __init__(self, manifest: Manifest, factory: SensorFactory, *,
                 contracts: Optional[ContractRegistry] = None,
                 config: Optional[Mapping[str, Any]] = None,
                 publisher: Any = None) -> None:
        self.manifest = manifest
        self._factory = factory
        self._contracts = contracts
        self._config = dict(config or {})
        self._publisher = publisher
        self._sensor: Optional[BaseSensor] = None
        self._health = Health.unknown
        self._register_contracts()

    @property
    def sensor(self) -> Optional[BaseSensor]:
        return self._sensor

    def _register_contracts(self) -> None:
        if self._contracts is None:
            return
        for event_type in self.manifest.produces_events:
            if not self._contracts.supports(event_type, 1):
                self._contracts.register(EventContract(event_type))

    async def validate(self) -> None:
        self.manifest.validate()
        if not callable(self._factory):
            raise TypeError(f"{self.manifest.id}: factory must be callable")

    async def start(self, ctx: ComponentContext) -> None:
        publisher = self._publisher or ctx.events
        if publisher is None:
            raise RuntimeError(f"{self.manifest.id}: no event port")
        self._register_contracts()
        sensor = self._factory(dict(self._config or ctx.config), publisher)
        if sensor is None:
            raise RuntimeError(f"{self.manifest.id}: factory returned no sensor")
        try:
            await sensor.start()
        except Exception:
            try:
                await sensor.stop()
            except Exception:
                pass
            raise
        self._sensor = sensor
        self._health = Health.healthy()

    async def drain(self, deadline_seconds: float) -> None:
        sensor = self._sensor
        drain = getattr(sensor, "drain", None) if sensor is not None else None
        if callable(drain):
            result = drain(deadline_seconds)
            if inspect.isawaitable(result):
                await result

    async def stop(self) -> None:
        sensor, self._sensor = self._sensor, None
        if sensor is not None:
            await sensor.stop()
        self._health = Health.unknown

    def health(self) -> Health:
        sensor = self._sensor
        if sensor is None:
            return Health.degraded("not started")
        try:
            report = sensor.health()
            if inspect.isawaitable(report):
                return Health.degraded("sensor health must be synchronous")
        except Exception as exc:
            return Health.failed(str(exc))
        if not isinstance(report, dict):
            return Health.healthy()
        if report.get("last_error"):
            return Health.degraded(str(report["last_error"]))
        if not bool(report.get("running", True)):
            return Health.degraded("sensor not running")
        return Health.healthy()


def builtin_sensor_component(config: Mapping[str, Any],
                             *, contracts: Optional[ContractRegistry] = None,
                             version: str = "1.0.0",
                             publisher: Any = None) -> SensorComponent:
    """Build a supervised component for one configured built-in sensor."""
    name = str(config.get("name") or "")

    if name == "hardware_sensor":
        from vira.devices.sensors.hardware_sensor import HardwareSensor

        def factory(cfg, publisher):
            return HardwareSensor(
                interval=cfg.get("interval", 5.0), publisher=publisher)
        events = ("sensor.hardware.state",)
    elif name == "process_sensor":
        from vira.devices.sensors.process_sensor import ProcessSensor

        def factory(cfg, publisher):
            return ProcessSensor(
                interval=cfg.get("interval", 10.0), publisher=publisher)
        events = ("sensor.process.state",)
    elif name == "network_sensor":
        from vira.devices.sensors.network_sensor import NetworkSensor

        def factory(cfg, publisher):
            return NetworkSensor(
                interval=cfg.get("interval", 5.0), publisher=publisher)
        events = ("sensor.network.state",)
    elif name == "user_activity_sensor":
        from vira.devices.sensors.user_activity_sensor import UserActivitySensor

        def factory(cfg, publisher):
            return UserActivitySensor(
                interval=cfg.get("interval", 2.0), publisher=publisher,
                storage_dir=cfg.get("storage_dir", "data/user_activity"),
                include_content=cfg.get("include_content", False),
                max_content_chars=cfg.get("max_content_chars", 0))
        events = ("sensor.clipboard.changed",)
    elif name == "wayland_idle_sensor":
        from vira.devices.sensors.wayland_idle_sensor import WaylandIdleSensor

        def factory(cfg, publisher):
            return WaylandIdleSensor(
                interval=cfg.get("interval", 5.0),
                idle_threshold_seconds=cfg.get("idle_threshold_seconds", 60),
                publisher=publisher)
        events = ("sensor.session.state",)
    elif name == "filesystem_sensor":
        from vira.devices.sensors.filesystem_sensor import FileSystemSensor

        def factory(cfg, publisher):
            return FileSystemSensor(
                watch_path=cfg.get("watch_path"), publisher=publisher,
                recursive=cfg.get("recursive", True),
                event_types=cfg.get("event_types"),
                include_patterns=cfg.get("include_patterns"),
                ignore_patterns=cfg.get("ignore_patterns"),
                debounce_seconds=cfg.get("debounce_seconds", 0.3))
        events = ("file.created", "file.modified", "file.deleted", "file.moved")
    else:
        raise ValueError(f"unknown built-in sensor: {name!r}")

    config = {**config}
    return SensorComponent(
        sensor_manifest(name, events, version=version,
                        config_schema=dict(config)),
        factory,
        contracts=contracts,
        config=config,
        publisher=publisher,
    )


def builtin_sensor_components(configs: Iterable[Mapping[str, Any]],
                              *, contracts: Optional[ContractRegistry] = None
                              ) -> list[SensorComponent]:
    return [builtin_sensor_component(config, contracts=contracts)
            for config in configs if config.get("enabled", False)]


def sensor_component(config: Mapping[str, Any], *,
                     contracts: Optional[ContractRegistry] = None,
                     version: str = "1.0.0", publisher: Any = None) -> SensorComponent:
    """Build a supervised component for a built-in or plugin sensor."""
    factory = config.get("factory")
    if callable(factory):
        name = str(config.get("name") or "plugin_sensor")
        event_types = tuple(config.get("event_types") or (f"{name}.event",))
        return SensorComponent(
            sensor_manifest(name, event_types, version=version),
            factory,
            contracts=contracts,
            config=dict(config.get("factory_config") or {}),
            publisher=publisher,
        )
    return builtin_sensor_component(
        config, contracts=contracts, version=version, publisher=publisher)
