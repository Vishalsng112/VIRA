#!/usr/bin/env python3
"""Run the deterministic strategy evaluation and print comparable results.

Examples::

    python3 scripts/evaluate.py
    python3 scripts/evaluate.py --json
    python3 scripts/evaluate.py --write
    python3 scripts/evaluate.py --strategies react review --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vira_server.evaluation.strategies import run_all  # noqa: E402

DEFAULT_JSON = "docs/dev/evaluations/strategy-evaluation.json"
DEFAULT_MARKDOWN = "docs/dev/evaluations/strategy-evaluation.md"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--strategies",
        nargs="+",
        metavar="NAME",
        help="Limit the evaluation to these strategies.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the JSON report instead of Markdown.",
    )
    parser.add_argument(
        "--write",
        nargs="?",
        const="both",
        choices=["both", "json", "markdown"],
        help="Write results under docs/dev/evaluations/.",
    )
    parser.add_argument(
        "--input-cost-per-1m",
        type=float,
        default=0.0,
        help="USD per one million input tokens.",
    )
    parser.add_argument(
        "--output-cost-per-1m",
        type=float,
        default=0.0,
        help="USD per one million output tokens.",
    )
    args = parser.parse_args()

    report = run_all(
        args.strategies,
        input_cost_per_1m=args.input_cost_per_1m,
        output_cost_per_1m=args.output_cost_per_1m,
    )
    print(
        json.dumps(report.as_dict(), indent=2)
        if args.json
        else report.markdown()
    )
    if args.write:
        target = ROOT / (
            DEFAULT_JSON if args.write == "json" else DEFAULT_MARKDOWN
        )
        if args.write in {"both", "json"}:
            json_path = ROOT / DEFAULT_JSON
            json_path.parent.mkdir(parents=True, exist_ok=True)
            json_path.write_text(
                json.dumps(report.as_dict(), indent=2) + "\n",
                encoding="utf-8",
            )
            target = json_path
        if args.write in {"both", "markdown"}:
            markdown_path = ROOT / DEFAULT_MARKDOWN
            markdown_path.parent.mkdir(parents=True, exist_ok=True)
            markdown_path.write_text(
                report.markdown() + "\n",
                encoding="utf-8",
            )
            target = markdown_path
        if args.write == "both":
            print(
                f"\nWrote {DEFAULT_JSON} and {DEFAULT_MARKDOWN}",
                file=sys.stderr,
            )
        else:
            print(f"\nWrote {target}", file=sys.stderr)
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
