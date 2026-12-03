"""Copy-on-write agent directory with an O(1) event index."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from vira.core.component_manifest import Manifest


@dataclass(frozen=True)
class AgentRecord:
    agent_id: str
    component_id: str
    name: str
    version: str
    agent: Any
    manifest: Manifest
    epoch: int = 0
    enabled: bool = True
    reentrant: bool = False
    capabilities: Tuple[str, ...] = ()
    subscribed_events: Tuple[str, ...] = ()


@dataclass(frozen=True)
class AgentSnapshot:
    epoch: int
    by_event: Mapping[str, Tuple[AgentRecord, ...]]
    wildcard: Tuple[AgentRecord, ...]
    by_id: Mapping[str, AgentRecord]

    def for_event(self, event_type: str) -> Tuple[AgentRecord, ...]:
        return self.by_event.get(event_type, ()) + self.wildcard


class AgentDirectory:
    """Maps event types to agents without scanning the registry.

    Mutations are rare and rebuild an immutable snapshot. The router reads the
    snapshot directly, so dispatch is an O(1) dictionary lookup plus wildcard
    fan-out.
    """

    def __init__(self) -> None:
        self._records: Dict[str, AgentRecord] = {}
        self._epoch = 0
        self._snapshot = AgentSnapshot(0, {}, (), {})

    @property
    def epoch(self) -> int:
        return self._epoch

    @property
    def snapshot(self) -> AgentSnapshot:
        return self._snapshot

    def get(self, agent_id: str) -> Optional[AgentRecord]:
        return self._records.get(agent_id)

    def records(self) -> List[AgentRecord]:
        return list(self._records.values())

    def __len__(self) -> int:
        return len(self._records)

    def _rebuild(self) -> None:
        by_event: Dict[str, List[AgentRecord]] = {}
        wildcard: List[AgentRecord] = []
        for record in self._records.values():
            if not record.enabled:
                continue
            events = tuple(dict.fromkeys(record.subscribed_events))
            if "*" in events:
                wildcard.append(record)
                continue
            for event_type in events:
                by_event.setdefault(event_type, []).append(record)
        self._snapshot = AgentSnapshot(
            epoch=self._epoch,
            by_event={name: tuple(items) for name, items in by_event.items()},
            wildcard=tuple(wildcard),
            by_id=dict(self._records),
        )

    def add(self, record: AgentRecord) -> AgentRecord:
        if record.agent_id in self._records:
            raise ValueError(f"agent {record.agent_id!r} is already registered")
        self._epoch += 1
        stored = replace(record, epoch=self._epoch)
        self._records[record.agent_id] = stored
        self._rebuild()
        return stored

    def replace(self, record: AgentRecord) -> AgentRecord:
        if record.agent_id not in self._records:
            raise KeyError(f"agent {record.agent_id!r} is not registered")
        self._epoch += 1
        stored = replace(record, epoch=self._epoch)
        self._records[record.agent_id] = stored
        self._rebuild()
        return stored

    def set_enabled(self, agent_id: str, enabled: bool) -> Optional[AgentRecord]:
        record = self._records.get(agent_id)
        if record is None:
            return None
        if record.enabled == bool(enabled):
            return record
        self._epoch += 1
        stored = replace(record, enabled=bool(enabled), epoch=self._epoch)
        self._records[agent_id] = stored
        self._rebuild()
        return stored

    def remove(self, agent_id: str) -> Optional[AgentRecord]:
        record = self._records.pop(agent_id, None)
        if record is None:
            return None
        self._epoch += 1
        self._rebuild()
        return record
