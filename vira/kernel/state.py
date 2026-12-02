"""Desired state and operation journal for the supervisor rewrite."""
from __future__ import annotations

import json
import os
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


class StateError(RuntimeError):
    pass


@dataclass
class DesiredComponent:
    id: str
    enabled: bool = True
    version: str = "*"
    config: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "enabled": self.enabled,
            "version": self.version,
            "config": self.config,
        }


@dataclass
class DesiredState:
    version: int = 0
    components: Dict[str, DesiredComponent] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "version": self.version,
            "components": {
                name: component.as_dict()
                for name, component in sorted(self.components.items())
            },
        }

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "DesiredState":
        components = {}
        for name, item in (payload.get("components") or {}).items():
            if not isinstance(item, dict):
                continue
            components[str(name)] = DesiredComponent(
                id=str(item.get("id") or name),
                enabled=bool(item.get("enabled", True)),
                version=str(item.get("version") or "*"),
                config=dict(item.get("config") or {}),
            )
        return cls(version=int(payload.get("version") or 0),
                   components=components)


def _atomic_write(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".vira-state-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True, default=str)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


class DesiredStateStore:
    """JSON-backed desired state; the source of truth for reconcile."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = Path(path) if path else None
        self._state = DesiredState()
        if self.path is not None and self.path.exists():
            self.reload()

    def reload(self) -> DesiredState:
        if self.path is None:
            return self._state
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise StateError(f"could not read desired state: {exc}") from exc
        self._state = DesiredState.from_dict(payload)
        return self._state

    def get(self) -> DesiredState:
        return DesiredState.from_dict(self._state.as_dict())

    def save(self, state: DesiredState) -> DesiredState:
        state.version = max(self._state.version, state.version) + 1
        self._state = DesiredState.from_dict(state.as_dict())
        if self.path is not None:
            _atomic_write(self.path, self._state.as_dict())
        return self.get()

    def set_component(self, component: DesiredComponent) -> DesiredState:
        state = self.get()
        state.components[component.id] = component
        return self.save(state)

    def remove_component(self, component_id: str) -> DesiredState:
        state = self.get()
        state.components.pop(component_id, None)
        return self.save(state)


OPERATION_STATUSES = {
    "planned", "running", "succeeded", "failed", "rolled_back", "cancelled",
}


@dataclass
class Operation:
    id: str
    kind: str
    idempotency_key: Optional[str]
    status: str
    actions: List[Dict[str, Any]]
    before: Dict[str, Any]
    after: Dict[str, Any]
    created_at: float
    updated_at: float
    error: str = ""
    result: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "idempotency_key": self.idempotency_key,
            "status": self.status,
            "actions": self.actions,
            "before": self.before,
            "after": self.after,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "error": self.error,
            "result": self.result,
        }

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "Operation":
        return cls(
            id=str(payload["id"]),
            kind=str(payload.get("kind") or "apply"),
            idempotency_key=payload.get("idempotency_key"),
            status=str(payload.get("status") or "planned"),
            actions=list(payload.get("actions") or []),
            before=dict(payload.get("before") or {}),
            after=dict(payload.get("after") or {}),
            created_at=float(payload.get("created_at") or time.time()),
            updated_at=float(payload.get("updated_at") or time.time()),
            error=str(payload.get("error") or ""),
            result=dict(payload.get("result") or {}),
        )


class OperationJournal:
    """JSON-backed operation history with idempotency keys."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = Path(path) if path else None
        self._operations: Dict[str, Operation] = {}
        self._keys: Dict[str, str] = {}
        if self.path is not None and self.path.exists():
            self.reload()

    def _load(self) -> None:
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        self._operations = {
            str(item["id"]): Operation.from_dict(item)
            for item in payload.get("operations") or []
        }
        self._keys = {
            str(op.idempotency_key): op.id
            for op in self._operations.values() if op.idempotency_key
        }

    def reload(self) -> None:
        if self.path is not None:
            try:
                self._load()
            except (OSError, ValueError) as exc:
                raise StateError(f"could not read operation journal: {exc}") from exc

    def _persist(self) -> None:
        if self.path is not None:
            _atomic_write(self.path, {
                "operations": [op.as_dict() for op in self._operations.values()],
            })

    def create(self, kind: str, actions: List[Dict[str, Any]],
               before: Dict[str, Any], after: Dict[str, Any],
               idempotency_key: Optional[str] = None) -> Operation:
        if idempotency_key and idempotency_key in self._keys:
            existing = self._operations.get(self._keys[idempotency_key])
            if existing is not None:
                return existing
        now = time.time()
        operation = Operation(
            id=str(uuid.uuid4()), kind=kind,
            idempotency_key=idempotency_key, status="planned",
            actions=actions, before=before, after=after,
            created_at=now, updated_at=now,
        )
        self._operations[operation.id] = operation
        if idempotency_key:
            self._keys[idempotency_key] = operation.id
        self._persist()
        return operation

    def update(self, operation: Operation) -> Operation:
        operation.updated_at = time.time()
        self._operations[operation.id] = operation
        if operation.idempotency_key:
            self._keys[operation.idempotency_key] = operation.id
        self._persist()
        return operation

    def get(self, operation_id: str) -> Optional[Operation]:
        operation = self._operations.get(operation_id)
        return Operation.from_dict(operation.as_dict()) if operation else None

    def by_key(self, key: str) -> Optional[Operation]:
        operation_id = self._keys.get(key)
        return self._operations.get(operation_id) if operation_id else None

    def list(self, limit: int = 100) -> List[Operation]:
        return sorted(
            (Operation.from_dict(op.as_dict()) for op in self._operations.values()),
            key=lambda op: op.created_at, reverse=True,
        )[:max(1, min(limit, 500))]
