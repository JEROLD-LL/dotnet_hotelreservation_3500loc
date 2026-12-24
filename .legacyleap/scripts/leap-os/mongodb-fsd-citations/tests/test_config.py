"""Config resolution: environment, then leap.properties, then defaults."""

from __future__ import annotations

from pathlib import Path

import pytest

from config import (
    DEFAULT_DATABASE,
    DEFAULT_LOCAL_URI,
    STORE_DOCUMENTDB,
    STORE_LOCAL,
    load_config,
)


def _clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "FSD_CITATION_STORE",
        "FSD_MONGODB_URI",
        "FSD_MONGODB_DATABASE",
        "MONGO_URI",
    ):
        monkeypatch.delenv(key, raising=False)


def test_local_defaults(monkeypatch):
    _clear_env(monkeypatch)
    config = load_config()
    assert config.store == STORE_LOCAL
    assert config.uri == DEFAULT_LOCAL_URI
    assert config.database == DEFAULT_DATABASE


def test_local_never_falls_back_to_mongo_uri(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("MONGO_URI", "mongodb://docdb.example:27017/?ssl=true")
    config = load_config()
    assert config.store == STORE_LOCAL
    assert config.uri == DEFAULT_LOCAL_URI
    assert "docdb.example" not in config.uri


def test_env_overrides_defaults(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("FSD_CITATION_STORE", "local")
    monkeypatch.setenv("FSD_MONGODB_URI", "mongodb://127.0.0.1:27018")
    monkeypatch.setenv("FSD_MONGODB_DATABASE", "fsd_lineage_custom")
    config = load_config()
    assert config.store == STORE_LOCAL
    assert config.uri == "mongodb://127.0.0.1:27018"
    assert config.database == "fsd_lineage_custom"


def test_documentdb_falls_back_to_mongo_uri_env(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("FSD_CITATION_STORE", "documentdb")
    monkeypatch.setenv("MONGO_URI", "mongodb://docdb.example:27017/?ssl=true")
    config = load_config()
    assert config.store == STORE_DOCUMENTDB
    assert config.uri.startswith("mongodb://docdb.example:27017")


def test_documentdb_requires_a_uri(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("FSD_CITATION_STORE", "documentdb")
    with pytest.raises(ValueError, match="MONGO_URI"):
        load_config()


def test_unknown_store_rejected(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("FSD_CITATION_STORE", "postgres")
    with pytest.raises(ValueError, match="Unknown FSD_CITATION_STORE"):
        load_config()


def _write_leap_properties(directory: Path, body: str) -> None:
    folder = directory / ".legacyleap"
    folder.mkdir()
    (folder / "leap.properties").write_text(body, encoding="utf-8")


def test_properties_file_used_when_env_absent(monkeypatch, tmp_path):
    _clear_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    _write_leap_properties(
        tmp_path,
        "\n".join(
            [
                "FSD_CITATION_STORE=documentdb",
                "FSD_MONGODB_URI=mongodb://file.example:27017",
                "FSD_MONGODB_DATABASE=from_file",
            ]
        )
        + "\n",
    )
    config = load_config()
    assert config.store == STORE_DOCUMENTDB
    assert config.uri == "mongodb://file.example:27017"
    assert config.database == "from_file"


def test_env_overrides_properties_file(monkeypatch, tmp_path):
    _clear_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    _write_leap_properties(
        tmp_path,
        "\n".join(
            [
                "FSD_CITATION_STORE=documentdb",
                "FSD_MONGODB_URI=mongodb://file.example:27017",
                "FSD_MONGODB_DATABASE=from_file",
            ]
        )
        + "\n",
    )
    monkeypatch.setenv("FSD_CITATION_STORE", "local")
    monkeypatch.setenv("FSD_MONGODB_URI", "mongodb://127.0.0.1:27018")
    monkeypatch.setenv("FSD_MONGODB_DATABASE", "from_env")
    config = load_config()
    assert config.store == STORE_LOCAL
    assert config.uri == "mongodb://127.0.0.1:27018"
    assert config.database == "from_env"


def test_placeholder_and_blank_properties_are_ignored(monkeypatch, tmp_path):
    _clear_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    _write_leap_properties(
        tmp_path,
        "\n".join(
            [
                "FSD_CITATION_STORE=<PLACEHOLDER>",
                "FSD_MONGODB_URI=",
                "FSD_MONGODB_DATABASE=   ",
            ]
        )
        + "\n",
    )
    config = load_config()
    assert config.store == STORE_LOCAL
    assert config.uri == DEFAULT_LOCAL_URI
    assert config.database == DEFAULT_DATABASE


def test_local_ignores_mongo_uri_in_properties(monkeypatch, tmp_path):
    _clear_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    _write_leap_properties(
        tmp_path,
        "\n".join(
            [
                "FSD_CITATION_STORE=local",
                "MONGO_URI=mongodb://docdb.example:27017/?ssl=true",
            ]
        )
        + "\n",
    )
    config = load_config()
    assert config.store == STORE_LOCAL
    assert config.uri == DEFAULT_LOCAL_URI
    assert "docdb.example" not in config.uri


def test_documentdb_uses_mongo_uri_from_properties(monkeypatch, tmp_path):
    _clear_env(monkeypatch)
    monkeypatch.chdir(tmp_path)
    _write_leap_properties(
        tmp_path,
        "\n".join(
            [
                "FSD_CITATION_STORE=documentdb",
                "FSD_MONGODB_URI=",
                "MONGO_URI=mongodb://docdb.example:27017/?ssl=true",
            ]
        )
        + "\n",
    )
    config = load_config()
    assert config.store == STORE_DOCUMENTDB
    assert config.uri.startswith("mongodb://docdb.example:27017")
