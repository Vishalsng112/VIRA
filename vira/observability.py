"""Console and JSON logging configuration.

The goal is a fast default that a developer can read:

    19:56:52 | INFO    | kernel.py:229 | ✓ Core modules loaded
    19:56:52 | INFO    | app.py:342    | ✅ API event forwarder registered

High-frequency event traces are emitted at TRACE, not DEBUG, so the default
INFO stream stays useful. Set ``VIRA_LOG_LEVEL=DEBUG`` when you need details,
or ``VIRA_LOG_JSON=1`` for structured production logs.
"""
from __future__ import annotations

import os
import sys

from loguru import logger

NOISY_LOGGERS = (
    "httpx",
    "httpcore",
    "urllib3",
    "aiohttp.access",
    "asyncio",
)

_CONSOLE_FORMAT = (
    "<green>{time:HH:mm:ss}</green> | "
    "<level>{level: <7}</level> | "
    "<cyan>{file}:{line}</cyan> | "
    "<level>{message}</level>"
)


def _truthy(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def log_level() -> str:
    return os.getenv("VIRA_LOG_LEVEL", "INFO").strip().upper() or "INFO"


def configure_logging() -> None:
    """Install the VIRA console/JSON handler.

    Safe to call more than once. Uses Loguru's queue so logging does not block
    the request or agent loop.
    """
    level = log_level()
    json_logs = _truthy(os.getenv("VIRA_LOG_JSON", ""))
    colorize = sys.stderr.isatty() and not _truthy(os.getenv("NO_COLOR", ""))

    logger.remove()
    if json_logs:
        logger.add(
            sys.stderr,
            level=level,
            serialize=True,
            enqueue=True,
            backtrace=False,
            diagnose=False,
        )
    else:
        logger.add(
            sys.stderr,
            level=level,
            format=_CONSOLE_FORMAT,
            colorize=colorize,
            enqueue=True,
            backtrace=False,
            diagnose=False,
        )

    for name in NOISY_LOGGERS:
        logger.disable(name)
