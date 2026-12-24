#!/usr/bin/env python3
"""Validate an FSD section JSON and its lineage sidecar against the editor contract."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from blocknote_units import build_section, parity_errors
from editor_contract import (
    LOCATION_KEYS,
    check_citation_usage,
    validate_block,
    validate_citation,
)

LINEAGE_KEYS = {"section_key", "services", "citations", "units"}
LINEAGE_OPTIONAL = {"project_id"}
SERVICE_KEYS = {"service_names", "edge_ids"}
MERMAID_FENCE_RE = re.compile(r"```mermaid\n(.*?)```", re.DOTALL)


# ---------------------------------------------------------------------------
# Services
# ---------------------------------------------------------------------------

def _check_services(services: Any) -> List[str]:
    if not isinstance(services, dict) or set(services) != SERVICE_KEYS:
        return ["services must have exactly service_names and edge_ids"]
    if not all(isinstance(services[key], list) for key in SERVICE_KEYS):
        return ["services.service_names and services.edge_ids must be lists"]
    return []


# ---------------------------------------------------------------------------
# Section validation
# ---------------------------------------------------------------------------

def validate_section(section: Dict[str, Any], section_key: str) -> List[str]:
    """Check the section JSON file shape.

    Validates: template_path, exactly one of content/journey_blocks, blocks[]
    shape, text parity between blocks and content/journey_blocks, and that no
    diagram* keys are present.
    """
    errors: List[str] = []
    if not isinstance(section, dict):
        errors.append("section must be a dict")
        return errors

    # template_path
    if not isinstance(section.get("template_path"), str) or not section["template_path"]:
        errors.append("section missing non-empty template_path")

    # diagram* keys forbidden
    for bad in ("diagram", "diagram_path", "diagram_type", "sub_journey_diagrams"):
        if bad in section:
            errors.append(f"section must not contain '{bad}'")

    # must have exactly one of content or journey_blocks
    has_content = "content" in section
    has_journeys = "journey_blocks" in section
    if has_content and has_journeys:
        errors.append("section must have exactly one of 'content' or 'journey_blocks', not both")
    elif not has_content and not has_journeys:
        errors.append("section must have exactly one of 'content' or 'journey_blocks'")

    blocks = section.get("blocks")
    if not isinstance(blocks, list) or not blocks:
        errors.append("section 'blocks' must be a non-empty list")
        return errors

    # validate blocks shape
    expected_prefix = f"blk_{section_key}_"
    prev_index: Optional[int] = None
    for idx, block in enumerate(blocks):
        bwhere = f"section blocks[{idx}]"
        if not isinstance(block, dict):
            errors.append(f"{bwhere} must be an object")
            continue
        # block_id
        bid = block.get("block_id")
        if not isinstance(bid, str) or not bid:
            errors.append(f"{bwhere} missing non-empty block_id")
        elif not bid.startswith(expected_prefix):
            errors.append(
                f"{bwhere} block_id '{bid}' must start with '{expected_prefix}'"
            )
        # block_index consecutive
        bi = block.get("block_index")
        if not isinstance(bi, int) or isinstance(bi, bool):
            errors.append(f"{bwhere} block_index must be an integer")
        else:
            expected = 1 if prev_index is None else prev_index + 1
            if bi != expected:
                errors.append(
                    f"{bwhere} block_index {bi} is not consecutive (expected {expected})"
                )
            prev_index = bi
        # text non-empty string, not a run list
        text = block.get("text")
        if isinstance(text, list):
            errors.append(
                f"{bwhere} 'text' must be a string, not a list of runs. "
                "BlockNote runs belong in the lineage 'units', not the section 'blocks'."
            )
        elif not isinstance(text, str) or not text.strip():
            errors.append(f"{bwhere} 'text' must be a non-empty string")

    if errors:
        return errors

    # text parity
    if has_content:
        content = section["content"]
        if not isinstance(content, str) or not content.strip():
            errors.append("section 'content' must be a non-empty string")
        else:
            joined = "".join(
                b["text"] for b in blocks if isinstance(b.get("text"), str)
            )
            if joined.replace(" ", "").replace("\n", "") != content.replace(" ", "").replace("\n", ""):
                errors.append(
                    "section 'content' must equal the concatenation of blocks[].text "
                    "(whitespace-insensitive). Check that blocks[] covers all content."
                )

    if has_journeys:
        journey_blocks = section.get("journey_blocks", [])
        block_texts = [b["text"] for b in blocks if isinstance(b.get("text"), str)]
        journey_texts = [
            jb["text_content"]
            for jb in journey_blocks
            if isinstance(jb, dict) and isinstance(jb.get("text_content"), str)
        ]
        if len(block_texts) != len(journey_texts):
            errors.append(
                f"journey section has {len(journey_texts)} journey_blocks but {len(block_texts)} blocks"
            )
        else:
            for i, (bt, jt) in enumerate(zip(block_texts, journey_texts)):
                if bt.replace(" ", "").replace("\n", "") != jt.replace(" ", "").replace("\n", ""):
                    errors.append(
                        f"blocks[{i}].text does not match journey_blocks[{i}].text_content"
                    )

    return errors


# ---------------------------------------------------------------------------
# Mermaid parity
# ---------------------------------------------------------------------------

def _mermaid_fences_in_text(text: str) -> List[str]:
    """Return the code bodies of every mermaid fence in text."""
    return [m.strip() for m in MERMAID_FENCE_RE.findall(text)]


def _check_mermaid_parity(
    section: Dict[str, Any],
    units: List[Any],
    errors: List[str],
) -> None:
    """Every mermaid fence in a block's text must have a matching mermaid unit."""
    # Build block_id -> list of fence codes from section blocks
    block_fences: Dict[str, List[str]] = {}
    for block in section.get("blocks", []):
        if not isinstance(block, dict):
            continue
        bid = block.get("block_id")
        text = block.get("text", "")
        if isinstance(bid, str) and isinstance(text, str):
            fences = _mermaid_fences_in_text(text)
            if fences:
                block_fences[bid] = fences

    # Build block_id -> list of mermaid unit codes from lineage
    unit_mermaid: Dict[str, List[str]] = {}
    for unit in units:
        if not isinstance(unit, dict) or unit.get("type") != "mermaid":
            continue
        bid = unit.get("block_id")
        code = unit.get("props", {}).get("code") if isinstance(unit.get("props"), dict) else None
        if isinstance(bid, str) and isinstance(code, str):
            unit_mermaid.setdefault(bid, []).append(code.strip())

    for bid, fences in block_fences.items():
        unit_codes = unit_mermaid.get(bid, [])
        if len(fences) != len(unit_codes):
            errors.append(
                f"block '{bid}' has {len(fences)} mermaid fence(s) in text but "
                f"{len(unit_codes)} mermaid unit(s) in lineage"
            )
        else:
            for fi, (fence, code) in enumerate(zip(fences, unit_codes)):
                if fence.replace(" ", "").replace("\n", "") != code.replace(" ", "").replace("\n", ""):
                    errors.append(
                        f"block '{bid}' mermaid fence {fi + 1} code does not match "
                        "the corresponding mermaid unit's props.code"
                    )


# ---------------------------------------------------------------------------
# Main pair validator
# ---------------------------------------------------------------------------

def validate_pair(section: Dict[str, Any], lineage: Dict[str, Any]) -> List[str]:
    """Return every rule the section/lineage pair breaks; empty when valid."""
    if not isinstance(section, dict):
        return ["section must be a dict"]
    if not isinstance(lineage, dict):
        return ["lineage must be a dict"]

    # --- lineage keys ---
    keys = set(lineage)
    allowed = LINEAGE_KEYS | LINEAGE_OPTIONAL
    errors = [f"lineage missing required field: {k}" for k in sorted(LINEAGE_KEYS - keys)]
    errors += [f"lineage has unexpected field: {k}" for k in sorted(keys - allowed)]
    if errors:
        return errors

    section_key = lineage["section_key"]
    if not isinstance(section_key, str) or not section_key:
        errors.append("section_key must be a non-empty string")
    if "project_id" in lineage and (
        not isinstance(lineage["project_id"], str) or not lineage["project_id"]
    ):
        errors.append("project_id must be a non-empty string when present")
    errors.extend(_check_services(lineage["services"]))

    citations = lineage["citations"]
    units = lineage["units"]
    if not isinstance(citations, dict):
        errors.append("citations must be a dict")
    if not isinstance(units, list) or not units:
        errors.append("units must be a non-empty list")
    if errors:
        return errors

    # validate section file
    errors.extend(validate_section(section, section_key))

    # validate each citation
    for cit_id, citation in citations.items():
        errors.extend(validate_citation(cit_id, citation, section_key, LOCATION_KEYS))

    # validate units (block_id stripped, structural=False)
    section_block_ids = {
        block["block_id"]
        for block in section.get("blocks", [])
        if isinstance(block, dict) and block.get("block_id")
    }
    for idx, unit in enumerate(units):
        if not isinstance(unit, dict):
            errors.append(f"unit {idx} must be a dict")
            continue
        block_id = unit.get("block_id")
        if not block_id:
            errors.append(f"unit {idx} missing block_id")
        elif block_id not in section_block_ids:
            errors.append(
                f"unit {idx} has block_id {block_id} not found in section"
            )
        body = {k: v for k, v in unit.items() if k != "block_id"}
        errors.extend(validate_block(body, f"unit {idx}", structural=False))

    # unit coverage
    unit_block_ids = {u.get("block_id") for u in units if isinstance(u, dict)}
    for bid in sorted(section_block_ids - unit_block_ids):
        errors.append(f"section block {bid} has no unit in lineage")

    # mermaid parity
    _check_mermaid_parity(section, units, errors)

    # text parity: units must carry exactly the block text
    blocks = section.get("blocks")
    if isinstance(blocks, list):
        errors.extend(parity_errors(blocks, units))

    # citation usage
    errors.extend(check_citation_usage(citations, units))
    return errors


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _write_json(path: Path, data: Any) -> None:
    """Write JSON through a temporary file so a failed write never leaves half a file."""
    temp_path = path.with_name(path.name + ".tmp")
    temp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    temp_path.replace(path)


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a section JSON and its lineage sidecar."
    )
    parser.add_argument("--section", type=Path, required=True)
    parser.add_argument("--lineage", type=Path, required=True)
    parser.add_argument(
        "--build",
        action="store_true",
        help="derive section content and lineage units from blocks before validating",
    )
    args = parser.parse_args(argv)
    try:
        section = json.loads(args.section.read_text(encoding="utf-8"))
        lineage = json.loads(args.lineage.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if args.build:
        try:
            section, lineage = build_section(section, lineage)
        except (KeyError, TypeError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        _write_json(args.section, section)
        _write_json(args.lineage, lineage)
    errors = validate_pair(section, lineage)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"OK: valid {lineage['section_key']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
