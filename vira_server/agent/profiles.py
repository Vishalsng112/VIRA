"""Markdown agent profile loading and catalog."""

from __future__ import annotations

from pathlib import Path

import yaml

from vira_server.agent.contracts import AgentDefinition, AgentMode

_DEFINITIONS = Path(__file__).parent / "profiles" / "definitions"


class ProfileError(ValueError):
    """An agent profile is invalid."""


def load_profile(path: Path) -> AgentDefinition:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        raise ProfileError(f"profile is missing frontmatter: {path}")
    parts = text.split("---", 2)
    if len(parts) < 3:
        raise ProfileError(f"profile frontmatter is not closed: {path}")
    metadata = yaml.safe_load(parts[1]) or {}
    prompt = parts[2].strip()
    if not isinstance(metadata, dict):
        raise ProfileError(f"profile frontmatter must be a mapping: {path}")
    name = str(metadata.get("name") or path.stem)
    if not prompt:
        raise ProfileError(f"profile prompt is empty: {path}")
    tools = metadata.get("tools") or ()
    return AgentDefinition(
        name=name,
        description=str(metadata.get("description") or ""),
        prompt=prompt,
        mode=AgentMode(str(metadata.get("mode") or "subagent")),
        policy=str(metadata.get("policy") or "chat"),
        max_steps=int(metadata.get("max_steps") or 5),
        max_tokens=metadata.get("max_tokens"),
        model=metadata.get("model"),
        tools=tuple(str(item) for item in tools),
        hidden=bool(metadata.get("hidden") or False),
        strategy=str(metadata.get("strategy") or "react"),
    )


def load_profiles(directory: Path | None = None) -> list[AgentDefinition]:
    root = directory or _DEFINITIONS
    if not root.is_dir():
        return []
    return [load_profile(path) for path in sorted(root.glob("*.md"))]


class ProfileCatalog:
    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or _DEFINITIONS
        self._profiles: dict[str, AgentDefinition] = {}

    def load(self) -> list[AgentDefinition]:
        for definition in load_profiles(self.directory):
            self._profiles[definition.name] = definition
        return list(self._profiles.values())

    def list(self) -> list[AgentDefinition]:
        if not self._profiles:
            self.load()
        return list(self._profiles.values())

    def get(self, name: str) -> AgentDefinition | None:
        if not self._profiles:
            self.load()
        return self._profiles.get(name)
