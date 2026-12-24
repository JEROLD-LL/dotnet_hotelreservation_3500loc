#!/usr/bin/env python3
"""Index one generated FSD version into matrix nodes and citable statements.

Reads only the FSD's own section/lineage pairs (the same input the editor
contract is built from). Each block of a node-bearing section becomes one node;
every sentence the editor shows becomes a statement with a content-stable id,
so an unchanged FSD always yields the same index and the same ``fsdHash``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
for path in (SCRIPT_DIR.parent / "fsd", SCRIPT_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from assemble_editor_contract import _section_id, _slug, _titles_match, load_pairs
from matrix_rules import SECTION_NODE_TYPES, badge_for

SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])|\s*\n\s*")
NAME_TRIM = " \t:;,.-—–"
ENUMERATION = re.compile(r"^\(?\d+[.)]\s+")
# Writers are told to say which areas are "not specified"; such notes are gaps, not elements.
GAP_NOTE = re.compile(r"\bnot specified\b|\bunspecified\b", re.IGNORECASE)
DESCRIPTION_CHARS = 220


def _plain(runs: Sequence[Mapping[str, Any]]) -> str:
    return "".join(run.get("text", "") for run in runs)


def _has_words(text: str) -> bool:
    return bool(re.search(r"[A-Za-z0-9]", text))


def _containers(units: Sequence[Mapping[str, Any]]) -> Iterator[Tuple[List[Mapping[str, Any]], bool]]:
    """Yield (runs, is_table_row) for each piece of text a reader sees, in order.

    A paragraph or list item is one container; a table row is one container with
    its cells joined by `` | ``. Mermaid diagrams carry no statements.
    """
    for unit in units:
        kind = unit.get("type")
        if kind == "table":
            for row in unit["content"]["rows"]:
                runs: List[Mapping[str, Any]] = []
                for index, cell in enumerate(row["cells"]):
                    if index:
                        runs.append({"text": " | ", "styles": {}})
                    runs.extend(cell)
                yield runs, True
        elif kind != "mermaid":
            yield list(unit.get("content") or []), False
            yield from _containers(unit.get("children") or [])


def _segments(runs: Sequence[Mapping[str, Any]], row: bool) -> Iterator[Tuple[str, List[str]]]:
    """Split one container into (statement text, citation ids).

    Each cited run is one statement, exactly as the writer cited it. Uncited
    text between them is split into sentences. A table row stays whole.
    """
    if row:
        cited = sorted({r["styles"]["citation"] for r in runs if r.get("styles", {}).get("citation")})
        yield _plain(runs).strip(), cited
        return
    pending: List[str] = []

    def flush() -> Iterator[Tuple[str, List[str]]]:
        for sentence in SENTENCE_SPLIT.split("".join(pending)):
            if _has_words(sentence):
                yield sentence.strip(), []
        pending.clear()

    for run in runs:
        citation = run.get("styles", {}).get("citation")
        if citation:
            yield from flush()
            yield run["text"].strip(), [citation]
        else:
            pending.append(run.get("text", ""))
    yield from flush()


def _label(units: Sequence[Mapping[str, Any]]) -> str:
    """The bold label that opens the block, or empty."""
    for runs, _ in _containers(units):
        first = next((run for run in runs if run.get("text", "").strip()), None)
        if first and first.get("styles", {}).get("bold"):
            return first["text"].strip(NAME_TRIM)
        break
    return ""


def _element_name(units: Sequence[Mapping[str, Any]], journey_name: str = "") -> str:
    """The element a block describes: its journey name, else the bold name it opens with.

    A block that opens with prose (a section introduction) describes no single
    element, so it gets no name. An opening field label such as
    "**Journey Name:** Register a New Owner" names a field, so the value after
    it is the name. Leading numbering ("1. Owner Management") is dropped.
    """
    name = journey_name
    if not name:
        for runs, _ in _containers(units):
            texts = [run for run in runs if run.get("text", "").strip()]
            if texts and texts[0].get("styles", {}).get("bold"):
                label = texts[0]["text"].strip()
                rest = _plain(runs[runs.index(texts[0]) + 1:]).strip()
                if label.endswith(":") or rest.startswith(":"):
                    rest = rest.lstrip(":").strip()
                    name = SENTENCE_SPLIT.split(rest)[0] if rest else ""
                else:
                    name = label
            break
    name = ENUMERATION.sub("", name.strip(NAME_TRIM)).strip(NAME_TRIM)
    if len(name) > 80:
        name = name[:80].rsplit(" ", 1)[0]
    return name


def _description(units: Sequence[Mapping[str, Any]], name: str) -> str:
    text = " ".join(_plain(runs).strip() for runs, _ in _containers(units))
    text = re.sub(r"\s+", " ", text).strip()
    if text.startswith(name):
        text = text[len(name):].lstrip(NAME_TRIM + " ")
    if len(text) > DESCRIPTION_CHARS:
        text = text[:DESCRIPTION_CHARS].rsplit(" ", 1)[0]
    return text


def _section_headings(editor: Mapping[str, Any], sections: Mapping[str, Any]) -> Dict[str, Tuple[str, str]]:
    """section_key -> (group slug, heading id the editor gives the section)."""
    placed: Dict[str, Tuple[str, str]] = {editor["summary"]: ("title", "title")}
    for group in editor["groups"]:
        group_slug = _slug(group["heading"])
        for key in group["sections"]:
            heading_id = group_slug if _titles_match(group, sections) else _section_id(key, editor)
            placed[key] = (group_slug, heading_id)
    return placed


def _journey_heading_ids(section: Mapping[str, Any]) -> Dict[str, str]:
    """block_id -> journey heading id, matching assemble_editor_contract."""
    ids: Dict[str, str] = {}
    for journey, block in zip(section.get("journey_blocks") or [], section["blocks"]):
        name = journey.get("journey_name") or ""
        if journey.get("journey_type") == "primary":
            ids[block["block_id"]] = _slug(f"Primary Journey {name}")
        else:
            parent = journey.get("parent_journey") or ""
            ids[block["block_id"]] = _slug(f"Sub-Journey {parent} {name}")
    return ids


def _unique(base: str, taken: Dict[str, int]) -> str:
    if base not in taken:
        taken[base] = 1
        return base
    taken[base] += 1
    return f"{base}-{taken[base]}"


def build_index(
    sections: Mapping[str, Any],
    pairs: Mapping[str, Tuple[Dict[str, Any], Dict[str, Any]]],
    doc_id: str,
    version: int,
) -> Dict[str, Any]:
    editor = sections["editor"]
    headings = _section_headings(editor, sections)
    nodes: List[Dict[str, Any]] = []
    statements: List[Dict[str, Any]] = []
    node_ids: Dict[str, int] = {}
    statement_ids: Dict[str, int] = {}

    for section_key in sections["order"]:
        if section_key not in headings:
            continue  # omitted from the published FSD
        section, lineage = pairs[section_key]
        group_slug, section_heading = headings[section_key]
        citations = lineage.get("citations", {})
        journey_ids = _journey_heading_ids(section)
        journey_names = {
            block["block_id"]: journey.get("journey_name") or ""
            for journey, block in zip(section.get("journey_blocks") or [], section["blocks"])
        }
        node_type = SECTION_NODE_TYPES.get(section_key)

        for block in section["blocks"]:
            block_id = block["block_id"]
            units = [unit for unit in lineage["units"] if unit.get("block_id") == block_id]
            heading_id = journey_ids.get(block_id, section_heading)
            label = _label(units)
            node: Optional[Dict[str, Any]] = None
            if node_type:
                name = _element_name(units, journey_names.get(block_id, ""))
                if name and not GAP_NOTE.search(name):
                    base = _slug(name) or _slug(block_id)
                    if base in node_ids:
                        base = f"{base}-{node_type}"
                    node = {
                        "id": _unique(base, node_ids),
                        "name": name,
                        "description": _description(units, name),
                        "type": node_type,
                        "sectionId": group_slug,
                        "sectionKey": section_key,
                        "headingId": heading_id,
                        "elementId": block_id,
                        "statementIds": [],
                    }
                    nodes.append(node)

            for runs, is_row in _containers(units):
                for text, cited in _segments(runs, row=is_row):
                    if not _has_words(text) or text.strip(NAME_TRIM) == label:
                        continue
                    digest = hashlib.sha1(f"{section_key}\n{text}".encode("utf-8")).hexdigest()[:12]
                    confidences = [citations[c]["confidence"] for c in cited if c in citations]
                    confidence = min(confidences) if confidences else None
                    statement = {
                        "id": _unique(f"st-{digest}", statement_ids),
                        "text": text,
                        "sectionKey": section_key,
                        "headingId": heading_id,
                        "elementId": block_id,
                        "nodeId": node["id"] if node else None,
                        "citationIds": cited,
                        "confidence": confidence,
                        "badge": badge_for(confidence),
                    }
                    statements.append(statement)
                    if node:
                        node["statementIds"].append(statement["id"])

    body = {"nodes": nodes, "statements": statements}
    fsd_hash = hashlib.sha256(
        json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return {"docId": doc_id, "fsdVersion": version, "fsdHash": fsd_hash, **body}


def render_view(index: Mapping[str, Any]) -> str:
    """A compact reading view of the index for the extraction agent."""
    nodes = {node["id"]: node for node in index["nodes"]}
    lines = [
        f"# FSD index for {index['docId']} v{index['fsdVersion']}",
        "",
        f"fsdHash: {index['fsdHash']}",
        "",
        "## Nodes",
        "",
        "| node id | type | name |",
        "|---|---|---|",
    ]
    lines += [f"| {n['id']} | {n['type']} | {n['name']} |" for n in index["nodes"]]
    lines += ["", "## Statements", ""]
    current: Tuple[Any, Any] = (None, None)
    for statement in index["statements"]:
        key = (statement["sectionKey"], statement["elementId"])
        if key != current:
            current = key
            node = nodes.get(statement["nodeId"]) if statement["nodeId"] else None
            label = f"node {node['id']} [{node['type']}] {node['name']}" if node else "no node"
            lines += ["", f"### {statement['sectionKey']} / {statement['elementId']} — {label}", ""]
        lines.append(f"- {statement['id']}: {statement['text']}")
    return "\n".join(lines) + "\n"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    temp.replace(path)


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Index an FSD version for the dependency matrix")
    parser.add_argument("--sections-dir", type=Path, required=True)
    parser.add_argument("--sections-json", type=Path, required=True)
    parser.add_argument("--doc-id", required=True)
    parser.add_argument("--version", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True, help="fsd_index.json")
    parser.add_argument("--view", type=Path, help="Optional Markdown reading view")
    args = parser.parse_args(argv)
    try:
        sections = json.loads(args.sections_json.read_text(encoding="utf-8"))
        pairs = load_pairs(args.sections_dir, list(sections["order"]))
        index = build_index(sections, pairs, args.doc_id, args.version)
        _write(args.output, json.dumps(index, indent=2, ensure_ascii=False))
        if args.view:
            _write(args.view, render_view(index))
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(
        f"OK: indexed nodes={len(index['nodes'])} statements={len(index['statements'])} "
        f"fsdHash={index['fsdHash']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
