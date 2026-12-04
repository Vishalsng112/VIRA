"""Device, consent, command and insight HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query

from vira_server.api.dependencies import current_user_dependency
from vira_server.core.contracts import AuthenticationError
from vira_server.devices.contracts import (
    AccessEndpoint,
    CommandAckRequest,
    Consent,
    ConsentUpdateRequest,
    Device,
    DeviceAccessGrant,
    DeviceAccessRequest,
    DeviceCommand,
    DeviceCommandCreateRequest,
    DeviceCreateRequest,
    DeviceEventBatch,
    DeviceRegistration,
    DeviceRegisterRequest,
    DeviceUpdateRequest,
    FleetSummary,
    HostSensorSummary,
    IngestResult,
    InsightRefreshRequest,
    InsightSummary,
    PairingClaimRequest,
    PairingCreateRequest,
    PairingSession,
    PushDelivery,
    PushRequest,
    PushToken,
    PushTokenRequest,
    TrendPoint,
)
from vira_server.devices.service import DeviceService
from vira_server.identity.contracts import DevicePrincipal, UserPrincipal
from vira_server.identity.service import IdentityService


def build_device_router(identity: IdentityService, devices: DeviceService) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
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

    @router.get("/devices/fleet", response_model=FleetSummary)
    def fleet(user: UserPrincipal = Depends(current_user)) -> FleetSummary:
        return devices.fleet(user.user_id)

    @router.get("/devices/sensors/host", response_model=HostSensorSummary)
    def host_sensors(user: UserPrincipal = Depends(current_user)) -> HostSensorSummary:
        return devices.host_sensors()

    @router.get("/devices/access", response_model=list[AccessEndpoint])
    def access_endpoints(user: UserPrincipal = Depends(current_user)) -> list[AccessEndpoint]:
        return devices.access_endpoints()

    @router.post("/devices/pairing", response_model=PairingSession)
    def create_pairing(
        body: PairingCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> PairingSession:
        return devices.create_pairing(user.user_id, body.device_name, body.ttl_seconds)

    @router.post("/devices/pairing/claim", response_model=DeviceRegistration)
    def claim_pairing(body: PairingClaimRequest) -> DeviceRegistration:
        return devices.claim_pairing(
            body.code,
            body.name,
            body.platform,
            body.app_version,
            body.capabilities,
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

    @router.post("/devices", response_model=DeviceRegistration)
    def register(
        body: DeviceCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> DeviceRegistration:
        return devices.register(DeviceRegisterRequest(
            user_id=user.user_id,
            name=body.name,
            platform=body.platform,
            app_version=body.app_version,
            capabilities=body.capabilities,
        ))

    @router.get("/devices", response_model=list[Device])
    def list_devices(user: UserPrincipal = Depends(current_user)) -> list[Device]:
        return devices.list_devices(user.user_id)

    @router.get("/devices/{device_id}", response_model=Device)
    def get_device(
        device_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> Device:
        return devices.get_device(user.user_id, device_id)

    @router.patch("/devices/{device_id}", response_model=Device)
    def update_device(
        device_id: str,
        body: DeviceUpdateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Device:
        return devices.update_device(
            user.user_id, device_id, body.name, body.visibility
        )

    @router.delete("/devices/{device_id}")
    def revoke_device(
        device_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"revoked": devices.revoke(user.user_id, device_id)}

    @router.post("/devices/{device_id}/access", response_model=DeviceAccessGrant)
    def grant_access(
        device_id: str,
        body: DeviceAccessRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> DeviceAccessGrant:
        return devices.grant_access(
            user.user_id, device_id, body.grantee_user_id, body.role
        )

    @router.get("/devices/{device_id}/access", response_model=list[DeviceAccessGrant])
    def list_access(
        device_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[DeviceAccessGrant]:
        return devices.list_access(user.user_id, device_id)

    @router.delete("/devices/{device_id}/access/{grant_id}")
    def revoke_access(
        device_id: str,
        grant_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"revoked": devices.revoke_access(user.user_id, device_id, grant_id)}

    @router.post("/devices/{device_id}/consent", response_model=Consent)
    def set_consent(
        device_id: str,
        body: ConsentUpdateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Consent:
        return devices.set_consent(
            user.user_id, device_id, body.event_type, body.granted
        )

    @router.get("/devices/{device_id}/consent", response_model=list[Consent])
    def list_consent(
        device_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[Consent]:
        return devices.list_consents(user.user_id, device_id)

    @router.post("/devices/{device_id}/commands", response_model=DeviceCommand)
    def create_command(
        device_id: str,
        body: DeviceCommandCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> DeviceCommand:
        return devices.create_command(
            user.user_id, device_id, body.command_type, body.payload
        )

    @router.get("/devices/{device_id}/commands", response_model=list[DeviceCommand])
    def list_commands(
        device_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[DeviceCommand]:
        return devices.list_commands(user.user_id, device_id)

    @router.get("/devices/{device_id}/trend", response_model=list[TrendPoint])
    def trend(
        device_id: str,
        days: int = Query(default=30, ge=1, le=365),
        user: UserPrincipal = Depends(current_user),
    ) -> list[TrendPoint]:
        return devices.trend(user.user_id, device_id, days)

    @router.post("/devices/{device_id}/push-tokens", response_model=PushToken)
    def register_push_token(
        device_id: str,
        body: PushTokenRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> PushToken:
        return devices.register_push_token(
            user.user_id, device_id, body.token, body.provider
        )

    @router.get("/devices/{device_id}/push-tokens", response_model=list[PushToken])
    def list_push_tokens(
        device_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> list[PushToken]:
        return devices.list_push_tokens(user.user_id, device_id)

    @router.delete("/devices/{device_id}/push-tokens/{token_id}")
    def delete_push_token(
        device_id: str,
        token_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        return {"deleted": devices.delete_push_token(
            user.user_id, device_id, token_id
        )}

    @router.post("/devices/{device_id}/push", response_model=PushDelivery)
    def send_push(
        device_id: str,
        body: PushRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> PushDelivery:
        return devices.send_push(user.user_id, device_id, body)

    @router.get("/devices/{device_id}/deliveries", response_model=list[PushDelivery])
    def list_deliveries(
        device_id: str,
        limit: int = Query(default=50, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[PushDelivery]:
        return devices.list_deliveries(user.user_id, device_id, limit)

    @router.get("/devices/{device_id}/insights", response_model=list[InsightSummary])
    def list_insights(
        device_id: str,
        days: int = Query(default=30, ge=1, le=365),
        user: UserPrincipal = Depends(current_user),
    ) -> list[InsightSummary]:
        return devices.list_insights(user.user_id, device_id, days)

    @router.post("/devices/{device_id}/insights/refresh", response_model=InsightSummary)
    def refresh_insights(
        device_id: str,
        body: InsightRefreshRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> InsightSummary:
        return devices.refresh_insight(user.user_id, device_id, body.day)

    @router.get("/client/commands", response_model=list[DeviceCommand])
    def client_commands(
        limit: int = Query(default=100, ge=1, le=200),
        device: DevicePrincipal = Depends(current_device),
    ) -> list[DeviceCommand]:
        return devices.client_commands(device, limit)

    @router.post("/client/commands/{command_id}/ack", response_model=DeviceCommand)
    def acknowledge_command(
        command_id: str,
        body: CommandAckRequest,
        device: DevicePrincipal = Depends(current_device),
    ) -> DeviceCommand:
        return devices.acknowledge_command(device, command_id, body)

    @router.post("/client/events", response_model=IngestResult)
    def ingest_events(
        body: DeviceEventBatch,
        device: DevicePrincipal = Depends(current_device),
    ) -> IngestResult:
        events = []
        for event in body.events:
            events.append(event.model_copy(update={"device_id": device.device_id}))
        return devices.ingest(events)

    return router
