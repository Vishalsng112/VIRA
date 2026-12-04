"""Doctor, setup check, configuration migration and policy explanation."""

from __future__ import annotations

import importlib
import shutil
from pathlib import Path
from typing import Any

import yaml

from vira_server.cli.contracts import CommandResult
from vira_server.platform.database import Database
from vira_server.platform.settings import ServerSettings, load_settings
from vira_server.security.contracts import PolicyRequest
from vira_server.security.policy import PolicyEngine
from vira_server.tools.policy_defaults import read_only_policy_rules


def _settings(config: str | None) -> ServerSettings:
    return load_settings(config)


def doctor(config: str | None = None) -> CommandResult:
    settings = _settings(config)
    checks: dict[str, bool] = {}
    detail: dict[str, Any] = {}
    checks["python"] = True
    for module in ("fastapi", "uvicorn", "yaml", "httpx", "cryptography"):
        try:
            importlib.import_module(module)
            checks[f"dependency:{module}"] = True
        except ImportError:
            checks[f"dependency:{module}"] = False
    checks["data_dir"] = _writable(settings.data_dir)
    checks["workspace_root"] = _writable(settings.workspace_root)
    checks["storage_root"] = _writable(settings.storage_root)
    database = Database.from_settings(settings)
    checks["database"] = database.health()
    checks["sqlite"] = shutil.which("sqlite3") is not None or database.backend() == "sqlite"
    detail["diagnostics"] = {
        "database": database.backend(),
        "data_dir": str(settings.data_dir),
        "environment": settings.environment,
    }
    ok = all(checks.values())
    summary = (
        "all checks passed" if ok else
        "failed checks: " + ", ".join(
            key for key, value in checks.items() if not value
        )
    )
    return CommandResult(
        command="doctor",
        ok=ok,
        exit_code=0 if ok else 1,
        summary=f"{summary} | database={detail['diagnostics']['database']}",
    )

def setup_check(config: str | None = None) -> CommandResult:
    settings = _settings(config)
    problems = []
    for name, path in (
        ("data_dir", settings.data_dir),
        ("workspace_root", settings.workspace_root),
        ("storage_root", settings.storage_root),
    ):
        if not _writable(path):
            problems.append(f"{name} is not writable")
    if settings.database_url and settings.database_url.startswith("postgres"):
        try:
            import psycopg
        except ImportError:
            problems.append("PostgreSQL support requires psycopg")
    ok = not problems
    return CommandResult(
        command="setup-check",
        ok=ok,
        exit_code=0 if ok else 1,
        summary="ready" if ok else "; ".join(problems),
    )


def config_migrate(input_path: str, output_path: str) -> CommandResult:
    source = Path(input_path)
    if not source.exists():
        return CommandResult(
            command="config-migrate",
            ok=False,
            exit_code=1,
            summary=f"configuration not found: {source}",
        )
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        return CommandResult(
            command="config-migrate",
            ok=False,
            exit_code=1,
            summary="configuration must be a mapping",
        )
    migrated = dict(data.get("server") or data)
    mapping = {
        "host": "api_host",
        "port": "api_port",
        "data": "data_dir",
        "workspaces": "workspace_root",
        "storage": "storage_root",
        "database": "database_url",
        "log": "log_level",
    }
    for old, new in mapping.items():
        if old in migrated and new not in migrated:
            migrated[new] = migrated.pop(old)
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(migrated, sort_keys=True), encoding="utf-8")
    return CommandResult(
        command="config-migrate",
        ok=True,
        summary=f"wrote {target}",
    )


def policy_explain(
    config: str | None,
    action: str,
    capability: str,
    resource: str,
    user_id: int = 1,
    roles: str = "user",
) -> CommandResult:
    settings = _settings(config)
    database = Database.from_settings(settings)
    rules = list(read_only_policy_rules())
    try:
        from vira_server.api.persistence import build_ownership_registry
        from vira_server.security.store import PolicyRuleStore

        stored = PolicyRuleStore(database, build_ownership_registry()).list_rules()
        rules.extend(stored)
    except Exception:
        pass
    engine = PolicyEngine(tuple(rules))
    from vira_server.identity.contracts import UserPrincipal

    decision = engine.authorize(PolicyRequest(
        principal=UserPrincipal(
            user_id=user_id,
            public_id=str(user_id),
            username=f"user{user_id}",
            roles=tuple(item.strip() for item in roles.split(",") if item.strip()),
        ),
        action=action,
        capability=capability,
        resource=resource,
    ))
    return CommandResult(
        command="policy-explain",
        ok=True,
        summary=(
            f"{decision.decision.value}: {decision.reason} "
            f"(rule {decision.rule_id})"
        ),
    )


def _writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".vira-write-check"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False
