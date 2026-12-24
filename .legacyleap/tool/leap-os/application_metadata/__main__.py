"""application_metadata — MCM → application_metadata.json baseline and validation.

Run from the project root:

  python3 -B .legacyleap/tool/leap-os/application_metadata baseline [--mcm PATH] [--out PATH]
  python3 -B .legacyleap/tool/leap-os/application_metadata validate --in PATH

Options: --root DIR (default .), --mcm PATH (default scan_assessment_reports/meta_cognitive_model.json)
Every command prints one JSON object. Exit codes: 0 ok, 2 error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True
_TOOL = Path(__file__).resolve().parent
sys.path.insert(0, str(_TOOL))
sys.path.insert(0, str(_TOOL.parent / "feature_facts"))

from baseline import build_baseline  # noqa: E402
from models import ApplicationAnalysisResult  # noqa: E402

try:
    from mcm import MCM, MCMError  # noqa: E402
except ImportError as exc:
    MCM = None  # type: ignore
    MCMError = Exception  # type: ignore
    _MCM_IMPORT_ERROR = exc
else:
    _MCM_IMPORT_ERROR = None

DEFAULT_MCM = "scan_assessment_reports/meta_cognitive_model.json"
DEFAULT_OUT = "scan_assessment_reports/scan_results/app_metastore/application_metadata.json"


def emit(obj, code=0):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    sys.exit(code)


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _resolve(root: Path, rel: str) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else root / p


def cmd_baseline(args):
    if MCM is None:
        emit({"ok": False, "error": f"feature_facts MCM import failed: {_MCM_IMPORT_ERROR}"}, 2)
    root = Path(args.root).resolve()
    mcm_path = _resolve(root, args.mcm)
    if not mcm_path.is_file():
        emit({"ok": False, "error": f"MCM not found: {mcm_path}"}, 2)
    try:
        mcm = MCM(str(mcm_path), profile="auto")
    except MCMError as exc:
        emit({"ok": False, "error": str(exc)}, 2)
    doc = build_baseline(mcm)
    stats = doc.pop("_baseline_stats", {})
    out_path = _resolve(root, args.out) if args.out else None
    if out_path:
        _write_atomic(out_path, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    emit(
        {
            "ok": True,
            "mcm": str(mcm_path),
            "output": str(out_path) if out_path else None,
            "stats": stats,
            "document": doc if not out_path else None,
        }
    )


def cmd_validate(args):
    in_path = Path(args.input_path)
    if not in_path.is_file():
        emit({"ok": False, "error": f"File not found: {in_path}"}, 2)
    try:
        raw = json.loads(in_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        emit({"ok": False, "error": f"Invalid JSON: {exc}"}, 2)
    try:
        ApplicationAnalysisResult.model_validate(raw)
    except Exception as exc:
        emit({"ok": False, "error": f"Schema validation failed: {exc}"}, 2)
    emit({"ok": True, "path": str(in_path)})


def _add_root(parser):
    parser.add_argument("--root", default=".", help="Project root")


def main():
    parser = argparse.ArgumentParser(description="Application metadata from MCM")
    _add_root(parser)
    sub = parser.add_subparsers(dest="command", required=True)

    p_base = sub.add_parser("baseline", help="Extract deterministic baseline from MCM")
    _add_root(p_base)
    p_base.add_argument("--mcm", default=DEFAULT_MCM)
    p_base.add_argument("--out", default=DEFAULT_OUT, help="Write JSON here (omit document from stdout)")
    p_base.set_defaults(func=cmd_baseline)

    p_val = sub.add_parser("validate", help="Validate application_metadata.json against schema")
    _add_root(p_val)
    p_val.add_argument("--in", dest="input_path", required=True)
    p_val.set_defaults(func=cmd_validate)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
