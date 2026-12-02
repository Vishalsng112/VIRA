"""Progressive skill instructions loaded from Markdown files.

Only names and descriptions are advertised. The full body is returned when the
model calls ``skill(name)``, so a large skill library does not consume the
context window.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import yaml

_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
MAX_BODY = 12000


@dataclass
class Skill:
    name: str
    description: str
    body: str
    source: str


def _dirs(extra: Optional[Iterable[str]] = None,
          workspace: Optional[str] = None) -> List[Path]:
    here = Path(__file__).resolve().parents[1]
    dirs = [
        here / "skills",
        Path.home() / ".config" / "vira" / "skills",
    ]
    if workspace:
        dirs.append(Path(workspace).expanduser() / ".vira" / "skills")
    dirs.append(Path.cwd() / ".vira" / "skills")
    for raw in extra or ():
        dirs.append(Path(str(raw)).expanduser())
    return dirs


def _parse(path: Path) -> Optional[Skill]:
    try:
        text = path.read_text(encoding="utf-8")[:MAX_BODY + 4000]
    except (OSError, UnicodeError):
        return None
    meta: Dict[str, Any] = {}
    body = text
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            try:
                meta = yaml.safe_load(parts[1]) or {}
            except yaml.YAMLError:
                meta = {}
            body = parts[2].strip()
    name = str(meta.get("name") or path.stem).strip().lower().replace(" ", "-")
    if not _NAME.match(name):
        return None
    description = str(meta.get("description") or "").strip()
    if not description:
        for line in body.splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                description = line.strip()
                break
    if not description:
        return None
    return Skill(name=name, description=description[:300],
                 body=body.strip()[:MAX_BODY], source=str(path))


def discover_skills(extra: Optional[Iterable[str]] = None,
                    workspace: Optional[str] = None) -> Dict[str, Skill]:
    found: Dict[str, Skill] = {}
    for directory in _dirs(extra, workspace):
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.md")):
            skill = _parse(path)
            if skill is not None:
                found[skill.name] = skill
    return found


def skill_spec(skills: Dict[str, Skill]) -> List[Dict[str, Any]]:
    if not skills:
        return []
    roster = "; ".join(f"{skill.name}: {skill.description[:100]}"
                       for skill in skills.values())
    return [{
        "name": "skill",
        "description": f"Load the full instructions for one skill. Available: {roster}",
        "parameters": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
        "actions": ["read"],
        "side_effects": "read",
    }]


def make_skill_tool(skills: Dict[str, Skill]):
    async def run_skill(params: Dict[str, Any]) -> str:
        name = str(params.get("name") or "").strip().lower()
        skill = skills.get(name)
        if skill is None:
            return f"ERROR: unknown skill '{name}'. Available: {', '.join(skills)}"
        return json.dumps({
            "name": skill.name,
            "description": skill.description,
            "instructions": skill.body,
        }, ensure_ascii=False)
    return run_skill
