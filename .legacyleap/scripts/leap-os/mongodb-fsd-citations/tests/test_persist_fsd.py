"""persist_fsd.py stores the editor contract verbatim in fsd_citations and fsd_blocks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from config import STORE_LOCAL, load_config
from persist_fsd import main as persist_main
from store.client_factory import create_mongo_client
from store.schema import COLLECTION_BLOCKS, COLLECTION_CITATIONS, REQUIRED_COLLECTIONS

DATABASE = "fsd_lineage_persist_pytest"
APP = "app-persist"
PROJECT = "project-persist"
CITE = "cite-what_this_system_does-0001"
KEY_FIELDS = {"_id", "appId", "projectId", "type", "version"}


def _contract(text: str = "Members borrow books.") -> dict:
    return {
        "citations": {
            CITE: {
                "confidence": 0.9,
                "sources": [
                    {
                        "id": "part-1",
                        "type": "code",
                        "name": "Book.cs",
                        "path": "src/Book.cs",
                        "lineStart": 10,
                        "lineEnd": 12,
                        "code": "public class Book {\n    public string Title;\n}",
                    }
                ],
            }
        },
        "blocks": [
            {
                "id": "title",
                "type": "heading",
                "props": {"level": 1},
                "content": [{"type": "text", "text": "Library FSD", "styles": {}}],
                "children": [],
            },
            {"type": "divider"},
            {
                "id": "what-this-system-does",
                "type": "heading",
                "props": {"level": 2},
                "content": [{"type": "text", "text": "What This System Does", "styles": {}}],
                "children": [
                    {
                        "type": "paragraph",
                        "content": [
                            {"type": "text", "text": text, "styles": {"citation": CITE}}
                        ],
                    }
                ],
            },
        ],
    }


def _write(tmp_path: Path, contract: dict) -> Path:
    path = tmp_path / "fsd-editor.contract.json"
    path.write_text(json.dumps(contract), encoding="utf-8")
    return path


def _args(path: Path, version: str = "0", *extra: str) -> list[str]:
    return ["--app-id", APP, "--version", version, "--editor-json", str(path), *extra]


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


def _row(db, collection: str, version: int = 0, project_id: str | None = None,
         doc_type: str = "fsd") -> dict:
    return db[collection].find_one(
        {"appId": APP, "projectId": project_id, "type": doc_type, "version": version}
    )


def test_persist_stores_contract_verbatim(database, tmp_path, capsys):
    contract = _contract()
    assert persist_main(_args(_write(tmp_path, contract))) == 0

    blocks = _row(database, COLLECTION_BLOCKS)
    citations = _row(database, COLLECTION_CITATIONS)
    assert set(blocks) == KEY_FIELDS | {"blocks"}
    assert set(citations) == KEY_FIELDS | {"citations"}
    assert blocks["blocks"] == contract["blocks"]
    assert citations["citations"] == contract["citations"]
    assert sorted(database.list_collection_names()) == sorted(REQUIRED_COLLECTIONS)
    assert capsys.readouterr().out.strip() == (
        f"OK: persisted appId={APP} projectId=None type=fsd version=0 blocks=3 citations=1"
    )


def test_project_level_and_tsd_documents_are_separate(database, tmp_path):
    path = _write(tmp_path, _contract())
    assert persist_main(_args(path)) == 0
    assert persist_main(_args(path, "0", "--project-id", PROJECT)) == 0
    assert persist_main(_args(path, "0", "--type", "tsd")) == 0
    assert _row(database, COLLECTION_BLOCKS, project_id=PROJECT) is not None
    assert _row(database, COLLECTION_BLOCKS, doc_type="tsd") is not None
    assert database[COLLECTION_BLOCKS].count_documents({"appId": APP}) == 3


def test_rerun_same_version_replaces(database, tmp_path):
    path = _write(tmp_path, _contract("First."))
    assert persist_main(_args(path)) == 0
    _write(tmp_path, _contract("Second."))
    assert persist_main(_args(path)) == 0

    assert database[COLLECTION_BLOCKS].count_documents({"appId": APP}) == 1
    paragraph = _row(database, COLLECTION_BLOCKS)["blocks"][2]["children"][0]
    assert paragraph["content"][0]["text"] == "Second."


def test_new_version_keeps_previous(database, tmp_path):
    path = _write(tmp_path, _contract())
    assert persist_main(_args(path, "0")) == 0
    assert persist_main(_args(path, "1")) == 0
    assert database[COLLECTION_CITATIONS].count_documents({"appId": APP}) == 2


def test_contract_without_source_code_writes_nothing(database, tmp_path, capsys):
    contract = _contract()
    del contract["citations"][CITE]["sources"][0]["code"]
    assert persist_main(_args(_write(tmp_path, contract))) == 1
    assert "missing keys ['code']" in capsys.readouterr().err
    assert _row(database, COLLECTION_CITATIONS) is None


def test_invalid_contract_writes_nothing(database, tmp_path, capsys):
    contract = _contract()
    contract["citations"][CITE]["sources"][0]["partId"] = "part-1"
    assert persist_main(_args(_write(tmp_path, contract))) == 1
    assert "unexpected keys ['partId']" in capsys.readouterr().err
    assert _row(database, COLLECTION_BLOCKS) is None
    assert _row(database, COLLECTION_CITATIONS) is None


def test_missing_file_fails(tmp_path, capsys):
    assert persist_main(_args(tmp_path / "absent.json")) == 1
    assert "Cannot read" in capsys.readouterr().err


def test_negative_version_fails(tmp_path, capsys):
    assert persist_main(_args(_write(tmp_path, _contract()), "-1")) == 1
    assert "version must be an integer >= 0" in capsys.readouterr().err


@pytest.mark.parametrize("missing", ["--app-id", "--version", "--editor-json"])
def test_all_arguments_are_required(tmp_path, missing):
    args = _args(tmp_path / "x.json")
    index = args.index(missing)
    del args[index : index + 2]
    with pytest.raises(SystemExit):
        persist_main(args)
