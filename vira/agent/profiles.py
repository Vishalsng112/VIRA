"""Safe management of user-defined markdown agent profiles."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import yaml

from .definitions import AgentDefinition, load_definitions

_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)*$")


def profiles_dir(kernel: Any = None) -> Path:
    configured = None
    if kernel is not None:
        configured = kernel.config_manager.get("agent_policy.profiles_dir")
    return Path(configured or "~/.config/vira/agents").expanduser()


def _target(directory: Path, name: str) -> Path:
    if not _NAME.match(name or ""):
        raise ValueError("profile name must be lowercase letters, digits, "
                         "dots, dashes or underscores, with optional '/'")
    target = (directory / f"{name}.md").resolve()
    root = directory.resolve()
    if root not in target.parents and target != root:
        raise ValueError("profile path escapes the profiles directory")
    return target


def catalog(kernel: Any = None) -> Dict[str, Any]:
    workspace = None
    if kernel is not None:
        workspace = (kernel.config_manager.get("tools.workspace_root")
                     or kernel.config_manager.get("workspace.root"))
    root = profiles_dir(kernel).resolve()
    definitions = load_definitions(
        extra_dirs=[str(root)], workspace=workspace)
    items = []
    for name, definition in definitions.items():
        source = Path(definition.source).resolve() if definition.source else None
        editable = bool(source and (root in source.parents))
        items.append({
            "name": name,
            "description": definition.description,
            "prompt": definition.prompt,
            "mode": definition.mode,
            "policy": definition.policy,
            "max_steps": definition.max_steps,
            "max_tokens": definition.max_tokens,
            "verification": definition.verification,
            "expose": definition.expose,
            "model": definition.model,
            "temperature": definition.temperature,
            "color": definition.color,
            "hidden": definition.hidden,
            "source": definition.source,
            "editable": editable,
            "kind": "profile" if definition.mode in ("primary", "all")
                    else "subagent",
        })
    return {"profiles_dir": str(root), "items": items}


def _document(name: str, description: str, mode: str, policy: str,
              max_steps: int, expose: Optional[Iterable[str]], prompt: str, *,
              model: Optional[str] = None, temperature: Optional[float] = None,
              color: Optional[str] = None, hidden: bool = False) -> str:
    meta: Dict[str, Any] = {
        "name": name,
        "description": " ".join((description or "").split()),
        "mode": mode,
        "policy": policy or "chat",
        "max_steps": max(1, min(int(max_steps or 5), 16)),
    }
    if expose is not None:
        meta["expose"] = [str(item) for item in expose]
    if model:
        meta["model"] = model
    if temperature is not None:
        meta["temperature"] = float(temperature)
    if color:
        meta["color"] = color
    if hidden:
        meta["hidden"] = True
    front = yaml.safe_dump(meta, sort_keys=False).strip()
    return f"---\n{front}\n---\n{(prompt or '').strip()}\n"


def save_profile(kernel: Any, name: str, *, description: str, mode: str,
                 policy: str, max_steps: int,
                 expose: Optional[Iterable[str]], prompt: str,
                 model: Optional[str] = None,
                 temperature: Optional[float] = None,
                 color: Optional[str] = None,
                 hidden: bool = False) -> Path:
    if mode not in ("primary", "subagent", "all"):
        raise ValueError("mode must be primary, subagent or all")
    if not (prompt or "").strip():
        raise ValueError("prompt is required")
    directory = profiles_dir(kernel)
    directory.mkdir(parents=True, exist_ok=True)
    target = _target(directory, name)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        _document(name, description, mode, policy, max_steps, expose, prompt,
                  model=model, temperature=temperature, color=color,
                  hidden=hidden),
        encoding="utf-8",
    )
    return target


def delete_profile(kernel: Any, name: str) -> bool:
    target = _target(profiles_dir(kernel), name)
    if not target.exists():
        return False
    target.unlink()
    _prune_empty(target.parent, profiles_dir(kernel))
    return True


def _prune_empty(directory: Path, root: Path) -> None:
    current = directory
    root = root.resolve()
    while current.resolve() != root and root in current.resolve().parents:
        try:
            if any(current.iterdir()):
                return
            current.rmdir()
        except OSError:
            return
        current = current.parent
