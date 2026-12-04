#!/usr/bin/env python3
"""Export the VIRA Server OpenAPI schema for the documentation site.

The docs page ``docs/reference/api.md`` renders this file with Swagger UI, so
the published reference cannot drift from the routes in ``vira_server/api``.

Usage:
    python scripts/export_openapi.py [output_path]

The default output is ``docs/reference/openapi.json``. The file is generated and
git-ignored; CI regenerates it on every documentation build.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "docs" / "reference" / "openapi.json"


def main() -> int:
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT

    sys.path.insert(0, str(ROOT))

    from vira_server.api.app import create_app  # noqa: PLC0415
    from vira_server.platform.settings import ServerSettings  # noqa: PLC0415

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        settings = ServerSettings(
            data_dir=base / "data",
            workspace_root=base / "workspaces",
            storage_root=base / "storage",
        )
        app = create_app(settings)
        schema = app.openapi()

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")

    paths = len(schema.get("paths", {}))
    print(f"Wrote {paths} API paths to {output.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
