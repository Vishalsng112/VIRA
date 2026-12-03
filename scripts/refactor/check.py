"""Check the repository structure against code_rebase.md guardrails.

During the migration, baseline mode validates the recorded import-cycle
baseline and reports naming debt. Strict mode (Stage 13) enforces layers,
forbids cycles and vague names, and rejects stale paths.
"""
from __future__ import annotations

import argparse
import json
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inventory as inventory_module  # noqa: E402


@dataclass
class CheckResult:
    ok: bool
    mode: str
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    details: Dict[str, object] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, object]:
        return {
            "ok": self.ok,
            "mode": self.mode,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "details": self.details,
        }


def _root(value: Optional[str] = None) -> Path:
    if value:
        return Path(value).resolve()
    return Path(__file__).resolve().parents[2]


def load_config(root: Path) -> Dict[str, object]:
    path = root / "refactor.toml"
    if not path.is_file():
        raise FileNotFoundError(f"DEFAULT_CONFIG_NOT_FOUND: {path}")
    with path.open("rb") as handle:
        return tomllib.load(handle)


def _cycles(value: object) -> Set[frozenset[str]]:
    if not isinstance(value, list):
        return set()
    result = set()
    for item in value:
        if isinstance(item, list):
            result.add(frozenset(str(part) for part in item))
    return result


def _summary(cycles: Iterable[Iterable[str]]) -> List[List[str]]:
    return [sorted(str(part) for part in cycle) for cycle in cycles]


def _layer_errors(root: Path, config: Dict[str, object],
                  current: Dict[str, object]) -> List[str]:
    layers = config.get("layers") or {}
    if not isinstance(layers, dict):
        return ["refactor.toml: [layers] must be a table"]
    allowed_by_layer = {
        str(name): {str(item) for item in (value or [])}
        for name, value in layers.items()
    }
    edges = current.get("import_edges") or {}
    errors: List[str] = []
    for source, targets in edges.items():
        source_layer = str(source)
        if source_layer not in allowed_by_layer:
            errors.append(
                f"unknown layer '{source_layer}' has imports; add it to "
                "[layers] or move it under a target area")
            continue
        allowed = allowed_by_layer[source_layer]
        if "*" in allowed:
            continue
        for target in targets:
            if target not in allowed:
                errors.append(
                    f"layer violation: {source} imports {target}; "
                    f"allowed: {sorted(allowed)}")
    return errors


def check_repository(root: Optional[Path] = None, *,
                     mode: Optional[str] = None) -> CheckResult:
    root = _root(str(root) if root else None)
    config = load_config(root)
    requested = str(mode or "").strip().lower()
    if requested not in {"baseline", "strict"}:
        requested = "baseline" if (config.get("mode") or {}).get(
            "baseline", True) else "strict"
    current = inventory_module.inventory(root)
    errors: List[str] = []
    warnings: List[str] = []

    recorded = _cycles((config.get("cycles") or {}).get("baseline"))
    present = _cycles(current.get("cycles"))
    if requested == "baseline":
        if present != recorded:
            errors.append(
                "import-cycle baseline changed; update [cycles].baseline in "
                "refactor.toml deliberately")
    else:
        allowed = _cycles((config.get("cycles") or {}).get("allowed"))
        unexpected = present - allowed
        for cycle in _summary(unexpected):
            errors.append(
                f"unexpected import cycle ({len(cycle)}): {', '.join(cycle)}")

    path_config = config.get("paths") or {}
    forbidden = path_config.get("forbidden") or []
    ignored = path_config.get("ignore") or []
    stale = inventory_module.stale_references(
        root, [str(item) for item in forbidden],
        ignore=[str(item) for item in ignored])
    for item in stale:
        errors.append(
            f"stale path: {item['path']} references {item['token']}")

    vague_names = (config.get("naming") or {}).get("vague") or []
    vague = inventory_module.vague_files(
        root, [str(item) for item in vague_names])
    if vague:
        message = f"vague file names: {len(vague)}"
        if requested == "strict":
            errors.append(message)
        else:
            warnings.append(message)

    layer_findings = _layer_errors(root, config, current)
    if layer_findings:
        if requested == "strict":
            errors.extend(layer_findings)
        else:
            warnings.append(
                f"layer violations: {len(layer_findings)} "
                "(reported only; strict mode enforces them)")

    details = {
        "root": str(root),
        "top_level_packages": len(current["top_level_packages"]),
        "top_level_modules": len(current["top_level_modules"]),
        "python_files": current["python_files"],
        "test_modules": current["test_modules"],
        "cycles": current["cycles"],
        "vague_files": vague,
        "stale_references": stale,
        "layer_violations": layer_findings,
    }
    return CheckResult(
        ok=not errors,
        mode=requested,
        errors=errors,
        warnings=warnings,
        details=details,
    )


def _print_human(result: CheckResult) -> None:
    details = result.details
    print(f"mode: {result.mode}")
    print(f"packages: {details['top_level_packages']}  "
          f"modules: {details['top_level_modules']}  "
          f"python files: {details['python_files']}  "
          f"tests: {details['test_modules']}")
    cycles = details.get("cycles") or []
    print(f"import cycles: {len(cycles)}")
    for cycle in cycles:
        print(f"  {len(cycle)} packages: {', '.join(cycle)}")
    if details.get("vague_files"):
        print(f"vague files: {len(details['vague_files'])}")
    if details.get("stale_references"):
        print(f"stale references: {len(details['stale_references'])}")
    if details.get("layer_violations"):
        print(f"layer violations: {len(details['layer_violations'])}")
    if result.warnings:
        print("warnings:")
        for warning in result.warnings:
            print(f"  - {warning}")
    if result.errors:
        print("errors:")
        for error in result.errors:
            print(f"  - {error}")
    else:
        print("ok")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json", action="store_true")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--baseline", action="store_const", dest="mode",
                       const="baseline")
    group.add_argument("--strict", action="store_const", dest="mode",
                       const="strict")
    parser.set_defaults(mode=None)
    args = parser.parse_args(argv)
    try:
        result = check_repository(
            Path(args.root) if args.root else None, mode=args.mode)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result.as_dict(), indent=2))
    else:
        _print_human(result)
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
