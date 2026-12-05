"""Structured console and JSON logging."""

from __future__ import annotations

import json
import logging
import sys
from collections import deque
from datetime import datetime, timezone
from threading import Lock

from vira_server.platform.tracing import current_correlation_id
from vira_server.core.redaction import redact


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact(record.getMessage()),
            "correlation_id": current_correlation_id(),
        }
        if record.exc_info:
            payload["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


class LogBufferHandler(logging.Handler):
    def __init__(self, capacity: int = 500) -> None:
        super().__init__()
        self._records = deque(maxlen=capacity)
        self._lock = Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            entry = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "level": record.levelname,
                "logger": record.name,
                "message": redact(record.getMessage()),
                "correlation_id": current_correlation_id(),
            }
            with self._lock:
                self._records.append(entry)
        except Exception:
            pass

    def recent(self, limit: int = 100) -> list[dict]:
        with self._lock:
            return list(self._records)[-max(1, min(int(limit), 500)):]


LOG_BUFFER = LogBufferHandler()


def recent_logs(limit: int = 100) -> list[dict]:
    return LOG_BUFFER.recent(limit)


class ConsoleFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        correlation = current_correlation_id()
        suffix = f" [{correlation}]" if correlation else ""
        return f"{record.levelname:<7} {record.name}: {redact(record.getMessage())}{suffix}"


def configure_logging(level: str = "INFO", json_logs: bool = False) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if json_logs else ConsoleFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.addHandler(LOG_BUFFER)
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
