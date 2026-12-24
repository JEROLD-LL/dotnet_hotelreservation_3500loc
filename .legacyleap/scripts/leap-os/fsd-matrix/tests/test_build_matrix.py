"""Tests for build_matrix.py: typing rules, permitted pairs, phrasing, roadmap labels."""

import copy
import json
import sys

import pytest

from apply_roadmap import main as apply_main
from build_matrix import ClaimsError, apply_roadmap, build_matrix, main


def sid(index, text):
    return next(st["id"] for st in index["statements"] if st["text"] == text)


APPLIES = "Order Placement applies the Credit Limit rule."
CANNOT = "An order cannot be confirmed until Payment Authorisation succeeds."
CREATES = "Invoicing creates Invoice records when an order ships."
WORKS = "Collections works from open Invoices."
JOURNEY = "The customer places an order through Order Placement."
CHECKS = "Payment Authorisation checks funds with the card provider."


def claims(index, relations=(), flows=(), untraceable=()):
    return {"fsdHash": index["fsdHash"], "relations": list(relations),
            "dataFlows": list(flows), "untraceable": list(untraceable)}


def rel(index, dependent, prerequisite, relation, *texts, necessity=False):
    return {"dependent": dependent, "prerequisite": prerequisite, "relation": relation,
            "necessityStated": necessity, "statementIds": [sid(index, t) for t in texts]}


def flow(index, element, entity, direction, *texts):
    return {"element": element, "dataEntity": entity, "direction": direction,
            "statementIds": [sid(index, t) for t in texts]}


def edges(matrix):
    return {dep["id"]: dep for dep in matrix["dependencies"]}


def codes(report):
    return [issue["code"] for issue in report["issues"]]


def test_uses_is_stored_prerequisite_to_dependent(index):
    matrix, _ = build_matrix(index, claims(index, [rel(index, "order-placement", "credit-limit", "uses", APPLIES)]))
    edge = edges(matrix)["credit-limit-uses-order-placement"]
    assert edge["sourceFeatureId"] == "credit-limit"
    assert edge["targetFeatureId"] == "order-placement"
    assert edge["necessityStated"] is False
    assert edge["phrases"] == {"source": "Is used by", "target": "Uses"}
    assert edge["citations"][0]["text"] == APPLIES
    assert edge["citations"][0]["deepLink"].startswith("fsd://proj-1/v3#core-business-functions?")


def test_requires_with_necessity(index):
    matrix, _ = build_matrix(index, claims(index, [
        rel(index, "order-placement", "payment-authorisation", "requires", CANNOT, necessity=True),
        rel(index, "order-placement", "payment-authorisation", "uses", CANNOT),
    ]))
    assert set(edges(matrix)) == {"payment-authorisation-requires-order-placement"}
    edge = edges(matrix)["payment-authorisation-requires-order-placement"]
    assert edge["phrases"] == {"source": "Is required by", "target": "Requires"}


def test_uses_beside_requires_kept_only_with_its_own_evidence(index):
    matrix, _ = build_matrix(index, claims(index, [
        rel(index, "order-placement", "payment-authorisation", "requires", CANNOT, necessity=True),
        rel(index, "order-placement", "payment-authorisation", "uses", CANNOT, CHECKS),
    ]))
    uses = edges(matrix)["payment-authorisation-uses-order-placement"]
    assert [c["text"] for c in uses["citations"]] == [CHECKS]


def test_requires_without_necessity_is_never_promoted(index):
    matrix, report = build_matrix(index, claims(index, [
        rel(index, "order-placement", "payment-authorisation", "requires", CANNOT, necessity=False)]))
    edge = edges(matrix)["payment-authorisation-uses-order-placement"]
    assert edge["necessityStated"] is False
    assert "necessity" in edge["description"].lower() or "cannot work" in edge["description"]
    assert "REQUIRES_DEMOTED" in codes(report)


def test_rule_is_never_a_requires_prerequisite(index):
    matrix, report = build_matrix(index, claims(index, [
        rel(index, "order-placement", "credit-limit", "requires", APPLIES, necessity=True)]))
    assert set(edges(matrix)) == {"credit-limit-uses-order-placement"}
    assert "REQUIRES_DEMOTED" in codes(report)


def test_enables_via_data_entity_cites_both_sides(index):
    matrix, _ = build_matrix(index, claims(index, flows=[
        flow(index, "invoicing", "invoice", "produces", CREATES),
        flow(index, "collections", "invoice", "consumes", WORKS),
    ]))
    edge = edges(matrix)["invoicing-enables-collections"]
    assert edge["via"] == [{"id": "invoice", "name": "Invoice"}]
    assert {c["text"] for c in edge["citations"]} == {CREATES, WORKS}
    assert edge["confidence"] == "H"  # weakest of I and H
    assert edge["phrases"] == {"source": "Enables", "target": "Is enabled by"}


def test_each_producer_gets_its_own_enables_edge_and_no_self_edge(index):
    matrix, _ = build_matrix(index, claims(index, flows=[
        flow(index, "invoicing", "invoice", "produces", CREATES),
        flow(index, "order-placement", "invoice", "produces", APPLIES),
        flow(index, "collections", "invoice", "consumes", WORKS),
        flow(index, "invoicing", "invoice", "consumes", CREATES),
    ]))
    assert {"invoicing-enables-collections", "order-placement-enables-collections",
            "order-placement-enables-invoicing"} == set(edges(matrix))


def test_untraceable_connections_are_withheld_and_reported(index):
    matrix, report = build_matrix(index, claims(
        index,
        [{"dependent": "collections", "prerequisite": "invoicing", "relation": "uses",
          "statementIds": ["st-doesnotexist"]},
         {"dependent": "collections", "prerequisite": "credit-limit", "relation": "uses",
          "statementIds": []}],
        untraceable=[{"dependent": "a", "prerequisite": "b", "relation": "uses", "reason": "implied"}],
    ))
    assert matrix["dependencies"] == []
    assert codes(report).count("UNTRACEABLE_EDGE") == 3


@pytest.mark.parametrize("dependent, prerequisite, relation", [
    ("invoice", "order-placement", "uses"),          # data entity never a dependent
    ("order-placement", "customer", "uses"),         # role never a prerequisite
    ("customer", "order-placement", "requires"),     # role only on Uses
    ("order-placement", "invoice", "requires"),      # data never a Requires prerequisite
    ("order-placement", "place-an-order", "uses"),   # journey never a prerequisite
])
def test_permitted_pairs_are_enforced(index, dependent, prerequisite, relation):
    matrix, report = build_matrix(index, claims(index, [
        rel(index, dependent, prerequisite, relation, APPLIES, necessity=True)]))
    assert matrix["dependencies"] == []
    assert codes(report)[-1] == "PAIR_NOT_PERMITTED"


def test_allowed_pairs_for_journey_role_and_data(index):
    matrix, _ = build_matrix(index, claims(index, [
        rel(index, "place-an-order", "order-placement", "uses", JOURNEY),
        rel(index, "customer", "order-placement", "uses", JOURNEY),
        rel(index, "order-placement", "invoice", "uses", CREATES),
    ]))
    assert set(edges(matrix)) == {
        "order-placement-uses-place-an-order", "order-placement-uses-customer",
        "invoice-uses-order-placement"}


def test_role_cannot_take_part_in_data_flow(index):
    matrix, report = build_matrix(index, claims(index, flows=[
        flow(index, "invoicing", "invoice", "produces", CREATES),
        flow(index, "customer", "invoice", "consumes", WORKS),
    ]))
    assert matrix["dependencies"] == []
    assert "PAIR_NOT_PERMITTED" in codes(report)


def test_self_loop_and_unknown_node_are_rejected(index):
    matrix, report = build_matrix(index, claims(index, [
        rel(index, "invoicing", "invoicing", "uses", CREATES),
        rel(index, "invoicing", "ghost", "uses", CREATES),
    ]))
    assert matrix["dependencies"] == []
    assert codes(report) == ["SELF_LOOP", "UNKNOWN_NODE"]


def test_repeated_claims_merge_and_keep_all_citations(index):
    matrix, _ = build_matrix(index, claims(index, [
        rel(index, "order-placement", "credit-limit", "uses", APPLIES),
        rel(index, "order-placement", "credit-limit", "uses", JOURNEY, APPLIES),
    ]))
    edge = edges(matrix)["credit-limit-uses-order-placement"]
    assert [c["text"] for c in edge["citations"]] == [APPLIES, JOURNEY]


def test_stale_claims_are_refused(index):
    stale = claims(index)
    stale["fsdHash"] = "old"
    with pytest.raises(ClaimsError):
        build_matrix(index, stale)


def test_same_inputs_build_identical_matrix(index):
    c = claims(index, [rel(index, "order-placement", "credit-limit", "uses", APPLIES)],
               [flow(index, "invoicing", "invoice", "produces", CREATES),
                flow(index, "collections", "invoice", "consumes", WORKS)])
    assert build_matrix(index, c) == build_matrix(copy.deepcopy(index), copy.deepcopy(c))


def test_matrix_keeps_react_flow_shape(index):
    matrix, _ = build_matrix(index, claims(index, [rel(index, "order-placement", "credit-limit", "uses", APPLIES)]))
    assert {"id", "name", "description", "type", "sectionId", "headingId"} <= set(matrix["features"][0])
    assert {"id", "sourceFeatureId", "targetFeatureId", "type", "description"} <= set(matrix["dependencies"][0])
    assert matrix["fsdVersion"] == 3


# --- roadmap -----------------------------------------------------------------

def _enables_matrix(index):
    matrix, _ = build_matrix(index, claims(index, flows=[
        flow(index, "invoicing", "invoice", "produces", CREATES),
        flow(index, "collections", "invoice", "consumes", WORKS),
    ]))
    return matrix


def snapshot(status="Approved", target="2026-12-01", ok=True, node="collections"):
    return {"approvedStatuses": ["Approved", "Committed"], "lastSuccessfulSync": "2026-10-21T09:00:00Z",
            "syncOk": ok, "links": {node: [{"key": "ROAD-7", "status": status, "targetDate": target}]}}


def test_enables_into_committed_node_displays_as_blocks(index):
    matrix = _enables_matrix(index)
    apply_roadmap(matrix, snapshot())
    edge = edges(matrix)["invoicing-enables-collections"]
    assert edge["type"] == "blocks" and edge["baseType"] == "enables"
    assert edge["roadmapItems"] == [{"key": "ROAD-7", "status": "Approved", "targetDate": "2026-12-01"}]
    assert edge["phrases"] == {"source": "Blocks", "target": "Is blocked by"}
    collections = next(f for f in matrix["features"] if f["id"] == "collections")
    assert collections["roadmap"]["committed"] is True


@pytest.mark.parametrize("change", [
    {"status": "In Review"}, {"target": None}, {"node": "invoicing"},
])
def test_blocks_reverts_when_commitment_ends(index, change):
    matrix = _enables_matrix(index)
    apply_roadmap(matrix, snapshot())
    apply_roadmap(matrix, snapshot(**change))
    edge = edges(matrix)["invoicing-enables-collections"]
    assert edge["type"] == "enables"
    assert "roadmapItems" not in edge


def test_uses_is_never_relabelled(index):
    matrix, _ = build_matrix(index, claims(index, [rel(index, "collections", "invoicing", "uses", WORKS)]),
                             roadmap=snapshot())
    assert edges(matrix)["invoicing-uses-collections"]["type"] == "uses"


def test_failed_sync_keeps_last_labels_and_marks_stale(index):
    matrix = _enables_matrix(index)
    apply_roadmap(matrix, snapshot(ok=False))
    assert edges(matrix)["invoicing-enables-collections"]["type"] == "blocks"
    assert matrix["roadmap"] == {"approvedStatuses": ["Approved", "Committed"],
                                 "lastSuccessfulSync": "2026-10-21T09:00:00Z", "stale": True}


def test_link_to_missing_node_is_reported(index):
    matrix = _enables_matrix(index)
    issues = apply_roadmap(matrix, snapshot(node="retired-node"))
    assert [i["code"] for i in issues] == ["ROADMAP_LINK_UNKNOWN_NODE"]


def test_apply_roadmap_cli_relabels_in_place(tmp_path, index):
    path, road = tmp_path / "m.json", tmp_path / "r.json"
    path.write_text(json.dumps(_enables_matrix(index)))
    road.write_text(json.dumps(snapshot()))
    assert apply_main(["--matrix", str(path), "--roadmap", str(road)]) == 0
    assert edges(json.loads(path.read_text()))["invoicing-enables-collections"]["type"] == "blocks"


# --- build path isolation (AC-1) ---------------------------------------------

def test_build_path_imports_no_mcm_or_store(tmp_path, sections_dir, monkeypatch):
    from matrix_fixtures import SECTIONS_JSON
    from index_fsd import main as index_main

    blocked = ("pymongo", "store", "neo4j", "mcp", "requests", "urllib.request", "socket", "http.client")
    for name in list(sys.modules):
        if name.split(".")[0] in {"index_fsd", "build_matrix", "assemble_editor_contract"}:
            monkeypatch.delitem(sys.modules, name)

    class Guard:
        def find_spec(self, name, path=None, target=None):
            if name in blocked or name.split(".")[0] in blocked:
                raise ImportError(f"matrix build must not import {name}")
            return None

    monkeypatch.setattr(sys, "meta_path", [Guard()] + sys.meta_path)
    for name in blocked:
        monkeypatch.delitem(sys.modules, name, raising=False)
    idx, cl = tmp_path / "i.json", tmp_path / "c.json"
    assert index_main(["--sections-dir", str(sections_dir), "--sections-json", str(SECTIONS_JSON),
                       "--doc-id", "p", "--version", "0", "--output", str(idx)]) == 0
    cl.write_text(json.dumps({"fsdHash": json.loads(idx.read_text())["fsdHash"]}))
    assert main(["--index", str(idx), "--claims", str(cl), "--output", str(tmp_path / "m.json"),
                 "--report", str(tmp_path / "r.json")]) == 0
