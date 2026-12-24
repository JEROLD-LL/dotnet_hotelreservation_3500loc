"""Derive section ``content`` and BlockNote lineage ``units`` from block text.

The writer authors ``blocks[].text`` once, as Markdown. This module derives the
section ``content`` (the Markdown that ``render_template`` reads) and the lineage
``units`` (the BlockNote form) from that same text, so both carry the same words.
Citations are placed only on the cited sentences the writer supplies, and each
cited sentence must occur exactly once in its block.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

Chars = List[Tuple[str, bool]]

FENCE_OPEN_RE = re.compile(r"^\s*```(\w*)\s*$")
FENCE_CLOSE_RE = re.compile(r"^\s*```\s*$")
HEADING_RE = re.compile(r"^\s*#{1,6}\s+(.*\S)\s*$")
BULLET_RE = re.compile(r"^(\s*)[-*]\s+(.*\S)\s*$")
NUMBERED_RE = re.compile(r"^(\s*)\d+\.\s+(.*\S)\s*$")
TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
TABLE_SEPARATOR_CELL_RE = re.compile(r"^:?-{3,}:?$")
UNSUPPORTED_CHARS = frozenset("*`<>[]")


@dataclass
class _Text:
    """Plain characters of one text container, each flagged bold or not."""

    chars: Chars
    index: int = -1


@dataclass
class _Node:
    """One element of a block in reading order."""

    kind: str  # "paragraph", "bullet", "numbered", "mermaid", or "table"
    raw: str = ""
    bold: bool = False
    code: str = ""
    rows: List[List[str]] = field(default_factory=list)
    header: bool = False
    children: List["_Node"] = field(default_factory=list)
    text: Optional[_Text] = None
    cells: List[List[_Text]] = field(default_factory=list)


def _tokenize(
    raw: str, bold: bool = False, unsupported: frozenset = UNSUPPORTED_CHARS
) -> _Text:
    """Strip ``**`` markers, flagging the characters they enclose as bold."""
    if raw.count("**") % 2:
        raise ValueError(f"unbalanced ** marker in {raw[:60]!r}")
    chars: Chars = []
    for position, part in enumerate(raw.split("**")):
        in_bold = bold or position % 2 == 1
        for char in part:
            if char in unsupported:
                raise ValueError(f"unsupported character {char!r} in {raw[:60]!r}")
            chars.append((char, in_bold))
    return _Text(chars)


def _walk(nodes: Sequence[_Node]) -> Iterator[_Node]:
    """Yield every node in reading order, parents before their children."""
    for node in nodes:
        yield node
        yield from _walk(node.children)


def _finalize(node: _Node, unsupported: frozenset) -> None:
    if node.kind == "table":
        node.cells = [
            [_tokenize(cell, unsupported=unsupported) for cell in row]
            for row in node.rows
        ]
    elif node.kind != "mermaid":
        node.text = _tokenize(node.raw, node.bold, unsupported)


def _parse(text: str, unsupported: frozenset = UNSUPPORTED_CHARS) -> List[_Node]:
    """Turn block Markdown into reading-order nodes.

    Blank lines separate units. An indented continuation under a list item becomes
    a paragraph child of that item, so the next numbered step stays a sibling.
    Unsupported constructs raise ValueError.
    """
    nodes: List[_Node] = []
    stack: List[Tuple[int, _Node]] = []
    last = ""
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if not line.strip():
            last = ""
            continue

        fence = FENCE_OPEN_RE.match(line)
        if fence:
            if fence.group(1) != "mermaid":
                raise ValueError(f"unsupported code fence {fence.group(1)!r}")
            body: List[str] = []
            while i < len(lines) and not FENCE_CLOSE_RE.match(lines[i]):
                body.append(lines[i])
                i += 1
            if i == len(lines):
                raise ValueError("mermaid fence is not closed")
            i += 1
            nodes.append(_Node("mermaid", code="\n".join(body)))
            stack, last = [], "block"
            continue

        if TABLE_ROW_RE.match(line):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if last != "table":
                nodes.append(_Node("table"))
                stack = []
            table = nodes[-1]
            if all(TABLE_SEPARATOR_CELL_RE.match(cell) for cell in cells):
                table.header = bool(table.rows)
            else:
                table.rows.append(cells)
            last = "table"
            continue

        heading = HEADING_RE.match(line)
        if heading:
            nodes.append(_Node("paragraph", raw=heading.group(1), bold=True))
            stack, last = [], "heading"
            continue

        bullet = BULLET_RE.match(line)
        numbered = None if bullet else NUMBERED_RE.match(line)
        if bullet or numbered:
            match = bullet or numbered
            node = _Node("bullet" if bullet else "numbered", raw=match.group(2))
            indent = len(match.group(1))
            while stack and stack[-1][0] >= indent:
                stack.pop()
            if stack:
                stack[-1][1].children.append(node)
            else:
                nodes.append(node)
            stack.append((indent, node))
            last = "item"
            continue

        stripped = line.strip()
        if last == "paragraph":
            nodes[-1].raw += "\n" + stripped
        elif line[:1].isspace() and stack:
            stack[-1][1].children.append(_Node("paragraph", raw=stripped))
            last = "continuation"
        else:
            nodes.append(_Node("paragraph", raw=stripped))
            stack, last = [], "paragraph"

    for node in _walk(nodes):
        _finalize(node, unsupported)
    return nodes


def _containers(nodes: Sequence[_Node]) -> List[_Text]:
    """Every text container in reading order, with its index set."""
    texts: List[_Text] = []
    for node in _walk(nodes):
        if node.kind == "table":
            texts.extend(text for row in node.cells for text in row)
        elif node.kind != "mermaid" and node.text is not None:
            texts.append(node.text)
    for index, text in enumerate(texts):
        text.index = index
    return texts


def _find_all(haystack: str, needle: str) -> List[int]:
    hits: List[int] = []
    position = haystack.find(needle)
    while position != -1:
        hits.append(position)
        position = haystack.find(needle, position + 1)
    return hits


def _container_index(
    starts: Sequence[int], pieces: Sequence[str], start: int, end: int
) -> Optional[int]:
    for index, (begin, piece) in enumerate(zip(starts, pieces)):
        if begin <= start and end <= begin + len(piece):
            return index
    return None


def locate_citations(
    texts: Sequence[_Text], cited: Sequence[Tuple[str, str]]
) -> Dict[int, List[Tuple[int, int, str]]]:
    """Find each cited sentence once in the block and map it to its container.

    ``cited`` pairs a sentence (copied from the block, ``**`` optional) with its
    citation key. Returns ``{container index: [(start, end, key), ...]}``.
    """
    pieces = ["".join(char for char, _ in text.chars) for text in texts]
    starts: List[int] = []
    position = 0
    for piece in pieces:
        starts.append(position)
        position += len(piece) + 1
    joined = "\n".join(pieces)

    located: Dict[int, List[Tuple[int, int, str]]] = {}
    for sentence, key in cited:
        needle = sentence.replace("**", "")
        if not needle.strip():
            raise ValueError(f"{key}: cited sentence is empty")
        hits = _find_all(joined, needle)
        if len(hits) != 1:
            raise ValueError(
                f"{key}: cited sentence must occur exactly once in its block, "
                f"found {len(hits)}: {needle[:60]!r}"
            )
        start = hits[0]
        end = start + len(needle)
        index = _container_index(starts, pieces, start, end)
        if index is None:
            raise ValueError(
                f"{key}: cited sentence crosses a paragraph, list item, or "
                f"table cell: {needle[:60]!r}"
            )
        offset = starts[index]
        located.setdefault(index, []).append((start - offset, end - offset, key))
    return located


def _styles(bold: bool, key: Optional[str]) -> Dict[str, Any]:
    styles: Dict[str, Any] = {}
    if bold:
        styles["bold"] = True
    if key:
        styles["citation"] = key
    return styles


def split_runs(
    chars: Chars, cited: Sequence[Tuple[int, int, str]]
) -> List[Dict[str, Any]]:
    """Cut characters into BlockNote text runs at bold and citation boundaries."""
    keys: List[Optional[str]] = [None] * len(chars)
    for start, end, key in cited:
        for position in range(start, end):
            if keys[position] is not None:
                raise ValueError(f"cited sentences overlap near {key}")
            keys[position] = key

    groups: List[List[Any]] = []
    for (char, bold), key in zip(chars, keys):
        if groups and groups[-1][0] == bold and groups[-1][1] == key:
            groups[-1][2].append(char)
        else:
            groups.append([bold, key, [char]])
    return [
        {"type": "text", "text": "".join(letters), "styles": _styles(bold, key)}
        for bold, key, letters in groups
    ]


def _table_unit(node: _Node, located: Dict[int, List[Tuple[int, int, str]]]) -> Dict:
    rows = [
        {"cells": [split_runs(cell.chars, located.get(cell.index, [])) for cell in row]}
        for row in node.cells
    ]
    content: Dict[str, Any] = {"type": "tableContent", "rows": rows}
    if node.header:
        content["headerRows"] = 1
    return {"type": "table", "content": content}


def _node_unit(node: _Node, located: Dict[int, List[Tuple[int, int, str]]]) -> Dict:
    if node.kind == "mermaid":
        return {"type": "mermaid", "props": {"code": node.code}}
    if node.kind == "table":
        return _table_unit(node, located)
    runs = split_runs(node.text.chars, located.get(node.text.index, []))
    if not runs:
        raise ValueError("empty text block")
    if node.kind == "paragraph":
        return {"type": "paragraph", "content": runs}
    unit_type = "bulletListItem" if node.kind == "bullet" else "numberedListItem"
    unit: Dict[str, Any] = {"type": unit_type, "content": runs}
    if node.children:
        unit["children"] = [_node_unit(child, located) for child in node.children]
    return unit


def markdown_to_units(
    text: str,
    block_id: str,
    cited: Sequence[Tuple[str, str]] = (),
    unsupported: frozenset = UNSUPPORTED_CHARS,
) -> List[Dict[str, Any]]:
    """Convert one block's Markdown into BlockNote units with citation runs.

    ``unsupported`` lists the characters rejected in text; already-generated
    documents pass an empty set so their literal ``<``, ``>``, ``[``, ``]`` stay.
    """
    nodes = _parse(text, unsupported)
    located = locate_citations(_containers(nodes), cited)
    return [{"block_id": block_id, **_node_unit(node, located)} for node in nodes]


def cited_sentences(
    units: Sequence[Mapping[str, Any]], citations: Mapping[str, Any]
) -> Dict[str, List[Tuple[str, str]]]:
    """Read the writer's cited sentences: citation runs in its lineage units."""
    cited: Dict[str, List[Tuple[str, str]]] = {}
    for unit in units:
        block_id = unit.get("block_id")
        if not isinstance(block_id, str):
            raise ValueError("lineage unit has no block_id")
        runs = unit.get("content")
        if not isinstance(runs, list):
            continue
        for run in runs:
            key = run.get("styles", {}).get("citation")
            if not key:
                continue
            if key not in citations:
                raise ValueError(f"unknown citation {key}")
            cited.setdefault(block_id, []).append((run["text"], key))
    return cited


def build_section(
    section: Mapping[str, Any], lineage: Mapping[str, Any]
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Return the section with derived content and the lineage with derived units."""
    blocks = section["blocks"]
    # Outer blank lines of a block are not content: join the trimmed texts.
    texts = [block["text"].strip() for block in blocks]
    cited = cited_sentences(lineage.get("units", []), lineage.get("citations", {}))

    units: List[Dict[str, Any]] = []
    for block in blocks:
        units.extend(
            markdown_to_units(
                block["text"], block["block_id"], cited.get(block["block_id"], [])
            )
        )

    built_section = dict(section)
    if "journey_blocks" in section:
        journey_blocks = section["journey_blocks"]
        if len(journey_blocks) != len(texts):
            raise ValueError("journey_blocks and blocks differ in length")
        built_section["journey_blocks"] = [
            {**journey, "text_content": text}
            for journey, text in zip(journey_blocks, texts)
        ]
    else:
        built_section["content"] = "\n\n".join(texts)

    built_lineage = dict(lineage)
    built_lineage["units"] = units
    return built_section, built_lineage


def block_pieces(text: str) -> List[str]:
    """Plain text of a block, element by element, with markup removed."""
    pieces: List[str] = []
    for node in _walk(_parse(text)):
        if node.kind == "mermaid":
            pieces.append(node.code)
        elif node.kind == "table":
            pieces.extend(
                "".join(char for char, _ in cell.chars)
                for row in node.cells
                for cell in row
            )
        else:
            pieces.append("".join(char for char, _ in node.text.chars))
    return pieces


def unit_pieces(units: Sequence[Mapping[str, Any]]) -> List[str]:
    """Plain text of units, element by element, in the same order as block_pieces."""
    pieces: List[str] = []
    for unit in units:
        if unit["type"] == "mermaid":
            pieces.append(unit["props"]["code"])
        elif unit["type"] == "table":
            pieces.extend(
                "".join(run["text"] for run in cell)
                for row in unit["content"]["rows"]
                for cell in row["cells"]
            )
        else:
            pieces.append("".join(run["text"] for run in unit["content"]))
            pieces.extend(unit_pieces(unit.get("children", [])))
    return pieces


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def parity_errors(
    blocks: Sequence[Mapping[str, Any]], units: Sequence[Mapping[str, Any]]
) -> List[str]:
    """Report every block whose units do not carry exactly its text."""
    by_block: Dict[Any, List[Mapping[str, Any]]] = {}
    for unit in units:
        by_block.setdefault(unit.get("block_id"), []).append(unit)

    errors: List[str] = []
    for block in blocks:
        block_id = block.get("block_id")
        if not isinstance(block.get("text"), str):
            continue
        try:
            expected = _squash("".join(block_pieces(block["text"])))
        except ValueError as exc:
            errors.append(f"block {block_id}: {exc}")
            continue
        try:
            actual = _squash("".join(unit_pieces(by_block.get(block_id, []))))
        except (KeyError, IndexError, TypeError):
            errors.append(f"block {block_id}: unit shape is invalid")
            continue
        if actual != expected:
            errors.append(f"block {block_id}: unit text does not match block text")
    return errors
