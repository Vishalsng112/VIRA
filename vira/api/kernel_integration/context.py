"""Build narrow component contexts backed by the new event plane."""
from __future__ import annotations

import logging
from typing import Any, Callable, Mapping, Optional

from vira.core.component import (
    AllowAllPolicy,
    ComponentContext,
    MemoryStatePort,
)
from vira.api.kernel_integration.events import EventBusPort


def component_context(component_id: str, *, bus: Any = None,
                      config: Optional[Mapping[str, Any]] = None,
                      policy: Any = None, state: Any = None,
                      logger: Optional[logging.Logger] = None) -> ComponentContext:
    return ComponentContext(
        component_id=component_id,
        config=dict(config or {}),
        events=EventBusPort(bus, source=component_id) if bus is not None else None,
        policy=policy or AllowAllPolicy(),
        state=state or MemoryStatePort(),
        logger=logger or logging.getLogger(f"vira.component.{component_id}"),
    )


def context_factory(bus: Any, *, config: Optional[Mapping[str, Any]] = None,
                    policy: Any = None,
                    states: Optional[Mapping[str, Any]] = None
                    ) -> Callable[[str, str], ComponentContext]:
    states = states or {}

    def factory(component_id: str, _state_name: str) -> ComponentContext:
        return component_context(
            component_id,
            bus=bus,
            config=config,
            policy=policy,
            state=states.get(component_id),
        )

    return factory
