"""Tests for assemble_editor_contract.py."""

import json
from pathlib import Path

import pytest

import assemble_editor_contract as assembler
from assemble_editor_contract import assemble_editor_contract, build_contract
from editor_contract import validate_contract
from source_code import SourceCodeError

PART_CODE = {"part-123": "class Order {}"}


@pytest.fixture(autouse=True)
def fake_mcm(monkeypatch):
    """Serve part code from PART_CODE instead of the MCP server."""
    monkeypatch.setattr(
        assembler, "mcm_code_fetcher",
        lambda: lambda ids: {i: PART_CODE[i] for i in ids if i in PART_CODE},
    )

SUMMARY = "document_summary"
OVERVIEW = "what_this_system_does"
GLOSSARY = "glossary"


def _sections_config(editor_overrides: dict | None = None) -> dict:
    editor = {
        "title": "Test Document",
        "summary": SUMMARY,
        "section_ids": {GLOSSARY: "glossary-terms"},
        "groups": [
            {"heading": "Business Overview", "sections": [OVERVIEW]},
            {"heading": "Glossary", "sections": [GLOSSARY]},
        ],
    }
    editor.update(editor_overrides or {})
    return {
        "order": [SUMMARY, OVERVIEW, GLOSSARY],
        "sections": {
            SUMMARY: {"heading": "Document Summary", "template_path": "t.summary"},
            OVERVIEW: {"heading": "What This System Does", "template_path": "t.overview"},
            GLOSSARY: {"heading": "Glossary of Terms", "template_path": "t.glossary"},
        },
        "editor": editor,
    }


def _section_file(key: str, text: str) -> dict:
    return {
        "template_path": f"functional_specification_document.overview.{key}",
        "content": text,
        "blocks": [{"block_id": f"blk_{key}_0001", "block_index": 1, "text": text}],
    }


def _lineage_file(key: str, text: str, cited: bool = True) -> dict:
    cid = f"cite-{key}-0001"
    styles = {"citation": cid} if cited else {}
    citations = (
        {
            cid: {
                "confidence": 0.95,
                "sources": [
                    {
                        "id": "part-123",
                        "type": "code",
                        "name": "Order.java",
                        "path": "src/Order.java",
                        "lineStart": 10,
                        "lineEnd": 20,
                    }
                ],
            }
        }
        if cited
        else {}
    )
    return {
        "section_key": key,
        "project_id": "proj-123",
        "services": {"service_names": [], "edge_ids": []},
        "citations": citations,
        "units": [
            {
                "block_id": f"blk_{key}_0001",
                "type": "paragraph",
                "content": [{"type": "text", "text": text, "styles": styles}],
            }
        ],
    }


def _glossary_with_overview_citation() -> dict:
    """Glossary lineage whose citation map reuses the overview's citation key."""
    lineage = _lineage_file(GLOSSARY, "g")
    lineage["citations"] = _lineage_file(OVERVIEW, "o")["citations"]
    return lineage


def _write_pair(sections_dir: Path, key: str, text: str, cited: bool = True) -> None:
    (sections_dir / f"{key}.json").write_text(json.dumps(_section_file(key, text)))
    (sections_dir / f"{key}.lineage.json").write_text(
        json.dumps(_lineage_file(key, text, cited))
    )


@pytest.fixture
def workspace(tmp_path: Path):
    sections_dir = tmp_path / "sections"
    sections_dir.mkdir()
    sections_json = tmp_path / "sections.json"
    sections_json.write_text(json.dumps(_sections_config()))
    _write_pair(sections_dir, SUMMARY, "Summary text", cited=False)
    _write_pair(sections_dir, OVERVIEW, "Overview text")
    _write_pair(sections_dir, GLOSSARY, "Glossary text", cited=False)
    return sections_dir, sections_json, tmp_path / "out" / "fsd-editor.contract.json"


def _assemble(workspace) -> dict:
    sections_dir, sections_json, output = workspace
    assemble_editor_contract(sections_dir, sections_json, output)
    return json.loads(output.read_text(encoding="utf-8"))


class TestNestedContract:
    def test_top_level_shape(self, workspace):
        contract = _assemble(workspace)
        assert set(contract) == {"citations", "blocks"}

    def test_written_contract_passes_strict_validation(self, workspace):
        assert validate_contract(_assemble(workspace)) == []

    def test_every_source_carries_its_part_code(self, workspace):
        citation = _assemble(workspace)["citations"][f"cite-{OVERVIEW}-0001"]
        assert citation["sources"][0]["code"] == "class Order {}"

    def test_unreachable_mcm_leaves_the_code_out_but_still_writes_the_contract(
        self, workspace, monkeypatch, capsys
    ):
        def unreachable():
            def fetch(ids):
                raise SourceCodeError("connection refused")
            return fetch

        monkeypatch.setattr(assembler, "mcm_code_fetcher", unreachable)
        contract = _assemble(workspace)
        assert contract["citations"][f"cite-{OVERVIEW}-0001"]["sources"][0]["code"] == ""
        assert validate_contract(contract) == []
        assert "code not attached" in capsys.readouterr().err

    def test_title_block_holds_summary_units(self, workspace):
        title, _divider, *_ = _assemble(workspace)["blocks"]
        assert title["id"] == "title"
        assert title["type"] == "heading"
        assert title["props"] == {"level": 1}
        assert title["content"] == [{"type": "text", "text": "Test Document", "styles": {}}]
        assert [child["type"] for child in title["children"]] == ["paragraph"]
        assert "block_id" not in title["children"][0]

    def test_divider_follows_title(self, workspace):
        _title, divider, *_ = _assemble(workspace)["blocks"]
        assert divider == {"type": "divider"}

    def test_group_and_section_headings_are_nested(self, workspace):
        blocks = _assemble(workspace)["blocks"]
        group = blocks[2]
        assert group["id"] == "business-overview"
        assert group["props"] == {"level": 2}
        assert group["content"][0]["text"] == "1. Business Overview"

        section = group["children"][0]
        assert section["id"] == "what-this-system-does"
        assert section["props"] == {"level": 3}
        assert section["content"][0]["text"] == "1.1 What This System Does"
        assert section["children"][0]["content"][0]["styles"] == {
            "citation": "cite-what_this_system_does-0001"
        }

    def test_section_id_override_from_config(self, workspace):
        blocks = _assemble(workspace)["blocks"]
        glossary_group = blocks[3]
        assert glossary_group["id"] == "glossary"
        assert glossary_group["content"][0]["text"] == "2. Glossary"
        assert glossary_group["children"][0]["id"] == "glossary-terms"
        assert glossary_group["children"][0]["content"][0]["text"] == "2.1 Glossary of Terms"

    def test_citations_are_merged_from_sections(self, workspace):
        contract = _assemble(workspace)
        assert set(contract["citations"]) == {"cite-what_this_system_does-0001"}

    def test_units_have_no_block_id(self, workspace):
        contract = _assemble(workspace)
        blocks = json.dumps(contract["blocks"])
        assert "block_id" not in blocks


class TestOutlineGaps:
    def test_matching_titles_omit_the_inner_heading(self):
        config = _sections_config()
        config["sections"][GLOSSARY]["heading"] = "Glossary"
        pairs = {
            SUMMARY: (_section_file(SUMMARY, "s"), _lineage_file(SUMMARY, "s", cited=False)),
            OVERVIEW: (_section_file(OVERVIEW, "o"), _lineage_file(OVERVIEW, "o")),
            GLOSSARY: (_section_file(GLOSSARY, "g"), _lineage_file(GLOSSARY, "g", cited=False)),
        }
        glossary = build_contract(config["editor"], config, pairs)["blocks"][3]
        assert glossary["content"][0]["text"] == "2. Glossary"
        assert [child["type"] for child in glossary["children"]] == ["paragraph"]

    def test_journey_names_nest_under_the_section(self):
        config = _sections_config()
        overview = _section_file(OVERVIEW, "Overview text")
        overview["blocks"] = [
            {"block_id": "blk_primary", "block_index": 1, "text": "All journeys."},
            {"block_id": "blk_login", "block_index": 2, "text": "Staff sign in."},
        ]
        overview["journey_blocks"] = [
            {"journey_type": "primary", "journey_name": "Hotel Journeys"},
            {
                "journey_type": "sub_journey",
                "parent_journey": "Hotel Journeys",
                "journey_name": "User Login",
            },
        ]
        del overview["content"]
        lineage = _lineage_file(OVERVIEW, "Overview text")
        lineage["units"] = [
            {
                "block_id": "blk_primary",
                "type": "paragraph",
                "content": [{"type": "text", "text": "All journeys.", "styles": {"citation": "cite-what_this_system_does-0001"}}],
            },
            {
                "block_id": "blk_login",
                "type": "paragraph",
                "content": [{"type": "text", "text": "Staff sign in.", "styles": {}}],
            },
        ]
        pairs = {
            SUMMARY: (_section_file(SUMMARY, "s"), _lineage_file(SUMMARY, "s", cited=False)),
            OVERVIEW: (overview, lineage),
            GLOSSARY: (_section_file(GLOSSARY, "g"), _lineage_file(GLOSSARY, "g", cited=False)),
        }
        section = build_contract(config["editor"], config, pairs)["blocks"][2]["children"][0]
        primary = section["children"][0]
        assert primary["props"]["level"] == 4
        assert primary["content"][0]["text"] == "Primary Journey: Hotel Journeys"
        assert primary["children"][0]["content"][0]["text"] == "All journeys."
        sub = primary["children"][1]
        assert sub["props"]["level"] == 5
        assert sub["content"][0]["text"] == "Sub-Journey: User Login"
        assert sub["children"][0]["content"][0]["text"] == "Staff sign in."


class TestErrors:
    def test_missing_lineage_file(self, workspace):
        sections_dir, sections_json, output = workspace
        (sections_dir / f"{OVERVIEW}.lineage.json").unlink()
        with pytest.raises(ValueError, match="Missing pair"):
            assemble_editor_contract(sections_dir, sections_json, output)

    def test_invalid_lineage_fails_validation(self, workspace):
        sections_dir, sections_json, output = workspace
        lineage = json.loads((sections_dir / f"{OVERVIEW}.lineage.json").read_text())
        lineage["units"] = []
        (sections_dir / f"{OVERVIEW}.lineage.json").write_text(json.dumps(lineage))
        with pytest.raises(ValueError, match="Validation failed"):
            assemble_editor_contract(sections_dir, sections_json, output)

    def test_config_missing_section_raises(self, workspace):
        sections_dir, sections_json, output = workspace
        config = _sections_config({"groups": [{"heading": "Glossary", "sections": [GLOSSARY]}]})
        sections_json.write_text(json.dumps(config))
        with pytest.raises(ValueError, match="missing="):
            assemble_editor_contract(sections_dir, sections_json, output)

    def test_config_repeated_section_raises(self, workspace):
        sections_dir, sections_json, output = workspace
        config = _sections_config(
            {
                "groups": [
                    {"heading": "Business Overview", "sections": [OVERVIEW]},
                    {"heading": "Glossary", "sections": [GLOSSARY, OVERVIEW]},
                ]
            }
        )
        sections_json.write_text(json.dumps(config))
        with pytest.raises(ValueError, match="repeated="):
            assemble_editor_contract(sections_dir, sections_json, output)

    def test_duplicate_citation_across_sections_raises(self):
        config = _sections_config()
        pairs = {
            SUMMARY: (_section_file(SUMMARY, "s"), _lineage_file(SUMMARY, "s", cited=False)),
            OVERVIEW: (_section_file(OVERVIEW, "o"), _lineage_file(OVERVIEW, "o")),
            GLOSSARY: (_section_file(GLOSSARY, "g"), _glossary_with_overview_citation()),
        }
        with pytest.raises(ValueError, match="duplicate citation id"):
            build_contract(config["editor"], config, pairs)

    def test_units_differing_from_block_text_raises(self):
        config = _sections_config()
        glossary_lineage = _lineage_file(GLOSSARY, "g", cited=False)
        glossary_lineage["units"][0]["content"][0]["text"] = "Condensed."
        pairs = {
            SUMMARY: (_section_file(SUMMARY, "s"), _lineage_file(SUMMARY, "s", cited=False)),
            OVERVIEW: (_section_file(OVERVIEW, "o"), _lineage_file(OVERVIEW, "o")),
            GLOSSARY: (_section_file(GLOSSARY, "g"), glossary_lineage),
        }
        with pytest.raises(ValueError, match="units differ from its block text"):
            build_contract(config["editor"], config, pairs)

    def test_missing_editor_block_raises(self, workspace):
        sections_dir, sections_json, output = workspace
        config = _sections_config()
        del config["editor"]
        sections_json.write_text(json.dumps(config))
        with pytest.raises(ValueError, match="has no editor block"):
            assemble_editor_contract(sections_dir, sections_json, output)

    def test_omit_list_counts_as_placed(self, tmp_path: Path):
        """Sections in editor.omit should not cause _check_config to fail."""
        OMITTED = "integration_points"
        config = _sections_config({"omit": [OMITTED]})
        config["order"].append(OMITTED)
        config["sections"][OMITTED] = {
            "heading": "Integration Points",
            "template_path": "t.integration",
        }
        sections_dir = tmp_path / "sections2"
        sections_dir.mkdir()
        sections_json = tmp_path / "sections2.json"
        sections_json.write_text(json.dumps(config))
        # Omitted sections still have pair files (writers produce them);
        # they're just excluded from the BlockNote contract output.
        _write_pair(sections_dir, SUMMARY, "Summary text", cited=False)
        _write_pair(sections_dir, OVERVIEW, "Overview text")
        _write_pair(sections_dir, GLOSSARY, "Glossary text", cited=False)
        _write_pair(sections_dir, OMITTED, "Integration text", cited=False)
        output = tmp_path / "out2" / "fsd-editor.contract.json"
        # Should NOT raise even though OMITTED is not in groups
        assemble_editor_contract(sections_dir, sections_json, output)
        contract = json.loads(output.read_text(encoding="utf-8"))
        # OMITTED section is excluded from output blocks
        block_ids = [b.get("id") for b in contract["blocks"]]
        assert "integration-points" not in block_ids
