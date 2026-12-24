"""Claims to cite, their batches, and the merge of the finders' answers.

A claim is one sentence of a paragraph, list item or table cell that occurs
exactly once in its block, so ``locate_citations`` can place it. Finders only
answer with sources and a confidence; the text is never changed.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterator, List, Mapping, Sequence, Tuple

from editor_contract import LOCATION_KEYS, validate_citation
from md_contract import block_units

SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")
MIN_WORDS = 4
CONTEXT_CHARS = 300
SKIPPED_SECTIONS = frozenset({"table_of_contents"})


def _containers(units: Sequence[Mapping[str, Any]]) -> Iterator[List[Mapping[str, Any]]]:
    """Text runs of every paragraph, list item and table cell, in reading order."""
    for unit in units:
        if unit["type"] == "table":
            for row in unit["content"]["rows"]:
                yield from row["cells"]
        elif unit["type"] != "mermaid":
            yield unit["content"]
            yield from _containers(unit.get("children", []))


def _sentences(text: str) -> Iterator[str]:
    for line in text.split("\n"):
        for sentence in SENTENCE_END_RE.split(line):
            sentence = sentence.strip()
            if len(sentence.split()) >= MIN_WORDS:
                yield sentence


def extract_claims(document: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Every citable sentence of the document, with its block and section."""
    claims: List[Dict[str, Any]] = []
    for block in document["blocks"]:
        if block["section_key"] in SKIPPED_SECTIONS:
            continue
        containers = list(_containers(block_units(block)))
        texts = ["".join(run["text"] for run in runs) for runs in containers]
        joined = "\n".join(texts)
        for runs, text in zip(containers, texts):
            if all(run["styles"].get("bold") for run in runs):
                continue
            for sentence in _sentences(text):
                if joined.count(sentence) != 1:
                    continue
                claims.append(
                    {
                        "claim_id": f"c_{len(claims) + 1:04d}",
                        "block_id": block["block_id"],
                        "section_key": block["section_key"],
                        "section": block["section"],
                        "text": sentence,
                        "context": text[:CONTEXT_CHARS],
                    }
                )
    return claims


def make_batches(claims: Sequence[Mapping[str, Any]], size: int) -> List[List[Mapping[str, Any]]]:
    """Cut claims into batches of at most ``size``, in document order.

    Neighbouring claims share sections, so a batch keeps related sentences
    together; each claim carries its own section for the finder.
    """
    return [list(claims[start:start + size]) for start in range(0, len(claims), size)]


def usable_result(result: Any) -> bool:
    """Whether a finder's result file can be merged: an object whose ``claims`` is a list of
    answers, each with a string ``claim_id`` and a list (or no) ``sources``, and no ``error``."""
    if not isinstance(result, dict) or result.get("error"):
        return False
    answers = result.get("claims")
    return isinstance(answers, list) and all(
        isinstance(answer, dict)
        and isinstance(answer.get("claim_id"), str)
        and isinstance(answer.get("sources") or [], list)
        for answer in answers
    )


def _clean_sources(raw: Any, confidence: float) -> List[Dict[str, Any]]:
    """Keep each source that has the citation source shape, once per id."""
    sources: List[Dict[str, Any]] = []
    seen = set()
    for source in raw if isinstance(raw, list) else []:
        if not isinstance(source, dict) or not isinstance(source.get("id"), str):
            continue
        source = {**{k: v for k, v in source.items() if k in LOCATION_KEYS}, "type": "code"}
        if source.get("id") in seen:
            continue
        check = {"confidence": confidence, "sources": [source]}
        if validate_citation("cite-check-0001", check, source_keys=LOCATION_KEYS):
            continue
        seen.add(source["id"])
        sources.append(source)
    return sources


def _is_confidence(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and 0 <= value <= 1
    )


def merge_results(
    claims: Sequence[Mapping[str, Any]], answers: Sequence[Mapping[str, Any]]
) -> Tuple[Dict[str, Any], Dict[str, List[Tuple[str, str]]], Dict[str, int]]:
    """Return ``(citations, cited sentences per block, counts)``.

    Claims of one section with the same sources and confidence share a key
    ``cite-<section_key>-NNNN``; keys are numbered in document order.
    """
    by_id = {claim["claim_id"]: claim for claim in claims}
    found: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
    dropped = 0
    for answer in answers:
        if (
            not isinstance(answer, dict)
            or not isinstance(answer.get("claim_id"), str)
            or answer["claim_id"] not in by_id
        ):
            dropped += 1
            continue
        confidence = answer.get("confidence")
        if not _is_confidence(confidence):
            dropped += 1
            continue
        confidence = round(float(confidence), 2)
        raw = answer.get("sources")
        raw = raw if isinstance(raw, list) else []
        sources = _clean_sources(raw, confidence)
        if len(sources) != len(raw):
            dropped += 1
        if sources:
            found[answer["claim_id"]] = (confidence, sources)

    citations: Dict[str, Any] = {}
    cited: Dict[str, List[Tuple[str, str]]] = {}
    keys: Dict[Tuple[str, float, Tuple[str, ...]], str] = {}
    counters: Dict[str, int] = {}
    for claim in claims:
        if claim["claim_id"] not in found:
            continue
        confidence, sources = found[claim["claim_id"]]
        section = claim["section_key"]
        group = (section, confidence, tuple(sorted(s["id"] for s in sources)))
        if group not in keys:
            counters[section] = counters.get(section, 0) + 1
            keys[group] = f"cite-{section}-{counters[section]:04d}"
            citations[keys[group]] = {"confidence": confidence, "sources": sources}
        cited.setdefault(claim["block_id"], []).append((claim["text"], keys[group]))
    counts = {"claims": len(claims), "cited": len(found), "dropped_answers": dropped}
    return citations, cited, counts
