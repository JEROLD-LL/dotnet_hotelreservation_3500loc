#!/usr/bin/env python3
"""Persist fsd-editor.contract.json as one fsd_citations and one fsd_blocks document.

Documents are keyed by appId, projectId (null for an application-level
document), type (fsd or tsd) and version.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
for path in (SCRIPT_DIR.parent / "fsd", SCRIPT_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from editor_contract import validate_contract
from store.interface import DocKey, FsdCitationStoreError
from store.pymongo_store import build_store
from store.schema import DOC_TYPES

UNAVAILABLE = (
    "MongoDB is unavailable and citation persistence cannot proceed."
)


class ContractError(Exception):
    """Raised when the editor contract cannot be read or breaks the BlockNote rules."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Persist the FSD editor contract into fsd_citations and fsd_blocks.",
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
        "--editor-json",
        required=True,
        type=Path,
        help="Path to fsd-editor.contract.json.",
    )
    return parser


def load_contract(path: Path) -> dict[str, Any]:
    """Read the editor contract and reject it unless it passes validate_contract."""
    try:
        contract = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContractError(f"Cannot read {path}: {exc}") from exc
    errors = validate_contract(contract)
    if errors:
        raise ContractError(f"{path} is not a valid editor contract:\n" + "\n".join(errors))
    return contract


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        key = DocKey(args.app_id, args.project_id, args.type, args.version)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    try:
        contract = load_contract(args.editor_json.expanduser().resolve())
    except ContractError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    store = None
    try:
        store = build_store()
        store.ping()
        store.ensure_schema()
        store.upsert_citations(key, contract["citations"])
        store.upsert_blocks(key, contract["blocks"])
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
        f"OK: persisted appId={key.app_id} projectId={key.project_id} type={key.type} "
        f"version={key.version} blocks={len(contract['blocks'])} "
        f"citations={len(contract['citations'])}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
