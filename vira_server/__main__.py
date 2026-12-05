"""Command dispatcher for the new VIRA Server image."""

from __future__ import annotations

import argparse
import json
import sys

USAGE = """VIRA Server

Usage:
  python -m vira_server api [--config PATH]
  python -m vira_server worker [--config PATH]
  python -m vira_server health
  python -m vira_server doctor [--config PATH]
  python -m vira_server setup-check [--config PATH]
  python -m vira_server knowledge-eval [--config PATH] [--dataset PATH]
  python -m vira_server tool-eval [--config PATH] [--dataset PATH]
  python -m vira_server config-migrate --input PATH --output PATH
  python -m vira_server policy-explain --action ACTION --capability CAP \\
      --resource RESOURCE [--config PATH] [--user-id N] [--roles role1,role2]
"""


def _print(result) -> int:
    print(json.dumps(result.model_dump(mode="json"), sort_keys=True))
    return result.exit_code


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in {"-h", "--help", "help"}:
        print(USAGE)
        return 0
    command, rest = args[0], args[1:]
    if command == "api":
        from vira_server.api.__main__ import main as api_main

        return api_main(rest)
    if command == "worker":
        from vira_server.operations.worker import main as worker_main

        return worker_main(rest)
    if command == "health":
        from vira_server.platform.runtime import PlatformRuntime
        from vira_server.platform.settings import load_settings

        runtime = PlatformRuntime(load_settings())
        print(json.dumps(runtime.health().model_dump(mode="json"), sort_keys=True))
        return 0
    if command in {"doctor", "setup-check"}:
        from vira_server.cli import commands

        parser = argparse.ArgumentParser(prog=f"vira-server {command}")
        parser.add_argument("--config", default=None)
        parsed = parser.parse_args(rest)
        result = (
            commands.doctor(parsed.config)
            if command == "doctor"
            else commands.setup_check(parsed.config)
        )
        return _print(result)
    if command == "knowledge-eval":
        from vira_server.cli.knowledge_eval import main as golden_main

        return golden_main(rest)
    if command == "tool-eval":
        from vira_server.cli.tool_eval import main as tool_eval_main

        return tool_eval_main(rest)
    if command == "config-migrate":
        from vira_server.cli import commands

        parser = argparse.ArgumentParser(prog="vira-server config-migrate")
        parser.add_argument("--input", required=True)
        parser.add_argument("--output", required=True)
        parsed = parser.parse_args(rest)
        return _print(commands.config_migrate(parsed.input, parsed.output))
    if command == "migrate":
        from vira_server.cli.migration import LegacyImporter
        from vira_server.platform.settings import load_settings

        parser = argparse.ArgumentParser(prog="vira-server migrate")
        parser.add_argument("--source", required=True)
        parser.add_argument("--config", default=None)
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--report", default="")
        parsed = parser.parse_args(rest)
        importer = LegacyImporter(parsed.source, load_settings(parsed.config))
        report = importer.dry_run() if parsed.dry_run else importer.run()
        payload = json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True)
        if parsed.report:
            from pathlib import Path

            Path(parsed.report).write_text(payload, encoding="utf-8")
        print(payload)
        return 0 if all(item.status != "failed" for item in report.tables) else 1
    if command == "policy-explain":
        from vira_server.cli import commands

        parser = argparse.ArgumentParser(prog="vira-server policy-explain")
        parser.add_argument("--config", default=None)
        parser.add_argument("--action", required=True)
        parser.add_argument("--capability", required=True)
        parser.add_argument("--resource", required=True)
        parser.add_argument("--user-id", type=int, default=1)
        parser.add_argument("--roles", default="user")
        parsed = parser.parse_args(rest)
        return _print(commands.policy_explain(
            parsed.config,
            parsed.action,
            parsed.capability,
            parsed.resource,
            parsed.user_id,
            parsed.roles,
        ))
    print(f"Unknown command: {command}\n\n{USAGE}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
