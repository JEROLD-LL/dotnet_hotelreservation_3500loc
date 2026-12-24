#!/usr/bin/env python3
"""Persist Latest_fsd_dependency_matrix.json as one fsd_dependency_matrix document.

Keyed like persist_fsd.py: appId, projectId (null for an application-level
document), type (fsd or tsd) and version.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from store.interface import DocKey, FsdCitationStoreError
from store.pymongo_store import build_store
from store.schema import DOC_TYPES

UNAVAILABLE = "MongoDB is unavailable and dependency matrix persistence cannot proceed."
DEPENDENCY_KEYS = ("id", "sourceFeatureId", "targetFeatureId", "type")


class MatrixError(Exception):
    """Raised when the matrix file cannot be read or does not belong to this FSD version."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Persist the FSD functional dependency matrix into fsd_dependency_matrix.",
    )
    parser.add_argument("--app-id", required=True)
    parser.add_argument(
        "--project-id",
        default=None,
        help="Set for a project-level document; omit for an application-level one.",
    )
    parser.add_argument("--type", default="fsd", choices=DOC_TYPES)
    parser.add_argument("--version", required=True, type=int)
    parser.add_argument(
        "--matrix-json",
        required=True,
        type=Path,
        help="Path to Latest_fsd_dependency_matrix.json.",
    )
    return parser


def matrix_errors(matrix: Any, doc_id: str, version: int) -> list[str]:
    """Every reason this matrix cannot be stored for doc_id/version; empty when it can."""
    if not isinstance(matrix, dict):
        return ["matrix must be a JSON object"]
    errors: list[str] = []
    if matrix.get("docId") != doc_id:
        errors.append(f"matrix docId {matrix.get('docId')!r} is not {doc_id!r} (projectId, or appId when there is none)")
    if matrix.get("fsdVersion") != version:
        errors.append(f"matrix fsdVersion {matrix.get('fsdVersion')!r} is not --version {version}")
    if not isinstance(matrix.get("fsdHash"), str) or not matrix.get("fsdHash"):
        errors.append("matrix fsdHash must be a non-empty string")
    features, dependencies = matrix.get("features"), matrix.get("dependencies")
    if not isinstance(features, list) or not isinstance(dependencies, list):
        return errors + ["matrix features and dependencies must be lists"]
    ids = {feature.get("id") for feature in features if isinstance(feature, dict)}
    if len(ids) != len(features) or None in ids:
        errors.append("every feature needs a unique id")
    for index, dependency in enumerate(dependencies):
        if not isinstance(dependency, dict) or any(not dependency.get(key) for key in DEPENDENCY_KEYS):
            errors.append(f"dependency {index} needs {', '.join(DEPENDENCY_KEYS)}")
            continue
        for end in ("sourceFeatureId", "targetFeatureId"):
            if dependency[end] not in ids:
                errors.append(f"dependency {dependency['id']} {end} {dependency[end]!r} is not a feature")
    return errors


def load_matrix(path: Path, doc_id: str, version: int) -> dict[str, Any]:
    try:
        matrix = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MatrixError(f"Cannot read {path}: {exc}") from exc
    errors = matrix_errors(matrix, doc_id, version)
    if errors:
        raise MatrixError(f"{path} cannot be stored:\n" + "\n".join(errors))
    return matrix


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        key = DocKey(args.app_id, args.project_id, args.type, args.version)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    # The matrix names its FSD by the project_id, or the application_id for an
    # application-level FSD.
    doc_id = key.project_id or key.app_id
    try:
        matrix = load_matrix(args.matrix_json.expanduser().resolve(), doc_id, key.version)
    except MatrixError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    store = None
    try:
        store = build_store()
        store.ping()
        store.ensure_schema()
        store.upsert_dependency_matrix(key, matrix)
    except FsdCitationStoreError as exc:
        print(UNAVAILABLE, file=sys.stderr)
        print(str(exc), file=sys.stderr)
        return 1
    except Exception as exc:
        print(UNAVAILABLE, file=sys.stderr)
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        if store is not None:
            store.close()

    print(
        f"OK: persisted dependency matrix appId={key.app_id} projectId={key.project_id} "
        f"type={key.type} version={key.version} "
        f"features={len(matrix['features'])} dependencies={len(matrix['dependencies'])}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
