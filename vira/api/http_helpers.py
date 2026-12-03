"""Helpers shared by the core HTTP routes."""
from __future__ import annotations

from typing import Any, List, Optional

from fastapi import HTTPException, status


_SECRET_MARKERS = ("secret", "api_key", "password", "token")


def _error_text(detail: Any) -> str:
    if isinstance(detail, dict):
        return str(detail.get("message") or detail.get("detail") or detail)
    return str(detail)


def _chat_http_error(status_code: int, detail: Any, *, stage: str,
                     run_id: Optional[str] = None,
                     conversation_id: Optional[str] = None,
                     user_message: Optional[str] = None,
                     recoverable: bool = True,
                     next_steps: Optional[List[str]] = None) -> HTTPException:
    """HTTPException carrying the recovery context the chat UI needs."""
    exc = HTTPException(status_code=status_code, detail=detail)
    exc.chat_context = {
        "stage": stage,
        "run_id": run_id,
        "conversation_id": conversation_id,
        "user_message": user_message,
        "recoverable": recoverable,
        "next_steps": next_steps or [],
    }
    return exc


def _redact(value):
    """Never return secrets (session key, provider API keys) from /config."""
    if isinstance(value, dict):
        return {
            k: "***" if any(m in str(k).lower() for m in _SECRET_MARKERS) else _redact(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact(v) for v in value]
    return value


def _preserve_redacted_values(value: Any, existing: Any) -> Any:
    """Keep existing values wherever the API returned a redacted placeholder.

    The dashboard round-trips the redacted config. Recursing through lists is
    important: agent settings live in a list, so redacted values there must be
    restored instead of being saved as ``"***"``.
    """
    if isinstance(value, dict) and isinstance(existing, dict):
        return {
            key: _preserve_redacted_values(item, existing.get(key))
            for key, item in value.items()
        }
    if isinstance(value, list) and isinstance(existing, list):
        return [
            _preserve_redacted_values(item, existing[index] if index < len(existing) else None)
            for index, item in enumerate(value)
        ]
    if value == "***" and existing is not None:
        return existing
    return value


