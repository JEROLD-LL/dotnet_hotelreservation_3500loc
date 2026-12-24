"""Rule-based evaluation of a feature list, from MCM evidence only.

Reads the MCM (through mcm.py), features.json and snapshot-map.json. Writes nothing. Every finding names the
MCM screens, parts or operation ids behind it. Nothing here is specific to a project, stack or domain; tunable
values live under `evaluate.*` in the stack profile and fall back to the defaults below.

Checks: coverage, dependency_evidence, cohesion, split_siblings, naming, layering, operations, effort, snapshots.
Severity: fail (the list should not drive spec generation as is), warn (review), info (context).
"""

from __future__ import annotations

import re
from collections import defaultdict

import snapmap
from mcm import qn

DEFAULTS = {
    "hub_in_degree": 3,           # a screen linked from this many other screens is a shared service, not a sibling
    "large_feature_screens": 6,   # features with more screens than this are reviewed for a split
    "blanket_dependency_share": 0.5,  # one target depended on by this share of features without evidence = blanket edge
    "cohesion_fail_components": 4,  # unconnected screen groups in one feature that make the list NOT READY
    "token_min_features": 2,      # a name word spread over this many features is reported as fragmentation
    "token_min_len": 4,
    "lifecycle_regex": r"^(new|__init__|constructor|init|initialize\w*|initializecomponent|ctor)$",
    "ui_name_regex": r"(form|screen|window|dialog|page|view|panel)$",
    "generic_words": ["form", "view", "edit", "create", "new", "list", "page", "screen", "dialog", "window", "panel",
                      "service", "repository", "helper", "manager", "controller", "base", "main", "model", "data",
                      "util", "utils", "common", "item", "items", "details", "detail", "master"],
    "effort_ops_small": 10,       # XS/S features with at least this many data operations are flagged
}


def _opt(mcm, key):
    return mcm.profile.get(f"evaluate.{key}", DEFAULTS[key])


def _words(key, generic, min_len):
    parts = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", key.split("/")[-1]).replace("_", " ").replace("-", " ").lower().split()
    out = set()
    for w in parts:
        w = w[:-1] if len(w) > min_len and w.endswith("s") else w
        if len(w) >= min_len and w not in generic:
            out.add(w)
    return out


def _links(mcm):
    """Directed screen -> screen links: navigation edges plus calls into other screens."""
    out = {k: set() for k in mcm.screens}
    for k in mcm.screens:
        out[k] |= {e["to_screen"] for e in mcm.navigation(k)}
        out[k] |= {c["screen"] for c in mcm.calls_to_platform(k)}
        for m in mcm.screens[k]["methods"]:
            for t in mcm.out_calls.get(m.get("id"), []):
                s = mcm.part_screen.get(t)
                if s and s != k:
                    out[k].add(s)
        out[k].discard(k)
    return out


def _components(nodes, edges):
    parent = {n: n for n in nodes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        if a in parent and b in parent:
            parent[find(a)] = find(b)
    groups = defaultdict(list)
    for n in nodes:
        groups[find(n)].append(n)
    return sorted(groups.values(), key=lambda g: nodes.index(g[0]))


def evaluate(mcm, index, snaps):
    feats = index["features"]
    member = {s["key"]: f["id"] for f in feats for s in f["screens"]}
    by_id = {f["id"]: f for f in feats}
    findings = []

    def add(check, severity, message, features=(), screens=(), evidence=()):
        findings.append({"id": f"E{len(findings) + 1:02d}", "check": check, "severity": severity,
                         "message": message, "features": sorted(set(features)), "screens": sorted(set(screens)),
                         "evidence": list(evidence)})

    links = _links(mcm)
    in_deg = defaultdict(set)
    for a, targets in links.items():
        for b in targets:
            in_deg[b].add(a)
    hubs = {k for k in mcm.screens if len(in_deg[k]) >= _opt(mcm, "hub_in_degree")}
    generic = set(_opt(mcm, "generic_words"))
    min_len = _opt(mcm, "token_min_len")

    # 1. coverage
    missing = [k for k in mcm.screens if k not in member]
    if missing:
        add("coverage", "fail", f"{len(missing)} MCM screen(s) belong to no feature", screens=missing)
    counts = defaultdict(list)
    for f in feats:
        for s in f["screens"]:
            counts[s["key"]].append(f["id"])
    for k, ids in counts.items():
        if len(ids) > 1:
            add("coverage", "fail", f"screen '{k}' is in several features", features=ids, screens=[k])
    for f in feats:
        if not f["screens"]:
            add("coverage", "fail", f"feature {f['id']} has no screens", features=[f["id"]])

    # 2. dependency evidence
    unbacked = defaultdict(list)
    dep_rows = {}
    for f in feats:
        rows = []
        mine = [s["key"] for s in f["screens"]]
        for dep in f["depends_on"]:
            if dep not in by_id:
                add("dependency_evidence", "fail", f"{f['id']} depends on '{dep}', which is not a feature in the list",
                    features=[f["id"]])
                continue
            theirs = [s["key"] for s in by_id[dep]["screens"]]
            backing = sorted({f"{a} -> {b}" for a in mine for b in theirs if b in links.get(a, ())})
            reads = sorted(set(f["lookup_objects"]) & set(by_id[dep]["owned_objects"]))
            rows.append({"depends_on": dep, "calls_or_navigation": backing, "data_reads": reads,
                         "backed": bool(backing or reads)})
            if not (backing or reads):
                unbacked[dep].append(f["id"])
        dep_rows[f["id"]] = rows
    share = _opt(mcm, "blanket_dependency_share")
    for dep, srcs in sorted(unbacked.items()):
        blanket = len(srcs) >= max(2, share * len(feats))
        add("dependency_evidence", "fail" if blanket else "warn",
            f"{len(srcs)} feature(s) depend on {dep} with no MCM call, navigation or data-read to it"
            + (" (blanket dependency)" if blanket else ""), features=[dep, *srcs],
            evidence=[f"{s} -> {dep}" for s in srcs])
    for cyc in index.get("broken_dependency_cycles") or []:
        add("dependency_evidence", "warn", "a dependency cycle was broken automatically", evidence=[str(cyc)])

    # 3. cohesion
    large = _opt(mcm, "large_feature_screens")
    for f in feats:
        keys = [s["key"] for s in f["screens"]]
        core = [k for k in keys if k not in hubs]
        if len(core) >= 2:
            edges = [(a, b) for a in core for b in links[a] if b in core]
            owned = defaultdict(list)
            for k in core:
                for o in mcm.owned(k):
                    owned[o].append(k)
            for ks in owned.values():
                edges += [(ks[0], x) for x in ks[1:]]
            words = defaultdict(list)  # screens that share a business word in their names are connected
            for k in core:
                for w in _words(k, generic, min_len):
                    words[w].append(k)
            for ks in words.values():
                edges += [(ks[0], x) for x in ks[1:]]
            comps = _components(core, edges)
            if len(comps) >= 2:
                add("cohesion", "fail" if len(comps) >= _opt(mcm, "cohesion_fail_components") else "warn",
                    f"{f['id']} holds {len(comps)} unconnected groups of screens (no navigation, call, shared "
                    "data object or shared name word between them; shared services ignored)",
                    features=[f["id"]], screens=core, evidence=[", ".join(c) for c in comps])
        if len(keys) > large:
            add("cohesion", "warn", f"{f['id']} has {len(keys)} screens (limit {large}); review for a split",
                features=[f["id"]], screens=keys)

    # 4. split siblings: connected or sharing a data object, but in different features
    pairs = {}
    for a in mcm.screens:
        if a in hubs or a not in member:
            continue
        for b in links[a]:
            if b not in hubs and b in member and member[a] != member[b]:
                pairs[tuple(sorted((a, b)))] = "navigation or call"
    owners = defaultdict(list)
    for k in mcm.screens:
        for o in mcm.owned(k):
            owners[o].append(k)
    for o, ks in owners.items():
        assigned = [k for k in ks if k in member]
        for i, a in enumerate(assigned):
            for b in assigned[i + 1:]:
                if member[a] != member[b]:
                    pairs[tuple(sorted((a, b)))] = f"both write {o}"
    for (a, b), why in sorted(pairs.items()):
        add("split_siblings", "warn", f"'{a}' and '{b}' are connected ({why}) but sit in different features",
            features=[member.get(a), member.get(b)], screens=[a, b])
    tokens = defaultdict(set)
    for k in mcm.screens:
        for w in _words(k, generic, min_len):
            tokens[w].add(k)
    for w, ks in sorted(tokens.items()):
        spread = {member[k] for k in ks if k in member}
        if len(ks) >= 2 and len(spread) >= _opt(mcm, "token_min_features"):
            add("split_siblings", "warn",
                f"screens named around '{w}' are spread over {len(spread)} features", features=spread,
                screens=ks)

    # 5. naming
    names = defaultdict(list)
    for f in feats:
        names[f["name"].strip().lower()].append(f["id"])
        if re.search(r"-\d+$", f["id"]):
            add("naming", "fail", f"{f['id']} has a collision suffix; its name repeats another feature's",
                features=[f["id"]])
        method_names = {mcm.by_qn[q].get("identity", {}).get("name") for q in f["qualified_names"] if q in mcm.by_qn
                        and mcm.by_qn[q].get("kind") == "Method"}
        if f["name"].replace(" ", "").lower() in {str(m).lower() for m in method_names if m}:
            add("naming", "warn", f"{f['id']} is named after a method ('{f['name']}'), not a business capability",
                features=[f["id"]])
    for n, ids in names.items():
        if len(ids) > 1:
            add("naming", "warn", f"features share the name '{n}'", features=ids)

    # 6. layering
    ui_name = re.compile(_opt(mcm, "ui_name_regex"), re.I)
    entry_kinds = set(mcm.profile.get("screen.entry_kinds", []))
    for f in feats:
        keys = [s["key"] for s in f["screens"]]
        if f["kind"] == "platform":
            suspects = [k for k in keys if mcm.screens[k]["primary"].get("kind") in entry_kinds or ui_name.search(k)]
            if suspects:
                add("layering", "fail",
                    f"{f['id']} is a platform feature but holds screen(s) whose kind or name marks a user surface",
                    features=[f["id"]], screens=suspects)
        if len(keys) == 1:
            k = keys[0]
            if k in hubs:
                add("layering", "warn", f"{f['id']} is only '{k}', a service used by {len(in_deg[k])} screens; "
                    "make it shared or attach it to the capability it serves", features=[f["id"]], screens=[k])
            elif not links[k] and not in_deg[k] and not mcm.owned(k):
                add("layering", "info", f"{f['id']} is a single screen with no links and no owned data",
                    features=[f["id"]], screens=[k])
    plain = [f["id"] for f in feats if f["kind"] == "standalone" and len(f["screens"]) == 1]
    if feats and len(plain) >= 0.5 * len(feats):
        add("layering", "warn", f"{len(plain)} of {len(feats)} features are single-screen standalone features; "
            "the grouping rules may be splitting capabilities by class", features=plain)

    # 7. operations
    life = re.compile(_opt(mcm, "lifecycle_regex"), re.I)
    for f in feats:
        no_sql, from_ctor, unknown = [], [], []
        for o in f["operations"]:
            op = mcm.operations.get(o["id"])
            if not op:
                continue
            m = mcm.by_qn.get(op["method"])
            name = (m or {}).get("identity", {}).get("name") or op["method"].split(".")[-1]
            if life.match(str(name)):
                from_ctor.append(o["id"])
            if not op.get("sql"):
                no_sql.append(o["id"])
            if not op.get("sql") and op["object"] not in mcm.known_objects:
                unknown.append(o["id"])
        if from_ctor:
            add("operations", "warn", f"{f['id']}: {len(from_ctor)} data operation(s) come from constructors or "
                "initializers, so the derived endpoint is probably not a real operation", features=[f["id"]],
                evidence=from_ctor)
        if unknown:
            add("operations", "warn", f"{f['id']}: {len(unknown)} operation(s) name an object that is not a known "
                "table and carry no SQL", features=[f["id"]], evidence=unknown)
        elif no_sql:
            add("operations", "info", f"{f['id']}: {len(no_sql)} operation(s) have no SQL; verb and fields are inferred",
                features=[f["id"]], evidence=no_sql)

    # 8. effort
    small = _opt(mcm, "effort_ops_small")
    for f in feats:
        if f["effort"] in ("XS", "S") and len(f["operations"]) >= small:
            add("effort", "warn", f"{f['id']} is sized {f['effort']} but has {len(f['operations'])} data operations",
                features=[f["id"]])

    # 9. snapshots
    for f in feats:
        n = sum(len(s["images"]) for s in f["screens"])
        if n == 0:
            ui = [s["key"] for s in f["screens"] if mcm.is_ui(s["key"]) and ui_name.search(s["key"])]
            add("snapshots", "info", f"{f['id']} has no snapshot; its spec rests on the MCM alone"
                + (" (it holds user-facing screens)" if ui else ""), features=[f["id"]], screens=ui)
    unmatched, unconfirmed = snapmap.unmatched(snaps), snapmap.unconfirmed(snaps)
    if unmatched or unconfirmed:
        add("snapshots", "warn", f"{len(unmatched)} unmatched and {len(unconfirmed)} unconfirmed image(s)",
            evidence=[*unmatched, *unconfirmed])
    null_images = [i for i, v in snaps["images"].items() if v.get("screen") is None]
    if null_images:
        add("snapshots", "info", f"{len(null_images)} image(s) show no screen", evidence=null_images)

    rank = {"fail": 0, "warn": 1, "info": 2}
    findings.sort(key=lambda x: (rank[x["severity"]], x["check"], x["id"]))
    summary = {s: sum(1 for x in findings if x["severity"] == s) for s in rank}
    verdict = "NOT READY" if summary["fail"] else ("READY WITH WARNINGS" if summary["warn"] else "READY")
    facts = [{"id": f["id"], "name": f["name"], "kind": f["kind"], "effort": f["effort"],
              "screens": [s["key"] for s in f["screens"]],
              "images": sum(len(s["images"]) for s in f["screens"]),
              "operations": len(f["operations"]), "depends_on": dep_rows[f["id"]]} for f in feats]
    return {"verdict_hint": verdict, "summary": summary, "shared_services": sorted(hubs),
            "features": facts, "findings": findings}
