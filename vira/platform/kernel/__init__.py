"""VIRA kernel: supervisor, event plane, policy and the process host."""
from vira.core.component import Component, ComponentContext, Health
from vira.platform.kernel.controller import KernelController
from vira.platform.events import (
    ContractRegistry,
    Event,
    EventBus,
    EventKind,
    EventPriority,
)
from vira.core.component_manifest import Manifest
from vira.platform.kernel.supervisor import ComponentSupervisor

__all__ = [
    "Component",
    "ComponentContext",
    "ComponentSupervisor",
    "ContractRegistry",
    "Event",
    "EventBus",
    "EventKind",
    "EventPriority",
    "Health",
    "KernelController",
    "Manifest",
]
