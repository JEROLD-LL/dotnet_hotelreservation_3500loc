"""Tests for blocknote_units.py: deriving content and units from block text."""

import pytest

from blocknote_units import build_section, markdown_to_units, parity_errors

KEY = "glossary"
BLOCK = f"blk_{KEY}_0007"
CITE = f"cite-{KEY}-0007"


def _plain(text):
    return {"type": "text", "text": text, "styles": {}}


def _section(*texts):
    blocks = [
        {"block_id": f"blk_{KEY}_{i:04d}", "block_index": i, "text": text}
        for i, text in enumerate(texts, 1)
    ]
    return {"template_path": f"fp.{KEY}", "blocks": blocks}


def _lineage(units=None):
    return {
        "section_key": KEY,
        "services": {"service_names": [], "edge_ids": []},
        "citations": {
            CITE: {
                "confidence": 0.9,
                "sources": [
                    {
                        "id": "ed3c77e9-00ad-4425-95d9-5d6ff232f7ad",
                        "type": "code",
                        "name": "Guest.java",
                        "path": "src/Guest.java",
                        "lineStart": 1,
                        "lineEnd": 5,
                    }
                ],
            }
        },
        "units": units or [],
    }


# ---------------------------------------------------------------------------
# Glossary example: bold label, cited sentence, plain tail
# ---------------------------------------------------------------------------

class TestGlossaryExample:
    def test_bold_label_cited_sentence_and_plain_tail(self):
        text = "**Guest** — A guest books a stay. Related terms: Reservation."
        units = markdown_to_units(text, BLOCK, [("A guest books a stay.", CITE)])
        assert units == [
            {
                "block_id": BLOCK,
                "type": "paragraph",
                "content": [
                    {"type": "text", "text": "Guest", "styles": {"bold": True}},
                    _plain(" — "),
                    {"type": "text", "text": "A guest books a stay.", "styles": {"citation": CITE}},
                    _plain(" Related terms: Reservation."),
                ],
            }
        ]

    def test_uncited_block_is_plain_runs(self):
        units = markdown_to_units("Plain sentence.", BLOCK)
        assert units == [
            {"block_id": BLOCK, "type": "paragraph", "content": [_plain("Plain sentence.")]}
        ]


# ---------------------------------------------------------------------------
# Supported Markdown constructs
# ---------------------------------------------------------------------------

class TestMarkdownConstructs:
    def test_heading_becomes_bold_paragraph(self):
        units = markdown_to_units("### Rules\n\nText.", BLOCK)
        assert units[0] == {
            "block_id": BLOCK,
            "type": "paragraph",
            "content": [{"type": "text", "text": "Rules", "styles": {"bold": True}}],
        }
        assert units[1]["content"] == [_plain("Text.")]

    def test_nested_bullets(self):
        units = markdown_to_units("- **Parent**\n  - Child", BLOCK)
        assert units == [
            {
                "block_id": BLOCK,
                "type": "bulletListItem",
                "content": [{"type": "text", "text": "Parent", "styles": {"bold": True}}],
                "children": [
                    {"type": "bulletListItem", "content": [_plain("Child")]}
                ],
            }
        ]

    def test_numbered_step_with_continuation_paragraph(self):
        text = "1. Goal: submit a booking.\n  Outcome: order saved."
        units = markdown_to_units(text, BLOCK)
        assert [u["type"] for u in units] == ["numberedListItem"]
        assert units[0]["content"] == [_plain("Goal: submit a booking.")]
        assert units[0]["children"] == [
            {"type": "paragraph", "content": [_plain("Outcome: order saved.")]}
        ]

    def test_numbered_steps_keep_sequence_around_continuations(self):
        text = (
            "1. Goal: search.\n"
            "   System Response: dates are checked.\n"
            "2. Goal: quote.\n"
            "   System Response: tax is applied.\n"
            "Denial paths"
        )
        units = markdown_to_units(text, BLOCK)
        assert [u["type"] for u in units] == [
            "numberedListItem",
            "numberedListItem",
            "paragraph",
        ]
        assert units[0]["children"][0]["content"] == [_plain("System Response: dates are checked.")]
        assert units[1]["children"][0]["content"] == [_plain("System Response: tax is applied.")]
        assert units[2]["content"] == [_plain("Denial paths")]

    def test_pipe_table_with_header_row(self):
        text = "| Role | Access |\n|---|---|\n| ADMIN | All |"
        (unit,) = markdown_to_units(text, BLOCK)
        assert unit["type"] == "table"
        assert unit["content"]["type"] == "tableContent"
        assert unit["content"]["headerRows"] == 1
        rows = unit["content"]["rows"]
        assert len(rows) == 2
        assert rows[0]["cells"][0] == [_plain("Role")]
        assert rows[1]["cells"][1] == [_plain("All")]

    def test_mermaid_fence_becomes_mermaid_unit(self):
        text = "Flow.\n\n```mermaid\nflowchart TD\n    A --> B\n```"
        units = markdown_to_units(text, BLOCK)
        assert units[0]["content"] == [_plain("Flow.")]
        assert units[1] == {
            "block_id": BLOCK,
            "type": "mermaid",
            "props": {"code": "flowchart TD\n    A --> B"},
        }

    def test_blank_line_separates_paragraphs(self):
        units = markdown_to_units("First.\n\nSecond.", BLOCK)
        assert [u["content"] for u in units] == [[_plain("First.")], [_plain("Second.")]]


# ---------------------------------------------------------------------------
# Cited sentence location errors
# ---------------------------------------------------------------------------

class TestLocateErrors:
    def test_cited_sentence_not_found(self):
        with pytest.raises(ValueError, match="exactly once"):
            markdown_to_units("Hello there.", BLOCK, [("Goodbye.", CITE)])

    def test_cited_sentence_occurs_twice(self):
        with pytest.raises(ValueError, match="found 2"):
            markdown_to_units("A. A.", BLOCK, [("A.", CITE)])

    def test_cited_sentence_crosses_list_items(self):
        text = "- Item one\n- Item two"
        with pytest.raises(ValueError, match="crosses a paragraph"):
            markdown_to_units(text, BLOCK, [("one\nItem", CITE)])

    def test_overlapping_cited_sentences(self):
        cited = [("Alpha beta", CITE), ("beta gamma", f"cite-{KEY}-0008")]
        with pytest.raises(ValueError, match="overlap"):
            markdown_to_units("Alpha beta gamma.", BLOCK, cited)


# ---------------------------------------------------------------------------
# Unsupported Markdown is rejected, not silently dropped
# ---------------------------------------------------------------------------

class TestUnsupported:
    def test_unbalanced_bold_marker(self):
        with pytest.raises(ValueError, match="unbalanced"):
            markdown_to_units("**Bold text.", BLOCK)

    def test_angle_bracket_placeholder(self):
        with pytest.raises(ValueError, match="unsupported character"):
            markdown_to_units("Status is <status>.", BLOCK)

    def test_empty_unsupported_set_keeps_literal_characters(self):
        units = markdown_to_units("Status -> [done] <ok>.", BLOCK, unsupported=frozenset())
        assert units[0]["content"] == [_plain("Status -> [done] <ok>.")]

    def test_non_mermaid_code_fence(self):
        with pytest.raises(ValueError, match="unsupported code fence"):
            markdown_to_units("```python\nx = 1\n```", BLOCK)


# ---------------------------------------------------------------------------
# Section build
# ---------------------------------------------------------------------------

class TestBuildSection:
    def test_content_is_block_texts_joined_by_blank_line(self):
        section, lineage = build_section(
            _section("First block.", "Second block."), _lineage()
        )
        assert section["content"] == "First block.\n\nSecond block."
        assert [u["block_id"] for u in lineage["units"]] == [
            f"blk_{KEY}_0001",
            f"blk_{KEY}_0002",
        ]

    def test_outer_blank_lines_of_blocks_are_trimmed(self):
        section, _ = build_section(
            _section("## Heading\n\n### Sub\n\nText.\n\n", "\nNext."), _lineage()
        )
        assert section["content"] == "## Heading\n\n### Sub\n\nText.\n\nNext."

    def test_build_uses_cited_sentences_from_writer_units(self):
        writer_units = [
            {
                "block_id": f"blk_{KEY}_0001",
                "type": "paragraph",
                "content": [
                    {"type": "text", "text": "A guest books a stay.", "styles": {"citation": CITE}}
                ],
            }
        ]
        section, lineage = build_section(
            _section("A guest books a stay. Related terms: Reservation."),
            _lineage(writer_units),
        )
        (unit,) = lineage["units"]
        assert unit["content"] == [
            {"type": "text", "text": "A guest books a stay.", "styles": {"citation": CITE}},
            _plain(" Related terms: Reservation."),
        ]
        assert parity_errors(section["blocks"], lineage["units"]) == []

    def test_journey_blocks_get_text_content_and_no_content(self):
        section = {
            "template_path": "fp.primary_user_journeys",
            "journey_blocks": [{"journey_type": "primary", "journey_name": "Book"}],
            "blocks": [
                {"block_id": f"blk_{KEY}_0001", "block_index": 1, "text": "Journey prose."}
            ],
        }
        built, _ = build_section(section, _lineage())
        assert "content" not in built
        assert built["journey_blocks"][0] == {
            "journey_type": "primary",
            "journey_name": "Book",
            "text_content": "Journey prose.",
        }

    def test_cited_sentence_not_in_block_raises(self):
        writer_units = [
            {
                "block_id": f"blk_{KEY}_0001",
                "type": "paragraph",
                "content": [{"type": "text", "text": "Missing.", "styles": {"citation": CITE}}],
            }
        ]
        with pytest.raises(ValueError, match="exactly once"):
            build_section(_section("Present."), _lineage(writer_units))


# ---------------------------------------------------------------------------
# Parity
# ---------------------------------------------------------------------------

class TestParity:
    def test_mixed_markdown_has_no_parity_errors(self):
        text = (
            "### Overview\n\n"
            "**Guest** — A guest books a stay.\n\n"
            "- Parent\n  1. Child\n\n"
            "| Role | Access |\n|---|---|\n| ADMIN | All |\n\n"
            "```mermaid\nflowchart TD\n    A --> B\n```"
        )
        section = _section(text)
        units = markdown_to_units(text, f"blk_{KEY}_0001", [("A guest books a stay.", CITE)])
        assert parity_errors(section["blocks"], units) == []

    def test_changed_unit_text_is_reported(self):
        section = _section("Orders move.")
        units = [
            {"block_id": f"blk_{KEY}_0001", "type": "paragraph", "content": [_plain("Orders moved.")]}
        ]
        errors = parity_errors(section["blocks"], units)
        assert len(errors) == 1
        assert "does not match block text" in errors[0]

    def test_missing_units_are_reported(self):
        section = _section("Orders move.")
        errors = parity_errors(section["blocks"], [])
        assert len(errors) == 1
