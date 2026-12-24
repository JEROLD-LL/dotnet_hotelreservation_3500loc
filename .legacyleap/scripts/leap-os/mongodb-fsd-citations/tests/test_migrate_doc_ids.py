"""migrate_doc_ids: old doc_id rows to the (appId, projectId, type, version) key."""

from __future__ import annotations

import pytest

from config import STORE_LOCAL, load_config
from migrate_doc_ids import main, migrate, plan_moves
from store.client_factory import create_mongo_client
from store.schema import COLLECTION_BLOCKS, COLLECTION_CITATIONS, INDEXES, LEGACY_INDEX


def test_each_old_row_becomes_an_application_level_document():
    moves, problems = plan_moves([{"_id": 1, "doc_id": "app-1", "version": 0},
                                  {"_id": 2, "doc_id": "app-1", "version": 1}], set(), "fsd")
    assert problems == []
    assert [(row_id, key.fields()) for row_id, key in moves] == [
        (1, {"appId": "app-1", "projectId": None, "type": "fsd", "version": 0}),
        (2, {"appId": "app-1", "projectId": None, "type": "fsd", "version": 1}),
    ]


def test_taken_keys_duplicates_and_bad_rows_stay_put():
    moves, problems = plan_moves([
        {"_id": 1, "doc_id": "app-1", "version": 0},
        {"_id": 2, "doc_id": "app-2", "version": 0},
        {"_id": 3, "doc_id": "app-2", "version": 0},
        {"_id": 4, "doc_id": "", "version": 0},
        {"_id": 5, "doc_id": "app-3", "version": "x"},
    ], {("app-1", None, "fsd", 0)}, "fsd")
    assert moves == []
    assert len(problems) == 5
    assert problems[0].startswith("4: appId")
    assert problems[1].startswith("5: version")
    assert problems[2].startswith("1:") and problems[2].endswith("already exists")
    assert sum("2 old rows" in p for p in problems) == 2


@pytest.fixture
def db():
    config = load_config()
    if config.store != STORE_LOCAL:
        pytest.skip("live store tests require FSD_CITATION_STORE=local")
    client = create_mongo_client(config)
    try:
        client.admin.command("ping")
    except Exception as exc:
        pytest.skip(f"local MongoDB is not reachable: {exc}")
    name = f"{config.database}_migrate_pytest"
    client.drop_database(name)
    yield client[name]
    client.drop_database(name)
    client.close()


def test_dry_run_writes_nothing_and_apply_moves_the_rows(db):
    db[COLLECTION_BLOCKS].insert_one({"doc_id": "app-1", "version": 0, "blocks": [{"type": "divider"}]})
    db[COLLECTION_CITATIONS].insert_one({"doc_id": "app-1", "version": 0, "citations": {}})

    dry = migrate(db, "fsd", apply=False)
    assert dry[COLLECTION_BLOCKS] == {"legacy": 1, "to_move": 1, "problems": []}
    assert db[COLLECTION_BLOCKS].find_one()["doc_id"] == "app-1"

    done = migrate(db, "fsd", apply=True)
    assert done[COLLECTION_CITATIONS]["moved"] == 1
    row = db[COLLECTION_BLOCKS].find_one({}, {"_id": 0})
    assert row == {"version": 0, "blocks": [{"type": "divider"}],
                   "appId": "app-1", "projectId": None, "type": "fsd"}
    assert migrate(db, "fsd", apply=True)[COLLECTION_BLOCKS]["legacy"] == 0, "a second run has nothing to do"


def test_apply_with_the_old_index_and_two_apps_at_one_version(db):
    for name in (COLLECTION_BLOCKS, COLLECTION_CITATIONS):
        db[name].create_index([("doc_id", 1), ("version", -1)], unique=True, name=LEGACY_INDEX)
        db[name].insert_many([{"doc_id": "app-A", "version": 0}, {"doc_id": "app-B", "version": 0}])

    done = migrate(db, "fsd", apply=True)

    for name in (COLLECTION_BLOCKS, COLLECTION_CITATIONS):
        assert done[name]["moved"] == 2 and done[name]["problems"] == []
        assert sorted(row["appId"] for row in db[name].find()) == ["app-A", "app-B"]
        assert LEGACY_INDEX not in db[name].index_information()


def test_project_mode_rows_move_under_the_given_application(db):
    db[COLLECTION_BLOCKS].insert_one({"doc_id": "proj-1", "version": 3, "blocks": []})
    db[COLLECTION_CITATIONS].insert_one({"doc_id": "proj-1", "version": 3, "citations": {}})

    migrate(db, "fsd", apply=True, app_id="app-1")

    row = db[COLLECTION_BLOCKS].find_one({}, {"_id": 0})
    assert (row["appId"], row["projectId"], row["version"]) == ("app-1", "proj-1", 3)


def test_apply_creates_the_unique_index(db, monkeypatch, capsys):
    db[COLLECTION_BLOCKS].insert_one({"doc_id": "app-1", "version": 2, "blocks": []})

    assert main(["--apply", "--database", db.name]) == 0

    for spec in INDEXES:
        assert db[spec.collection].index_information()[spec.name]["unique"] is True
    assert "applied" in capsys.readouterr().out
