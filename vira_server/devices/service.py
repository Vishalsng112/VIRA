"""Device, event ingestion, command, pairing, push and insight service."""

from __future__ import annotations

import base64
import io
import json
import secrets

from vira_server.core.contracts import (
    AuthenticationError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from vira_server.devices.access import AccessProviderRegistry
from vira_server.devices.contracts import (
    AccessEndpoint,
    CommandAckRequest,
    Consent,
    Device,
    DeviceAccessGrant,
    DeviceCommand,
    DeviceEvent,
    DeviceRegistration,
    DeviceRegisterRequest,
    FleetSummary,
    HostSensorSummary,
    IngestResult,
    InsightSummary,
    PairingSession,
    PushDelivery,
    PushRequest,
    PushToken,
    TrendPoint,
)
from vira_server.devices.events import EventRateLimiter, validate_event
from vira_server.devices.push import build_push_sender
from vira_server.devices.sensors import HostSensorRegistry
from vira_server.devices.store import DeviceStore
from vira_server.identity.contracts import DevicePrincipal
from vira_server.platform.clock import iso_now, iso_after
from vira_server.platform.settings import ServerSettings


class DeviceService:
    def __init__(
        self,
        store: DeviceStore,
        settings: ServerSettings | None = None,
        push_sender=None,
        rate_limiter: EventRateLimiter | None = None,
        sensors: HostSensorRegistry | None = None,
        access: AccessProviderRegistry | None = None,
    ) -> None:
        self.store = store
        self.settings = settings or ServerSettings()
        self.push = push_sender if push_sender is not None else build_push_sender(self.settings)
        self.rate_limiter = rate_limiter or EventRateLimiter(
            self.settings.device_event_rate_limit_per_minute
        )
        self.sensors = sensors or HostSensorRegistry()
        self.access = access or AccessProviderRegistry(self.settings)
        self.outbox = None

    def register(self, request: DeviceRegisterRequest) -> DeviceRegistration:
        device, credential = self.store.create_device(
            request.user_id,
            request.name,
            request.platform,
            request.app_version,
            request.capabilities,
            request.visibility,
        )
        return DeviceRegistration(device=device, credential=credential)

    def authenticate(self, credential: str | None) -> DevicePrincipal:
        if not credential:
            raise AuthenticationError("device credential required")
        device = self.store.get_by_credential(credential)
        if device is None or device.status != "active":
            raise AuthenticationError("device credential is invalid")
        self.store.touch(device.device_id)
        return DevicePrincipal(
            device_id=device.device_id,
            credential_id=device.device_id,
            scopes=("events:write", "commands:read", "commands:ack"),
            device_status=device.status,
        )

    def list_devices(self, user_id: int) -> list[Device]:
        return self.store.list_for_user(user_id)

    def get_device(self, user_id: int, device_id: str) -> Device:
        return self._owned(user_id, device_id)

    def update_device(
        self,
        user_id: int,
        device_id: str,
        name: str | None = None,
        visibility: str | None = None,
    ) -> Device:
        self._owned(user_id, device_id, write=True)
        if visibility is not None and visibility not in {"private", "shared", "public"}:
            raise ValidationError("visibility must be private, shared or public")
        if name is not None and not name.strip():
            raise ValidationError("device name is required")
        updated = self.store.update_device(device_id, user_id, name, visibility)
        if updated is None:
            raise NotFoundError("device not found")
        return updated

    def revoke(self, user_id: int, device_id: str) -> bool:
        self._owned(user_id, device_id, write=True)
        return self.store.revoke(device_id, user_id)

    def grant_access(
        self,
        user_id: int,
        device_id: str,
        grantee_user_id: int,
        role: str,
    ) -> DeviceAccessGrant:
        device = self._owned(user_id, device_id)
        if device.user_id != user_id:
            raise ForbiddenError("device owner required")
        if role not in {"view", "control"}:
            raise ValidationError("role must be view or control")
        return self.store.add_access_grant(device_id, grantee_user_id, role)

    def list_access(self, user_id: int, device_id: str) -> list[DeviceAccessGrant]:
        self._owned(user_id, device_id)
        return self.store.list_access_grants(device_id)

    def revoke_access(self, user_id: int, device_id: str, grant_id: str) -> bool:
        device = self._owned(user_id, device_id)
        if device.user_id != user_id:
            raise ForbiddenError("device owner required")
        return self.store.delete_access_grant(device_id, grant_id)

    def create_pairing(
        self,
        user_id: int,
        device_name: str = "",
        ttl_seconds: int | None = None,
    ) -> PairingSession:
        ttl = ttl_seconds or self.settings.device_pairing_ttl_seconds
        code = secrets.token_hex(4).upper()
        pairing = self.store.create_pairing(user_id, code, iso_after(ttl))
        payload = self._pairing_payload(code, device_name)
        return pairing.model_copy(update={"qr_payload": self._qr_data_uri(payload)})

    def claim_pairing(
        self,
        code: str,
        name: str,
        platform: str,
        app_version: str = "",
        capabilities: tuple[str, ...] = (),
    ) -> DeviceRegistration:
        pairing = self.store.get_pairing_by_code(code.strip().upper())
        if pairing is None:
            raise NotFoundError("pairing code not found")
        if pairing.expires_at <= iso_now():
            raise ValidationError("pairing code has expired")
        if not self.store.claim_pairing(pairing.pairing_id):
            raise ValidationError("pairing code was already used")
        return self.register(DeviceRegisterRequest(
            user_id=pairing.user_id,
            name=name,
            platform=platform,
            app_version=app_version,
            capabilities=capabilities,
            visibility="shared",
        ))

    def get_pairing(self, user_id: int, pairing_id: str) -> PairingSession:
        pairing = self.store.get_pairing(pairing_id)
        if pairing is None or pairing.user_id != user_id:
            raise NotFoundError("pairing not found")
        payload = self._pairing_payload(pairing.code, "")
        return pairing.model_copy(update={"qr_payload": self._qr_data_uri(payload)})

    def cancel_pairing(self, user_id: int, pairing_id: str) -> bool:
        return self.store.cancel_pairing(pairing_id, user_id)

    def set_consent(self, user_id: int, device_id: str, event_type: str, granted: bool) -> Consent:
        self._owned(user_id, device_id, write=True)
        return self.store.set_consent(device_id, event_type, granted)

    def list_consents(self, user_id: int, device_id: str) -> list[Consent]:
        self._owned(user_id, device_id)
        return self.store.list_consents(device_id)

    def create_command(
        self,
        user_id: int,
        device_id: str,
        command_type: str,
        payload: dict,
    ) -> DeviceCommand:
        self._owned(user_id, device_id, write=True)
        if not command_type.strip():
            raise ValidationError("command type is required")
        return self.store.create_command(device_id, command_type, payload)

    def list_commands(self, user_id: int, device_id: str) -> list[DeviceCommand]:
        self._owned(user_id, device_id)
        return self.store.list_commands(device_id)

    def client_commands(self, device_principal: DevicePrincipal, limit: int = 100) -> list[DeviceCommand]:
        commands = self.store.list_pending_commands(device_principal.device_id, limit)
        for command in commands:
            if command.status == "queued":
                self.store.mark_command_delivered(command.command_id)
        return commands

    def acknowledge_command(
        self,
        device_principal: DevicePrincipal,
        command_id: str,
        request: CommandAckRequest,
    ) -> DeviceCommand:
        command = self.store.get_command(command_id)
        if command is None or command.device_id != device_principal.device_id:
            raise NotFoundError("command not found")
        if request.status not in {"succeeded", "failed", "cancelled"}:
            raise ValidationError("status must be succeeded, failed or cancelled")
        self.store.acknowledge_command(command_id, request.status, request.result)
        updated = self.store.get_command(command_id)
        if updated is None:
            raise NotFoundError("command not found")
        return updated

    def ingest(self, events: list[DeviceEvent]) -> IngestResult:
        if len(events) > self.settings.device_event_batch_limit:
            return IngestResult(
                rejected=len(events),
                reasons=("batch exceeds the configured event limit",),
            )
        accepted = 0
        rejected = 0
        rate_limited = 0
        reasons: list[str] = []
        for event in events:
            device = self.store.get(event.device_id)
            if device is None or device.status != "active":
                rejected += 1
                reasons.append(f"{event.event_id}: unknown or inactive device")
                continue
            if not self.rate_limiter.allow(event.device_id):
                rejected += 1
                rate_limited += 1
                reasons.append(f"{event.event_id}: device event rate limit exceeded")
                continue
            problem = validate_event(event)
            if problem is not None:
                rejected += 1
                reasons.append(problem)
                continue
            consent = self.store.get_consent(event.device_id, event.event_type)
            if consent is None or not consent.granted:
                rejected += 1
                reasons.append(f"{event.event_id}: consent not granted")
                continue
            if self.store.insert_event(event):
                accepted += 1
            else:
                rejected += 1
                reasons.append(f"{event.event_id}: duplicate event")
        result = IngestResult(
            accepted=accepted,
            rejected=rejected,
            reasons=tuple(reasons),
            rate_limited=rate_limited,
        )
        if self.outbox is not None and accepted:
            self.outbox.enqueue("device.events.ingested", {
                "accepted": accepted,
                "rejected": rejected,
            })
        return result

    def refresh_insight(self, user_id: int, device_id: str, day: str) -> InsightSummary:
        self._owned(user_id, device_id)
        events = self.store.events_for_day(device_id, day)
        focus = 0
        screen = 0
        for event in events:
            payload = event.get("payload") or "{}"
            try:
                data = json.loads(payload) if isinstance(payload, str) else payload
            except Exception:
                data = {}
            focus += int(data.get("focus_minutes", 0) or 0)
            screen += int(data.get("screen_minutes", 0) or 0)
        top = self.store.top_event_types(device_id, day, 5)
        insight = InsightSummary(
            device_id=device_id,
            day=day,
            focus_minutes=focus,
            screen_minutes=screen,
            summary=f"{len(events)} events, {focus} focus minutes, {screen} screen minutes",
            event_count=len(events),
            top_event_types=tuple(item["event_type"] for item in top),
        )
        return self.store.upsert_insight(insight)

    def list_insights(self, user_id: int, device_id: str, days: int = 30) -> list[InsightSummary]:
        self._owned(user_id, device_id)
        return self.store.list_insights(device_id, days)

    def trend(self, user_id: int, device_id: str, days: int = 30) -> list[TrendPoint]:
        self._owned(user_id, device_id)
        return self.store.trend(device_id, days)

    def fleet(self, user_id: int) -> FleetSummary:
        devices = self.store.list_for_user(user_id)
        platforms: dict[str, int] = {}
        active = 0
        revoked = 0
        events_today = 0
        last_seen = ""
        today = iso_now()[:10]
        for device in devices:
            platforms[device.platform] = platforms.get(device.platform, 0) + 1
            if device.status == "active":
                active += 1
            if device.status == "revoked":
                revoked += 1
            if device.status == "active":
                events_today += self.store.count_events_for_day(device.device_id, today)
            if device.last_seen_at > last_seen:
                last_seen = device.last_seen_at
        return FleetSummary(
            devices=len(devices),
            active=active,
            revoked=revoked,
            platforms=platforms,
            events_today=events_today,
            last_seen_at=last_seen,
        )

    def host_sensors(self) -> HostSensorSummary:
        return self.sensors.collect()

    def access_endpoints(self) -> list[AccessEndpoint]:
        return self.access.describe()

    def register_push_token(self, user_id: int, device_id: str, token: str, provider: str) -> PushToken:
        self._owned(user_id, device_id, write=True)
        if not token.strip():
            raise ValidationError("push token is required")
        if provider not in {"fcm", "relay"}:
            raise ValidationError("provider must be fcm or relay")
        return self.store.register_push_token(device_id, token, provider)

    def list_push_tokens(self, user_id: int, device_id: str) -> list[PushToken]:
        self._owned(user_id, device_id)
        return self.store.list_push_tokens(device_id)

    def delete_push_token(self, user_id: int, device_id: str, token_id: str) -> bool:
        self._owned(user_id, device_id, write=True)
        return self.store.delete_push_token(device_id, token_id)

    def send_push(self, user_id: int, device_id: str, request: PushRequest) -> PushDelivery:
        self._owned(user_id, device_id, write=True)
        tokens = [item.token for item in self.store.list_push_tokens(device_id)]
        delivery = PushDelivery(
            delivery_id=secrets.token_hex(16),
            device_id=device_id,
            title=request.title,
            body=request.body,
            provider="",
            status="queued",
        )
        if not tokens:
            return self.store.record_delivery(delivery.model_copy(update={
                "status": "no_tokens",
                "detail": "no push tokens are registered for this device",
            }))
        if self.push is None:
            return self.store.record_delivery(delivery.model_copy(update={
                "status": "unconfigured",
                "detail": "no push provider is configured",
            }))
        outcome = self.push.send(tokens, request.title, request.body, request.data)
        status = "sent" if outcome.sent else "failed"
        return self.store.record_delivery(delivery.model_copy(update={
            "provider": outcome.provider,
            "status": status,
            "detail": outcome.detail,
        }))

    def list_deliveries(self, user_id: int, device_id: str, limit: int = 50) -> list[PushDelivery]:
        self._owned(user_id, device_id)
        return self.store.list_deliveries(device_id, limit)

    def export_user_data(self, user_id: int) -> dict:
        return {
            "devices": [device.model_dump() for device in self.list_devices(user_id)],
        }

    def delete_user_data(self, user_id: int) -> dict[str, int]:
        return self.store.delete_user_data(user_id)

    def _owned(self, user_id: int, device_id: str, write: bool = False) -> Device:
        device = self.store.get(device_id)
        if device is None:
            raise NotFoundError("device not found")
        if device.user_id == user_id:
            return device
        grant = self.store.get_access_grant(device_id, user_id)
        if grant is None:
            raise NotFoundError("device not found")
        if write and grant.role != "control":
            raise ForbiddenError("device control access is required")
        return device

    def _pairing_payload(self, code: str, device_name: str) -> str:
        base = self.settings.public_base_url.rstrip("/")
        if base:
            payload = f"{base}/pair?code={code}"
        else:
            payload = f"vira://pair?code={code}"
        if device_name:
            payload = f"{payload}&name={device_name}"
        return payload

    @staticmethod
    def _qr_data_uri(payload: str) -> str:
        import qrcode
        import qrcode.image.svg

        image = qrcode.make(payload, image_factory=qrcode.image.svg.SvgPathImage)
        buffer = io.BytesIO()
        image.save(buffer)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        return f"data:image/svg+xml;base64,{encoded}"
