"""One-shot migration from the old approval config to ``security.policy``."""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import yaml

from vira.cli.doctor import ROOT, load_config

OLD_KEYS = ("safe_tools", "destructive_tools", "unknown_tools", "tools")


def migrate(config: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    data = dict(config or {})
    security = dict(data.get("security") or {})
    approvals = dict(security.get("approvals") or {})
    changes: List[str] = []

    old = {key: approvals.get(key) for key in OLD_KEYS if key in approvals}
    if not old and "policy" in security:
        return data, changes

    if "policy" not in security:
        rules = [
            {"id": "allow-all", "match": {"tool": "*"}, "effect": "allow"},
            {"id": "allow-sandbox", "match": {"environment": "sandbox"},
             "effect": "allow"},
            {"id": "workspace-write-approval",
             "match": {"capability": "filesystem.write",
                       "environment": "host_workspace"},
             "effect": "ask"},
            {"id": "sensitive-command-approval",
             "match": {"capability": "process.inspect",
                       "command_class": "sensitive_read"},
             "effect": "ask"},
            {"id": "blocked-command", "match": {"capability": "process.inspect",
                                                "command_class": "blocked"},
             "effect": "deny"},
        ]
        for pattern in old.get("destructive_tools") or []:
            rules.insert(-1, {
                "id": f"migrated-destructive-{len(rules)}",
                "match": {"tool": str(pattern)}, "effect": "ask",
            })
        for pattern in (old.get("tools") or {}):
            rules.insert(-1, {
                "id": f"migrated-tool-{len(rules)}",
                "match": {"tool": str(pattern)}, "effect": "ask",
            })
        security["policy"] = {
            "default": "allow",
            "default_policy": "chat",
            "roles": {
                "admin": {"grants": ["*"]},
                "user": {"grants": ["*"]},
            },
            "policies": {
                "chat": {"grants": ["*"], "scope": ["*"], "rules": rules},
            },
        }
        changes.append("added security.policy")

    for key in OLD_KEYS:
        if key in approvals:
            approvals.pop(key, None)
            changes.append(f"removed security.approvals.{key}")
        if key in security:
            security.pop(key, None)
            changes.append(f"removed security.{key}")
    if "approvals" in security:
        security["approvals"] = approvals
    data["security"] = security
    return data, changes


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="vira config migrate")
    parser.add_argument("--config", default=None)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    path = Path(args.config or "config.yaml")
    if not path.is_absolute():
        path = ROOT / path
    config = load_config(str(path))
    if not config:
        print(f"No config at {path}", file=sys.stderr)
        return 1
    migrated, changes = migrate(config)
    if not changes:
        print("Nothing to migrate.")
        return 0
    for change in changes:
        print(f"- {change}")
    if not args.write:
        print("\nDry run. Re-run with --write to update the file.")
        return 0
    backup = path.with_suffix(path.suffix + ".bak")
    shutil.copy2(path, backup)
    path.write_text(yaml.safe_dump(migrated, sort_keys=False, allow_unicode=True),
                    encoding="utf-8")
    print(f"\nWrote {path} (backup: {backup})")
    return 0
