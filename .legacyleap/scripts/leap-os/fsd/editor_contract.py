"""Strict BlockNote rules for fsd-editor.contract.json and lineage units.

The contract is ``{"citations": {...}, "blocks": [...]}``. Every object must
carry exactly the keys listed here; anything else is rejected so the stored
document matches what the editor loads.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, Iterable, Iterator, List, Optional, Set

CITATION_KEY = re.compile(r"^cite-[a-z0-9_]+-\d{4}$")
CITATION_KEYS = {"confidence", "sources"}
# Finders and lineage files locate a source; the stored contract also carries
# the MCM part's code, attached by source_code.attach_code.
LOCATION_KEYS = frozenset({"id", "type", "name", "path", "lineStart", "lineEnd"})
SOURCE_KEYS = LOCATION_KEYS | {"code"}
RUN_KEYS = {"type", "text", "styles"}
FLAG_STYLES = {"bold", "italic"}
LIST_TYPES = {"bulletListItem", "numberedListItem"}
UNIT_TYPES = {"paragraph", "mermaid", "table"} | LIST_TYPES
STRUCTURAL_TYPES = {"heading", "divider"}
HEADING_LEVELS = {1, 2, 3, 4, 5}


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def _check_keys(
    obj: Any,
    required: Set[str],
    where: str,
    errors: List[str],
    optional: Set[str] = frozenset(),
) -> bool:
    """Record missing/unexpected keys. Return True when all required keys exist."""
    if not isinstance(obj, dict):
        errors.append(f"{where} must be an object")
        return False
    keys = set(obj)
    missing = sorted(required - keys)
    extra = sorted(keys - required - optional)
    if missing:
        errors.append(f"{where} missing keys {missing}")
    if extra:
        errors.append(f"{where} has unexpected keys {extra}")
    return not missing


def validate_citation(
    cit_id: str,
    citation: Any,
    section_key: Optional[str] = None,
    source_keys: frozenset = SOURCE_KEYS,
) -> List[str]:
    """Check one citation entry; section_key pins the key to cite-<section_key>-NNNN.

    ``source_keys`` is LOCATION_KEYS for sources that have no code attached yet.
    """
    errors: List[str] = []
    if section_key is None:
        key_ok = bool(CITATION_KEY.match(cit_id))
    else:
        key_ok = bool(re.fullmatch(rf"cite-{re.escape(section_key)}-\d{{4}}", cit_id))
    if not key_ok:
        errors.append(
            f"citation key '{cit_id}' does not match pattern cite-<section_key>-NNNN"
        )
    where = f"citation {cit_id}"
    if not _check_keys(citation, CITATION_KEYS, where, errors):
        return errors

    confidence = citation["confidence"]
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not (
        0 <= confidence <= 1
    ):
        errors.append(f"{where} confidence must be 0-1, got {confidence!r}")

    sources = citation["sources"]
    if not isinstance(sources, list) or not sources:
        errors.append(f"{where} sources must be a non-empty list")
        return errors
    seen: Set[str] = set()
    for idx, source in enumerate(sources):
        src_where = f"{where} source {idx}"
        if not _check_keys(source, set(source_keys), src_where, errors):
            continue
        if "code" in source_keys and not isinstance(source["code"], str):
            errors.append(f"{src_where} code must be a string")
        source_id = source["id"]
        if not _is_text(source_id):
            errors.append(f"{src_where} id must be a non-empty MCM part id")
        elif source_id in seen:
            errors.append(f"{where} repeats source id {source_id}")
        else:
            seen.add(source_id)
        if source["type"] != "code":
            errors.append(f"{src_where} type must be 'code'")
        if not _is_text(source["name"]) or not _is_text(source["path"]):
            errors.append(f"{src_where} name and path must be non-empty strings")
        start, end = source["lineStart"], source["lineEnd"]
        if not (_is_int(start) and _is_int(end) and 1 <= start <= end):
            errors.append(f"{src_where} needs integer 1 <= lineStart <= lineEnd")
    return errors


def _validate_runs(
    runs: Any, where: str, errors: List[str], allow_empty: bool = False
) -> None:
    if not isinstance(runs, list) or (not runs and not allow_empty):
        errors.append(f"{where} content must be a non-empty list of text runs")
        return
    for idx, run in enumerate(runs):
        run_where = f"{where} content[{idx}]"
        if not _check_keys(run, RUN_KEYS, run_where, errors):
            continue
        if run["type"] != "text":
            errors.append(f"{run_where} type must be 'text'")
        if not _is_text(run["text"]):
            errors.append(f"{run_where} text must be a non-empty string")
        styles = run["styles"]
        if not isinstance(styles, dict):
            errors.append(f"{run_where} styles must be an object")
            continue
        for name, value in styles.items():
            if name in FLAG_STYLES:
                if value is not True:
                    errors.append(f"{run_where} style {name} must be true")
            elif name == "citation":
                if not isinstance(value, str) or not CITATION_KEY.match(value):
                    errors.append(
                        f"{run_where} citation {value!r} is not cite-<section_key>-NNNN"
                    )
            else:
                errors.append(f"{run_where} has unsupported style {name!r}")


def _validate_table(content: Any, where: str, errors: List[str]) -> None:
    table_where = f"{where} table content"
    if not _check_keys(content, {"type", "rows"}, table_where, errors, {"headerRows"}):
        return
    if content["type"] != "tableContent":
        errors.append(f"{table_where} type must be 'tableContent'")
    rows = content["rows"]
    if not isinstance(rows, list) or not rows:
        errors.append(f"{table_where} rows must be a non-empty list")
        return
    if "headerRows" in content:
        header_rows = content["headerRows"]
        if not _is_int(header_rows) or not 0 <= header_rows <= len(rows):
            errors.append(f"{table_where} headerRows must be an integer within row count")
    widths = set()
    for row_idx, row in enumerate(rows):
        row_where = f"{table_where} row {row_idx}"
        if not _check_keys(row, {"cells"}, row_where, errors):
            continue
        cells = row["cells"]
        if not isinstance(cells, list) or not cells:
            errors.append(f"{row_where} cells must be a non-empty list")
            continue
        widths.add(len(cells))
        for cell_idx, cell in enumerate(cells):
            _validate_runs(cell, f"{row_where} cell {cell_idx}", errors, allow_empty=True)
    if len(widths) > 1:
        errors.append(f"{table_where} rows must all have the same number of cells")


def validate_block(block: Any, where: str, *, structural: bool) -> List[str]:
    """Check one block. structural=True also allows assembler headings and dividers."""
    errors: List[str] = []
    allowed = UNIT_TYPES | STRUCTURAL_TYPES if structural else UNIT_TYPES
    block_type = block.get("type") if isinstance(block, dict) else None
    if block_type not in allowed:
        errors.append(f"{where} type {block_type!r} not in {sorted(allowed)}")
        return errors

    if block_type == "paragraph":
        if _check_keys(block, {"type", "content"}, where, errors):
            _validate_runs(block["content"], where, errors)
    elif block_type in LIST_TYPES:
        if _check_keys(block, {"type", "content"}, where, errors, {"children"}):
            _validate_runs(block["content"], where, errors)
        children = block.get("children", [])
        if not isinstance(children, list):
            errors.append(f"{where} children must be a list")
            children = []
        for idx, child in enumerate(children):
            child_where = f"{where} children[{idx}]"
            if isinstance(child, dict) and child.get("type") not in LIST_TYPES | {"paragraph"}:
                errors.append(f"{child_where} must be a list item or a paragraph")
                continue
            errors.extend(validate_block(child, child_where, structural=False))
    elif block_type == "mermaid":
        if _check_keys(block, {"type", "props"}, where, errors):
            props = block["props"]
            if _check_keys(props, {"code"}, f"{where} props", errors) and not _is_text(
                props["code"]
            ):
                errors.append(f"{where} mermaid code must be a non-empty string")
    elif block_type == "table":
        if _check_keys(block, {"type", "content"}, where, errors):
            _validate_table(block["content"], where, errors)
    elif block_type == "heading":
        if _check_keys(block, {"id", "type", "props", "content", "children"}, where, errors):
            if not _is_text(block["id"]):
                errors.append(f"{where} id must be a non-empty string")
            props = block["props"]
            if _check_keys(props, {"level"}, f"{where} props", errors) and (
                props["level"] not in HEADING_LEVELS or not _is_int(props["level"])
            ):
                errors.append(f"{where} heading level must be one of {sorted(HEADING_LEVELS)}")
            _validate_runs(block["content"], where, errors)
            children = block["children"]
            if not isinstance(children, list):
                errors.append(f"{where} children must be a list")
            else:
                for idx, child in enumerate(children):
                    errors.extend(
                        validate_block(child, f"{where} children[{idx}]", structural=True)
                    )
    else:
        _check_keys(block, {"type"}, where, errors)
    return errors


def _runs(block: Dict[str, Any]) -> Iterator[Dict[str, Any]]:
    content = block.get("content")
    if isinstance(content, list):
        yield from (run for run in content if isinstance(run, dict))
    elif isinstance(content, dict):
        for row in content.get("rows", []):
            for cell in row.get("cells", []) if isinstance(row, dict) else []:
                if isinstance(cell, list):
                    yield from (run for run in cell if isinstance(run, dict))


def citation_refs(blocks: Iterable[Any]) -> Iterator[str]:
    """Yield every styles.citation value in blocks, table cells, and children."""
    for block in blocks:
        if not isinstance(block, dict):
            continue
        for run in _runs(block):
            styles = run.get("styles")
            if isinstance(styles, dict) and isinstance(styles.get("citation"), str):
                yield styles["citation"]
        children = block.get("children")
        if isinstance(children, list):
            yield from citation_refs(children)


def _heading_ids(blocks: Iterable[Any]) -> Iterator[str]:
    for block in blocks:
        if isinstance(block, dict):
            if block.get("type") == "heading":
                yield block.get("id")
            if isinstance(block.get("children"), list):
                yield from _heading_ids(block["children"])


def check_citation_usage(citations: Dict[str, Any], blocks: Iterable[Any]) -> List[str]:
    """Every referenced citation must exist and every defined citation must be used."""
    refs = set(citation_refs(blocks))
    errors = [
        f"text references unknown citation {ref}" for ref in sorted(refs - set(citations))
    ]
    errors += [
        f"citation {cit_id} is defined but never used in any unit"
        for cit_id in sorted(set(citations) - refs)
    ]
    return errors


def validate_contract(contract: Any) -> List[str]:
    """Return every rule the editor contract breaks; empty when it is valid."""
    errors: List[str] = []
    if not _check_keys(contract, {"citations", "blocks"}, "contract", errors):
        return errors
    citations, blocks = contract["citations"], contract["blocks"]
    if not isinstance(citations, dict):
        return errors + ["contract citations must be an object"]
    if not isinstance(blocks, list) or not blocks:
        return errors + ["contract blocks must be a non-empty list"]

    for cit_id, citation in citations.items():
        errors.extend(validate_citation(cit_id, citation))
    for idx, block in enumerate(blocks):
        errors.extend(validate_block(block, f"blocks[{idx}]", structural=True))

    repeated = [hid for hid, count in Counter(_heading_ids(blocks)).items() if count > 1]
    errors += [f"heading id {hid!r} is repeated" for hid in repeated]
    errors.extend(check_citation_usage(citations, blocks))
    return errors
