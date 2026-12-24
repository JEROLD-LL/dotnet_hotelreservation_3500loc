"""Schema holds exactly the API collections, keyed by appId/projectId/type/version."""

import pytest

from store.interface import DocKey
from store.schema import INDEXES, REQUIRED_COLLECTIONS

KEYS = (("appId", 1), ("projectId", 1), ("type", 1), ("version", -1))


def test_required_collections():
    assert REQUIRED_COLLECTIONS == ("fsd_blocks", "fsd_citations", "fsd_dependency_matrix")


def test_one_unique_document_key_index_per_collection():
    assert {(spec.collection, spec.name, tuple(spec.keys), spec.unique) for spec in INDEXES} == {
        ("fsd_blocks", "appId_projectId_type_version", KEYS, True),
        ("fsd_citations", "appId_projectId_type_version", KEYS, True),
        ("fsd_dependency_matrix", "appId_projectId_type_version", KEYS, True),
    }


def test_application_level_key_has_null_project():
    assert DocKey("app-1", None, "fsd", 0).fields() == {
        "appId": "app-1", "projectId": None, "type": "fsd", "version": 0,
    }


@pytest.mark.parametrize(
    "args, message",
    [
        (("", None, "fsd", 0), "appId"),
        (("app", "", "fsd", 0), "projectId"),
        (("app", None, "brd", 0), "type"),
        (("app", None, "fsd", -1), "version"),
    ],
)
def test_invalid_keys_are_rejected(args, message):
    with pytest.raises(ValueError, match=message):
        DocKey(*args)
