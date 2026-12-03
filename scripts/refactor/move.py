"""Move a package or module and rewrite its references.

Examples:

    python3 scripts/refactor/move.py --from vira/tooling --to vira/tools --dry-run
    python3 scripts/refactor/move.py --from vira/tooling --to vira/tools
    python3 scripts/refactor/move.py --from vira/tooling --to vira/tools --check

The tool uses ``git mv`` for tracked paths, rewrites Python imports with
LibCST, and rewrites dotted/path references in text files. It never changes
behaviour and never performs a copy-and-delete.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inventory as inventory_module  # noqa: E402

try:
    import libcst as cst
except ImportError:  # pragma: no cover - reported at runtime
    cst = None

TEXT_SUFFIXES = {
    ".py", ".md", ".yaml", ".yml", ".json", ".toml", ".sh", ".cfg", ".ini",
    ".txt",
}
SKIP_PARTS = {
    ".git", ".venv", "__pycache__", "node_modules", "dist", "build", "data",
    "client", "site", "site-pdf",
}
SKIP_PREFIXES = ("vira/web/static", "vira/web/frontend")


def _root(value: Optional[str] = None) -> Path:
    if value:
        return Path(value).resolve()
    return Path(__file__).resolve().parents[2]


def _rel(path: Path, root: Path) -> Path:
    try:
        return path.resolve().relative_to(root.resolve())
    except ValueError as exc:
        raise SystemExit(f"path must stay inside {root}: {path}") from exc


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


def _module_for(path: Path, root: Path) -> str:
    relative = _rel(path, root)
    if relative.suffix == ".py":
        relative = relative.with_suffix("")
    parts = list(relative.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _path_ref(path: Path, root: Path) -> str:
    return _rel(path, root).as_posix()


def _reference_files(root: Path) -> List[Path]:
    try:
        result = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=root, capture_output=True, text=True, check=True,
        )
        paths = [
            root / line.strip()
            for line in result.stdout.splitlines()
            if line.strip()
        ]
    except (OSError, subprocess.SubprocessError):
        paths = [
            path for path in root.rglob("*")
            if path.is_file()
        ]
    return sorted(
        path for path in paths
        if path.is_file()
        and path.suffix in TEXT_SUFFIXES
        and not _skipped(path, root)
    )


def _ignored(path: Path, root: Path, patterns: Iterable[str]) -> bool:
    relative = _rel(path, root).as_posix()
    for pattern in patterns:
        item = str(pattern).strip("/")
        if relative == item or relative.startswith(item + "/"):
            return True
    return False


def _matches(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def _dotted(node: Any) -> str:
    if cst is None:
        return ""
    if isinstance(node, cst.Name):
        return node.value
    if isinstance(node, cst.Attribute):
        return _dotted(node.value) + "." + node.attr.value
    return ""


def _relative_absolute(file_path: Path, root: Path, level: int,
                       module: str) -> str:
    try:
        relative = _rel(file_path, root / "vira")
    except SystemExit:
        return ""
    parts = list(relative.parent.parts)
    if level > 1:
        keep = max(0, len(parts) - (level - 1))
        parts = parts[:keep]
    suffix = [part for part in (module or "").split(".") if part]
    return "vira." + ".".join([*parts, *suffix])


class _ImportRewriter(cst.CSTTransformer if cst else object):
    def __init__(self, old_prefix: str, new_prefix: str,
                 old_file: Path, root: Path) -> None:
        self.old_prefix = old_prefix
        self.new_prefix = new_prefix
        self.old_file = old_file
        self.root = root
        self.changes = 0

    def _new_name(self, full: str) -> str:
        return self.new_prefix + full[len(self.old_prefix):]

    def leave_Import(self, original_node, updated_node):
        names = []
        changed = False
        for alias in updated_node.names:
            full = _dotted(alias.name)
            if _matches(full, self.old_prefix):
                new_full = self._new_name(full)
                alias = alias.with_changes(
                    name=cst.parse_expression(new_full))
                changed = True
            names.append(alias)
        if changed:
            self.changes += 1
            return updated_node.with_changes(names=names)
        return updated_node

    def leave_ImportFrom(self, original_node, updated_node):
        level = len(original_node.relative)
        if level:
            absolute = _relative_absolute(
                self.old_file, self.root, level,
                _dotted(original_node.module) if original_node.module else "")
        else:
            absolute = _dotted(original_node.module) if original_node.module else ""
        if not _matches(absolute, self.old_prefix):
            return updated_node
        new_absolute = self._new_name(absolute)
        self.changes += 1
        return updated_node.with_changes(
            module=cst.parse_expression(new_absolute),
            relative=(),
        )


def _rewrite_python(path: Path, root: Path, old_prefix: str,
                    new_prefix: str,
                    old_file: Optional[Path] = None) -> Tuple[str, int]:
    if cst is None:
        raise SystemExit(
            "libcst is required for Python import rewriting; "
            "install requirements-dev.txt")
    text = path.read_text(encoding="utf-8")
    try:
        module = cst.parse_module(text)
    except cst.ParserSyntaxError:
        return text, 0
    transformer = _ImportRewriter(
        old_prefix, new_prefix, old_file or path, root)
    updated = module.visit(transformer)
    return updated.code, transformer.changes


def _replace_text(text: str, old_path: str, new_path: str,
                  old_module: str, new_module: str) -> Tuple[str, int]:
    count = 0
    if old_path and old_path != new_path:
        pattern = re.compile(
            r"(?<![A-Za-z0-9_.-])" + re.escape(old_path) +
            r"(?![A-Za-z0-9_.-])")
        text, n = pattern.subn(new_path, text)
        count += n
    if old_module and old_module != new_module:
        pattern = re.compile(
            r"(?<![A-Za-z0-9_])" + re.escape(old_module) +
            r"(?![A-Za-z0-9_])")
        text, n = pattern.subn(new_module, text)
        count += n
    return text, count


def _rewrite_references(root: Path, old: Path, new: Path, *,
                        ignore: Iterable[str] = (),
                        dry_run: bool = False) -> List[Dict[str, Any]]:
    old_path = _path_ref(old, root)
    new_path = _path_ref(new, root)
    old_module = _module_for(old, root)
    new_module = _module_for(new, root)
    changes: List[Dict[str, Any]] = []
    for path in _reference_files(root):
        if _ignored(path, root, ignore):
            continue
        target = path
        old_file = path
        try:
            relative = path.resolve().relative_to(new.resolve())
            target = old / relative
        except ValueError:
            pass
        if target != path:
            old_file = target
        if path.suffix == ".py":
            text, n = _rewrite_python(
                path, root, old_module, new_module, old_file)
        else:
            text = path.read_text(encoding="utf-8")
            n = 0
        text, m = _replace_text(
            text, old_path, new_path, old_module, new_module)
        total = n + m
        if total:
            changes.append({
                "path": _rel(path, root).as_posix(),
                "references": total,
            })
            if not dry_run:
                path.write_text(text, encoding="utf-8")
    return changes


def _git_move(root: Path, old: Path, new: Path, dry_run: bool) -> str:
    old_rel = _rel(old, root).as_posix()
    new_rel = _rel(new, root).as_posix()
    if dry_run:
        return "git mv (dry run)"
    new.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["git", "mv", old_rel, new_rel],
        cwd=root, capture_output=True, text=True,
    )
    if result.returncode == 0:
        return "git mv"
    if (root / old_rel).exists():
        shutil.move(str(old), str(new))
        return "filesystem move (source was untracked)"
    raise SystemExit(
        f"could not move {old_rel} -> {new_rel}: {result.stderr.strip()}")


def _check(root: Path, old: Optional[Path], new: Optional[Path],
           ignore: Iterable[str]) -> List[str]:
    errors: List[str] = []
    if old is not None:
        if old.exists():
            errors.append(f"old path still exists: {_path_ref(old, root)}")
        if new is not None and not new.exists():
            errors.append(f"new path does not exist: {_path_ref(new, root)}")
        old_path = _path_ref(old, root)
        old_module = _module_for(old, root)
        for path in _reference_files(root):
            if _ignored(path, root, ignore):
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            if old_path in text or old_module in text:
                errors.append(
                    f"stale reference in {_rel(path, root).as_posix()}")
    else:
        config = _load_config(root)
        forbidden = (config.get("paths") or {}).get("forbidden") or []
        hits = inventory_module.stale_references(
            root, [str(item) for item in forbidden],
            ignore=[str(item) for item in ignore])
        for item in hits:
            errors.append(
                f"stale path: {item['path']} references {item['token']}")
    return errors


def _load_config(root: Path) -> Dict[str, Any]:
    path = root / "refactor.toml"
    if not path.is_file():
        return {}
    with path.open("rb") as handle:
        return tomllib.load(handle)


def move(root: Path, old: Path, new: Path, *, dry_run: bool = False,
         ignore: Iterable[str] = ()) -> Dict[str, Any]:
    old_rel = _rel(old, root)
    new_rel = _rel(new, root)
    if not old.exists():
        raise SystemExit(f"source does not exist: {old_rel.as_posix()}")
    if new.exists():
        raise SystemExit(f"destination already exists: {new_rel.as_posix()}")
    if old_rel == new_rel:
        raise SystemExit("source and destination are the same")
    moved_with = _git_move(root, old, new, dry_run)
    changes = _rewrite_references(
        root, old, new, ignore=ignore, dry_run=dry_run)
    return {
        "ok": True,
        "dry_run": bool(dry_run),
        "from": old_rel.as_posix(),
        "to": new_rel.as_posix(),
        "move": moved_with,
        "changed_files": changes,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=None)
    parser.add_argument("--from", dest="source", default=None)
    parser.add_argument("--to", dest="destination", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = _root(args.root)
    config = _load_config(root)
    ignore = (config.get("paths") or {}).get("ignore") or []
    old = _rel(root / args.source, root) if args.source else None
    new = _rel(root / args.destination, root) if args.destination else None
    if args.check:
        errors = _check(root, old, new, ignore)
        if args.json:
            print(json.dumps({"ok": not errors, "errors": errors}, indent=2))
        else:
            if errors:
                for error in errors:
                    print(error)
            else:
                print("ok")
        return 0 if not errors else 1
    if old is None or new is None:
        parser.error("--from and --to are required unless --check is used")
    try:
        result = move(root, old, new, dry_run=args.dry_run, ignore=ignore)
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"{result['move']}: {result['from']} -> {result['to']}")
        for item in result["changed_files"]:
            print(f"  rewrite {item['path']} ({item['references']} refs)")
        if result["dry_run"]:
            print("dry run: no files were moved or written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
