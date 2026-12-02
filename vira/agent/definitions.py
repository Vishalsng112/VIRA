"""Claude-style agent definitions: one markdown file per sub-agent.

    ---
    name: researcher
    description: when the main agent should delegate to this one
    expose: [web.browse]       # omit = all visible; [] = none visible
    max_steps: 5
    ---
    System prompt body...

Definitions are loaded from vira/agent/definitions/ plus any extra directory
configured via `definitions_dir` (later directories override earlier ones).
Delegation gives the sub-agent a fresh, small context, which is what makes
this pattern work well with small local models.
"""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import yaml

BUILTIN_DIR = Path(__file__).parent / "definitions"


@dataclass
class AgentDefinition:
    name: str
    description: str
    prompt: str
    expose: Optional[List[str]] = None  # None = all visible; [] = none visible
    max_steps: int = 5
    model: Optional[str] = None
    temperature: Optional[float] = None
    version: str = "1.0.0"
    source: str = field(default="", repr=False)
    mode: str = "subagent"             # primary | subagent | all
    hidden: bool = False
    disabled: bool = False
    color: Optional[str] = None
    policy: str = "chat"


_REGISTERED: Dict[str, AgentDefinition] = {}
_OWNERS: Dict[str, str] = {}
_VERSION = 0


def definitions_version() -> int:
    return _VERSION


def parse_definition(text: str, source: str = "",
                     default_name: Optional[str] = None) -> Optional[AgentDefinition]:
    if not text.startswith("---"):
        return None
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None
    try:
        meta = yaml.safe_load(parts[1]) or {}
    except yaml.YAMLError:
        return None
    name = meta.get("name") or default_name
    description = meta.get("description")
    if not isinstance(name, str) or not name.strip():
        return None
    if not isinstance(description, str):
        description = ""
    expose = meta.get("expose")
    if expose is not None and not isinstance(expose, list):
        expose = [t.strip() for t in str(expose).split(",") if t.strip()]
    try:
        max_steps = max(1, min(int(meta.get("max_steps", meta.get("steps", 5))), 12))
    except (TypeError, ValueError):
        max_steps = 5
    temperature = meta.get("temperature")
    mode = str(meta.get("mode", "subagent")).strip().lower()
    if mode not in {"primary", "subagent", "all"}:
        mode = "subagent"
    return AgentDefinition(
        name=name.strip(), description=" ".join(description.split()),
        prompt=parts[2].strip(), expose=expose, max_steps=max_steps,
        model=meta.get("model"),
        temperature=float(temperature) if isinstance(temperature, (int, float)) else None,
        version=str(meta.get("version", "1.0.0")),
        source=source, mode=mode, hidden=bool(meta.get("hidden", False)),
        disabled=bool(meta.get("disabled", False)),
        color=(str(meta.get("color")) if meta.get("color") else None),
        policy=str(meta.get("policy") or "chat"),
    )


def register_definition(definition: AgentDefinition, owner: str = "") -> None:
    """Register a runtime (plugin-contributed) agent definition."""
    global _VERSION
    _VERSION += 1
    _REGISTERED[definition.name] = definition
    if owner:
        _OWNERS[definition.name] = owner


def unregister_definitions(owner: str) -> int:
    global _VERSION
    names = [name for name, value in _OWNERS.items() if value == owner]
    if names:
        _VERSION += 1
    for name in names:
        _REGISTERED.pop(name, None)
        _OWNERS.pop(name, None)
    return len(names)


def profile_expose_config(definition: AgentDefinition) -> Dict[str, Any]:
    """Translate a profile's visibility list into a ToolPolicy config."""
    if definition.expose is None:
        return {}
    return {"tools": {"expose": [str(name) for name in definition.expose]}}


def selectable_profiles(
        definitions: Dict[str, AgentDefinition]) -> Dict[str, AgentDefinition]:
    """Definitions that may appear as primary chat profiles."""
    return {
        name: definition for name, definition in definitions.items()
        if not definition.hidden and not definition.disabled
        and definition.mode in {"primary", "all"}
    }


def load_definitions(extra_dirs: Iterable[str] = (),
                     workspace: Optional[str] = None) -> Dict[str, AgentDefinition]:
    """Load built-in, global, project and extra definitions.

    Later directories override earlier ones. Nested paths become IDs, e.g.
    ``.vira/agents/team/reviewer.md`` -> ``team/reviewer``.
    """
    found: Dict[str, AgentDefinition] = dict(_REGISTERED)
    directories = [
        BUILTIN_DIR,
        Path.home() / ".config" / "vira" / "agents",
    ]
    if workspace:
        directories.append(Path(workspace).expanduser() / ".vira" / "agents")
    directories.append(Path.cwd() / ".vira" / "agents")
    directories += [Path(d).expanduser() for d in extra_dirs if d]
    seen: set = set()
    for directory in directories:
        try:
            resolved = directory.resolve()
        except OSError:
            continue
        if resolved in seen or not directory.is_dir():
            continue
        seen.add(resolved)
        for path in sorted(directory.rglob("*.md")):
            try:
                relative = path.relative_to(directory).with_suffix("").as_posix()
                definition = parse_definition(
                    path.read_text(encoding="utf-8"), str(path), default_name=relative)
            except (OSError, ValueError):
                continue
            if definition is None:
                continue
            if definition.disabled:
                found.pop(definition.name, None)
            else:
                found[definition.name] = definition
    return found
