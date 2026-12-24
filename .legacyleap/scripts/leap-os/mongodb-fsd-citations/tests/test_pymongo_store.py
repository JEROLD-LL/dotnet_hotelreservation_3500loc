"""PymongoFsdCitationStore against local MongoDB."""

from __future__ import annotations

import pytest

from config import STORE_LOCAL, load_config
from store.client_factory import create_mongo_client
from store.interface import DocKey, FsdCitationStore, FsdCitationStoreError
from store.pymongo_store import PymongoFsdCitationStore
from store.schema import (
    COLLECTION_BLOCKS,
    COLLECTION_DEPENDENCY_MATRIX,
    INDEXES,
    LEGACY_INDEX,
    REQUIRED_COLLECTIONS,
)

APP = "app-test"
PROJECT = "project-test"
BLOCKS = [
    {
        "id": "title",
        "type": "heading",
        "props": {"level": 1},
        "content": [{"type": "text", "text": "Title", "styles": {}}],
        "children": [],
    },
    {"type": "divider"},
]
CITATIONS = {
    "cite-glossary-0001": {
        "confidence": 0.9,
        "sources": [
            {
                "id": "part-1",
                "type": "code",
                "name": "Book.cs",
                "path": "Book.cs",
                "lineStart": 1,
                "lineEnd": 2,
                "code": "class Book {}",
            }
        ],
    }
}


def _key(version: int = 0, project_id: str | None = None, doc_type: str = "fsd") -> DocKey:
    return DocKey(APP, project_id, doc_type, version)


def _local_client_or_skip():
    config = load_config()
    if config.store != STORE_LOCAL:
        pytest.skip("live store tests require FSD_CITATION_STORE=local")
    client = create_mongo_client(config)
    try:
        client.admin.command("ping")
    except Exception as exc:
        pytest.skip(f"local MongoDB is not reachable: {exc}")
    return client, config


@pytest.fixture
def store():
    client, config = _local_client_or_skip()
    database = f"{config.database}_pytest"
    client.drop_database(database)
    store = PymongoFsdCitationStore(client, database)
    store.ensure_schema()
    yield store
    client.drop_database(database)
    store.close()


def test_store_is_interface(store):
    assert isinstance(store, FsdCitationStore)


def test_ensure_schema_creates_only_api_collections(store):
    assert store.list_collections() == sorted(REQUIRED_COLLECTIONS)
    store.verify_schema()
    for spec in INDEXES:
        info = store._db[spec.collection].index_information()[spec.name]
        assert info.get("unique") is True


def test_ensure_schema_leaves_the_doc_id_index_and_asks_for_the_migration(store):
    store._db[COLLECTION_BLOCKS].create_index(
        [("doc_id", 1), ("version", -1)], unique=True, name=LEGACY_INDEX
    )
    with pytest.raises(FsdCitationStoreError, match="migrate_doc_ids"):
        store.ensure_schema()
    assert LEGACY_INDEX in store._db[COLLECTION_BLOCKS].index_information()


def test_ensure_schema_refuses_unmigrated_rows_that_share_a_version(store):
    for spec in INDEXES:  # the fixture's store built the new indexes; start from an old database
        store._db[spec.collection].drop_index(spec.name)
    store._db[COLLECTION_BLOCKS].insert_many([
        {"doc_id": "a", "version": 0}, {"doc_id": "b", "version": 0},
    ])
    with pytest.raises(FsdCitationStoreError, match="migrate_doc_ids"):
        store.ensure_schema()
    assert store._db[COLLECTION_BLOCKS].count_documents({}) == 2


def test_round_trip_returns_exact_payload(store):
    store.upsert_blocks(_key(), BLOCKS)
    store.upsert_citations(_key(), CITATIONS)
    assert store.get_blocks(_key()) == BLOCKS
    assert store.get_citations(_key()) == CITATIONS


def test_stored_document_has_only_key_and_payload(store):
    store.upsert_blocks(_key(), BLOCKS)
    row = store._db[COLLECTION_BLOCKS].find_one({"appId": APP})
    assert set(row) == {"_id", "appId", "projectId", "type", "version", "blocks"}
    assert row["projectId"] is None


def test_same_key_is_replaced(store):
    store.upsert_blocks(_key(), BLOCKS)
    store.upsert_blocks(_key(), BLOCKS[:1])
    assert store.get_blocks(_key()) == BLOCKS[:1]
    assert store._db[COLLECTION_BLOCKS].count_documents({"appId": APP}) == 1


def test_application_project_and_type_are_separate_documents(store):
    store.upsert_blocks(_key(), BLOCKS)
    store.upsert_blocks(_key(project_id=PROJECT), BLOCKS[:1])
    store.upsert_blocks(_key(doc_type="tsd"), [])
    assert store.get_blocks(_key()) == BLOCKS
    assert store.get_blocks(_key(project_id=PROJECT)) == BLOCKS[:1]
    assert store.get_blocks(_key(doc_type="tsd")) == []


def test_versions_are_kept_side_by_side(store):
    store.upsert_citations(_key(0), CITATIONS)
    store.upsert_citations(_key(1), {})
    assert store.get_citations(_key(0)) == CITATIONS
    assert store.get_citations(_key(1)) == {}


def test_missing_document_returns_none(store):
    assert store.get_blocks(_key(7)) is None
    assert store.get_citations(_key(7)) is None
    assert store.get_dependency_matrix(_key(7)) is None


MATRIX = {
    "schemaVersion": 1, "docId": APP, "fsdVersion": 0, "fsdHash": "abc",
    "features": [{"id": "a", "type": "capability"}, {"id": "b", "type": "rule"}],
    "dependencies": [{"id": "b-uses-a", "sourceFeatureId": "b", "targetFeatureId": "a", "type": "uses"}],
    "roadmap": None,
}


def test_dependency_matrix_round_trip_and_versions(store):
    store.upsert_dependency_matrix(_key(0), MATRIX)
    store.upsert_dependency_matrix(_key(1), {**MATRIX, "fsdVersion": 1})
    assert store.get_dependency_matrix(_key(0)) == MATRIX
    assert store.get_dependency_matrix(_key(1))["fsdVersion"] == 1
    row = store._db[COLLECTION_DEPENDENCY_MATRIX].find_one(_key(0).fields())
    assert set(row) == {"_id", "appId", "projectId", "type", "version", "matrix"}
    store.upsert_dependency_matrix(_key(0), {**MATRIX, "dependencies": []})
    assert store.get_dependency_matrix(_key(0))["dependencies"] == []
    assert store._db[COLLECTION_DEPENDENCY_MATRIX].count_documents({"appId": APP}) == 2
