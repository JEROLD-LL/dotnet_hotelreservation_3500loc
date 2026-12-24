"""Tests for lineage.py: section/lineage pair validation and its CLI."""

import json

from lineage import main, validate_pair

KEY = "what_this_system_does"
BLOCK = f"blk_{KEY}_0001"
CITE = f"cite-{KEY}-0001"
PART_ID = "ed3c77e9-00ad-4425-95d9-5d6ff232f7ad"


def _run(text, **styles):
    return {"type": "text", "text": text, "styles": styles}


def _section(text="Orders move from purchase to cancellation.", *extra_blocks):
    blocks = [{"block_id": BLOCK, "block_index": 1, "text": text}]
    for i, (bid, btext) in enumerate(extra_blocks, 2):
        blocks.append({"block_id": bid, "block_index": i, "text": btext})
    return {
        "template_path": f"functional_specification_document.business_overview.{KEY}",
        "content": "".join(b["text"] for b in blocks),
        "blocks": blocks,
    }


def _lineage(units=None, citations=None, include_project_id=True):
    lin = {
        "section_key": KEY,
        "services": {"service_names": [], "edge_ids": []},
        "citations": {
            CITE: {
                "confidence": 0.95,
                "sources": [
                    {
                        "id": PART_ID,
                        "type": "code",
                        "name": "OrderServiceImpl.java",
                        "path": "src/main/java/order/service/OrderServiceImpl.java",
                        "lineStart": 102,
                        "lineEnd": 111,
                    }
                ],
            }
        }
        if citations is None
        else citations,
        "units": units
        if units is not None
        else [
            {
                "block_id": BLOCK,
                "type": "paragraph",
                "content": [
                    _run("Orders move "),
                    _run("from purchase to cancellation.", citation=CITE),
                ],
            }
        ],
    }
    if include_project_id:
        lin["project_id"] = "proj-123"
    return lin


def _errors_with(mutate):
    sec = _section()
    lin = _lineage()
    mutate(sec, lin)
    return validate_pair(sec, lin)


def _has(errors, text):
    return any(text in e for e in errors)


# ---------------------------------------------------------------------------
# Valid pairs
# ---------------------------------------------------------------------------

class TestValidPairs:
    def test_valid_pair(self):
        assert validate_pair(_section(), _lineage()) == []

    def test_application_mode_no_project_id(self):
        """Application mode: top-level project_id is optional."""
        assert validate_pair(_section(), _lineage(include_project_id=False)) == []

    def test_several_units_share_a_block(self):
        units = _lineage()["units"] + [
            {"block_id": BLOCK, "type": "bulletListItem", "content": [_run("More.")]}
        ]
        section = _section("Orders move from purchase to cancellation. More.")
        assert validate_pair(section, _lineage(units=units)) == []

    def test_nested_list_and_table(self):
        text = (
            "- **Parent**\n"
            "  1. Child\n\n"
            "| Role | Access |\n"
            "|---|---|\n"
            "| ADMIN | All |"
        )
        units = [
            {
                "block_id": BLOCK,
                "type": "bulletListItem",
                "content": [_run("Parent", bold=True)],
                "children": [
                    {"type": "numberedListItem", "content": [_run("Child")]}
                ],
            },
            {
                "block_id": BLOCK,
                "type": "table",
                "content": {
                    "type": "tableContent",
                    "rows": [
                        {"cells": [[_run("Role")], [_run("Access")]]},
                        {"cells": [[_run("ADMIN")], [_run("All", citation=CITE)]]},
                    ],
                },
            },
        ]
        assert validate_pair(_section(text), _lineage(units=units)) == []

    def test_mermaid_parity_passes(self):
        fence_code = "flowchart TD\n    A --> B"
        text = f"Orders move.\n\n```mermaid\n{fence_code}\n```"
        sec = _section(text)
        lin = _lineage(
            citations={},
            units=[
                {"block_id": BLOCK, "type": "paragraph", "content": [_run("Orders move.")]},
                {"block_id": BLOCK, "type": "mermaid", "props": {"code": fence_code}},
            ],
        )
        assert validate_pair(sec, lin) == []


# ---------------------------------------------------------------------------
# Lineage shape
# ---------------------------------------------------------------------------

class TestLineageShape:
    def test_items_field_rejected(self):
        def mutate(sec, lin):
            lin["items"] = []
        assert _has(_errors_with(mutate), "unexpected field: items")

    def test_unexpected_lineage_field(self):
        def mutate(sec, lin):
            lin["blocks"] = []
        assert _has(_errors_with(mutate), "unexpected field: blocks")

    def test_empty_units(self):
        assert _has(validate_pair(_section(), _lineage(units=[])), "units must be a non-empty")

    def test_invalid_project_id_present(self):
        def mutate(sec, lin):
            lin["project_id"] = ""
        assert _has(_errors_with(mutate), "project_id must be a non-empty string")


# ---------------------------------------------------------------------------
# Section validation
# ---------------------------------------------------------------------------

class TestSectionValidation:
    def test_missing_content_rejected(self):
        sec = {
            "template_path": "functional_specification_document.business_overview.test",
            "blocks": [{"block_id": BLOCK, "block_index": 1, "text": "Text"}],
        }
        errors = validate_pair(sec, _lineage())
        assert _has(errors, "must have exactly one of 'content' or 'journey_blocks'")

    def test_run_shaped_block_text_rejected(self):
        sec = {
            "template_path": "functional_specification_document.business_overview.test",
            "content": "Text",
            "blocks": [
                {
                    "block_id": BLOCK,
                    "block_index": 1,
                    "text": [{"type": "text", "text": "Text", "styles": {}}],
                }
            ],
        }
        errors = validate_pair(sec, _lineage())
        assert _has(errors, "must be a string, not a list of runs")

    def test_non_consecutive_block_index(self):
        sec = {
            "template_path": "fp",
            "content": "ABA",
            "blocks": [
                {"block_id": BLOCK, "block_index": 1, "text": "A"},
                {"block_id": f"blk_{KEY}_0002", "block_index": 3, "text": "BA"},
            ],
        }
        errors = validate_pair(sec, _lineage())
        assert _has(errors, "not consecutive")

    def test_text_mismatch(self):
        sec = {
            "template_path": "fp",
            "content": "Totally different text.",
            "blocks": [{"block_id": BLOCK, "block_index": 1, "text": "Orders move from purchase to cancellation."}],
        }
        errors = validate_pair(sec, _lineage())
        assert _has(errors, "concatenation of blocks[].text")

    def test_diagram_key_rejected(self):
        sec = _section()
        sec["diagram"] = "some path"
        errors = validate_pair(sec, _lineage())
        assert _has(errors, "'diagram'")


# ---------------------------------------------------------------------------
# Mermaid parity
# ---------------------------------------------------------------------------

class TestMermaidParity:
    def test_fence_in_text_without_mermaid_unit(self):
        fence = "flowchart TD\n    A --> B"
        text = f"Text.\n\n```mermaid\n{fence}\n```"
        sec = _section(text)
        lin = _lineage(
            units=[{"block_id": BLOCK, "type": "paragraph", "content": [_run("Text.")]}]
        )
        errors = validate_pair(sec, lin)
        assert _has(errors, "mermaid fence(s) in text but")

    def test_mermaid_code_mismatch(self):
        fence = "flowchart TD\n    A --> B"
        text = f"Text.\n\n```mermaid\n{fence}\n```"
        sec = _section(text)
        lin = _lineage(
            units=[
                {"block_id": BLOCK, "type": "paragraph", "content": [_run("Text.")]},
                {"block_id": BLOCK, "type": "mermaid", "props": {"code": "graph LR\n  X --> Y"}},
            ]
        )
        errors = validate_pair(sec, lin)
        assert _has(errors, "code does not match")


# ---------------------------------------------------------------------------
# Citations
# ---------------------------------------------------------------------------

class TestCitations:
    def test_key_wrong_section(self):
        def mutate(sec, lin):
            lin["citations"] = {
                "cite-glossary-0001": lin["citations"][CITE]
            }
        assert _has(_errors_with(mutate), "does not match pattern")

    def test_confidence_out_of_range(self):
        def mutate(sec, lin):
            lin["citations"][CITE]["confidence"] = 1.5
        assert _has(_errors_with(mutate), "confidence must be 0-1")

    def test_source_with_part_id_field_rejected(self):
        def mutate(sec, lin):
            lin["citations"][CITE]["sources"][0]["partId"] = "x"
        assert _has(_errors_with(mutate), "unexpected keys ['partId']")

    def test_unused_citation(self):
        units = [{"block_id": BLOCK, "type": "paragraph", "content": [_run("Plain text.")]}]
        errors = validate_pair(_section(), _lineage(units=units))
        assert _has(errors, "never used")

    def test_unknown_citation_reference(self):
        units = [
            {
                "block_id": BLOCK,
                "type": "paragraph",
                "content": [_run("Text", citation=f"cite-{KEY}-0099")],
            }
        ]
        errors = validate_pair(_section(), _lineage(units=units, citations={}))
        assert _has(errors, "unknown citation")


# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------

class TestUnits:
    def test_unit_block_id_not_in_section(self):
        def mutate(sec, lin):
            lin["units"][0]["block_id"] = f"blk_{KEY}_9999"
        assert _has(_errors_with(mutate), "not found in section")

    def test_section_block_without_unit(self):
        bid2 = f"blk_{KEY}_0002"
        sec = _section("A", (bid2, "B"))
        assert _has(validate_pair(sec, _lineage()), f"{bid2} has no unit")

    def test_heading_unit_rejected(self):
        units = [
            {
                "block_id": BLOCK,
                "type": "heading",
                "props": {"level": 3},
                "content": [_run("Title")],
                "children": [],
            }
        ]
        errors = validate_pair(_section(), _lineage(units=units, citations={}))
        assert _has(errors, "type 'heading' not in")

    def test_unsupported_style_rejected(self):
        def mutate(sec, lin):
            lin["units"][0]["content"][0]["styles"] = {"underline": True}
        assert _has(_errors_with(mutate), "unsupported style 'underline'")

    def test_unit_text_must_match_block_text(self):
        def mutate(sec, lin):
            lin["units"][0]["content"][0]["text"] = "Orders moved "
        assert _has(_errors_with(mutate), "does not match block text")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

class TestCli:
    def _write(self, tmp_path, section, lineage):
        sp = tmp_path / f"{KEY}.json"
        lp = tmp_path / f"{KEY}.lineage.json"
        sp.write_text(json.dumps(section), encoding="utf-8")
        lp.write_text(json.dumps(lineage), encoding="utf-8")
        return ["--section", str(sp), "--lineage", str(lp)]

    def test_valid_pair_prints_ok(self, tmp_path, capsys):
        assert main(self._write(tmp_path, _section(), _lineage())) == 0
        assert capsys.readouterr().out.strip() == f"OK: valid {KEY}"

    def test_invalid_pair_exits_1(self, tmp_path, capsys):
        assert main(self._write(tmp_path, _section(), _lineage(units=[]))) == 1
        assert "ERROR:" in capsys.readouterr().err

    def test_build_derives_content_and_units(self, tmp_path, capsys):
        """Writer-style files: blocks + cited sentences only; --build fills the rest."""
        section = _section()
        del section["content"]
        cited_only = [
            {
                "block_id": BLOCK,
                "type": "paragraph",
                "content": [_run("from purchase to cancellation.", citation=CITE)],
            }
        ]
        args = self._write(tmp_path, section, _lineage(units=cited_only))
        assert main(args + ["--build"]) == 0
        assert capsys.readouterr().out.strip() == f"OK: valid {KEY}"

        built_section = json.loads((tmp_path / f"{KEY}.json").read_text(encoding="utf-8"))
        built_lineage = json.loads(
            (tmp_path / f"{KEY}.lineage.json").read_text(encoding="utf-8")
        )
        assert built_section["content"] == "Orders move from purchase to cancellation."
        assert built_lineage["units"][0]["content"] == [
            _run("Orders move "),
            _run("from purchase to cancellation.", citation=CITE),
        ]

    def test_build_with_missing_cited_sentence_exits_1(self, tmp_path, capsys):
        section = _section()
        del section["content"]
        units = [
            {
                "block_id": BLOCK,
                "type": "paragraph",
                "content": [_run("not in the block.", citation=CITE)],
            }
        ]
        args = self._write(tmp_path, section, _lineage(units=units))
        assert main(args + ["--build"]) == 1
        assert "exactly once" in capsys.readouterr().err
