#!/usr/bin/env python3
"""
Render a Jinja2 template file and write the result to a file.

Use this to assemble a final document (for example `Latest_fsd.md` / `Latest_tsd.md`)
from a vendored `.md.j2` template. Provide absolute paths.

Two ways to supply context:

1. `--context` — path to a JSON object used directly as the render context.
2. `--fragments` — path to a directory of section fragment `*.json` files. Each
   fragment must include a dotted `template_path` key; the tool nests the rest of
   the object at that path. `*.lineage.json` files are ignored. When both
   `--fragments` and `--context` are set, the assembled object is also written to
   `--context` as an artifact.

The template is rendered with a Jinja2 environment (autoescape off,
`trim_blocks`/`lstrip_blocks` on) that supports the common Jinja constructs used by
the LegacyLeap document templates (`if`, `for`, `set`, and the `default`/
`capitalize` filters).

Every ```mermaid fence in the rendered document is parsed before anything is
written. If any diagram fails to parse the tool writes nothing and reports the
offending line, nearest heading, and grammar error, so fix the Mermaid in the
source fragment and call the tool again.

The same validation rejects theme-specific configuration, styling statements,
and custom CSS classes. Mermaid source must stay theme-neutral so the frontend
can apply its current light or dark theme.

Required: `--template`, `--output`. Provide either `--context` or `--fragments` (or both).

Usage:
    python3 render_template.py --template /path/to/template.md.j2 --output /path/to/output.md --context /path/to/context.json
    python3 render_template.py --template /path/to/template.md.j2 --output /path/to/output.md --fragments /path/to/fragments/
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

try:
    from jinja2 import ChainableUndefined, Environment
except ImportError:
    print(
        json.dumps(
            {
                "ok": False,
                "error": "jinja2 is not installed. Install it with: pip install jinja2",
            },
            indent=2,
        )
    )
    sys.exit(1)


# ---------------------------------------------------------------------------
# Nunjucks-compatible Jinja environment
#
# The LegacyLeap fsd-plugin rendered these templates with Nunjucks (autoescape
# off, trimBlocks, lstripBlocks, throwOnUndefined false). Jinja2 differs in a few
# ways that change the output, so this environment matches Nunjucks:
# - a missing value (at any depth) renders empty instead of raising;
# - `obj.key` on a JSON object reads the key, never a dict method (`doc.items`);
# - null renders empty, booleans as true/false, whole floats without ".0";
# - the template's trailing newline is kept;
# - `{# comments #}` leave their line break behind (trimBlocks skips comments).
# ---------------------------------------------------------------------------

_COMMENT = re.compile(r"\{#.*?#\}", re.DOTALL)


class _NunjucksEnvironment(Environment):
    def getattr(self, obj, attribute):
        if isinstance(obj, dict):
            if attribute in obj:
                return obj[attribute]
            return self.undefined(obj=obj, name=attribute)
        return super().getattr(obj, attribute)


def _finalize(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _environment() -> Environment:
    return _NunjucksEnvironment(
        autoescape=False,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
        undefined=ChainableUndefined,
        finalize=_finalize,
    )


def _strip_comments(source: str) -> str:
    return _COMMENT.sub("", source)


# ---------------------------------------------------------------------------
# Mermaid fence extraction & validation (validation is shared with validate_mermaid.py)
# ---------------------------------------------------------------------------

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from validate_mermaid import validate_many  # noqa: E402


def _extract_fences(markdown: str) -> list[dict]:
    """Extract ```mermaid fences with line numbers and nearest heading."""
    lines = markdown.split("\n")
    found: list[dict] = []
    heading = ""
    idx = 0

    while idx < len(lines):
        atx = re.match(r"^ {0,3}#{1,6}\s+(.*)", lines[idx])
        if atx:
            heading = atx.group(1).strip()
            idx += 1
            continue

        open_match = re.match(r"^( {0,3})(`{3,}|~{3,})\s*([^\s`]*)", lines[idx])
        if not open_match:
            idx += 1
            continue

        indent_len = len(open_match.group(1))
        fence_char = open_match.group(2)[0]
        fence_len = len(open_match.group(2))
        lang = open_match.group(3)

        dedent_re = re.compile(r"^ {0," + str(indent_len) + r"}")
        close_re = re.compile(
            r"^ {0,3}" + re.escape(fence_char) + r"{" + str(fence_len) + r",}\s*$"
        )

        body: list[str] = []
        cursor = idx + 1
        while cursor < len(lines) and not close_re.match(lines[cursor]):
            body.append(dedent_re.sub("", lines[cursor]))
            cursor += 1

        if lang.lower() == "mermaid":
            found.append(
                {"code": "\n".join(body), "line": idx + 1, "heading": heading}
            )
        idx = cursor + 1

    return found


# ---------------------------------------------------------------------------
# Context assembly
# ---------------------------------------------------------------------------

def _build_context_from_fragments(fragments_dir: str) -> tuple[bool, dict | str]:
    """Build context from fragment JSON files in a directory."""
    frag_path = Path(fragments_dir)
    if not frag_path.is_dir():
        return False, f"Fragments directory not found: {fragments_dir}"

    files = sorted(
        f.name
        for f in frag_path.iterdir()
        if f.is_file()
        and f.name.endswith(".json")
        and not f.name.endswith(".lineage.json")
    )

    context: dict = {}
    for name in files:
        filepath = frag_path / name
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                fragment = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            return False, f"Failed to read fragment {name}: {e}"

        if not isinstance(fragment, dict):
            return False, f"Fragment is not a JSON object: {name}"

        template_path = fragment.get("template_path")
        if not isinstance(template_path, str) or not template_path:
            return False, f"Fragment missing string template_path: {name}"

        rest = {k: v for k, v in fragment.items() if k != "template_path"}
        _assign_path(context, template_path, rest)

    return True, context


def _assign_path(root: dict, dotted: str, value: object) -> None:
    """Assign a value at a dotted path inside a nested dict."""
    keys = dotted.split(".")
    node = root
    for key in keys[:-1]:
        if key not in node or not isinstance(node[key], dict):
            node[key] = {}
        node = node[key]
    node[keys[-1]] = value


def _build_context(
    fragments_dir: str | None, context_path: str | None
) -> tuple[bool, dict | str]:
    if fragments_dir:
        return _build_context_from_fragments(fragments_dir)

    if not context_path:
        return False, "Provide either --context or --fragments."

    try:
        with open(context_path, "r", encoding="utf-8") as f:
            parsed = json.load(f)
    except FileNotFoundError:
        return False, f"Context not found: {context_path}"
    except json.JSONDecodeError as e:
        return False, f"Context is not valid JSON: {context_path}: {e}"

    if not isinstance(parsed, dict):
        return False, f"Context is not a JSON object: {context_path}"

    return True, parsed


# ---------------------------------------------------------------------------
# Main rendering logic
# ---------------------------------------------------------------------------

def render(
    template_path: str,
    output_path: str,
    context_path: str | None = None,
    fragments_dir: str | None = None,
) -> dict:
    """
    Render a Jinja2 template and write the result.

    Returns a result dict with status and metadata.
    """

    def meta(exit_code: int, nbytes: int = 0, mermaid_blocks: int = 0, mermaid_invalid: int = 0) -> dict:
        return {
            "template": template_path,
            "context": context_path,
            "fragments": fragments_dir,
            "output": output_path,
            "bytes": nbytes,
            "mermaid_blocks": mermaid_blocks,
            "mermaid_invalid": mermaid_invalid,
            "exit_code": exit_code,
        }

    # Read template
    try:
        with open(template_path, "r", encoding="utf-8") as f:
            template_source = f.read()
    except FileNotFoundError:
        return {
            "ok": False,
            "message": f"Template not found: {template_path}",
            "metadata": meta(1),
        }

    # Build context
    ok, result = _build_context(fragments_dir, context_path)
    if not ok:
        return {"ok": False, "message": result, "metadata": meta(1)}
    context = result

    # Write assembled context artifact when both fragments and context are provided
    if fragments_dir and context_path:
        os.makedirs(os.path.dirname(context_path), exist_ok=True)
        with open(context_path, "w", encoding="utf-8") as f:
            json.dump(context, f, indent=2, ensure_ascii=False)
            f.write("\n")

    # Render template
    env = _environment()

    try:
        tmpl = env.from_string(_strip_comments(template_source))
        content = tmpl.render(context)
    except Exception as e:
        return {
            "ok": False,
            "message": f"Failed to render {os.path.basename(template_path)}: {e}",
            "metadata": meta(1),
        }

    # Validate all Mermaid fences before writing
    diagrams = _extract_fences(content)
    broken: list[str] = []
    for fence, vresult in zip(diagrams, validate_many([fence["code"] for fence in diagrams])):
        if not vresult["valid"]:
            heading_note = f" ({fence['heading']})" if fence["heading"] else ""
            broken.append(
                f"- line {fence['line']}{heading_note}: {vresult['message']}"
            )

    if broken:
        msg_lines = [
            f"Refusing to write {os.path.basename(output_path)}: "
            f"{len(broken)} of {len(diagrams)} Mermaid block(s) failed to parse.",
            *broken,
            "Fix the Mermaid source in the offending fragment(s), then call render_template again.",
        ]
        return {
            "ok": False,
            "message": "\n".join(msg_lines),
            "metadata": meta(1, 0, len(diagrams), len(broken)),
        }

    # Write output
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(content)

    nbytes = len(content.encode("utf-8"))
    result = {
        "ok": True,
        "message": f"Rendered {os.path.basename(template_path)} to {output_path} ({len(content)} chars).",
        "metadata": meta(0, nbytes, len(diagrams)),
    }
    metrics = _metrics(fragments_dir) if fragments_dir else {}
    if metrics:
        stem, _ = os.path.splitext(output_path)
        metrics_path = f"{stem}_metrics.json"
        with open(metrics_path, "w", encoding="utf-8") as f:
            json.dump(metrics, f, indent=2, ensure_ascii=False)
            f.write("\n")
        result["metadata"]["metrics"] = metrics_path
    return result


def _metrics(fragments_dir: str) -> dict:
    """{metric_key: distinct metric_items ids} from the fragments that declare a metric.

    The FSD prompts rely on this sidecar (Latest_fsd.md -> Latest_fsd_metrics.json);
    the counts come only from what each section published, never from the model.
    """
    ids: dict = {}
    for path in sorted(Path(fragments_dir).glob("*.json")):
        if path.name.endswith(".lineage.json"):
            continue
        try:
            fragment = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        key = fragment.get("metric_key") if isinstance(fragment, dict) else None
        items = fragment.get("metric_items") if isinstance(fragment, dict) else None
        if not isinstance(key, str) or not key or not isinstance(items, list):
            continue
        ids.setdefault(key, set()).update(
            str(item.get("id") or item.get("name")) for item in items if isinstance(item, dict)
        )
    return {key: len(values) for key, values in ids.items()}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Render a Jinja2/Nunjucks template and write the result to a file."
    )
    parser.add_argument(
        "--template",
        required=True,
        help="Absolute path to the Jinja2/Nunjucks template file (e.g. a vendored .md.j2)",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Absolute path to write the rendered output to",
    )
    parser.add_argument(
        "--context",
        help=(
            "Absolute path to a JSON file holding the render context object. "
            "When --fragments is set, the assembled context is written here as an artifact."
        ),
    )
    parser.add_argument(
        "--fragments",
        help=(
            "Absolute path to a directory of section fragment *.json files "
            "(each with a dotted template_path key). *.lineage.json files are ignored."
        ),
    )
    args = parser.parse_args()

    if not args.context and not args.fragments:
        parser.error("Provide either --context or --fragments (or both).")

    template_path = os.path.abspath(args.template)
    output_path = os.path.abspath(args.output)
    context_path = os.path.abspath(args.context) if args.context else None
    fragments_dir = os.path.abspath(args.fragments) if args.fragments else None

    result = render(template_path, output_path, context_path, fragments_dir)
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
