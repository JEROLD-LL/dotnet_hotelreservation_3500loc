#!/usr/bin/env python3
"""
Validate Mermaid syntax without rendering an image.

Pass Mermaid source only, without the surrounding Markdown fence. The tool uses
Mermaid's real parsers and prints either `VALID: <diagram type>` or an
`INVALID:` parse error with its line and expected tokens.

Diagrams must remain theme-neutral so the frontend can render the same source
in light or dark mode. Mermaid configuration directives, styling statements,
and custom CSS classes are invalid. Do not use `%%{...}%%`, `style`,
`classDef`, `linkStyle`, flowchart `class` assignments, or `:::class` syntax.
Structural `class` declarations remain valid inside a `classDiagram`.

This tool does not create SVG, PNG, or other files.

Parsing runs the vendored mermaid-parser-bundle (the parser the LegacyLeap
fsd-plugin used) through `mermaid_parse.mjs` under Node >= 20 or Bun. Set
LEAP_OS_JS_RUNTIME to a specific executable to choose one. Without a runtime the
tool reports every diagram INVALID rather than accept one it could not parse.

Usage:
    python3 validate_mermaid.py --code "graph TD; A-->B"
    python3 validate_mermaid.py --file /path/to/diagram.mmd
    echo "graph TD; A-->B" | python3 validate_mermaid.py --stdin
    ... --json   prints {"valid": ..., "type"|"message": ...} instead

Exit code 0 means valid.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence

RUNNER = Path(__file__).resolve().parent / "mermaid_parse.mjs"
RUNTIMES = ("node", "bun")
TIMEOUT_SECONDS = 120


def theme_violations(code: str) -> List[str]:
    """Theme-specific configuration the frontend cannot restyle (same rules as fsd-plugin)."""
    class_diagram = bool(re.search(r"^\s*classDiagram\b", code, re.MULTILINE))
    violations: List[str] = []
    for index, line in enumerate(code.split("\n"), 1):
        source = line.strip()
        if re.match(r"^%%\{", source):
            violations.append(f"line {index} uses a Mermaid configuration directive")
        elif re.match(r"^(style|classDef|linkStyle)\s", source) or (
            not class_diagram and re.match(r"^class\s", source)
        ):
            violations.append(f"line {index} uses a hardcoded styling statement")
        elif re.search(r":::[A-Za-z_][\w-]*", source):
            violations.append(f"line {index} assigns a custom CSS class")
    return violations


def find_runtime() -> Optional[str]:
    override = os.environ.get("LEAP_OS_JS_RUNTIME")
    if override:
        return shutil.which(override) or (override if os.path.isfile(override) else None)
    for name in RUNTIMES:
        found = shutil.which(name)
        if found:
            return found
    return None


def _parse_all(sources: Sequence[str]) -> List[Dict[str, object]]:
    """Run Mermaid's parsers over every source in one runtime process."""
    if not sources:
        return []
    runtime = find_runtime()
    if runtime is None:
        message = (
            "Mermaid parser unavailable: install Node.js 20+ or Bun (or set LEAP_OS_JS_RUNTIME) "
            "so diagrams can be parsed"
        )
        return [{"valid": False, "message": message} for _ in sources]
    try:
        completed = subprocess.run(
            [runtime, str(RUNNER)],
            input=json.dumps(list(sources)),
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
        )
        if completed.returncode != 0:
            raise RuntimeError(completed.stderr.strip() or f"exit code {completed.returncode}")
        results = json.loads(completed.stdout)
        if not isinstance(results, list) or len(results) != len(sources):
            raise RuntimeError("parser returned an unexpected result")
        return results
    except (OSError, subprocess.SubprocessError, RuntimeError, json.JSONDecodeError) as error:
        message = f"Mermaid parser failed to run ({os.path.basename(runtime)}): {error}"
        return [{"valid": False, "message": message} for _ in sources]


def validate_many(sources: Sequence[str]) -> List[Dict[str, object]]:
    """Validate several diagrams; theme policy first, then the real parser."""
    results: List[Optional[Dict[str, object]]] = []
    to_parse: List[str] = []
    for code in sources:
        violations = theme_violations(code)
        if violations:
            results.append({"valid": False, "message": f"Theme policy error: {'; '.join(violations)}"})
        else:
            results.append(None)
            to_parse.append(code)
    parsed = iter(_parse_all(to_parse))
    return [result if result is not None else next(parsed) for result in results]


def validate(code: str) -> Dict[str, object]:
    """Validate one diagram: {"valid": True, "type": ...} or {"valid": False, "message": ...}."""
    return validate_many([code])[0]


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Mermaid syntax without rendering.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--code", help="Mermaid source string (without Markdown fence)")
    group.add_argument("--file", help="Path to a file containing Mermaid source")
    group.add_argument("--stdin", action="store_true", help="Read Mermaid source from stdin")
    parser.add_argument("--json", action="store_true", help="Print the result as JSON")
    args = parser.parse_args()

    if args.code is not None:
        code = args.code
    elif args.file:
        try:
            code = Path(args.file).read_text(encoding="utf-8")
        except OSError as error:
            result = {"valid": False, "message": f"Cannot read {args.file}: {error}"}
            print(json.dumps(result) if args.json else f"INVALID: {result['message']}")
            return 1
    else:
        code = sys.stdin.read()

    result = validate(code)
    if args.json:
        print(json.dumps(result, indent=2))
    elif result["valid"]:
        print(f"VALID: {result['type']}")
    else:
        print(f"INVALID: {result['message']}")
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
