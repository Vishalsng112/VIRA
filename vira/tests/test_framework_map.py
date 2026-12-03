"""The generated framework map must match the live component model.

If this fails, run ``python3 scripts/framework_map.py`` and commit the updated
Markdown, Mermaid and SVG output with the component change.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_framework_map_is_current():
    result = subprocess.run(
        [sys.executable, "scripts/framework_map.py", "--check", "--no-render"],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
