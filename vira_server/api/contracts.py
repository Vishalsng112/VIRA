"""HTTP response envelope contracts."""

from __future__ import annotations

from typing import Any

from vira_server.core.contracts import StrictModel


class ErrorBody(StrictModel):
    code: str
    message: str
    correlation_id: str = ""
    retryable: bool = False
    details: dict[str, Any] = {}


class ErrorEnvelope(StrictModel):
    error: ErrorBody
