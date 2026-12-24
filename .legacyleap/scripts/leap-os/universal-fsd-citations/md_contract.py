"""Turn a finished FSD Markdown file into the BlockNote editor contract.

The input is an FSD as published (CLI draft or refined FSD). It is normalized
in memory only: diagram images become the Mermaid code of their ``.mmd``
sibling, links keep their text, inline code and italic markers are removed,
and HTML comments go. The words of the document are not changed;
``parity_problems`` proves that against the original Markdown.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from blocknote_units import markdown_to_units

Cited = Mapping[str, Sequence[Tuple[str, str]]]
ReadMermaid = Callable[[str], Optional[str]]

LITERAL = frozenset()
DEFAULT_TITLE = "Functional Specification Document"
MAX_HEADING_LEVEL = 5

COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
# An opening fence may carry any info string (``c++``, ``json {...}``); its first word is the language.
FENCE_RE = re.compile(r"^\s*```\s*([^\s`]*)[^`]*$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
RULE_RE = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")
IMAGE_LINE_RE = re.compile(r"^\s*!\[[^\]]*\]\(\s*<?([^)\s>]+)>?\s*\)(\{[^}]*\})?\s*$")
IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)(\{[^}]*\})?")
LINK_RE = re.compile(r"(?<!!)\[([^\]]+)\]\([^)]*\)")
INLINE_CODE_RE = re.compile(r"`([^`]*)`")
ITALIC_RE = re.compile(r"(?<![*\w])\*(?![*\s])([^*\n]+?)(?<![\s*])\*(?![*\w])")
NUMBERED_RE = re.compile(r"^(\s*)\d+\.\s+")
WORD_RE = re.compile(r"\w+")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "section"


def section_key(text: str) -> str:
    """Snake-case key used in citation ids: cite-<section_key>-NNNN."""
    key = re.sub(r"^[\d.\s]+", "", text.lower())
    return re.sub(r"[^a-z0-9]+", "_", key).strip("_") or "section"


def _inline(line: str) -> str:
    """Remove inline markup that the editor contract cannot carry."""
    line = IMAGE_RE.sub("", line)
    line = LINK_RE.sub(r"\1", line)
    line = INLINE_CODE_RE.sub(r"\1", line)
    line = ITALIC_RE.sub(r"\1", line)
    if line.count("**") % 2:
        line = line.replace("**", "")
    return "" if not line.replace("*", "").strip() else line


def _heading_text(raw: str) -> str:
    # Only a closing run of #s that follows a space is markup ("## Intro ##"); "C#" keeps its #.
    text = re.sub(r"(^|\s)#+$", "", raw.strip()).strip().replace("**", "")
    return _inline(text).strip() or text


def _diagram_code(target: str, read_mermaid: ReadMermaid) -> Optional[str]:
    """Mermaid source of a CLI diagram image: X_diagram.png has X.mmd beside it.

    When rendering failed the CLI links the ``.mmd`` file itself.
    """
    stem = re.sub(r"(_diagram)?\.(png|svg|jpe?g|mmd)$", "", target, flags=re.IGNORECASE)
    code = read_mermaid(stem + ".mmd")
    return code.strip() if code and code.strip() else None


def normalize(text: str, read_mermaid: ReadMermaid) -> Tuple[List[str], List[str]]:
    """Return normalized lines and notes on diagrams that could not be kept.

    Mermaid fences pass through unchanged. Other fences keep their marker lines
    (so a ``#`` or ``---`` inside one is not read as a heading or a rule); their
    lines stay text and the markers are removed when blocks are built.
    """
    lines: List[str] = []
    notes: List[str] = []
    fence: Optional[str] = None
    for line in COMMENT_RE.sub("", text).split("\n"):
        match = FENCE_RE.match(line)
        if fence is not None:
            if match and not match.group(1):
                lines.append(line)
                fence = None
            else:
                lines.append(line if fence == "mermaid" else _inline(line))
            continue
        if match:
            fence = match.group(1)
            lines.append(line)
            continue
        image = IMAGE_LINE_RE.match(line)
        if image:
            code = _diagram_code(image.group(1), read_mermaid)
            if code:
                lines.extend(["", "```mermaid", code, "```", ""])
            else:
                notes.append(f"diagram dropped, no Mermaid source for {image.group(1)}")
            continue
        keep = HEADING_RE.match(line) or RULE_RE.match(line)
        lines.append(line if keep else _inline(line))
    return lines, notes


def _sections(lines: Sequence[str]) -> List[Dict[str, Any]]:
    """Split lines into a preamble (level 0) and one entry per heading.

    A rule line is recorded on its entry with the level of the next heading
    (0 at the end), so the caller can keep only the top-level ones as dividers.
    """
    entries: List[Dict[str, Any]] = [{"level": 0, "text": "", "body": [], "rules": []}]
    in_fence = False
    for index, line in enumerate(lines):
        if FENCE_RE.match(line):
            in_fence = not in_fence
        heading = None if in_fence else HEADING_RE.match(line)
        if heading:
            entries.append(
                {"level": len(heading.group(1)), "text": _heading_text(heading.group(2)),
                 "body": [], "rules": []}
            )
        elif not in_fence and RULE_RE.match(line):
            following = next((rest for rest in lines[index + 1:] if rest.strip()), "")
            next_heading = HEADING_RE.match(following)
            if next_heading:
                entries[-1]["rules"].append(len(next_heading.group(1)))
            elif not following:
                entries[-1]["rules"].append(0)
        else:
            entries[-1]["body"].append(line)
    return entries


def _unfence(text: str) -> str:
    """Drop the marker lines of non-mermaid fences; their content stays as text."""
    out: List[str] = []
    fence: Optional[str] = None
    for line in text.split("\n"):
        match = FENCE_RE.match(line)
        if fence is not None:
            if match and not match.group(1):
                if fence == "mermaid":
                    out.append(line)
                fence = None
            else:
                out.append(line)
        elif match:
            fence = match.group(1)
            if fence == "mermaid":
                out.append(line)
        else:
            out.append(line)
    return "\n".join(out)


class _Builder:
    """Nest heading entries into document nodes and collect their blocks."""

    def __init__(self, nest_under_h1: bool) -> None:
        self.nest_under_h1 = nest_under_h1
        self.top_level = 1 if nest_under_h1 else 2
        self.nodes: List[Dict[str, Any]] = []
        self.blocks: List[Dict[str, Any]] = []
        self.stack: List[Tuple[int, Dict[str, Any], str]] = []
        self.ids: Dict[str, int] = {}

    def _node_id(self, text: str, is_title: bool) -> str:
        if is_title:
            return "title"
        base = _slug(text)
        self.ids[base] = self.ids.get(base, 0) + 1
        return base if self.ids[base] == 1 else f"{base}-{self.ids[base]}"

    def add(self, entry: Mapping[str, Any], is_title: bool) -> None:
        level = min(entry["level"], MAX_HEADING_LEVEL)
        while self.stack and self.stack[-1][0] >= level:
            self.stack.pop()
        node = {"kind": "heading", "id": self._node_id(entry["text"], is_title),
                "level": level, "text": entry["text"], "children": []}
        (self.stack[-1][1]["children"] if self.stack else self.nodes).append(node)
        path = self.stack + [(level, node, entry["text"])]
        if level > 1 or self.nest_under_h1:
            self.stack.append((level, node, entry["text"]))

        body = _unfence("\n".join(entry["body"])).strip()
        if body:
            by_level = {lvl: text for lvl, _, text in path}
            block_id = f"blk_{len(self.blocks) + 1:04d}"
            node["children"].append({"kind": "block", "block_id": block_id})
            self.blocks.append(
                {
                    "block_id": block_id,
                    "text": body,
                    "section_key": section_key(by_level.get(3) or by_level.get(2) or "summary"),
                    "section": " > ".join(text for _, _, text in path),
                }
            )
        if any(next_level <= self.top_level for next_level in entry["rules"]):
            self.nodes.append({"kind": "divider"})


def parse_document(
    markdown: str, read_mermaid: ReadMermaid, title: str = DEFAULT_TITLE
) -> Tuple[Dict[str, Any], List[str]]:
    """Build the document model: a heading tree whose leaves are Markdown blocks.

    Returns ``({"nodes", "blocks", "title_added"}, notes)``. Each block holds its
    normalized Markdown, its ``section_key`` and the heading path it sits under.
    Text before the first heading goes under a ``title`` heading (``title``
    unless the Markdown opens with its only H1).
    """
    lines, notes = normalize(markdown, read_mermaid)
    entries = _sections(lines)
    preamble = entries.pop(0)
    h1_count = sum(1 for entry in entries if entry["level"] == 1)
    title_added = any(line.strip() for line in preamble["body"]) or h1_count == 0
    if title_added:
        entries.insert(0, {**preamble, "level": 1, "text": title})

    builder = _Builder(nest_under_h1=sum(1 for e in entries if e["level"] == 1) > 1)
    for index, entry in enumerate(entries):
        builder.add(entry, is_title=index == 0 and entry["level"] == 1)
    document = {"nodes": builder.nodes, "blocks": builder.blocks, "title_added": title_added}
    return document, notes


def _to_block(unit: Mapping[str, Any]) -> Dict[str, Any]:
    block = {key: value for key, value in unit.items() if key != "block_id"}
    if "children" in block:
        block["children"] = [_to_block(child) for child in block["children"]]
    return block


def block_units(
    block: Mapping[str, Any], cited: Sequence[Tuple[str, str]] = ()
) -> List[Dict[str, Any]]:
    """BlockNote units of one document block, with citation runs on ``cited``."""
    units = markdown_to_units(block["text"], block["block_id"], cited, LITERAL)
    return [_to_block(unit) for unit in units]


def build_contract(
    document: Mapping[str, Any], cited: Optional[Cited] = None
) -> Tuple[Dict[str, Any], List[str]]:
    """Return ``({"citations": {}, "blocks": [...]}, fallback_block_ids)``.

    A block whose cited sentences cannot be placed is kept uncited and listed,
    so one bad placement never loses the document.
    """
    cited = cited or {}
    units: Dict[str, List[Dict[str, Any]]] = {}
    fallback: List[str] = []
    for block in document["blocks"]:
        block_id = block["block_id"]
        try:
            units[block_id] = block_units(block, cited.get(block_id, ()))
        except ValueError:
            if not cited.get(block_id):
                raise
            units[block_id] = block_units(block)
            fallback.append(block_id)

    def render(node: Mapping[str, Any]) -> List[Dict[str, Any]]:
        if node["kind"] == "divider":
            return [{"type": "divider"}]
        if node["kind"] == "block":
            return units[node["block_id"]]
        children: List[Dict[str, Any]] = []
        for child in node["children"]:
            children.extend(render(child))
        return [
            {
                "id": node["id"],
                "type": "heading",
                "props": {"level": node["level"]},
                "content": [{"type": "text", "text": node["text"], "styles": {}}],
                "children": children,
            }
        ]

    blocks: List[Dict[str, Any]] = []
    for node in document["nodes"]:
        blocks.extend(render(node))
    return {"citations": {}, "blocks": blocks}, fallback


def _original_words(markdown: str) -> List[str]:
    words: List[str] = []
    fence: Optional[str] = None
    for line in COMMENT_RE.sub("", markdown).split("\n"):
        match = FENCE_RE.match(line)
        if fence is not None:
            if match and not match.group(1):
                fence = None
            elif fence != "mermaid":
                words.extend(WORD_RE.findall(NUMBERED_RE.sub(r"\1", _inline(line))))
            continue
        if match:
            fence = match.group(1)
            continue
        if not HEADING_RE.match(line):
            line = NUMBERED_RE.sub(r"\1", line)
        line = LINK_RE.sub(r"\1", IMAGE_RE.sub("", line))
        words.extend(WORD_RE.findall(line))
    return words


def _contract_words(blocks: Sequence[Mapping[str, Any]], skip_title: bool) -> List[str]:
    words: List[str] = []

    def add(runs: Sequence[Mapping[str, Any]]) -> None:
        for run in runs:
            words.extend(WORD_RE.findall(run["text"]))

    def walk(items: Sequence[Mapping[str, Any]]) -> None:
        for item in items:
            kind = item["type"]
            if kind == "heading":
                if not (skip_title and item["id"] == "title"):
                    add(item["content"])
            elif kind == "table":
                for row in item["content"]["rows"]:
                    for cell in row["cells"]:
                        add(cell)
            elif kind not in ("mermaid", "divider"):
                add(item["content"])
            walk(item.get("children", []))

    walk(blocks)
    return words


def _original_headings(markdown: str) -> List[str]:
    headings: List[str] = []
    fence: Optional[str] = None
    for line in COMMENT_RE.sub("", markdown).split("\n"):
        match = FENCE_RE.match(line)
        if fence is not None:
            if match and not match.group(1):
                fence = None
        elif match:
            fence = match.group(1)
        else:
            heading = HEADING_RE.match(line)
            if heading:
                headings.append(_heading_text(heading.group(2)))
    return headings


def _contract_headings(blocks: Sequence[Mapping[str, Any]], skip_title: bool) -> List[str]:
    headings: List[str] = []
    for item in blocks:
        if item["type"] == "heading" and not (skip_title and item["id"] == "title"):
            headings.append("".join(run["text"] for run in item["content"]))
        headings.extend(_contract_headings(item.get("children", []), skip_title))
    return headings


def parity_problems(
    markdown: str, contract: Mapping[str, Any], title_added: bool
) -> List[str]:
    """Report where the contract differs from the original Markdown: its words, then its headings."""
    original, built = _original_headings(markdown), _contract_headings(contract["blocks"], title_added)
    if original != built:
        index = next((i for i, (a, b) in enumerate(zip(original, built)) if a != b),
                     min(len(original), len(built)))
        return [
            f"headings differ at heading {index}: markdown {original[index:index + 1]!r} "
            f"vs contract {built[index:index + 1]!r} ({len(original)} vs {len(built)} headings)"
        ]
    expected = _original_words(markdown)
    actual = _contract_words(contract["blocks"], title_added)
    if expected == actual:
        return []
    index = next(
        (i for i, (a, b) in enumerate(zip(expected, actual)) if a != b),
        min(len(expected), len(actual)),
    )
    return [
        f"words differ at word {index}: markdown {' '.join(expected[index:index + 8])!r} "
        f"vs contract {' '.join(actual[index:index + 8])!r} "
        f"({len(expected)} vs {len(actual)} words)"
    ]
