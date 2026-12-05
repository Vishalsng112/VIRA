#!/usr/bin/env python3
"""Export the frozen public client API schema for Flutter code generation."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "docs" / "reference" / "openapi-app-v1.json"
PREFIXES = ("/app/v1", "/admin/v1")


def _refs(value, found: set[str]) -> None:
    if isinstance(value, dict):
        reference = value.get("$ref")
        if isinstance(reference, str) and reference.startswith("#/components/schemas/"):
            found.add(reference.rsplit("/", 1)[-1])
        for item in value.values():
            _refs(item, found)
    elif isinstance(value, list):
        for item in value:
            _refs(item, found)


def main() -> int:
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT
    sys.path.insert(0, str(ROOT))

    from vira_server.api.app import create_app
    from vira_server.platform.settings import ServerSettings

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        app = create_app(ServerSettings(
            data_dir=base / "data",
            workspace_root=base / "workspaces",
            storage_root=base / "storage",
        ))
        schema = app.openapi()

    paths = {
        path: value
        for path, value in schema.get("paths", {}).items()
        if path.startswith(PREFIXES)
    }
    schemas = schema.get("components", {}).get("schemas", {})
    required: set[str] = set()
    _refs(paths, required)
    pending = list(required)
    while pending:
        name = pending.pop()
        definition = schemas.get(name)
        if definition is None:
            continue
        before = set(required)
        _refs(definition, required)
        pending.extend(required - before)

    frozen = {
        "openapi": schema.get("openapi", "3.1.0"),
        "info": {
            "title": "VIRA Public Client API",
            "version": "1.0.0",
            "description": (
                "Frozen contract for /app/v1 and /admin/v1. "
                "Internal /api/v1 routes are intentionally excluded."
            ),
        },
        "paths": paths,
        "components": {
            "schemas": {
                name: schemas[name]
                for name in sorted(required)
                if name in schemas
            },
        },
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {len(paths)} public paths to {output.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
