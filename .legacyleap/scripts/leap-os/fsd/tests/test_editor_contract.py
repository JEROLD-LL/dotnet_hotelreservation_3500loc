"""Tests for editor_contract.validate_contract against the BlockNote sample shape."""

import copy

import pytest

from editor_contract import validate_contract

CITE = "cite-what_this_system_does-0001"


def _run(text, **styles):
    return {"type": "text", "text": text, "styles": styles}


def _heading(block_id, level, text, children):
    return {
        "id": block_id,
        "type": "heading",
        "props": {"level": level},
        "content": [_run(text)],
        "children": children,
    }


@pytest.fixture
def contract():
    """Mirrors the sample contract: title, divider, group, section, mixed units."""
    return {
        "citations": {
            CITE: {
                "confidence": 0.95,
                "sources": [
                    {
                        "id": "ed3c77e9-00ad-4425-95d9-5d6ff232f7ad",
                        "type": "code",
                        "name": "OrderServiceImpl.java",
                        "path": "src/main/java/order/service/OrderServiceImpl.java",
                        "lineStart": 102,
                        "lineEnd": 111,
                        "code": "public void cancel(Order order) {\n    order.cancel();\n}",
                    }
                ],
            }
        },
        "blocks": [
            _heading(
                "title",
                1,
                "Train Order Service — Functional Specification",
                [{"type": "paragraph", "content": [_run("Name:", bold=True), _run(" Orders")]}],
            ),
            {"type": "divider"},
            _heading(
                "business-overview",
                2,
                "Business Overview",
                [
                    _heading(
                        "what-this-system-does",
                        3,
                        "What This System Does",
                        [
                            {
                                "type": "paragraph",
                                "content": [
                                    _run("Manages bookings "),
                                    _run("from purchase to cancellation", citation=CITE),
                                ],
                            },
                            {"type": "mermaid", "props": {"code": "flowchart TD\n A --> B"}},
                            {
                                "type": "bulletListItem",
                                "content": [_run("USER", bold=True)],
                                "children": [
                                    {"type": "bulletListItem", "content": [_run("Creates orders")]}
                                ],
                            },
                            {"type": "numberedListItem", "content": [_run("Goal: book.")]},
                            {
                                "type": "table",
                                "content": {
                                    "type": "tableContent",
                                    "rows": [
                                        {"cells": [[_run("Role")], [_run("Access")]]},
                                        {"cells": [[_run("ADMIN")], []]},
                                    ],
                                },
                            },
                        ],
                    )
                ],
            ),
        ],
    }


def _section_children(contract):
    return contract["blocks"][2]["children"][0]["children"]


def test_sample_shape_is_valid(contract):
    assert validate_contract(contract) == []


@pytest.mark.parametrize(
    "mutate, expected",
    [
        (lambda c: c.update(project_id="x"), "contract has unexpected keys ['project_id']"),
        (lambda c: c["citations"][CITE].update(notes="x"), "unexpected keys ['notes']"),
        (
            lambda c: c["citations"][CITE]["sources"][0].update(partId="x"),
            "unexpected keys ['partId']",
        ),
        (lambda c: c["blocks"][1].update(id="x"), "blocks[1] has unexpected keys ['id']"),
        (lambda c: c["blocks"][0]["props"].update(color="red"), "unexpected keys ['color']"),
        (lambda c: _section_children(c)[0].update(id="p1"), "unexpected keys ['id']"),
        (
            lambda c: _section_children(c)[0]["content"][0].update(href="x"),
            "unexpected keys ['href']",
        ),
    ],
)
def test_extra_key_at_each_level_is_rejected(contract, mutate, expected):
    mutate(contract)
    assert any(expected in error for error in validate_contract(contract))


def test_source_without_code_is_rejected(contract):
    del contract["citations"][CITE]["sources"][0]["code"]
    assert any("missing keys ['code']" in e for e in validate_contract(contract))


def test_source_code_must_be_text(contract):
    contract["citations"][CITE]["sources"][0]["code"] = None
    assert any("code must be a string" in e for e in validate_contract(contract))


def test_unknown_style_is_rejected(contract):
    _section_children(contract)[0]["content"][0]["styles"] = {"underline": True}
    assert any("unsupported style 'underline'" in e for e in validate_contract(contract))


def test_false_flag_style_is_rejected(contract):
    _section_children(contract)[0]["content"][0]["styles"] = {"bold": False}
    assert any("style bold must be true" in e for e in validate_contract(contract))


def test_empty_run_text_is_rejected(contract):
    _section_children(contract)[0]["content"][0]["text"] = ""
    assert any("text must be a non-empty string" in e for e in validate_contract(contract))


def test_uneven_table_rows_are_rejected(contract):
    _section_children(contract)[4]["content"]["rows"][1]["cells"].append([])
    assert any("same number of cells" in e for e in validate_contract(contract))


def test_heading_level_six_is_rejected(contract):
    contract["blocks"][2]["props"]["level"] = 6
    assert any("heading level must be one of" in e for e in validate_contract(contract))


def test_paragraph_children_are_rejected(contract):
    _section_children(contract)[0]["children"] = []
    assert any("unexpected keys ['children']" in e for e in validate_contract(contract))


def test_list_child_must_be_list_item_or_paragraph(contract):
    _section_children(contract)[2]["children"] = [
        {"type": "mermaid", "props": {"code": "flowchart TD\n A --> B"}}
    ]
    assert any("must be a list item or a paragraph" in e for e in validate_contract(contract))


def test_numbered_item_accepts_paragraph_child(contract):
    _section_children(contract)[3]["children"] = [{"type": "paragraph", "content": [_run("Outcome: saved.")]}]
    assert validate_contract(contract) == []


def test_repeated_heading_id_is_rejected(contract):
    contract["blocks"].append(copy.deepcopy(contract["blocks"][2]))
    assert any("heading id 'business-overview' is repeated" in e for e in validate_contract(contract))


def test_unused_citation_is_rejected(contract):
    contract["citations"]["cite-glossary-0001"] = copy.deepcopy(contract["citations"][CITE])
    assert any("cite-glossary-0001 is defined but never used" in e for e in validate_contract(contract))


def test_unknown_citation_reference_is_rejected(contract):
    contract["citations"] = {}
    assert any(f"unknown citation {CITE}" in e for e in validate_contract(contract))


def test_citation_key_pattern_is_enforced(contract):
    contract["citations"]["cite-order-lifecycle"] = contract["citations"].pop(CITE)
    errors = validate_contract(contract)
    assert any("does not match pattern" in e for e in errors)
