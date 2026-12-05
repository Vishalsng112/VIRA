"""Secret redaction for output, logs and audit."""

from __future__ import annotations

import re
from typing import Any

_SENSITIVE_KEY = (
    r"authorization|api[_-]?key|password|secret|token|"
    r"access[_-]?token|refresh[_-]?token|client[_-]?secret"
)
_PATTERNS = (
    re.compile(r"(?i)(authorization:\s*bearer\s+)[^\s]+"),
    re.compile(r"(?i)(api[_-]?key\s*[=:]\s*)[^\s,;]+"),
    re.compile(r"(?i)(password\s*[=:]\s*)[^\s,;]+"),
    re.compile(r"(?i)(secret\s*[=:]\s*)[^\s,;]+"),
    re.compile(r"(?i)(token\s*[=:]\s*)[^\s,;]+"),
    re.compile(
        r'(?i)("(?:%s)"\s*:\s*")([^"]*)(?=")' % _SENSITIVE_KEY
    ),
    re.compile(
        r"(?i)('(?:%s)'\s*:\s*')([^']*)(?=')" % _SENSITIVE_KEY
    ),
)

_SENSITIVE_KEYS = frozenset({
    "authorization",
    "api_key",
    "apikey",
    "password",
    "passwd",
    "secret",
    "secret_key",
    "client_secret",
    "token",
    "access_token",
    "refresh_token",
    "private_key",
    "cookie",
    "set_cookie",
})


def redact(text: str) -> str:
    result = text
    for pattern in _PATTERNS:
        result = pattern.sub(lambda match: match.group(1) + "[REDACTED]", result)
    return result


def _sensitive_key(key: object) -> bool:
    if not isinstance(key, str):
        return False
    normalized = key.strip().lower().replace("-", "_")
    return normalized in _SENSITIVE_KEYS


def redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if _sensitive_key(key) else redact_value(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_value(item) for item in value)
    return value
