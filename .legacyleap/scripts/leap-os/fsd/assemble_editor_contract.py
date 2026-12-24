#!/usr/bin/env python3
"""Assemble fsd-editor.contract.json: a nested BlockNote tree from section/lineage pairs."""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from blocknote_units import parity_errors
from editor_contract import validate_contract
from lineage import validate_pair
from source_code import CodeFetcher, SourceCodeError, attach_code, mcm_code_fetcher

Pair = Tuple[Dict[str, Any], Dict[str, Any]]


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _section_id(section_key: str, editor: Mapping[str, Any]) -> str:
    return editor.get("section_ids", {}).get(section_key) or _slug(section_key)


def _text_run(text: str) -> Dict[str, Any]:
    return {"type": "text", "text": text, "styles": {}}


def _heading(block_id: str, level: int, text: str, children: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "id": block_id,
        "type": "heading",
        "props": {"level": level},
        "content": [_text_run(text)],
        "children": children,
    }


def _to_block(unit: Mapping[str, Any]) -> Dict[str, Any]:
    """Copy a lineage unit into a BlockNote block. Drops block_id only."""
    block: Dict[str, Any] = {}
    for key, value in unit.items():
        if key == "block_id":
            continue
        if key == "children":
            block[key] = [_to_block(child) for child in value]
        else:
            block[key] = value
    return block


def _check_config(editor: Mapping[str, Any], order: List[str]) -> None:
    """Every sections.json order key must appear in editor summary, groups, or omit."""
    omit = set(editor.get("omit", []))
    placed = [editor.get("summary", "")] + [
        key for group in editor.get("groups", []) for key in group.get("sections", [])
    ]
    counts = Counter(placed)
    # Keys in omit count as accounted for
    accounted = set(placed) | omit
    missing = sorted(set(order) - accounted)
    repeated = sorted(key for key, count in counts.items() if count > 1)
    unknown = sorted(set(placed) - set(order))
    if missing or repeated or unknown:
        raise ValueError(
            f"sections.json editor config mismatch: missing={missing} "
            f"repeated={repeated} unknown={unknown}"
        )


def _merge_citations(target: Dict[str, Any], source: Mapping[str, Any]) -> None:
    for citation_id, citation in source.items():
        if citation_id in target:
            raise ValueError(f"duplicate citation id {citation_id}")
        target[citation_id] = citation


def _units_for_block(units: List[Mapping[str, Any]], block_id: str) -> List[Mapping[str, Any]]:
    return [unit for unit in units if unit.get("block_id") == block_id]


def _journey_children(section: Mapping[str, Any], units: List[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Wrap each journey block the way template.md.j2 labels Primary and Sub journeys."""
    journeys = section.get("journey_blocks") or []
    blocks = section.get("blocks") or []
    if not journeys:
        return [_to_block(unit) for unit in units]
    if len(journeys) != len(blocks):
        raise ValueError("journey_blocks and blocks differ in length")

    primaries: Dict[str, Dict[str, Any]] = {}
    ordered: List[Dict[str, Any]] = []
    for journey, block in zip(journeys, blocks):
        name = journey.get("journey_name") or ""
        kind = journey.get("journey_type")
        body = [_to_block(unit) for unit in _units_for_block(units, block.get("block_id"))]
        if kind == "primary":
            node = _heading(_slug(f"Primary Journey {name}"), 4, f"Primary Journey: {name}", body)
            primaries[name] = node
            ordered.append(node)
            continue
        if kind != "sub_journey":
            raise ValueError(f"unknown journey_type {kind!r}")
        parent_name = journey.get("parent_journey") or ""
        parent = primaries.get(parent_name)
        if parent is None:
            raise ValueError(f"sub-journey {name!r} has no parent {parent_name!r}")
        parent["children"].append(
            _heading(
                _slug(f"Sub-Journey {parent_name} {name}"),
                5,
                f"Sub-Journey: {name}",
                body,
            )
        )
    return ordered


def _titles_match(group: Mapping[str, Any], sections: Mapping[str, Any]) -> bool:
    """A one-section group whose title repeats the section title, as Glossary does."""
    keys = group.get("sections") or []
    if len(keys) != 1:
        return False
    return sections["sections"][keys[0]]["heading"] == group["heading"]


def build_contract(
    editor: Mapping[str, Any],
    sections: Mapping[str, Any],
    pairs: Mapping[str, Pair],
) -> Dict[str, Any]:
    """Return {citations, blocks} in the nested BlockNote shape."""
    _check_config(editor, list(sections["order"]))
    for section_key, (section, lineage) in pairs.items():
        errors = parity_errors(section["blocks"], lineage["units"])
        if errors:
            raise ValueError(
                f"{section_key} units differ from its block text:\n" + "\n".join(errors)
            )
    citations: Dict[str, Any] = {}

    summary_key = editor["summary"]
    _, summary_lineage = pairs[summary_key]
    _merge_citations(citations, summary_lineage["citations"])
    blocks: List[Dict[str, Any]] = [
        _heading("title", 1, editor["title"], [_to_block(u) for u in summary_lineage["units"]]),
        {"type": "divider"},
    ]

    for group_index, group in enumerate(editor["groups"], start=1):
        if _titles_match(group, sections):
            section_key = group["sections"][0]
            section, lineage = pairs[section_key]
            _merge_citations(citations, lineage["citations"])
            group_children = _journey_children(section, lineage["units"])
        else:
            group_children = []
            for section_index, section_key in enumerate(group["sections"], start=1):
                section, lineage = pairs[section_key]
                _merge_citations(citations, lineage["citations"])
                heading = sections["sections"][section_key]["heading"]
                group_children.append(
                    _heading(
                        _section_id(section_key, editor),
                        3,
                        f"{group_index}.{section_index} {heading}",
                        _journey_children(section, lineage["units"]),
                    )
                )
        blocks.append(
            _heading(
                _slug(group["heading"]),
                2,
                f"{group_index}. {group['heading']}",
                group_children,
            )
        )

    return {"citations": citations, "blocks": blocks}


def load_pairs(sections_dir: Path, order: List[str]) -> Dict[str, Pair]:
    pairs: Dict[str, Pair] = {}
    for section_key in order:
        section_file = sections_dir / f"{section_key}.json"
        lineage_file = sections_dir / f"{section_key}.lineage.json"
        if not section_file.exists() or not lineage_file.exists():
            raise ValueError(
                f"Missing pair for {section_key}: "
                f"section={section_file.exists()}, lineage={lineage_file.exists()}"
            )
        section = json.loads(section_file.read_text(encoding="utf-8"))
        lineage = json.loads(lineage_file.read_text(encoding="utf-8"))
        errors = validate_pair(section, lineage)
        if errors:
            raise ValueError(f"Validation failed for {section_key}:\n" + "\n".join(errors))
        pairs[section_key] = (section, lineage)
    return pairs


def _write_atomic(output_path: Path, contract: Mapping[str, Any]) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output_path.with_name(output_path.name + ".tmp")
    try:
        temp_path.write_text(
            json.dumps(contract, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        temp_path.replace(output_path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def assemble_editor_contract(
    sections_dir: Path,
    sections_json_path: Path,
    output_path: Path,
    fetch_code: Optional[CodeFetcher] = None,
) -> None:
    sections = json.loads(sections_json_path.read_text(encoding="utf-8"))
    if "editor" not in sections:
        raise ValueError(f"{sections_json_path} has no editor block")
    pairs = load_pairs(sections_dir, list(sections["order"]))
    contract = build_contract(sections["editor"], sections, pairs)
    try:
        attach_code(contract["citations"], fetch_code or mcm_code_fetcher())
    except SourceCodeError as exc:
        # The FSD pipeline worked without MCP before; a missing server leaves the code out.
        print(f"WARNING: code not attached to the citations: {exc}", file=sys.stderr)
        attach_code(contract["citations"], lambda ids: {})
    errors = validate_contract(contract)
    if errors:
        raise ValueError("Assembled contract is invalid:\n" + "\n".join(errors))
    _write_atomic(output_path, contract)
    print(f"OK: assembled {output_path}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Assemble FSD editor contract from section/lineage pairs"
    )
    parser.add_argument("--sections-dir", type=Path, required=True)
    parser.add_argument("--sections-json", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    try:
        assemble_editor_contract(args.sections_dir, args.sections_json, args.output)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
