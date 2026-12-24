"""Tests for index_fsd.py: nodes and statements come only from the FSD."""

import json

from matrix_fixtures import SECTIONS_JSON, write_fsd
from index_fsd import main, render_view


def _by_name(index):
    return {node["name"]: node for node in index["nodes"]}


def test_each_element_in_node_sections_is_one_typed_node(index):
    nodes = _by_name(index)
    assert nodes["Order Placement"]["type"] == "capability"
    assert nodes["Credit Limit"]["type"] == "rule"
    assert nodes["Invoice"]["type"] == "data"
    assert nodes["Customer"]["type"] == "role"
    assert nodes["Place an Order"]["type"] == "journey"
    assert nodes["Order Placement"]["elementId"] == "blk_core_business_functions_0001"
    assert len({node["id"] for node in index["nodes"]}) == len(index["nodes"])


def test_overview_glossary_and_omitted_sections_give_no_nodes(index):
    section_keys = {node["sectionKey"] for node in index["nodes"]}
    assert not section_keys & {
        "document_summary", "what_this_system_does", "business_value", "glossary",
        "information_flow", "integration_points", "assumptions_confidence_and_gaps",
    }
    assert "Order" not in _by_name(index)


def test_omitted_sections_give_no_statements(index):
    keys = {st["sectionKey"] for st in index["statements"]}
    assert "integration_points" not in keys
    assert "glossary" in keys


def test_cited_sentence_is_its_own_statement_with_badge(index):
    statements = {st["text"]: st for st in index["statements"]}
    cited = statements["Order Placement applies the Credit Limit rule."]
    assert cited["citationIds"] == ["cite-core_business_functions-0001"]
    assert cited["badge"] == "V"
    assert statements["An order cannot be confirmed until Payment Authorisation succeeds."]["badge"] == "I"
    assert statements["Collections works from open Invoices."]["badge"] == "H"
    assert "Order Placement" not in statements  # the bold label is a name, not a statement


def test_journey_statements_point_at_journey_heading(index):
    journey = _by_name(index)["Place an Order"]
    assert journey["headingId"] == "primary-journey-place-an-order"


def test_unchanged_fsd_gives_identical_index(tmp_path, index):
    again = tmp_path / "again"
    write_fsd(again)
    out = tmp_path / "idx.json"
    assert main(["--sections-dir", str(again), "--sections-json", str(SECTIONS_JSON),
                 "--doc-id", "proj-1", "--version", "3", "--output", str(out)]) == 0
    assert json.loads(out.read_text()) == index


def test_changed_text_changes_hash_but_keeps_other_ids(tmp_path, index):
    from matrix_fixtures import FSD_TEXT

    changed = tmp_path / "changed"
    blocks = list(FSD_TEXT["business_logic"])
    blocks[0] = ("**Credit Limit**\nOrders above the limit wait for a manager.", [])
    write_fsd(changed, {"business_logic": blocks})
    out = tmp_path / "idx.json"
    main(["--sections-dir", str(changed), "--sections-json", str(SECTIONS_JSON),
          "--doc-id", "proj-1", "--version", "4", "--output", str(out)])
    new = json.loads(out.read_text())
    assert new["fsdHash"] != index["fsdHash"]
    old_ids = {st["id"] for st in index["statements"] if st["sectionKey"] != "business_logic"}
    assert old_ids <= {st["id"] for st in new["statements"]}


def test_view_lists_nodes_and_statement_ids(index):
    view = render_view(index)
    assert "| order-placement | capability | Order Placement |" in view
    assert all(st["id"] in view for st in index["statements"])


# --- the FSD as EA-39 assembles it -------------------------------------------

RICH_RULES = [(
    "**Order Approval**\n"
    "1. A sales manager opens the held order.\n"
    "   The order shows the customer's outstanding balance.\n"
    "2. The manager approves or rejects the order.\n"
    "\n"
    "- Held orders expire after five days.\n"
    "  - An expired order is cancelled automatically.\n"
    "\n"
    "| Rule | Outcome |\n"
    "|---|---|\n"
    "| Over limit | Held |\n",
    [("The manager approves or rejects the order.", 0.8)],
)]
RICH_JOURNEYS = [
    ("primary", "Place an Order", None, "The customer places an order through Order Placement."),
    ("sub_journey", "Amend an Order", "Place an Order", "The customer changes the delivery address."),
    ("primary", "Collect Payment", None, "Finance collects payment for open invoices."),
]


def _rich(tmp_path):
    from assemble_editor_contract import build_contract, load_pairs
    from index_fsd import build_index

    sections_dir = tmp_path / "rich"
    write_fsd(sections_dir, {"business_logic": RICH_RULES}, journeys=RICH_JOURNEYS)
    sections = json.loads(SECTIONS_JSON.read_text(encoding="utf-8"))
    pairs = load_pairs(sections_dir, list(sections["order"]))
    contract = build_contract(sections["editor"], sections, pairs)
    return build_index(sections, pairs, "proj-1", 3), contract


def _heading_ids(blocks):
    for block in blocks:
        if block.get("type") == "heading":
            yield block["id"]
        yield from _heading_ids(block.get("children") or [])


def _texts(blocks):
    for block in blocks:
        content = block.get("content")
        if isinstance(content, list):
            yield "".join(run.get("text", "") for run in content)
        elif isinstance(content, dict):
            for row in content.get("rows", []):
                yield " | ".join("".join(run["text"] for run in cell) for cell in row["cells"])
        yield from _texts(block.get("children") or [])


def test_every_heading_id_exists_in_the_assembled_editor_contract(tmp_path):
    index, contract = _rich(tmp_path)
    ids = set(_heading_ids(contract["blocks"]))
    used = {n["headingId"] for n in index["nodes"]} | {s["headingId"] for s in index["statements"]}
    assert used <= ids, sorted(used - ids)
    journeys = {n["name"]: n["headingId"] for n in index["nodes"] if n["type"] == "journey"}
    assert journeys["Amend an Order"] == "sub-journey-place-an-order-amend-an-order"


def test_every_statement_is_text_the_editor_shows(tmp_path):
    index, contract = _rich(tmp_path)
    shown = " ".join(_texts(contract["blocks"]))
    missing = [s["text"] for s in index["statements"] if s["text"] not in shown]
    assert not missing, missing


def test_numbered_step_continuations_and_nested_items_are_statements(tmp_path):
    index, _ = _rich(tmp_path)
    texts = {s["text"]: s for s in index["statements"] if s["sectionKey"] == "business_logic"}
    assert "The order shows the customer's outstanding balance." in texts  # paragraph under step 1
    assert "An expired order is cancelled automatically." in texts         # nested bullet
    assert "Over limit | Held" in texts                                     # table row
    cited = texts["The manager approves or rejects the order."]
    assert cited["citationIds"] == ["cite-business_logic-0001"] and cited["badge"] == "I"
    assert {s["nodeId"] for s in texts.values()} == {"order-approval"}


# --- what is an element, on real FSD layouts ---------------------------------

def test_only_named_blocks_become_nodes(tmp_path):
    from assemble_editor_contract import load_pairs
    from index_fsd import build_index

    sections_dir = tmp_path / "layout"
    write_fsd(sections_dir, {
        "core_business_functions": [
            ("PetClinic gives staff one place for client records. Five areas are live.", []),  # section intro
            ("### 1. Owner Management\n\nOwner Management keeps the client directory.", []),
            ("### Areas not specified\n\nScheduling is not described in the records.", []),   # gap note
        ],
    }, journeys=[
        ("primary", "Register a New Owner", None,
         "**Journey Name:** Register a New Owner\n\n**User Type:** Clinic Staff"),
    ])
    sections = json.loads(SECTIONS_JSON.read_text(encoding="utf-8"))
    index = build_index(sections, load_pairs(sections_dir, list(sections["order"])), "p", 0)
    nodes = {n["name"]: n for n in index["nodes"]}
    capabilities = sorted(n for n, v in nodes.items() if v["sectionKey"] == "core_business_functions")
    assert capabilities == ["Owner Management"]  # numbering dropped, intro and gap note are not elements
    assert nodes["Owner Management"]["id"] == "owner-management"
    assert "Register a New Owner" in nodes and "Journey Name" not in nodes
    statements = {s["text"] for s in index["statements"]}
    assert "Scheduling is not described in the records." in statements  # still citable evidence
    assert "PetClinic gives staff one place for client records." in statements


def test_field_label_value_names_the_element():
    from index_fsd import _element_name

    units = [{"type": "paragraph", "content": [
        {"type": "text", "text": "Journey Name:", "styles": {"bold": True}},
        {"type": "text", "text": " Find an Owner", "styles": {}}]}]
    assert _element_name(units) == "Find an Owner"
    units[0]["content"][0]["text"] = "Journey Name"
    units[0]["content"][1]["text"] = ": Find an Owner. More text."
    assert _element_name(units) == "Find an Owner"
    assert _element_name(units, "Given Name") == "Given Name"
