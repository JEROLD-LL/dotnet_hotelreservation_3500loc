"""Abstract FSD store and its document key. Callers depend on this, not pymongo."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence

from store.schema import DOC_TYPES


class FsdCitationStoreError(Exception):
    """Raised when the store is unreachable or schema is invalid."""


@dataclass(frozen=True)
class DocKey:
    """One stored document: an application-level one when project_id is None."""

    app_id: str
    project_id: Optional[str]
    type: str
    version: int

    def __post_init__(self) -> None:
        if not isinstance(self.app_id, str) or not self.app_id.strip():
            raise ValueError("appId must be a non-blank string")
        if self.project_id is not None and (
            not isinstance(self.project_id, str) or not self.project_id.strip()
        ):
            raise ValueError("projectId must be a non-blank string or null")
        if self.type not in DOC_TYPES:
            raise ValueError(f"type must be one of {', '.join(DOC_TYPES)}")
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 0:
            raise ValueError("version must be an integer >= 0")

    def fields(self) -> dict[str, Any]:
        """The stored key fields, also the query for this document."""
        return {
            "appId": self.app_id,
            "projectId": self.project_id,
            "type": self.type,
            "version": self.version,
        }


class FsdCitationStore(ABC):
    """Holds one editor contract per DocKey as a blocks and a citations document,
    plus its functional dependency matrix."""

    @abstractmethod
    def ping(self) -> None:
        """Fail if the database is not reachable."""

    @abstractmethod
    def ensure_schema(self) -> None:
        """Create missing collections and indexes. Idempotent."""

    @abstractmethod
    def list_collections(self) -> list[str]:
        """Return collection names in the database."""

    @abstractmethod
    def verify_schema(self) -> None:
        """Fail if required collections or unique indexes are missing."""

    @abstractmethod
    def upsert_blocks(self, key: DocKey, blocks: Sequence[Mapping[str, Any]]) -> None:
        """Insert or replace the contract `blocks` array for this key."""

    @abstractmethod
    def upsert_citations(self, key: DocKey, citations: Mapping[str, Any]) -> None:
        """Insert or replace the contract `citations` object for this key."""

    @abstractmethod
    def get_blocks(self, key: DocKey) -> list[dict[str, Any]] | None:
        """Return the stored `blocks` array, or None."""

    @abstractmethod
    def get_citations(self, key: DocKey) -> dict[str, Any] | None:
        """Return the stored `citations` object, or None."""

    @abstractmethod
    def upsert_dependency_matrix(self, key: DocKey, matrix: Mapping[str, Any]) -> None:
        """Insert or replace this key's functional dependency matrix."""

    @abstractmethod
    def get_dependency_matrix(self, key: DocKey) -> dict[str, Any] | None:
        """Return the stored dependency matrix, or None."""

    @abstractmethod
    def close(self) -> None:
        """Release the underlying client."""
