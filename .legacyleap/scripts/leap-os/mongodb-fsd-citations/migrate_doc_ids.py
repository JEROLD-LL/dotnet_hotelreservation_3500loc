#!/usr/bin/env python3
"""Move fsd_blocks / fsd_citations rows from the old doc_id key to (appId, projectId, type, version).

Old rows carry ``doc_id`` (the application id) and ``version``. Each becomes an
application-level document: ``appId`` = doc_id, ``projectId`` null, ``type``
fsd unless ``--type`` says otherwise; ``doc_id`` is removed. A row whose new key
is already taken, or that shares its new key with another old row, is left as it
is and reported. Rows written in project mode (``doc_id`` = the project id) move
with ``--application-id APP``: ``appId`` = APP, ``projectId`` = doc_id. Without ``--apply`` nothing is written. With it, the unique
(appId, projectId, type, version) index is created afterwards, which fails while
any reported conflict is still in place.

The database is the one persist_fsd.py uses (FSD_MONGODB_DATABASE, or
``--database``). Run from the workspace whose leap.properties holds the store
settings, and back the database up first.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any, Iterable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from config import load_config
from store.client_factory import create_mongo_client
from store.interface import DocKey
from store.pymongo_store import PymongoFsdCitationStore
from store.schema import DOC_TYPES, LEGACY_INDEX, REQUIRED_COLLECTIONS

LEGACY_QUERY = {"doc_id": {"$exists": True}, "appId": {"$exists": False}}


def plan_moves(
    legacy: Iterable[dict[str, Any]], taken: set[tuple], doc_type: str, app_id: str = "",
) -> tuple[list[tuple[Any, DocKey]], list[str]]:
    """Pair each old row's ``_id`` with its new key; list the rows that cannot move and why."""
    rows = list(legacy)
    keys: dict[Any, DocKey] = {}
    problems: list[str] = []
    for row in rows:
        try:
            doc_id = str(row.get("doc_id") or "")
            keys[row["_id"]] = (
                DocKey(app_id, doc_id, doc_type, row.get("version")) if app_id
                else DocKey(doc_id, None, doc_type, row.get("version"))
            )
        except ValueError as exc:
            problems.append(f"{row['_id']}: {exc}")
    counts = Counter(tuple(key.fields().values()) for key in keys.values())
    moves = []
    for row_id, key in keys.items():
        values = tuple(key.fields().values())
        if values in taken:
            problems.append(f"{row_id}: {key.fields()} already exists")
        elif counts[values] > 1:
            problems.append(f"{row_id}: {counts[values]} old rows map to {key.fields()}")
        else:
            moves.append((row_id, key))
    return moves, problems


def migrate(db, doc_type: str, apply: bool, app_id: str = "") -> dict[str, dict[str, Any]]:
    """Plan (and with ``apply``, perform) the move in every FSD collection."""
    report = {}
    for name in REQUIRED_COLLECTIONS:
        collection = db[name]
        taken = {
            (row.get("appId"), row.get("projectId"), row.get("type"), row.get("version"))
            for row in collection.find({"appId": {"$exists": True}},
                                       {"appId": 1, "projectId": 1, "type": 1, "version": 1})
        }
        legacy = list(collection.find(LEGACY_QUERY, {"_id": 1, "doc_id": 1, "version": 1}))
        moves, problems = plan_moves(legacy, taken, doc_type, app_id)
        if apply:
            # The old unique (doc_id, version) index would reject the second moved row of a
            # version: $unset doc_id turns every moved row into (null, version).
            if LEGACY_INDEX in collection.index_information():
                collection.drop_index(LEGACY_INDEX)
            for row_id, key in moves:
                collection.update_one({"_id": row_id}, {"$set": key.fields(), "$unset": {"doc_id": ""}})
        report[name] = {"legacy": len(legacy), "moved" if apply else "to_move": len(moves),
                        "problems": problems}
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    parser.add_argument("--type", default="fsd", choices=DOC_TYPES, help="type of the old documents")
    parser.add_argument("--application-id", default="",
                        help="the old rows were written in project mode (doc_id = project id): "
                             "move them to this application, with projectId = doc_id")
    parser.add_argument("--database", default=None, help="database to migrate (default FSD_MONGODB_DATABASE)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_config()
    if args.database:
        config = replace(config, database=args.database)
    client = create_mongo_client(config)
    try:
        report = migrate(client[config.database], args.type, args.apply, args.application_id)
        mode = "applied" if args.apply else "dry run"
        print(f"{mode}: database {config.database}")
        for name, item in report.items():
            counts = ", ".join(f"{k} {v}" for k, v in item.items() if k != "problems")
            print(f"  {name}: {counts}, problems {len(item['problems'])}")
            for problem in item["problems"]:
                print(f"    {problem}")
        if not args.apply:
            print("nothing written; rerun with --apply")
            return 0
        if any(item["problems"] for item in report.values()):
            print("unique index not created: resolve the problems above first", file=sys.stderr)
            return 1
        PymongoFsdCitationStore(client, config.database).ensure_schema()
        print("unique index appId_projectId_type_version is in place")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
