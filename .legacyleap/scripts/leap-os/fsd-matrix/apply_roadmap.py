#!/usr/bin/env python3
"""Re-label an existing dependency matrix after a roadmap sync, without rebuilding it."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from build_matrix import apply_roadmap, write_json


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--roadmap", type=Path, required=True, help="roadmap sync snapshot JSON")
    parser.add_argument("--output", type=Path, help="defaults to overwriting --matrix")
    args = parser.parse_args(argv)
    try:
        matrix = json.loads(args.matrix.read_text(encoding="utf-8"))
        snapshot = json.loads(args.roadmap.read_text(encoding="utf-8"))
        issues = apply_roadmap(matrix, snapshot)
        write_json(args.output or args.matrix, matrix)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    blocks = sum(1 for dep in matrix["dependencies"] if dep["type"] == "blocks")
    print(f"OK: relabelled blocks={blocks} issues={len(issues)}")
    for issue in issues:
        print(f"WARN: {issue['code']}: {issue['detail']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
