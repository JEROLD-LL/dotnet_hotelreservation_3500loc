"""persist_matrix.py stores the dependency matrix verbatim in fsd_dependency_matrix."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from config import STORE_LOCAL, load_config
from persist_matrix import main as persist_main
from persist_matrix import matrix_errors
from store.client_factory import create_mongo_client
from store.schema import COLLECTION_DEPENDENCY_MATRIX

DATABASE = "fsd_lineage_matrix_pytest"
APP = "app-matrix"
PROJECT = "proj-matrix"
DOC = PROJECT  # the matrix names its FSD by projectId


def _matrix(version: int = 0, doc: str = DOC) -> dict:
    return {
        "schemaVersion": 1,
        "docId": doc,
        "fsdVersion": version,
        "fsdHash": "f" * 64,
        "features": [
            {"id": "order-capture", "name": "Order Capture", "type": "capability"},
            {"id": "credit-limit", "name": "Credit Limit", "type": "rule"},
        ],
        "dependencies": [
            {
                "id": "credit-limit-uses-order-capture",
                "sourceFeatureId": "credit-limit",
                "targetFeatureId": "order-capture",
                "type": "uses",
                "baseType": "uses",
                "citations": [{"statementId": "st-1", "text": "Order Capture applies the Credit Limit."}],
            }
        ],
        "roadmap": None,
    }


def _write(tmp_path: Path, matrix: dict) -> Path:
    path = tmp_path / "Latest_fsd_dependency_matrix.json"
    path.write_text(json.dumps(matrix), encoding="utf-8")
    return path


def _args(path: Path, version: str = "0", project: str | None = PROJECT) -> list[str]:
    key = ["--app-id", APP] + (["--project-id", project] if project else [])
    return key + ["--type", "fsd", "--version", version, "--matrix-json", str(path)]


@pytest.fixture
def database(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FSD_CITATION_STORE", "local")
    monkeypatch.delenv("MONGO_URI", raising=False)
    monkeypatch.setenv("FSD_MONGODB_DATABASE", DATABASE)
    config = load_config()
    if config.store != STORE_LOCAL:
        pytest.skip("persist tests require FSD_CITATION_STORE=local")
    client = create_mongo_client(config)
    try:
        client.admin.command("ping")
    except Exception as exc:
        pytest.skip(f"local MongoDB is not reachable: {exc}")
    client.drop_database(DATABASE)
    yield client[DATABASE]
    client.drop_database(DATABASE)
    client.close()


def _row(db, version: int = 0) -> dict:
    return db[COLLECTION_DEPENDENCY_MATRIX].find_one(
        {"appId": APP, "projectId": PROJECT, "type": "fsd", "version": version}
    )


def test_persist_stores_matrix_verbatim(database, tmp_path, capsys):
    matrix = _matrix()
    assert persist_main(_args(_write(tmp_path, matrix))) == 0
    row = _row(database)
    assert set(row) == {"_id", "appId", "projectId", "type", "version", "matrix"}
    assert row["matrix"] == matrix
    assert capsys.readouterr().out.strip() == (
        f"OK: persisted dependency matrix appId={APP} projectId={PROJECT} type=fsd version=0 "
        "features=2 dependencies=1"
    )


def test_rerun_replaces_and_new_version_keeps_previous(database, tmp_path):
    path = _write(tmp_path, _matrix())
    assert persist_main(_args(path)) == 0
    rebuilt = _matrix()
    rebuilt["dependencies"] = []
    _write(tmp_path, rebuilt)
    assert persist_main(_args(path)) == 0
    assert _row(database)["matrix"]["dependencies"] == []
    assert persist_main(_args(_write(tmp_path, _matrix(1)), "1")) == 0
    assert database[COLLECTION_DEPENDENCY_MATRIX].count_documents({"appId": APP}) == 2


def test_matrix_for_another_version_or_doc_writes_nothing(database, tmp_path, capsys):
    assert persist_main(_args(_write(tmp_path, _matrix(3)))) == 1
    assert "fsdVersion 3 is not --version 0" in capsys.readouterr().err
    assert persist_main(_args(_write(tmp_path, _matrix(doc="other")))) == 1
    assert "docId 'other' is not 'proj-matrix'" in capsys.readouterr().err
    assert _row(database) is None


@pytest.mark.parametrize("break_it, message", [
    (lambda m: m.update(features="x"), "must be lists"),
    (lambda m: m["dependencies"][0].update(targetFeatureId="ghost"), "'ghost' is not a feature"),
    (lambda m: m["dependencies"][0].pop("type"), "needs id, sourceFeatureId, targetFeatureId, type"),
    (lambda m: m["features"].append({"id": "order-capture"}), "unique id"),
    (lambda m: m.update(fsdHash=""), "fsdHash"),
])
def test_malformed_matrix_is_rejected_before_connecting(break_it, message):
    matrix = _matrix()
    break_it(matrix)
    assert any(message in error for error in matrix_errors(matrix, DOC, 0))


def test_missing_file_and_negative_version_fail(tmp_path, capsys):
    assert persist_main(_args(tmp_path / "absent.json")) == 1
    assert "Cannot read" in capsys.readouterr().err
    assert persist_main(_args(_write(tmp_path, _matrix()), "-1")) == 1
    assert "version must be an integer >= 0" in capsys.readouterr().err


def test_application_level_matrix_is_keyed_by_app_id_and_null_project(database, tmp_path):
    assert persist_main(_args(_write(tmp_path, _matrix(doc=APP)), project=None)) == 0
    row = database[COLLECTION_DEPENDENCY_MATRIX].find_one({"appId": APP, "projectId": None})
    assert row["matrix"]["docId"] == APP
