"""Single source of truth for the server version."""

from __future__ import annotations

from importlib import metadata
from pathlib import Path


def _version_from_file() -> str | None:
    for candidate in (
        Path(__file__).resolve().parents[2] / "VERSION",
        Path(__file__).resolve().parent / "VERSION",
    ):
        if not candidate.is_file():
            continue
        value = candidate.read_text(encoding="utf-8").strip().lstrip("v")
        if value:
            return value
    return None


def _version_from_metadata() -> str | None:
    for distribution in ("vira-server", "vira_server"):
        try:
            value = metadata.version(distribution).strip().lstrip("v")
        except metadata.PackageNotFoundError:
            continue
        if value:
            return value
    return None


SERVER_VERSION: str = _version_from_file() or _version_from_metadata() or "0.0.0"
