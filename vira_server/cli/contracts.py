"""CLI command result contract."""

from __future__ import annotations

from vira_server.core.contracts import StrictModel


class CommandResult(StrictModel):
    command: str
    ok: bool
    exit_code: int = 0
    summary: str = ""
