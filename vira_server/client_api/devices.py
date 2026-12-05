"""Device, consent, command, insight and pairing routes for the client application."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query

from vira_server.api.dependencies import current_user_dependency
from vira_server.client_api.contracts import (
    ClientEventBatch,
    CommandAck,
    Consent,
    Device,
    DeviceCommand,
    DeviceCommandBody,
    DeviceConsentBody,
    DeviceRegistration,
    DeviceUpdateBody,
    InsightSummary,
    Page,
    PairingClaim,
    PairingCreate,
    PairingSession,
    TrendPoint,
)
from vira_server.client_api.pagination import paginate
from vira_server.core.contracts import AuthenticationError
from vira_server.devices.contracts import (
    CommandAckRequest,
    DeviceEvent,
    DeviceEventBatch,
    IngestResult,
)
from vira_server.devices.service import DeviceService
from vira_server.identity.contracts import DevicePrincipal, UserPrincipal
from vira_server.identity.service import IdentityService


def build_device_router(
    identity: IdentityService,
    devices: DeviceService,
) -> APIRouter:
    router = APIRouter(prefix="/app/v1")
    current_user = current_user_dependency(identity)

    def current_device(
        authorization: str = Header(default=""),
        x_device_credential: str = Header(default=""),
    ) -> DevicePrincipal:
        token = x_device_credential
        if not token and authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        if not token:
            raise AuthenticationError("device credential required")
        return devices.authenticate(token)

    @router.get("/devices", response_model=Page[Device])
    def list_devices(
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[Device]:
        items = devices.list_devices(user.user_id)
        window, next_cursor = paginate(items, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.post("/devices/pairing", response_model=PairingSession)
    def create_pairing(
        body: PairingCreate,
        user: UserPrincipal = Depends(current_user),
    ) -> PairingSession:
        return devices.create_pairing(
            user.user_id, body.device_name, body.ttl_seconds)

    @router.post("/devices/pairing/claim", response_model=DeviceRegistration)
    def claim_pairing(body: PairingClaim) -> DeviceRegistration:
        return devices.claim_pairing(
            body.code,
            body.name,
            body.platform,
            body.app_version,
            tuple(body.capabilities),
        )

    @router.get("/devices/pairing/{pairing_id}", response_model=PairingSession)
    def get_pairing(
        pairing_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> PairingSession:
        return devices.get_pairing(user.user_id, pairing_id)

    @router.delete("/devices/pairing/{pairing_id}")
    def cancel_pairing(
        pairing_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"cancelled": devices.cancel_pairing(user.user_id, pairing_id)}

    @router.get("/devices/{device_id}", response_model=Device)
    def get_device(
        device_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> Device:
        return devices.get_device(user.user_id, device_id)

    @router.patch("/devices/{device_id}", response_model=Device)
    def update_device(
        device_id: str,
        body: DeviceUpdateBody,
        user: UserPrincipal = Depends(current_user),
    ) -> Device:
        return devices.update_device(
            user.user_id, device_id, body.name, body.visibility)

    @router.delete("/devices/{device_id}")
    def revoke_device(
        device_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"revoked": devices.revoke(user.user_id, device_id)}

    @router.get("/devices/{device_id}/insights", response_model=Page[InsightSummary])
    def list_insights(
        device_id: str,
        days: int = Query(default=30, ge=1, le=365),
        cursor: str | None = Query(default=None),
        limit: int = Query(default=30, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[InsightSummary]:
        items = devices.list_insights(user.user_id, device_id, days)
        window, next_cursor = paginate(items, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.get("/devices/{device_id}/trend", response_model=Page[TrendPoint])
    def trend(
        device_id: str,
        days: int = Query(default=30, ge=1, le=365),
        cursor: str | None = Query(default=None),
        limit: int = Query(default=90, ge=1, le=365),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[TrendPoint]:
        items = devices.trend(user.user_id, device_id, days)
        window, next_cursor = paginate(items, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.get("/devices/{device_id}/consent", response_model=Page[Consent])
    def list_consent(
        device_id: str,
        cursor: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[Consent]:
        items = devices.list_consents(user.user_id, device_id)
        window, next_cursor = paginate(items, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.post("/devices/{device_id}/consent", response_model=Consent)
    def set_consent(
        device_id: str,
        body: DeviceConsentBody,
        user: UserPrincipal = Depends(current_user),
    ) -> Consent:
        return devices.set_consent(
            user.user_id, device_id, body.event_type, body.granted)

    @router.get("/devices/{device_id}/commands", response_model=Page[DeviceCommand])
    def list_commands(
        device_id: str,
        cursor: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> Page[DeviceCommand]:
        items = devices.list_commands(user.user_id, device_id)
        window, next_cursor = paginate(items, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.post("/devices/{device_id}/commands", response_model=DeviceCommand)
    def create_command(
        device_id: str,
        body: DeviceCommandBody,
        user: UserPrincipal = Depends(current_user),
    ) -> DeviceCommand:
        return devices.create_command(
            user.user_id, device_id, body.command_type, body.payload)

    @router.post("/client/events", response_model=IngestResult)
    def ingest_events(
        body: ClientEventBatch,
        principal: DevicePrincipal = Depends(current_device),
    ) -> IngestResult:
        events = [
            DeviceEvent(
                event_id=item.event_id,
                device_id=principal.device_id,
                event_type=item.event_type,
                schema_version=item.schema_version,
                occurred_at=item.occurred_at,
                payload=item.payload,
            )
            for item in body.events
        ]
        return devices.ingest(events)

    @router.get("/client/commands", response_model=Page[DeviceCommand])
    def client_commands(
        cursor: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=100),
        principal: DevicePrincipal = Depends(current_device),
    ) -> Page[DeviceCommand]:
        items = devices.client_commands(principal, limit=100)
        window, next_cursor = paginate(items, cursor, limit)
        return Page(items=window, next_cursor=next_cursor)

    @router.post("/client/commands/{command_id}/ack", response_model=DeviceCommand)
    def acknowledge_command(
        command_id: str,
        body: CommandAck,
        principal: DevicePrincipal = Depends(current_device),
    ) -> DeviceCommand:
        return devices.acknowledge_command(
            principal,
            command_id,
            CommandAckRequest(status=body.status, result=body.result),
        )

    return router
