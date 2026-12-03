"""Static conformance checks for the component graph.

The supervisor resolves start order separately; this module covers the rules
that ordering cannot express: unique capability ownership, route-prefix
collisions and declared requirement versions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from vira.core.component_manifest import Capability, Manifest, Requirement

_CLAUSE = re.compile(r"^(>=|<=|>|<|==|=)?\s*(\d+)$")


class ConformanceError(ValueError):
    def __init__(self, findings: Sequence["Finding"]) -> None:
        self.findings = list(findings)
        super().__init__("; ".join(item.message for item in self.findings))


@dataclass(frozen=True)
class Finding:
    code: str
    component_id: str
    message: str

    def as_dict(self) -> Dict[str, str]:
        return {
            "code": self.code,
            "component_id": self.component_id,
            "message": self.message,
        }


def version_satisfies(version: int, expression: str) -> bool:
    """Evaluate a simple capability version expression.

    Supported forms: ``*``, ``1``, ``==1``, ``>=1``, ``<2`` and comma-separated
    combinations such as ``>=1,<2``.  This intentionally stays smaller than a
    full semver range parser because capability versions are integers.
    """
    value = str(expression or "*").strip()
    if value in {"", "*"}:
        return True
    for raw in value.split(","):
        clause = raw.strip()
        if not clause or clause == "*":
            continue
        match = _CLAUSE.match(clause)
        if match is None:
            return False
        operator = match.group(1) or "=="
        expected = int(match.group(2))
        if operator in {"=", "=="} and not version == expected:
            return False
        if operator == ">=" and not version >= expected:
            return False
        if operator == "<=" and not version <= expected:
            return False
        if operator == ">" and not version > expected:
            return False
        if operator == "<" and not version < expected:
            return False
    return True


def _capability_owners(manifests: Mapping[str, Manifest]) -> Dict[str, List[Tuple[str, Capability]]]:
    owners: Dict[str, List[Tuple[str, Capability]]] = {}
    for component_id, manifest in manifests.items():
        for capability in manifest.capabilities():
            owners.setdefault(capability.name, []).append(
                (component_id, capability))
    return owners


def _route_owners(manifests: Mapping[str, Manifest]) -> Dict[str, List[str]]:
    owners: Dict[str, List[str]] = {}
    for component_id, manifest in manifests.items():
        for route in manifest.routes:
            owners.setdefault(route.prefix, []).append(component_id)
    return owners


def validate_manifests(manifests: Mapping[str, Manifest]) -> List[Finding]:
    """Return all static graph violations without starting anything."""
    findings: List[Finding] = []
    owners = _capability_owners(manifests)

    for capability, providers in sorted(owners.items()):
        if len(providers) > 1:
            ids = ", ".join(component_id for component_id, _ in providers)
            findings.append(Finding(
                "duplicate_capability", providers[0][0],
                f"capability '{capability}' is provided by multiple "
                f"components: {ids}"))

    for prefix, component_ids in sorted(_route_owners(manifests).items()):
        if len(component_ids) > 1:
            findings.append(Finding(
                "route_collision", component_ids[0],
                f"route prefix '{prefix}' is owned by multiple components: "
                + ", ".join(component_ids)))

    for component_id, manifest in sorted(manifests.items()):
        for requirement in manifest.requires:
            findings.extend(_requirement_findings(
                component_id, requirement, manifests, owners))
    return findings


def _requirement_findings(
    component_id: str,
    requirement: Requirement,
    manifests: Mapping[str, Manifest],
    owners: Mapping[str, List[Tuple[str, Capability]]],
) -> List[Finding]:
    providers = owners.get(requirement.capability, [])
    if not providers and requirement.id in manifests:
        return []
    if not providers:
        if requirement.optional:
            return []
        return [Finding(
            "missing_requirement", component_id,
            f"{component_id}: missing required capability "
            f"'{requirement.capability}'")]
    if any(version_satisfies(capability.version, requirement.version)
           for _, capability in providers):
        return []
    offered = ", ".join(f"{component_id}@{capability.version}"
                        for component_id, capability in providers)
    return [Finding(
        "version_mismatch", component_id,
        f"{component_id}: requires '{requirement.capability}' "
        f"{requirement.version}, offered by {offered}")]


def assert_conformant(manifests: Mapping[str, Manifest],
                      component_ids: Optional[Iterable[str]] = None) -> None:
    """Raise :class:`ConformanceError` when the graph is invalid."""
    selected = manifests
    if component_ids is not None:
        keep = set(component_ids)
        selected = {key: value for key, value in manifests.items()
                    if key in keep}
    findings = validate_manifests(selected)
    if findings:
        raise ConformanceError(findings)
