"""Client factory selects local vs DocumentDB MongoClient kwargs."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from config import FsdMongoConfig, STORE_DOCUMENTDB, STORE_LOCAL
from store.client_factory import create_mongo_client


def test_local_client_does_not_force_retry_writes():
    config = FsdMongoConfig(
        store=STORE_LOCAL,
        uri="mongodb://127.0.0.1:27017",
        database="fsd_lineage",
    )
    fake_client = MagicMock(name="MongoClient")
    with patch(
        "store.client_factory.MongoClient",
        return_value=fake_client,
    ) as ctor:
        client = create_mongo_client(config)
    assert client is fake_client
    kwargs = ctor.call_args.kwargs
    assert ctor.call_args.args[0] == config.uri
    assert "retryWrites" not in kwargs
    assert kwargs["serverSelectionTimeoutMS"] == 8000


def test_documentdb_client_disables_retry_writes():
    config = FsdMongoConfig(
        store=STORE_DOCUMENTDB,
        uri="mongodb://docdb.example:27017/?ssl=true",
        database="fsd_lineage",
    )
    fake_client = MagicMock(name="MongoClient")
    with patch(
        "store.client_factory.MongoClient",
        return_value=fake_client,
    ) as ctor:
        create_mongo_client(config)
    kwargs = ctor.call_args.kwargs
    assert kwargs["retryWrites"] is False
    assert ctor.call_args.args[0] == config.uri


def test_unknown_store_rejected():
    config = FsdMongoConfig(
        store="sqlite",
        uri="mongodb://127.0.0.1:27017",
        database="fsd_lineage",
    )
    with pytest.raises(ValueError, match="Unknown citation store"):
        create_mongo_client(config)
