#!/usr/bin/env python3
"""Build the Functional Dependency Matrix from an FSD index and extracted claims.

The extraction agent only reports what the FSD states, as claims that cite
statement ids from ``fsd_index.json``:

- ``relations``: X Uses / Requires Y, with whether the FSD states necessity;
- ``dataFlows``: an element produces or consumes a data entity.

This script owns every rule: it withholds untraceable claims, enforces the
permitted-pairs table, demotes Requires without stated necessity, derives
Enables from data flows, merges duplicates, grades confidence, and labels
Enables as Blocks when the dependent is committed on the roadmap. Given the
same index and claims it always writes the same matrix.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Set, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from matrix_rules import (
    BLOCKS,
    DATA,
    ENABLES,
    FLOW_PARTICIPANTS,
    PHRASES,
    REQUIRES,
    RULE,
    USES,
    is_permitted,
    weakest_badge,
)

SCHEMA_VERSION = 1
CLAIM_RELATIONS = {USES, REQUIRES}
FLOW_DIRECTIONS = {"produces", "consumes"}

EdgeKey = Tuple[str, str, str]  # (source/prerequisite, target/dependent, base type)


class ClaimsError(ValueError):
    """The claims file cannot be used with this index."""


class _Builder:
    def __init__(self, index: Mapping[str, Any]) -> None:
        self.index = index
        self.nodes = {node["id"]: node for node in index["nodes"]}
        self.statements = {st["id"]: st for st in index["statements"]}
        self.issues: List[Dict[str, Any]] = []
        self.edges: Dict[EdgeKey, Dict[str, Any]] = {}

    def issue(self, code: str, claim: Mapping[str, Any], detail: str) -> None:
        self.issues.append({"code": code, "detail": detail, "claim": dict(claim)})

    def _evidence(self, claim: Mapping[str, Any]) -> Optional[List[str]]:
        """Known statement ids the claim cites, or None (and an issue) when none."""
        cited = claim.get("statementIds") or []
        known = [sid for sid in cited if sid in self.statements]
        unknown = [sid for sid in cited if sid not in self.statements]
        if unknown:
            self.issue("UNKNOWN_STATEMENT", claim, f"statement ids not in this FSD: {unknown}")
        if not known:
            self.issue("UNTRACEABLE_EDGE", claim, "no FSD statement supports this connection")
            return None
        return known

    def _nodes_exist(self, claim: Mapping[str, Any], *ids: Any) -> bool:
        missing = [node_id for node_id in ids if node_id not in self.nodes]
        if missing:
            self.issue("UNKNOWN_NODE", claim, f"node ids not in this FSD: {missing}")
        return not missing

    def _add(self, key: EdgeKey, statements: List[str], necessity: bool = False, via: Optional[str] = None) -> None:
        edge = self.edges.setdefault(key, {"statements": [], "necessity": False, "via": []})
        edge["statements"] += [sid for sid in statements if sid not in edge["statements"]]
        edge["necessity"] = edge["necessity"] or necessity
        if via and via not in edge["via"]:
            edge["via"].append(via)

    def relation(self, claim: Mapping[str, Any]) -> None:
        relation = claim.get("relation")
        dependent, prerequisite = claim.get("dependent"), claim.get("prerequisite")
        if relation not in CLAIM_RELATIONS:
            self.issue("INVALID_CLAIM", claim, f"relation must be one of {sorted(CLAIM_RELATIONS)}")
            return
        if not self._nodes_exist(claim, dependent, prerequisite):
            return
        if dependent == prerequisite:
            self.issue("SELF_LOOP", claim, "a node cannot depend on itself")
            return
        statements = self._evidence(claim)
        if statements is None:
            return
        necessity = claim.get("necessityStated") is True
        prerequisite_type = self.nodes[prerequisite]["type"]
        if relation == REQUIRES and not necessity:
            self.issue("REQUIRES_DEMOTED", claim, "necessity not stated; recorded as Uses")
            relation = USES
        if relation == REQUIRES and prerequisite_type == RULE:
            self.issue("REQUIRES_DEMOTED", claim, "a business rule is never a Requires prerequisite")
            relation = USES
        if not is_permitted(relation, self.nodes[dependent]["type"], prerequisite_type):
            self.issue(
                "PAIR_NOT_PERMITTED",
                claim,
                f"{self.nodes[dependent]['type']} cannot {relation} {prerequisite_type}",
            )
            return
        self._add((prerequisite, dependent, relation), statements, necessity)

    def flows(self, claims: List[Mapping[str, Any]]) -> None:
        produced: Dict[str, Dict[str, List[str]]] = defaultdict(dict)
        consumed: Dict[str, Dict[str, List[str]]] = defaultdict(dict)
        for claim in claims:
            element, entity = claim.get("element"), claim.get("dataEntity")
            direction = claim.get("direction")
            if direction not in FLOW_DIRECTIONS:
                self.issue("INVALID_CLAIM", claim, f"direction must be one of {sorted(FLOW_DIRECTIONS)}")
                continue
            if not self._nodes_exist(claim, element, entity):
                continue
            if self.nodes[entity]["type"] != DATA:
                self.issue("PAIR_NOT_PERMITTED", claim, f"{entity} is not a data entity")
                continue
            if self.nodes[element]["type"] not in FLOW_PARTICIPANTS:
                self.issue(
                    "PAIR_NOT_PERMITTED",
                    claim,
                    f"a {self.nodes[element]['type']} cannot {direction[:-1]} a data entity in an Enables edge",
                )
                continue
            statements = self._evidence(claim)
            if statements is None:
                continue
            side = produced if direction == "produces" else consumed
            side[entity].setdefault(element, [])
            side[entity][element] += [s for s in statements if s not in side[entity][element]]

        for entity in sorted(produced):
            for producer in sorted(produced[entity]):
                for consumer in sorted(consumed.get(entity, {})):
                    if producer == consumer:
                        continue
                    evidence = produced[entity][producer] + [
                        s for s in consumed[entity][consumer] if s not in produced[entity][producer]
                    ]
                    self._add((producer, consumer, ENABLES), evidence, via=entity)

    def drop_uses_covered_by_requires(self) -> None:
        """A pair carries Uses beside Requires only on evidence of its own."""
        for (source, target, base), edge in list(self.edges.items()):
            if base != USES or (source, target, REQUIRES) not in self.edges:
                continue
            required = set(self.edges[(source, target, REQUIRES)]["statements"])
            edge["statements"] = [s for s in edge["statements"] if s not in required]
            if not edge["statements"]:
                del self.edges[(source, target, base)]


def _deep_link(index: Mapping[str, Any], heading_id: str, element_id: str, statement_id: Optional[str] = None) -> str:
    link = f"fsd://{index['docId']}/v{index['fsdVersion']}#{heading_id}?element={element_id}"
    return link + (f"&statement={statement_id}" if statement_id else "")


def _description(base: str, source: Mapping[str, Any], target: Mapping[str, Any], via: List[Mapping[str, Any]], necessity: bool) -> str:
    if base == USES:
        note = "" if necessity else " The FSD does not state that it cannot work without it."
        return f"{target['name']} uses {source['name']}.{note}"
    if base == REQUIRES:
        return f"{target['name']} cannot complete without {source['name']}."
    names = ", ".join(entity["name"] for entity in via)
    return f"{source['name']} produces {names}, which {target['name']} consumes."


def _features(index: Mapping[str, Any]) -> List[Dict[str, Any]]:
    return [
        {
            "id": node["id"],
            "name": node["name"],
            "description": node["description"],
            "type": node["type"],
            "sectionId": node["sectionId"],
            "headingId": node["headingId"],
            "sectionKey": node["sectionKey"],
            "elementId": node["elementId"],
            "deepLink": _deep_link(index, node["headingId"], node["elementId"]),
        }
        for node in index["nodes"]
    ]


def _dependencies(builder: _Builder) -> List[Dict[str, Any]]:
    index, nodes, statements = builder.index, builder.nodes, builder.statements
    dependencies = []
    for (source_id, target_id, base), edge in builder.edges.items():
        cited = [statements[sid] for sid in edge["statements"]]
        via = [nodes[entity] for entity in edge["via"]]
        dependency: Dict[str, Any] = {
            "id": f"{source_id}-{base}-{target_id}",
            "sourceFeatureId": source_id,
            "targetFeatureId": target_id,
            "type": base,
            "baseType": base,
            "description": _description(base, nodes[source_id], nodes[target_id], via, edge["necessity"]),
            "phrases": {"source": PHRASES[base][0], "target": PHRASES[base][1]},
            "confidence": weakest_badge(st["badge"] for st in cited),
            "citations": [
                {
                    "statementId": st["id"],
                    "text": st["text"],
                    "sectionKey": st["sectionKey"],
                    "headingId": st["headingId"],
                    "elementId": st["elementId"],
                    "citationIds": st["citationIds"],
                    "badge": st["badge"],
                    "deepLink": _deep_link(index, st["headingId"], st["elementId"], st["id"]),
                }
                for st in cited
            ],
        }
        if base in (USES, REQUIRES):
            dependency["necessityStated"] = edge["necessity"] if base == USES else True
        if base == ENABLES:
            dependency["via"] = [{"id": entity["id"], "name": entity["name"]} for entity in via]
        dependencies.append(dependency)
    return sorted(dependencies, key=lambda dep: dep["id"])


def _committed_items(items: List[Mapping[str, Any]], approved: Set[str]) -> List[Dict[str, Any]]:
    return [
        {"key": item["key"], "status": item.get("status"), "targetDate": item.get("targetDate")}
        for item in items
        if str(item.get("status", "")).lower() in approved and item.get("targetDate")
    ]


def apply_roadmap(matrix: Dict[str, Any], snapshot: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Label Enables edges into committed nodes as Blocks. Idempotent; returns issues.

    ``snapshot`` is the last roadmap sync: ``approvedStatuses``, ``links``
    (node id -> items with key, status, targetDate), ``lastSuccessfulSync`` and
    ``syncOk``. When the latest sync failed the snapshot still holds the last
    known items, so labels stay as they were and the matrix is marked stale.
    """
    issues: List[Dict[str, Any]] = []
    features = {feature["id"]: feature for feature in matrix["features"]}
    links: Mapping[str, List[Mapping[str, Any]]] = (snapshot or {}).get("links") or {}
    approved = {status.lower() for status in (snapshot or {}).get("approvedStatuses") or []}
    for node_id in sorted(set(links) - set(features)):
        issues.append({
            "code": "ROADMAP_LINK_UNKNOWN_NODE",
            "detail": f"roadmap items are linked to {node_id}, which this FSD version does not contain",
            "claim": {"node": node_id, "items": [item.get("key") for item in links[node_id]]},
        })

    committed: Dict[str, List[Dict[str, Any]]] = {}
    for feature in matrix["features"]:
        items = list(links.get(feature["id"], []))
        qualifying = _committed_items(items, approved)
        feature["roadmap"] = {
            "linkedItems": [
                {"key": item["key"], "status": item.get("status"), "targetDate": item.get("targetDate")}
                for item in items
            ],
            "linkedItemCount": len(items),
            "committed": bool(qualifying),
        }
        if qualifying:
            committed[feature["id"]] = qualifying

    for dependency in matrix["dependencies"]:
        base = dependency["baseType"]
        dependency.pop("roadmapItems", None)
        label = base
        if base == ENABLES and dependency["targetFeatureId"] in committed:
            label = BLOCKS
            dependency["roadmapItems"] = committed[dependency["targetFeatureId"]]
        dependency["type"] = label
        dependency["phrases"] = {"source": PHRASES[label][0], "target": PHRASES[label][1]}

    matrix["roadmap"] = None if snapshot is None else {
        "approvedStatuses": sorted((snapshot or {}).get("approvedStatuses") or []),
        "lastSuccessfulSync": snapshot.get("lastSuccessfulSync"),
        "stale": snapshot.get("syncOk") is False,
    }
    return issues


def build_matrix(
    index: Mapping[str, Any],
    claims: Mapping[str, Any],
    roadmap: Optional[Mapping[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Return (matrix, build report)."""
    if claims.get("fsdHash") != index["fsdHash"]:
        raise ClaimsError(
            f"claims were extracted from fsdHash {claims.get('fsdHash')!r}, "
            f"but this FSD index is {index['fsdHash']!r}; re-run extraction"
        )
    builder = _Builder(index)
    for claim in claims.get("relations") or []:
        builder.relation(claim)
    builder.flows(list(claims.get("dataFlows") or []))
    builder.drop_uses_covered_by_requires()
    for claim in claims.get("untraceable") or []:
        builder.issue("UNTRACEABLE_EDGE", claim, claim.get("reason") or "no FSD statement supports this connection")

    matrix: Dict[str, Any] = {
        "schemaVersion": SCHEMA_VERSION,
        "docId": index["docId"],
        "fsdVersion": index["fsdVersion"],
        "fsdHash": index["fsdHash"],
        "features": _features(index),
        "dependencies": _dependencies(builder),
    }
    issues = builder.issues + apply_roadmap(matrix, roadmap)

    counts: Dict[str, int] = defaultdict(int)
    for dependency in matrix["dependencies"]:
        counts[dependency["type"]] += 1
    issue_counts: Dict[str, int] = defaultdict(int)
    for issue in issues:
        issue_counts[issue["code"]] += 1
    report = {
        "docId": index["docId"],
        "fsdVersion": index["fsdVersion"],
        "fsdHash": index["fsdHash"],
        "nodes": len(matrix["features"]),
        "edges": dict(sorted(counts.items())),
        "issueCounts": dict(sorted(issue_counts.items())),
        "issues": issues,
    }
    return matrix, report


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the FSD functional dependency matrix")
    parser.add_argument("--index", type=Path, required=True, help="fsd_index.json")
    parser.add_argument("--claims", type=Path, required=True, help="claims.json from the extraction agent")
    parser.add_argument("--output", type=Path, required=True, help="dependency matrix JSON")
    parser.add_argument("--report", type=Path, required=True, help="build report JSON")
    parser.add_argument("--roadmap", type=Path, help="optional roadmap sync snapshot JSON")
    args = parser.parse_args(argv)
    try:
        roadmap = _read_json(args.roadmap) if args.roadmap else None
        matrix, report = build_matrix(_read_json(args.index), _read_json(args.claims), roadmap)
        write_json(args.output, matrix)
        write_json(args.report, report)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(
        f"OK: matrix nodes={report['nodes']} edges={report['edges']} "
        f"issues={report['issueCounts']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
