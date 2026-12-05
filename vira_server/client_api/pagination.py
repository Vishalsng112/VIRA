"""Cursor pagination for the public client API."""

from __future__ import annotations

import base64
import binascii

from typing import TypeVar

from vira_server.core.contracts import ValidationError

T = TypeVar("T")


def encode_cursor(offset: int) -> str:
    value = f"offset:{offset}".encode("ascii")
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    padded = cursor + "=" * (-len(cursor) % 4)
    try:
        value = base64.urlsafe_b64decode(padded.encode("ascii")).decode("ascii")
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise ValidationError("invalid cursor") from exc
    prefix, _, raw = value.partition(":")
    if prefix != "offset" or not raw.isdigit():
        raise ValidationError("invalid cursor")
    return int(raw)


def paginate(items: list[T], cursor: str | None, limit: int) -> tuple[list[T], str | None]:
    offset = decode_cursor(cursor)
    window = items[offset: offset + limit]
    following = offset + len(window)
    next_cursor = encode_cursor(following) if following < len(items) else None
    return window, next_cursor
