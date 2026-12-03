"""Component lifecycle states and legal transitions."""
from __future__ import annotations

from enum import Enum
from typing import Dict, FrozenSet


class State(str, Enum):
    discovered = "discovered"
    validated = "validated"
    starting = "starting"
    running = "running"
    draining = "draining"
    stopped = "stopped"
    failed = "failed"
    quarantined = "quarantined"


_ALLOWED: Dict[State, FrozenSet[State]] = {
    State.discovered: frozenset({State.validated, State.failed}),
    State.validated: frozenset({State.starting, State.stopped, State.failed}),
    State.starting: frozenset({State.running, State.failed}),
    State.running: frozenset({State.draining, State.failed}),
    State.draining: frozenset({State.stopped, State.failed}),
    State.stopped: frozenset({State.validated, State.discovered}),
    State.failed: frozenset({State.validated, State.quarantined, State.stopped}),
    State.quarantined: frozenset({State.stopped}),
}


class InvalidTransition(RuntimeError):
    def __init__(self, component_id: str, current: State, target: State) -> None:
        super().__init__(
            f"{component_id}: invalid transition {current.value} -> {target.value}")
        self.component_id = component_id
        self.current = current
        self.target = target


def transition(component_id: str, current: State, target: State) -> State:
    if target not in _ALLOWED.get(current, frozenset()):
        raise InvalidTransition(component_id, current, target)
    return target
