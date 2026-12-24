"""Collection names, document key fields and unique indexes for the FSD store:
editor contract (blocks, citations) and dependency matrix."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

COLLECTION_BLOCKS = "fsd_blocks"
COLLECTION_CITATIONS = "fsd_citations"
COLLECTION_DEPENDENCY_MATRIX = "fsd_dependency_matrix"

REQUIRED_COLLECTIONS: tuple[str, ...] = (
    COLLECTION_BLOCKS,
    COLLECTION_CITATIONS,
    COLLECTION_DEPENDENCY_MATRIX,
)

DOC_TYPES: tuple[str, ...] = ("fsd", "tsd")
KEY_FIELDS: tuple[str, ...] = ("appId", "projectId", "type", "version")
# Unique index of the earlier doc_id key. Rows without doc_id would collide on it.
LEGACY_INDEX = "doc_id_version"


@dataclass(frozen=True)
class IndexSpec:
    """One index on an FSD collection."""

    collection: str
    keys: Sequence[tuple[str, int]]
    unique: bool
    name: str


INDEXES: tuple[IndexSpec, ...] = tuple(
    IndexSpec(
        collection=collection,
        keys=(("appId", 1), ("projectId", 1), ("type", 1), ("version", -1)),
        unique=True,
        name="appId_projectId_type_version",
    )
    for collection in REQUIRED_COLLECTIONS
)
