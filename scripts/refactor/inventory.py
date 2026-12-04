"""Inventory and import-graph report for the repository restructure.

Run from the repository root:

    python3 scripts/refactor/inventory.py
    python3 scripts/refactor/inventory.py --json
"""
from __future__ import annotations

import argparse
import ast
import json
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Set, Tuple

SKIP_PARTS = {
    "__pycache__", ".git", ".venv", "node_modules", "dist", "build", "data",
    "vira_companion", "site", "site-pdf",
}
SKIP_PREFIXES = ("vira_server/web/static", "vira_server/web/frontend")
SKIP_TOP_LEVEL = {"tests", "web", "__pycache__"}
DEFAULT_VAGUE = {"base.py", "common.py", "utils.py", "helpers.py"}


def _root(value: str | None = None) -> Path:
    if value:
        return Path(value).resolve()
    return Path(__file__).resolve().parents[2]


def _skipped(path: Path, root: Path) -> bool:
    try:
        relative = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return True
    parts = set(relative.split("/"))
    if parts & SKIP_PARTS:
        return True
    if relative.startswith("session-") and relative.endswith(".md"):
        return True
    return any(relative == prefix or relative.startswith(prefix + "/")
               for prefix in SKIP_PREFIXES)


def top_level_packages(root: Path) -> List[str]:
    package = root / "vira_server"
    result = []
    for path in sorted(package.iterdir()):
        if not path.is_dir() or path.name in SKIP_TOP_LEVEL:
            continue
        if any(child.suffix == ".py" for child in path.iterdir()):
            result.append(path.name)
    return result


def top_level_modules(root: Path) -> List[str]:
    package = root / "vira_server"
    return sorted(path.stem for path in package.glob("*.py"))


def python_files(root: Path) -> List[Path]:
    package = root / "vira_server"
    return sorted(
        path for path in package.rglob("*.py")
        if not _skipped(path, root)
    )


def test_modules(root: Path) -> List[Path]:
    return sorted((root / "vira_server" / "tests").rglob("test_*.py"))


def _relative_module(path: Path, root: Path, level: int,
                     module: str) -> str:
    relative = path.resolve().relative_to((root / "vira_server").resolve())
    if relative.name == "__init__.py":
        package_parts = relative.parent.parts
    else:
        package_parts = relative.parent.parts
    if level <= 1:
        base = package_parts
    else:
        keep = max(0, len(package_parts) - (level - 1))
        base = package_parts[:keep]
    suffix = tuple(part for part in (module or "").split(".") if part)
    parts = (*base, *suffix)
    return "vira_server." + ".".join(parts) if parts else "vira_server"


def imports_from(path: Path, root: Path) -> Iterable[str]:
    """Yield module-level imports only.

    Function-local imports are explicit lazy boundaries: they do not create an
    import-time package cycle and are excluded from the dependency graph.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeError):
        return
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("vira_server."):
                    yield alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                yield _relative_module(
                    path, root, int(node.level), node.module or "")
            elif node.module and node.module.startswith("vira_server."):
                yield node.module


def _top(name: str) -> str | None:
    if not name.startswith("vira_server."):
        return None
    parts = name.split(".")
    return parts[1] if len(parts) > 1 else None


def import_edges(root: Path) -> Dict[str, Set[str]]:
    packages = set(top_level_packages(root))
    edges: Dict[str, Set[str]] = {name: set() for name in packages}
    for path in python_files(root):
        source = path.relative_to(root / "vira_server").parts[0]
        if source not in packages:
            continue
        for module in imports_from(path, root):
            target = _top(module)
            if target in packages and target != source:
                edges[source].add(target)
    return edges


def strongly_connected(edges: Dict[str, Set[str]]) -> List[List[str]]:
    index = 0
    stack: List[str] = []
    on_stack: Set[str] = set()
    indices: Dict[str, int] = {}
    low: Dict[str, int] = {}
    components: List[List[str]] = []

    def visit(node: str) -> None:
        nonlocal index
        indices[node] = low[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)
        for target in edges.get(node, ()):
            if target not in indices:
                visit(target)
                low[node] = min(low[node], low[target])
            elif target in on_stack:
                low[node] = min(low[node], indices[target])
        if low[node] == indices[node]:
            component = []
            while True:
                current = stack.pop()
                on_stack.discard(current)
                component.append(current)
                if current == node:
                    break
            if len(component) > 1:
                components.append(sorted(component))

    for node in sorted(edges):
        if node not in indices:
            visit(node)
    return sorted(components, key=lambda item: (len(item), item))


def stale_references(root: Path,
                     forbidden: Iterable[str],
                     ignore: Iterable[str] = ()) -> List[Dict[str, str]]:
    tokens = [str(token) for token in forbidden if token]
    if not tokens:
        return []
    ignored = [str(item).strip("/") for item in ignore if str(item).strip()]
    hits: List[Dict[str, str]] = []
    suffixes = {".py", ".md", ".yaml", ".yml", ".json", ".toml", ".sh"}
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix not in suffixes:
            continue
        if _skipped(path, root):
            continue
        relative = path.relative_to(root).as_posix()
        if any(relative == item or relative.startswith(item + "/")
               for item in ignored):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        for token in tokens:
            if token in text:
                hits.append({"path": relative, "token": token})
    return sorted(hits, key=lambda item: (item["path"], item["token"]))


def vague_files(root: Path,
                names: Iterable[str] = DEFAULT_VAGUE) -> List[str]:
    wanted = set(names)
    return sorted(
        path.relative_to(root).as_posix()
        for path in python_files(root)
        if path.name in wanted
    )


def inventory(root: Path | None = None,
              *, forbidden: Iterable[str] = (),
              ignore_paths: Iterable[str] = (),
              vague: Iterable[str] = DEFAULT_VAGUE) -> Dict[str, object]:
    root = _root(str(root) if root else None)
    edges = import_edges(root)
    return {
        "root": str(root),
        "top_level_packages": top_level_packages(root),
        "top_level_modules": top_level_modules(root),
        "python_files": len(python_files(root)),
        "test_modules": len(test_modules(root)),
        "import_edges": {
            source: sorted(targets) for source, targets in sorted(edges.items())
        },
        "cycles": strongly_connected(edges),
        "vague_files": vague_files(root, vague),
        "stale_references": stale_references(
            root, forbidden, ignore=ignore_paths),
    }


def _print_human(data: Dict[str, object]) -> None:
    print(f"Repository: {data['root']}")
    print(f"Top-level packages: {len(data['top_level_packages'])}")
    print(f"Top-level modules: {len(data['top_level_modules'])}")
    print(f"Python files: {data['python_files']}")
    print(f"Test modules: {data['test_modules']}")
    print("Import cycles:")
    if not data["cycles"]:
        print("  none")
    for cycle in data["cycles"]:
        print(f"  {len(cycle)} packages: {', '.join(cycle)}")
    if data["vague_files"]:
        print("Vague file names:")
        for path in data["vague_files"]:
            print(f"  {path}")
    if data["stale_references"]:
        print("Stale references:")
        for item in data["stale_references"]:
            print(f"  {item['path']}: {item['token']}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--forbidden", action="append", default=[])
    parser.add_argument("--vague", action="append", default=None)
    args = parser.parse_args(argv)
    vague = args.vague if args.vague is not None else DEFAULT_VAGUE
    data = inventory(
        Path(args.root) if args.root else None,
        forbidden=args.forbidden,
        vague=vague,
    )
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        _print_human(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
