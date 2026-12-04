"""Shared pack services and manifest helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from vira_server.platform.settings import ServerSettings


@dataclass(frozen=True)
class PackServices:
    settings: ServerSettings
    workspaces: Any
    sandboxes: Any
    knowledge: Any
    devices: Any
    database: Any
    web: Any


def require_workspace(context) -> str:
    if not context.workspace:
        raise ValueError("a workspace is required for this tool")
    return context.workspace


def require_user(context) -> int:
    if context.user_id is None:
        raise ValueError("an authenticated user is required for this tool")
    return context.user_id
