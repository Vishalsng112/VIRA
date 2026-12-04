"""Device, event, consent, command and insight persistence."""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import datetime, timezone

from vira_server.devices.contracts import (
    Consent,
    Device,
    DeviceAccessGrant,
    DeviceCommand,
    DeviceEvent,
    InsightSummary,
    PairingSession,
    PushDelivery,
    PushToken,
    TrendPoint,
)
from vira_server.platform.clock import iso_now
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope

MODULE = "devices"
TABLES = (
    "devices",
    "device_events",
    "device_consents",
    "device_commands",
    "push_tokens",
    "insight_rollups",
)


def _json(value) -> str:
    return json.dumps(value, default=str)


def _load(value: str) -> dict:
    try:
        loaded = json.loads(value or "{}")
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _load_list(value: str) -> list:
    try:
        loaded = json.loads(value or "[]")
    except json.JSONDecodeError:
        return []
    return loaded if isinstance(loaded, list) else []


def credential_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class DeviceStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def create_device(
        self,
        user_id: int,
        name: str,
        platform: str,
        app_version: str = "",
        capabilities: tuple[str, ...] = (),
        visibility: str = "private",
    ) -> tuple[Device, str]:
        device_id = str(uuid.uuid4())
        credential_id = str(uuid.uuid4())
        credential = secrets.token_urlsafe(32)
        device = Device(
            device_id=device_id,
            user_id=user_id,
            name=name,
            platform=platform,
            app_version=app_version,
            capabilities=capabilities,
            visibility=visibility,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO devices
                    (device_id, user_id, name, platform, app_version, status,
                     capabilities, credential_id, credential_hash, created_at,
                     last_seen_at, visibility)
                VALUES (?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, '', ?)
                """,
                (
                    device.device_id,
                    device.user_id,
                    device.name,
                    device.platform,
                    device.app_version,
                    _json(list(device.capabilities)),
                    credential_id,
                    credential_hash(credential),
                    iso_now(),
                    visibility,
                ),
            )
        return device, credential

    def get(self, device_id: str) -> Device | None:
        row = self.scope.fetchone(
            "SELECT * FROM devices WHERE device_id = ?",
            (device_id,),
        )
        return self._device(row) if row else None

    def get_by_credential(self, credential: str) -> Device | None:
        row = self.scope.fetchone(
            "SELECT * FROM devices WHERE credential_hash = ?",
            (credential_hash(credential),),
        )
        return self._device(row) if row else None

    def list_for_user(self, user_id: int, limit: int = 100) -> list[Device]:
        rows = self.scope.fetchall(
            "SELECT * FROM devices WHERE user_id = ? ORDER BY created_at LIMIT ?",
            (user_id, max(1, min(int(limit), 200))),
        )
        devices = [self._device(row) for row in rows]
        known = {device.device_id for device in devices}
        granted_ids = [
            row["device_id"]
            for row in self.scope.fetchall(
                "SELECT device_id FROM device_access_grants WHERE grantee_user_id = ?",
                (user_id,),
            )
        ]
        for device_id in granted_ids:
            if device_id in known:
                continue
            row = self.scope.fetchone(
                "SELECT * FROM devices WHERE device_id = ?",
                (device_id,),
            )
            if row is not None:
                devices.append(self._device(row))
        return devices

    def update_device(
        self,
        device_id: str,
        user_id: int,
        name: str | None = None,
        visibility: str | None = None,
    ) -> Device | None:
        fields = []
        params = []
        if name is not None:
            fields.append("name = ?")
            params.append(name)
        if visibility is not None:
            fields.append("visibility = ?")
            params.append(visibility)
        if not fields:
            return self.get(device_id)
        params.extend([device_id, user_id])
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                f"UPDATE devices SET {', '.join(fields)} WHERE device_id = ? AND user_id = ?",
                tuple(params),
            )
            if cursor.rowcount != 1:
                return None
        row = self.scope.fetchone(
            "SELECT * FROM devices WHERE device_id = ?",
            (device_id,),
        )
        return self._device(row) if row else None

    def add_access_grant(self, device_id: str, grantee_user_id: int, role: str) -> DeviceAccessGrant:
        grant = DeviceAccessGrant(
            grant_id=str(uuid.uuid4()),
            device_id=device_id,
            grantee_user_id=grantee_user_id,
            role=role,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                "DELETE FROM device_access_grants WHERE device_id = ? AND grantee_user_id = ?",
                (device_id, grantee_user_id),
            )
            connection.execute(
                """
                INSERT INTO device_access_grants
                    (grant_id, device_id, grantee_user_id, role, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (grant.grant_id, device_id, grantee_user_id, role, iso_now()),
            )
        return grant

    def list_access_grants(self, device_id: str) -> list[DeviceAccessGrant]:
        rows = self.scope.fetchall(
            "SELECT * FROM device_access_grants WHERE device_id = ? ORDER BY created_at",
            (device_id,),
        )
        return [
            DeviceAccessGrant(
                grant_id=row["grant_id"],
                device_id=row["device_id"],
                grantee_user_id=int(row["grantee_user_id"]),
                role=row["role"],
            )
            for row in rows
        ]

    def get_access_grant(self, device_id: str, user_id: int) -> DeviceAccessGrant | None:
        row = self.scope.fetchone(
            "SELECT * FROM device_access_grants WHERE device_id = ? AND grantee_user_id = ?",
            (device_id, user_id),
        )
        if row is None:
            return None
        return DeviceAccessGrant(
            grant_id=row["grant_id"],
            device_id=row["device_id"],
            grantee_user_id=int(row["grantee_user_id"]),
            role=row["role"],
        )

    def delete_access_grant(self, device_id: str, grant_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM device_access_grants WHERE device_id = ? AND grant_id = ?",
                (device_id, grant_id),
            )
            return cursor.rowcount == 1

    def create_pairing(self, user_id: int, code: str, expires_at: str) -> PairingSession:
        pairing = PairingSession(
            pairing_id=str(uuid.uuid4()),
            user_id=user_id,
            code=code,
            expires_at=expires_at,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO device_pairings
                    (pairing_id, user_id, code, status, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (pairing.pairing_id, user_id, code, "pending", iso_now(), expires_at),
            )
        return pairing

    def get_pairing(self, pairing_id: str) -> PairingSession | None:
        row = self.scope.fetchone(
            "SELECT * FROM device_pairings WHERE pairing_id = ?",
            (pairing_id,),
        )
        return self._pairing(row) if row else None

    def get_pairing_by_code(self, code: str) -> PairingSession | None:
        row = self.scope.fetchone(
            "SELECT * FROM device_pairings WHERE code = ? AND status = 'pending'",
            (code,),
        )
        return self._pairing(row) if row else None

    def claim_pairing(self, pairing_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE device_pairings SET status = 'claimed' WHERE pairing_id = ? AND status = 'pending'",
                (pairing_id,),
            )
            return cursor.rowcount == 1

    def cancel_pairing(self, pairing_id: str, user_id: int) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE device_pairings SET status = 'cancelled' "
                "WHERE pairing_id = ? AND user_id = ? AND status = 'pending'",
                (pairing_id, user_id),
            )
            return cursor.rowcount == 1

    def revoke(self, device_id: str, user_id: int) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE devices SET status = 'revoked' WHERE device_id = ? AND user_id = ?",
                (device_id, user_id),
            )
            return cursor.rowcount == 1

    def touch(self, device_id: str) -> None:
        with self.scope.transaction() as connection:
            connection.execute(
                "UPDATE devices SET last_seen_at = ? WHERE device_id = ?",
                (iso_now(), device_id),
            )

    def set_consent(self, device_id: str, event_type: str, granted: bool) -> Consent:
        updated_at = iso_now()
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO device_consents
                    (device_id, event_type, granted, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (device_id, event_type)
                DO UPDATE SET granted = excluded.granted,
                              updated_at = excluded.updated_at
                """,
                (device_id, event_type, int(granted), updated_at),
            )
        return Consent(
            device_id=device_id,
            event_type=event_type,
            granted=granted,
            updated_at=updated_at,
        )

    def get_consent(self, device_id: str, event_type: str) -> Consent | None:
        row = self.scope.fetchone(
            "SELECT * FROM device_consents WHERE device_id = ? AND event_type = ?",
            (device_id, event_type),
        )
        if row is None:
            return None
        return Consent(
            device_id=row["device_id"],
            event_type=row["event_type"],
            granted=bool(row["granted"]),
            updated_at=row["updated_at"],
        )

    def list_consents(self, device_id: str) -> list[Consent]:
        rows = self.scope.fetchall(
            "SELECT * FROM device_consents WHERE device_id = ? ORDER BY event_type",
            (device_id,),
        )
        return [
            Consent(
                device_id=row["device_id"],
                event_type=row["event_type"],
                granted=bool(row["granted"]),
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def insert_event(self, event: DeviceEvent) -> bool:
        with self.scope.transaction() as connection:
            try:
                connection.execute(
                    """
                    INSERT INTO device_events
                        (event_id, device_id, event_type, schema_version,
                         occurred_at, received_at, payload)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event.event_id,
                        event.device_id,
                        event.event_type,
                        event.schema_version,
                        event.occurred_at,
                        iso_now(),
                        _json(event.payload),
                    ),
                )
            except Exception:
                return False
            return True

    def create_command(
        self,
        device_id: str,
        command_type: str,
        payload: dict,
    ) -> DeviceCommand:
        now = iso_now()
        command = DeviceCommand(
            command_id=str(uuid.uuid4()),
            device_id=device_id,
            command_type=command_type,
            payload=payload,
            status="queued",
            created_at=now,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO device_commands
                    (command_id, device_id, command_type, payload, status,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    command.command_id,
                    command.device_id,
                    command.command_type,
                    _json(command.payload),
                    command.status,
                    now,
                    now,
                ),
            )
        return command

    def get_command(self, command_id: str) -> DeviceCommand | None:
        row = self.scope.fetchone(
            "SELECT * FROM device_commands WHERE command_id = ?",
            (command_id,),
        )
        return self._command(row) if row else None

    def list_pending_commands(self, device_id: str, limit: int = 100) -> list[DeviceCommand]:
        rows = self.scope.fetchall(
            "SELECT * FROM device_commands WHERE device_id = ? AND status IN ('queued', 'delivered') "
            "ORDER BY created_at LIMIT ?",
            (device_id, max(1, min(int(limit), 200))),
        )
        return [self._command(row) for row in rows]

    def mark_command_delivered(self, command_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE device_commands SET status = 'delivered', updated_at = ? "
                "WHERE command_id = ? AND status = 'queued'",
                (iso_now(), command_id),
            )
            return cursor.rowcount == 1

    def acknowledge_command(self, command_id: str, status: str, result: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE device_commands SET status = ?, result = ?, acknowledged_at = ?, "
                "updated_at = ? WHERE command_id = ?",
                (status, result, iso_now(), iso_now(), command_id),
            )
            return cursor.rowcount == 1

    def list_commands(self, device_id: str, limit: int = 100) -> list[DeviceCommand]:
        rows = self.scope.fetchall(
            "SELECT * FROM device_commands WHERE device_id = ? "
            "ORDER BY created_at DESC LIMIT ?",
            (device_id, max(1, min(int(limit), 200))),
        )
        return [self._command(row) for row in rows]

    def register_push_token(self, device_id: str, token: str, provider: str) -> PushToken:
        item = PushToken(
            token_id=str(uuid.uuid4()),
            device_id=device_id,
            token=token,
            provider=provider,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO push_tokens (token_id, device_id, token, provider, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (item.token_id, device_id, token, provider, iso_now()),
            )
        return item

    def list_push_tokens(self, device_id: str) -> list[PushToken]:
        rows = self.scope.fetchall(
            "SELECT * FROM push_tokens WHERE device_id = ? ORDER BY created_at",
            (device_id,),
        )
        return [
            PushToken(
                token_id=row["token_id"],
                device_id=row["device_id"],
                token=row["token"],
                provider=row["provider"],
            )
            for row in rows
        ]

    def delete_push_token(self, device_id: str, token_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM push_tokens WHERE device_id = ? AND token_id = ?",
                (device_id, token_id),
            )
            return cursor.rowcount == 1

    def record_delivery(self, delivery: PushDelivery) -> PushDelivery:
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO push_deliveries
                    (delivery_id, device_id, title, body, provider, status,
                     detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    delivery.delivery_id,
                    delivery.device_id,
                    delivery.title,
                    delivery.body,
                    delivery.provider,
                    delivery.status,
                    delivery.detail,
                    iso_now(),
                ),
            )
        return delivery

    def list_deliveries(self, device_id: str, limit: int = 50) -> list[PushDelivery]:
        rows = self.scope.fetchall(
            "SELECT * FROM push_deliveries WHERE device_id = ? ORDER BY created_at DESC LIMIT ?",
            (device_id, max(1, min(int(limit), 200))),
        )
        return [self._delivery(row) for row in rows]

    def upsert_insight(self, insight: InsightSummary) -> InsightSummary:
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO insight_rollups
                    (device_id, day, focus_minutes, screen_minutes, summary, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (device_id, day)
                DO UPDATE SET focus_minutes = excluded.focus_minutes,
                              screen_minutes = excluded.screen_minutes,
                              summary = excluded.summary,
                              updated_at = excluded.updated_at
                """,
                (
                    insight.device_id,
                    insight.day,
                    insight.focus_minutes,
                    insight.screen_minutes,
                    insight.summary,
                    iso_now(),
                ),
            )
        return insight

    def list_insights(self, device_id: str, days: int = 30) -> list[InsightSummary]:
        rows = self.scope.fetchall(
            "SELECT * FROM insight_rollups WHERE device_id = ? "
            "ORDER BY day DESC LIMIT ?",
            (device_id, max(1, min(int(days), 365))),
        )
        return [
            InsightSummary(
                device_id=row["device_id"],
                day=row["day"],
                focus_minutes=int(row["focus_minutes"]),
                screen_minutes=int(row["screen_minutes"]),
                summary=row["summary"],
                event_count=len(self.events_for_day(row["device_id"], row["day"])),
                top_event_types=tuple(
                    item["event_type"]
                    for item in self.top_event_types(row["device_id"], row["day"], 3)
                ),
            )
            for row in rows
        ]

    def top_event_types(self, device_id: str, day: str, limit: int = 5) -> list[dict]:
        rows = self.scope.fetchall(
            "SELECT event_type, COUNT(*) AS count FROM device_events "
            "WHERE device_id = ? AND occurred_at LIKE ? "
            "GROUP BY event_type ORDER BY count DESC LIMIT ?",
            (device_id, f"{day}%", max(1, min(int(limit), 20))),
        )
        return [dict(row) for row in rows]

    def count_events_for_day(self, device_id: str, day: str) -> int:
        row = self.scope.fetchone(
            "SELECT COUNT(*) AS count FROM device_events WHERE device_id = ? AND occurred_at LIKE ?",
            (device_id, f"{day}%"),
        )
        return int(row["count"]) if row else 0

    def trend(self, device_id: str, days: int = 30) -> list[TrendPoint]:
        rows = self.scope.fetchall(
            "SELECT substr(occurred_at, 1, 10) AS day, COUNT(*) AS count FROM device_events "
            "WHERE device_id = ? GROUP BY day ORDER BY day DESC LIMIT ?",
            (device_id, max(1, min(int(days), 365))),
        )
        points = []
        for row in reversed(rows):
            insights = [
                item for item in self.list_insights(device_id, 1)
                if item.day == row["day"]
            ]
            insight = insights[0] if insights else None
            points.append(TrendPoint(
                day=row["day"],
                focus_minutes=insight.focus_minutes if insight else 0,
                screen_minutes=insight.screen_minutes if insight else 0,
                event_count=int(row["count"]),
            ))
        return points

    def delete_user_data(self, user_id: int) -> dict[str, int]:
        with self.scope.transaction() as connection:
            device_ids = [
                row["device_id"]
                for row in connection.execute(
                    "SELECT device_id FROM devices WHERE user_id = ?",
                    (user_id,),
                ).fetchall()
            ]
            counts = {"devices": len(device_ids), "events": 0, "consents": 0, "commands": 0, "insights": 0}
            for device_id in device_ids:
                counts["events"] += connection.execute(
                    "DELETE FROM device_events WHERE device_id = ?", (device_id,)
                ).rowcount
                counts["consents"] += connection.execute(
                    "DELETE FROM device_consents WHERE device_id = ?", (device_id,)
                ).rowcount
                counts["commands"] += connection.execute(
                    "DELETE FROM device_commands WHERE device_id = ?", (device_id,)
                ).rowcount
                counts["insights"] += connection.execute(
                    "DELETE FROM insight_rollups WHERE device_id = ?", (device_id,)
                ).rowcount
                connection.execute("DELETE FROM push_tokens WHERE device_id = ?", (device_id,))
                connection.execute(
                    "DELETE FROM device_access_grants WHERE device_id = ?", (device_id,)
                )
                connection.execute(
                    "DELETE FROM push_deliveries WHERE device_id = ?", (device_id,)
                )
            connection.execute(
                "DELETE FROM device_access_grants WHERE grantee_user_id = ?", (user_id,)
            )
            connection.execute("DELETE FROM devices WHERE user_id = ?", (user_id,))
            return counts

    def events_for_day(self, device_id: str, day: str) -> list[dict]:
        rows = self.scope.fetchall(
            "SELECT * FROM device_events WHERE device_id = ? AND occurred_at LIKE ?",
            (device_id, f"{day}%"),
        )
        return [dict(row) for row in rows]

    @staticmethod
    def _device(row) -> Device:
        capabilities = _load_list(row["capabilities"])
        keys = row.keys()
        return Device(
            device_id=row["device_id"],
            user_id=int(row["user_id"]),
            name=row["name"],
            platform=row["platform"],
            app_version=row["app_version"],
            status=row["status"],
            capabilities=tuple(capabilities or ()),
            visibility=row["visibility"] if "visibility" in keys else "private",
            last_seen_at=row["last_seen_at"] if "last_seen_at" in keys else "",
        )

    @staticmethod
    def _pairing(row) -> PairingSession:
        return PairingSession(
            pairing_id=row["pairing_id"],
            user_id=int(row["user_id"]),
            code=row["code"],
            expires_at=row["expires_at"],
            status=row["status"],
        )

    @staticmethod
    def _delivery(row) -> PushDelivery:
        return PushDelivery(
            delivery_id=row["delivery_id"],
            device_id=row["device_id"],
            title=row["title"],
            body=row["body"],
            provider=row["provider"],
            status=row["status"],
            detail=row["detail"],
        )

    @staticmethod
    def _command(row) -> DeviceCommand:
        return DeviceCommand(
            command_id=row["command_id"],
            device_id=row["device_id"],
            command_type=row["command_type"],
            payload=_load(row["payload"]),
            status=row["status"],
            result=row["result"] if "result" in row.keys() else "",
            created_at=row["created_at"],
            acknowledged_at=row["acknowledged_at"] if "acknowledged_at" in row.keys() else "",
        )
