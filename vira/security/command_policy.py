"""Risk classification for read-only host commands.

One classifier is shared by the runtime command tool and the approval policy.
It never executes anything: it parses argv, applies hard shell/executable rules
and classifies the request as safe, workspace-scoped, sensitive or blocked.
"""
from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set

DEFAULT_SAFE: Set[str] = {
    "date", "pwd", "whoami", "id", "uname", "uptime", "df", "free",
}
DEFAULT_WORKSPACE_SAFE: Set[str] = {"ls", "stat", "wc", "find"}
DEFAULT_SENSITIVE: Set[str] = {"cat", "head", "tail", "env", "du", "git"}
DEFAULT_BLOCKED: Set[str] = set()

_SHELL_MARKERS = (";", "&&", "||", "|", ">", "<", "$(", "`", "\n", "\r")
_GIT_SAFE = {"status", "branch", "rev-parse"}
_GIT_SENSITIVE = {"diff", "log", "show"}


@dataclass(frozen=True)
class CommandRisk:
    level: str                     # safe_read | workspace_read | sensitive_read | blocked
    reason: str
    categories: tuple[str, ...] = ()

    @property
    def needs_approval(self) -> bool:
        return self.level == "sensitive_read"

    @property
    def allowed(self) -> bool:
        return self.level != "blocked"


def _policy_set(config: Optional[Dict[str, Any]], key: str,
                default: Set[str]) -> Set[str]:
    if isinstance(config, dict) and isinstance(config.get(key), list):
        return {str(item) for item in config[key]}
    return set(default)


def _resolve(path_text: str, cwd: Path) -> Path:
    candidate = Path(path_text).expanduser()
    if not candidate.is_absolute():
        candidate = cwd / candidate
    try:
        return candidate.resolve()
    except OSError:
        return candidate.absolute()


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _path_arguments(args: Sequence[str]) -> List[str]:
    values: List[str] = []
    for raw in args:
        if raw.startswith("-"):
            continue
        if any(marker in raw for marker in ("*", "?", "[")):
            continue
        values.append(raw)
    return values


def classify_command(command: Any, *, cwd: Optional[str] = None,
                     workspace_root: Optional[str] = None,
                     config: Optional[Dict[str, Any]] = None) -> CommandRisk:
    """Classify one runtime command without executing it."""
    if isinstance(command, (list, tuple)):
        argv = [str(item) for item in command]
        raw = " ".join(argv)
    else:
        raw = str(command or "")
        if any(marker in raw for marker in _SHELL_MARKERS):
            return CommandRisk(
                "blocked", "Shell operators, chaining and substitutions are not allowed.",
                ("shell",))
        try:
            argv = shlex.split(raw)
        except ValueError as exc:
            return CommandRisk("blocked", f"Could not parse the command: {exc}",
                               ("invalid",))
    if not argv or not argv[0]:
        return CommandRisk("blocked", "The command is empty.", ("invalid",))
    if any(not item for item in argv):
        return CommandRisk("blocked", "The command contains an empty argument.",
                           ("invalid",))
    if any(any(marker in item for marker in _SHELL_MARKERS) for item in argv):
        return CommandRisk(
            "blocked", "Shell operators, chaining and substitutions are not allowed.",
            ("shell",))

    safe = _policy_set(config, "safe", DEFAULT_SAFE)
    workspace_safe = _policy_set(config, "workspace_safe", DEFAULT_WORKSPACE_SAFE)
    sensitive = _policy_set(config, "sensitive", DEFAULT_SENSITIVE)
    blocked = _policy_set(config, "blocked", DEFAULT_BLOCKED)

    executable = os.path.basename(argv[0])
    if executable in blocked:
        return CommandRisk("blocked", f"'{executable}' is blocked by policy.",
                           ("blocked",))

    root = _resolve(workspace_root or cwd or os.getcwd(), Path.cwd())
    base = _resolve(cwd or workspace_root or os.getcwd(), Path.cwd())

    if executable == "git":
        if len(argv) < 2:
            return CommandRisk("blocked", "A read-only git subcommand is required.",
                               ("git",))
        sub = argv[1]
        if sub in _GIT_SAFE:
            return CommandRisk("safe_read", f"'git {sub}' is read-only.",
                               ("git", "read"))
        if sub in _GIT_SENSITIVE:
            return CommandRisk(
                "sensitive_read",
                f"'git {sub}' can expose file history, diffs or secrets.",
                ("git", "sensitive"),
            )
        
        return CommandRisk(
            "blocked", f"'git {sub}' is not a read-only inspection command.",
            ("git", "write"),
        )

    if executable == "ps":
        lower = {item.lower() for item in argv[1:]}
        if lower & {"aux", "e", "-e", "-ef", "-aux", "--forest"} or any(
                item.startswith("e") for item in lower):
            return CommandRisk(
                "sensitive_read",
                "'ps' with environment or full command-line flags can expose secrets.",
                ("process", "sensitive"),
            )
        return CommandRisk("safe_read", "Process listing is read-only.",
                           ("process", "read"))

    if executable in sensitive:
        return CommandRisk(
            "sensitive_read",
            f"'{executable}' can read files, environment or history outside the "
            "workspace.",
            (executable, "sensitive"),
        )

    if executable in workspace_safe:
        paths = _path_arguments(argv[1:])
        if not paths:
            return CommandRisk("workspace_read", f"'{executable}' runs in the workspace.",
                               (executable, "workspace"))
        outside = [value for value in paths
                   if not _inside(_resolve(value, base), root)]
        if outside:
            return CommandRisk(
                "sensitive_read",
                f"'{executable}' targets a path outside the workspace: {outside[0]}",
                (executable, "path", "sensitive"),
            )
        return CommandRisk("workspace_read", f"'{executable}' stays inside the workspace.",
                           (executable, "workspace"))

    if executable in safe:
        return CommandRisk("safe_read", f"'{executable}' is a read-only inspection command.",
                           (executable, "read"))

    return CommandRisk(
        "blocked",
        f"'{executable}' is not in the read-only allowlist.",
        ("unknown",),
    )
