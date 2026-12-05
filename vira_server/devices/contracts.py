"""Device, event, consent and insight contracts."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from vira_server.core.contracts import StrictModel


class Device(StrictModel):
    device_id: str
    user_id: int
    name: str
    platform: str
    app_version: str = ""
    status: str = "active"
    capabilities: tuple[str, ...] = ()
    visibility: str = "private"
    last_seen_at: str = ""


class DeviceEvent(StrictModel):
    event_id: str
    device_id: str
    event_type: str
    schema_version: int = 1
    occurred_at: str
    payload: dict[str, Any] = {}


class DeviceEventInput(StrictModel):
    event_id: str
    device_id: str = ""
    event_type: str
    schema_version: int = 1
    occurred_at: str
    payload: dict[str, Any] = {}

    def to_event(self, device_id: str) -> DeviceEvent:
        return DeviceEvent(
            event_id=self.event_id,
            device_id=device_id,
            event_type=self.event_type,
            schema_version=self.schema_version,
            occurred_at=self.occurred_at,
            payload=self.payload,
        )


class DeviceEventInputBatch(StrictModel):
    events: list[DeviceEventInput] = []


class Consent(StrictModel):
    device_id: str
    event_type: str
    granted: bool
    updated_at: str = ""


class DeviceCommand(StrictModel):
    command_id: str
    device_id: str
    command_type: str
    payload: dict[str, Any] = {}
    status: str = "queued"
    result: str = ""
    created_at: str = ""
    acknowledged_at: str = ""


class InsightSummary(StrictModel):
    device_id: str
    day: str
    focus_minutes: int = 0
    screen_minutes: int = 0
    summary: str = ""
    event_count: int = 0
    top_event_types: tuple[str, ...] = ()


class TrendPoint(StrictModel):
    day: str
    focus_minutes: int = 0
    screen_minutes: int = 0
    event_count: int = 0


class FleetSummary(StrictModel):
    devices: int = 0
    active: int = 0
    revoked: int = 0
    platforms: dict[str, int] = {}
    events_today: int = 0
    last_seen_at: str = ""


class PairingCreateRequest(StrictModel):
    device_name: str = ""
    ttl_seconds: int = 600


class PairingSession(StrictModel):
    pairing_id: str
    user_id: int
    code: str
    expires_at: str
    status: str = "pending"
    qr_payload: str = ""


class PairingClaimRequest(StrictModel):
    code: str
    name: str
    platform: str
    app_version: str = ""
    capabilities: tuple[str, ...] = ()


class DeviceAccessGrant(StrictModel):
    grant_id: str
    device_id: str
    grantee_user_id: int
    role: str = "view"


class DeviceAccessRequest(StrictModel):
    grantee_user_id: int
    role: str = "view"


class DeviceUpdateRequest(StrictModel):
    name: str | None = None
    visibility: str | None = None


class CommandAckRequest(StrictModel):
    status: str = "succeeded"
    result: str = ""


class PushToken(StrictModel):
    token_id: str
    device_id: str
    token: str
    provider: str = "fcm"


class PushTokenRequest(StrictModel):
    token: str
    provider: str = "fcm"


class PushDelivery(StrictModel):
    delivery_id: str
    device_id: str
    title: str
    body: str
    provider: str = ""
    status: str = "queued"
    detail: str = ""


class PushRequest(StrictModel):
    title: str
    body: str
    data: dict[str, str] = {}


class AccessEndpoint(StrictModel):
    provider: str
    available: bool
    url: str = ""
    detail: str = ""


class SensorReading(StrictModel):
    sensor: str
    available: bool = True
    values: dict[str, Any] = {}


class HostSensorSummary(StrictModel):
    readings: list[SensorReading] = []


class DeviceRegisterRequest(StrictModel):
    user_id: int
    name: str
    platform: str
    app_version: str = ""
    capabilities: tuple[str, ...] = ()
    visibility: str = "private"


class DeviceCreateRequest(StrictModel):
    name: str
    platform: str
    app_version: str = ""
    capabilities: tuple[str, ...] = ()
    visibility: str = "private"


class DeviceRegistration(StrictModel):
    device: Device
    credential: str


class DeviceEventBatch(StrictModel):
    events: list[DeviceEvent]


class IngestResult(StrictModel):
    accepted: int = 0
    rejected: int = 0
    reasons: tuple[str, ...] = ()
    rate_limited: int = 0


class ConsentUpdateRequest(StrictModel):
    event_type: str
    granted: bool


class DeviceCommandCreateRequest(StrictModel):
    command_type: str
    payload: dict[str, Any] = {}


class InsightRefreshRequest(StrictModel):
    day: str


class EventSchema(StrictModel):
    event_type: str
    required: tuple[str, ...] = ()
    numeric: tuple[str, ...] = ()


@runtime_checkable
class DeviceService(Protocol):
    def register(self, request: DeviceRegisterRequest) -> Device: ...

    def list_for_user(self, user_id: int) -> list[Device]: ...

    def revoke(self, device_id: str, user_id: int) -> bool: ...


@runtime_checkable
class EventIngestionService(Protocol):
    async def ingest(self, events: list[DeviceEvent]) -> IngestResult: ...


@runtime_checkable
class ConsentService(Protocol):
    def set_consent(self, consent: Consent) -> None: ...

    def list_for_device(self, device_id: str) -> list[Consent]: ...


@runtime_checkable
class InsightService(Protocol):
    def summarize(self, device_id: str, day: str) -> InsightSummary: ...

    def list_daily(self, device_id: str, days: int = 30) -> list[InsightSummary]: ...
