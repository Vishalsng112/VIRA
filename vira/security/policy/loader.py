"""Load ``security.policy`` into an immutable policy engine."""
from __future__ import annotations

from typing import Any, Dict, Iterable, Optional

from .engine import PolicyEngine
from .types import Decision, MATCH_FIELDS, PolicySet, Rule

DEFAULT_POLICY_NAME = "chat"

DEFAULT_RULES = (
    Rule("workspace-write-approval", Decision.ask, {
        "capability": "filesystem.write", "environment": "host_workspace"}),
    Rule("sensitive-command-approval", Decision.ask, {
        "capability": "process.inspect", "command_class": "sensitive_read"}),
    Rule("blocked-command", Decision.deny, {
        "capability": "process.inspect", "command_class": "blocked"}),
)

DEFAULT_POLICY = PolicySet(
    DEFAULT_POLICY_NAME, DEFAULT_RULES, default=Decision.allow,
    grants=("*",), expose=("*",))

DEFAULT_ROLES = {"admin": ("*",), "user": ("*",)}


def _parse_rules(raw: Any, policy_name: str) -> tuple:
    if not isinstance(raw, list):
        return ()
    rules = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(f"{policy_name}.rules[{index}] must be a mapping")
        rule_id = str(item.get("id") or f"rule-{index + 1}")
        try:
            effect = Decision(str(item.get("effect") or "deny").lower())
        except ValueError as exc:
            raise ValueError(
                f"{policy_name}/{rule_id}: effect must be allow, ask or deny") from exc
        match = item.get("match") or {}
        if not isinstance(match, dict):
            raise ValueError(f"{policy_name}/{rule_id}: match must be a mapping")
        unknown = set(match) - MATCH_FIELDS
        if unknown:
            raise ValueError(
                f"{policy_name}/{rule_id}: unknown match field(s): "
                + ", ".join(sorted(unknown)))
        rules.append(Rule(rule_id, effect,
                          {str(key): str(value) for key, value in match.items()}))
    return tuple(rules)


def _parse_grants(raw: Any, label: str) -> tuple:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ValueError(f"{label} must be a list of grant patterns")
    return tuple(str(item) for item in raw)


def load_policy(config: Optional[Dict[str, Any]] = None) -> PolicyEngine:
    config = config or {}
    default_name = str(config.get("default_policy") or DEFAULT_POLICY_NAME)
    default_effect = str(config.get("default") or "allow").lower()
    try:
        fallback = Decision(default_effect)
    except ValueError as exc:
        raise ValueError("security.policy.default must be allow, ask or deny") from exc

    roles: Dict[str, tuple] = dict(DEFAULT_ROLES)
    raw_roles = config.get("roles")
    if isinstance(raw_roles, dict):
        roles = {
            str(name): _parse_grants(
                (body or {}).get("grants") if isinstance(body, dict) else body,
                f"security.policy.roles.{name}.grants")
            for name, body in raw_roles.items()
        }

    def policy_set(name: str, body: Dict[str, Any]) -> PolicySet:
        return PolicySet(
            name,
            _parse_rules(body.get("rules"), name),
            default=fallback,
            grants=(_parse_grants(body.get("grants"), f"{name}.grants")
                    if "grants" in body else ("*",)),
            expose=(_parse_grants(body.get("expose"), f"{name}.expose")
                    if "expose" in body else ("*",)),
            scope=(_parse_grants(body.get("scope"), f"{name}.scope")
                   if "scope" in body else ("*",)),
        )

    policies: Dict[str, PolicySet] = {
        DEFAULT_POLICY_NAME: PolicySet(
            DEFAULT_POLICY_NAME, DEFAULT_RULES, default=fallback,
            grants=("*",), expose=("*",), scope=("*",)),
    }
    raw_policies = config.get("policies")
    if isinstance(raw_policies, dict):
        for name, body in raw_policies.items():
            body = body or {}
            if not isinstance(body, dict):
                raise ValueError(f"security.policy.policies.{name} must be a mapping")
            policies[str(name)] = policy_set(str(name), body)
    if default_name not in policies:
        policies[default_name] = PolicySet(
            default_name, DEFAULT_RULES, default=fallback,
            grants=("*",), expose=("*",), scope=("*",))
    return PolicyEngine(policies, default_policy=default_name, roles=roles)
