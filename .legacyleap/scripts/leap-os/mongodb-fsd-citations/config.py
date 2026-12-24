"""Load FSD citation-store settings from the environment, then leap.properties, then defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

STORE_LOCAL = "local"
STORE_DOCUMENTDB = "documentdb"
ALLOWED_STORES = frozenset({STORE_LOCAL, STORE_DOCUMENTDB})

ENV_STORE = "FSD_CITATION_STORE"
ENV_URI = "FSD_MONGODB_URI"
ENV_DATABASE = "FSD_MONGODB_DATABASE"
ENV_DOCUMENTDB_URI = "MONGO_URI"

DEFAULT_STORE = STORE_LOCAL
DEFAULT_LOCAL_URI = "mongodb://127.0.0.1:27017"
DEFAULT_DATABASE = "fsd_lineage"

_PLACEHOLDER = "<PLACEHOLDER>"


@dataclass(frozen=True)
class FsdMongoConfig:
    """Resolved citation-store connection settings (URI is never logged)."""

    store: str
    uri: str
    database: str


def _usable(value: str | None) -> str:
    if value is None:
        return ""
    stripped = value.strip()
    if not stripped or stripped == _PLACEHOLDER:
        return ""
    return stripped


def _leap_properties() -> dict[str, str]:
    """Read `{cwd}/.legacyleap/leap.properties`. A missing file yields no settings."""
    path = Path.cwd() / ".legacyleap" / "leap.properties"
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, raw_value = line.partition("=")
        key = key.strip()
        value = _usable(raw_value)
        if key and value:
            values[key] = value
    return values


def _setting(name: str, properties: dict[str, str]) -> str:
    """Environment wins. A missing, blank, or placeholder value falls back to the file."""
    return _usable(os.environ.get(name)) or properties.get(name, "")


def load_config() -> FsdMongoConfig:
    """Resolve store/uri/database from the environment, then leap.properties, then defaults.

    The local store never falls back to MONGO_URI.
    The documentdb store may use MONGO_URI when FSD_MONGODB_URI is unset.
    """
    properties = _leap_properties()
    store = (_setting(ENV_STORE, properties) or DEFAULT_STORE).lower()
    if store not in ALLOWED_STORES:
        allowed = ", ".join(sorted(ALLOWED_STORES))
        raise ValueError(
            f"Unknown {ENV_STORE}={store!r}; expected one of: {allowed}"
        )

    database = _setting(ENV_DATABASE, properties) or DEFAULT_DATABASE

    fsd_uri = _setting(ENV_URI, properties)
    if store == STORE_LOCAL:
        uri = fsd_uri or DEFAULT_LOCAL_URI
    else:
        uri = fsd_uri or _setting(ENV_DOCUMENTDB_URI, properties)
        if not uri:
            raise ValueError(
                "DocumentDB store requires FSD_MONGODB_URI or MONGO_URI"
            )

    return FsdMongoConfig(store=store, uri=uri, database=database)
