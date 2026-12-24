"""Pymongo implementation of FsdCitationStore. Works for local Mongo and DocumentDB."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from config import FsdMongoConfig, load_config
from store.client_factory import create_mongo_client
from store.interface import DocKey, FsdCitationStore, FsdCitationStoreError
from store.schema import (
    COLLECTION_BLOCKS,
    COLLECTION_CITATIONS,
    COLLECTION_DEPENDENCY_MATRIX,
    INDEXES,
    LEGACY_INDEX,
    REQUIRED_COLLECTIONS,
)


class PymongoFsdCitationStore(FsdCitationStore):
    """FSD store over a MongoClient: editor contract blocks, citations, and dependency matrix."""

    def __init__(self, client: MongoClient, database_name: str) -> None:
        self._client = client
        self._db: Database = client[database_name]

    def ping(self) -> None:
        try:
            self._client.admin.command("ping")
        except PyMongoError as exc:
            raise FsdCitationStoreError(
                "MongoDB is unavailable and citation persistence cannot proceed."
            ) from exc

    def ensure_schema(self) -> None:
        """Create the collections and unique indexes. Never changes an old doc_id database.

        Old rows and the old doc_id_version index are left alone: the new unique index
        cannot be built over them, so this stops and points at migrate_doc_ids.py.
        """
        existing = set(self._db.list_collection_names())
        for name in REQUIRED_COLLECTIONS:
            if name not in existing:
                continue
            collection = self._db[name]
            if LEGACY_INDEX in collection.index_information() or collection.find_one(
                {"appId": {"$exists": False}}, {"_id": 1}
            ):
                raise FsdCitationStoreError(
                    f"{name} still holds doc_id rows: run migrate_doc_ids.py --apply first."
                )
        for name in REQUIRED_COLLECTIONS:
            if name not in existing:
                self._db.create_collection(name)
        for spec in INDEXES:
            self._db[spec.collection].create_index(
                list(spec.keys),
                unique=spec.unique,
                name=spec.name,
            )

    def list_collections(self) -> list[str]:
        return sorted(self._db.list_collection_names())

    def verify_schema(self) -> None:
        existing = set(self._db.list_collection_names())
        missing = [name for name in REQUIRED_COLLECTIONS if name not in existing]
        if missing:
            raise FsdCitationStoreError(
                "Required collections are missing: " + ", ".join(missing)
            )
        for spec in INDEXES:
            info = self._db[spec.collection].index_information().get(spec.name)
            if info is None:
                raise FsdCitationStoreError(
                    f"Missing index {spec.name!r} on {spec.collection}"
                )
            if spec.unique and not info.get("unique"):
                raise FsdCitationStoreError(
                    f"Index {spec.name!r} on {spec.collection} must be unique"
                )

    def _replace(self, collection: str, key: DocKey, field: str, value: Any) -> None:
        query = key.fields()
        self._db[collection].replace_one(query, {**query, field: value}, upsert=True)

    def _field(self, collection: str, key: DocKey, field: str) -> Any:
        row = self._db[collection].find_one(key.fields())
        return row[field] if row else None

    def upsert_blocks(self, key: DocKey, blocks: Sequence[Mapping[str, Any]]) -> None:
        self._replace(COLLECTION_BLOCKS, key, "blocks", list(blocks))

    def upsert_citations(self, key: DocKey, citations: Mapping[str, Any]) -> None:
        self._replace(COLLECTION_CITATIONS, key, "citations", dict(citations))

    def get_blocks(self, key: DocKey) -> list[dict[str, Any]] | None:
        return self._field(COLLECTION_BLOCKS, key, "blocks")

    def get_citations(self, key: DocKey) -> dict[str, Any] | None:
        return self._field(COLLECTION_CITATIONS, key, "citations")

    def upsert_dependency_matrix(self, key: DocKey, matrix: Mapping[str, Any]) -> None:
        self._replace(COLLECTION_DEPENDENCY_MATRIX, key, "matrix", dict(matrix))

    def get_dependency_matrix(self, key: DocKey) -> dict[str, Any] | None:
        return self._field(COLLECTION_DEPENDENCY_MATRIX, key, "matrix")

    def close(self) -> None:
        self._client.close()


def build_store(config: FsdMongoConfig | None = None) -> PymongoFsdCitationStore:
    """Wire config → client factory → store. FSD logic should call this."""
    resolved = config if config is not None else load_config()
    client = create_mongo_client(resolved)
    return PymongoFsdCitationStore(client, resolved.database)
