"""Default policy rules for read-only built-in tools."""

from __future__ import annotations

from vira_server.security.contracts import PolicyRule


def read_only_policy_rules() -> tuple[PolicyRule, ...]:
    return (
        PolicyRule(
            rule_id="builtin-core",
            effect="allow",
            capability="tool.execute",
            resource_pattern="core.*",
        ),
        PolicyRule(
            rule_id="builtin-web-read",
            effect="allow",
            capability="web.read",
            resource_pattern="web.*",
        ),
        PolicyRule(
            rule_id="builtin-workspace-read",
            effect="allow",
            capability="workspace.read",
            resource_pattern="workspace.*",
        ),
        PolicyRule(
            rule_id="builtin-sandbox-read",
            effect="allow",
            capability="execution.read",
            resource_pattern="sandbox.*",
        ),
        PolicyRule(
            rule_id="builtin-database-read",
            effect="allow",
            capability="database.read",
            resource_pattern="database.*",
        ),
        PolicyRule(
            rule_id="builtin-knowledge-read",
            effect="allow",
            capability="knowledge.read",
            resource_pattern="knowledge.*",
        ),
        PolicyRule(
            rule_id="builtin-vira-read",
            effect="allow",
            capability="vira.read",
            resource_pattern="vira.*",
        ),
        PolicyRule(
            rule_id="external-mcp",
            effect="allow",
            capability="external.tool",
            resource_pattern="mcp_*",
        ),
        PolicyRule(
            rule_id="builtin-workspace-write",
            effect="allow",
            capability="workspace.write",
            resource_pattern="workspace.*",
        ),
        PolicyRule(
            rule_id="builtin-execution-manage",
            effect="ask",
            capability="execution.manage",
            resource_pattern="sandbox.*",
        ),
        PolicyRule(
            rule_id="builtin-execution-write",
            effect="ask",
            capability="execution.write",
            resource_pattern="sandbox.*",
        ),
        PolicyRule(
            rule_id="builtin-execution-run",
            effect="allow",
            capability="execution.run",
            resource_pattern="shell.*",
        ),
        PolicyRule(
            rule_id="builtin-knowledge-write",
            effect="ask",
            capability="knowledge.write",
            resource_pattern="knowledge.*",
        ),
    )
