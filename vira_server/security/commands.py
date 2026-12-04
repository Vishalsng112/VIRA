"""Command risk classification for shell and sandbox execution."""

from __future__ import annotations

import re

from vira_server.security.contracts import CommandClassification, CommandRisk

_SAFE_READ = {
    "cat", "echo", "find", "grep", "head", "ls", "pwd", "stat", "tail",
    "wc", "which", "whoami",
}
_SAFE_WRITE = {
    "cp", "mkdir", "mv", "printf", "tee", "touch",
}
_DESTRUCTIVE = {
    "dd", "mkfs", "reboot", "rm", "rmdir", "shutdown", "sudo", "truncate",
}
_SPLIT = re.compile(r"(\|\||&&|[|;])")


def classify_command(command: str) -> CommandClassification:
    parts = [part.strip() for part in _SPLIT.split(command or "") if part.strip()]
    risks = []
    for part in parts:
        if part in {"|", "||", "&&", ";"}:
            continue
        token = part.split()[0] if part.split() else ""
        if token in _DESTRUCTIVE:
            risks.append((CommandRisk.DESTRUCTIVE, token))
        elif token in _SAFE_WRITE:
            risks.append((CommandRisk.SAFE_WRITE, token))
        elif token in _SAFE_READ:
            risks.append((CommandRisk.SAFE_READ, token))
        elif token == "git":
            subcommand = part.split()[1] if len(part.split()) > 1 else ""
            if subcommand in {"status", "log", "diff", "show"}:
                risks.append((CommandRisk.SAFE_READ, "git " + subcommand))
            elif subcommand in {"add", "commit", "checkout", "switch"}:
                risks.append((CommandRisk.SAFE_WRITE, "git " + subcommand))
            else:
                risks.append((CommandRisk.UNKNOWN, "git " + subcommand))
        else:
            risks.append((CommandRisk.UNKNOWN, token or "empty"))
    if not risks:
        return CommandClassification(command=command, risk=CommandRisk.UNKNOWN, reason="empty command")
    for risk in (CommandRisk.DESTRUCTIVE, CommandRisk.UNKNOWN, CommandRisk.SAFE_WRITE):
        for candidate, token in risks:
            if candidate is risk:
                return CommandClassification(
                    command=command,
                    risk=risk,
                    reason=f"matched {token}",
                )
    return CommandClassification(
        command=command,
        risk=CommandRisk.SAFE_READ,
        reason="read-only command",
    )
