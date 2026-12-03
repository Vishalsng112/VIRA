"""Per-agent tool visibility.

This is not authorization. Policy grants and rules decide whether a call may
run; this object only decides what the model is shown and which tools are
pinned for retrieval.
"""
from __future__ import annotations

from fnmatch import fnmatch
from typing import Optional, Sequence

from pydantic import Field

from vira.tools.core.contract import StrictModel


class ToolPolicy(StrictModel):
    expose: Optional[list[str]] = None
    pinned: list[str] = Field(default_factory=list)

    @classmethod
    def from_config(cls, config: dict | None = None) -> "ToolPolicy":
        config = config or {}
        raw = config.get("tools")
        if isinstance(raw, dict):
            expose = raw.get("expose")
            pinned = raw.get("pinned")
        else:
            expose = None
            pinned = config.get("pinned_tools")
        return cls(
            expose=[str(item) for item in expose]
            if isinstance(expose, (list, tuple)) else None,
            pinned=[str(item) for item in pinned]
            if isinstance(pinned, (list, tuple)) else [],
        )

    @staticmethod
    def _matches(name: str, patterns: Sequence[str]) -> bool:
        short = name.split(".")[-1]
        return any(fnmatch(name, pattern) or fnmatch(short, pattern)
                   for pattern in patterns)

    def exposes(self, name: str) -> bool:
        if self.expose is None:
            return True
        return self._matches(name, self.expose)

    def is_pinned(self, name: str) -> bool:
        return self._matches(name, self.pinned)

    def visible(self, names: Sequence[str]) -> list[str]:
        return [name for name in names if self.exposes(name)]
