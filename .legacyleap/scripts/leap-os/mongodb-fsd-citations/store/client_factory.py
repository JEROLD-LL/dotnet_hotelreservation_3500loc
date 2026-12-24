"""Build a MongoClient from FsdMongoConfig. Switch local vs DocumentDB here."""

from __future__ import annotations

from pymongo import MongoClient

from config import STORE_DOCUMENTDB, STORE_LOCAL, FsdMongoConfig

_TIMEOUT_MS = 8000


def create_mongo_client(config: FsdMongoConfig) -> MongoClient:
    """Return a MongoClient. Persist logic must not call this directly."""
    timeouts = {
        "serverSelectionTimeoutMS": _TIMEOUT_MS,
        "connectTimeoutMS": _TIMEOUT_MS,
        "socketTimeoutMS": _TIMEOUT_MS,
    }
    if config.store == STORE_LOCAL:
        return MongoClient(config.uri, **timeouts)
    if config.store == STORE_DOCUMENTDB:
        return MongoClient(config.uri, retryWrites=False, **timeouts)
    raise ValueError(f"Unknown citation store {config.store!r}")
