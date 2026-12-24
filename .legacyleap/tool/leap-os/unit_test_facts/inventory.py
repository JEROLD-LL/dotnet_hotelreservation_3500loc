"""inventory, classify, units and evidence: which units exist, how they are classified, what is known about them."""

from __future__ import annotations

from collections import Counter

import schema_lite
from facts_common import (SCHEMA_VERSION, ToolError, case_prefixes, load_schema, read_json, write_json)

SCOPES_FOR_TESTS = ("canonical", "collaborator-only")


def _short(text, n=300):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


# ------------------------------------------------------------------ inventory

def build_units(ctx):
    mcm, feats = ctx.mcm, ctx.features
    units = []
    for p in mcm.parts:
        if not mcm.is_unit(p):
            continue
        container = mcm.container_of(p)
        deps = mcm.dependency_types(p)
        calls = sorted({mcm.qn(mcm.by_id[t]) for t in mcm.calls.get(p["id"], []) if t != p["id"]})
        units.append({
            "part_id": p["id"],
            "qualified_name": mcm.qn(p),
            "name": mcm.ident(p, "name") or mcm.qn(p).split(".")[-1],
            "feature": feats.feature_of(mcm, p),
            "parent": mcm.qn(container) if container else None,
            "mcm_kind": p.get("kind") or "",
            "language": mcm.ident(p, "language") or "",
            "file_path": mcm.ident(p, "file_path") or "",
            "line_start": mcm.ident(p, "line_start"),
            "line_end": mcm.ident(p, "line_end"),
            "facts": {
                "cyclomatic_complexity": mcm.metric(p, "cyclomatic_complexity"),
                "loc": mcm.metric(p, "loc"),
                "dependency_types": deps,
                "calls": calls,
                "called_by_count": int(mcm.callers.get(p["id"], 0)),
            },
            "classification": None,
        })
    units.sort(key=lambda u: (u["qualified_name"], u["part_id"]))
    return units


def cmd_inventory(ctx, args):
    units = build_units(ctx)
    warnings = []
    if not ctx.features.exists:
        warnings.append({"code": "features_missing", "message": f"{ctx.rel(ctx.features_path)} not found; every unit has feature null"})
    old = read_json(ctx.inventory_path) if ctx.inventory_path.is_file() else None
    old_units = {u["part_id"]: u for u in (old or {}).get("units", [])}
    for u in units:
        prev = old_units.get(u["part_id"])
        if prev and prev.get("classification"):
            u["classification"] = prev["classification"]
    new_ids = {u["part_id"] for u in units}
    added = sorted(u["qualified_name"] for u in units if u["part_id"] not in old_units) if old else []
    removed = sorted(u["qualified_name"] for pid, u in old_units.items() if pid not in new_ids)
    doc = {"schema_version": SCHEMA_VERSION, "mcm_sha256": ctx.mcm.sha256, "units": units}
    errs = schema_lite.validate(doc, load_schema("inventory"))
    if errs:
        raise ToolError("internal error: inventory does not match its schema", 2, errors=errs[:10])
    write_json(ctx.inventory_path, doc)
    by_feature = Counter((u["feature"] or "(none)") for u in units)
    return {
        "ok": True, "written": ctx.rel(ctx.inventory_path), "units": len(units),
        "by_feature": dict(sorted(by_feature.items())),
        "unclassified": sum(1 for u in units if not u["classification"]),
        "mcm_changed": bool(old and old.get("mcm_sha256") != doc["mcm_sha256"]),
        "added": added[:100], "removed": removed[:100], "added_count": len(added), "removed_count": len(removed),
        "warnings": warnings,
    }, 0


# ------------------------------------------------------------------ classify

def cmd_classify(ctx, args):
    inv = ctx.inventory()
    raw = read_json(_abs(args.input) or ctx.root / args.input)
    items = raw.get("classifications") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        raise ToolError("the input must be a JSON list of {part_id, kind, testability, scope, reason}", 1)
    schema = load_schema("inventory")
    cls_schema = schema["$defs"]["unit"]["properties"]["classification"]
    known = {u["part_id"]: u for u in inv["units"]}
    errors, unknown, accepted = [], [], {}
    for i, item in enumerate(items):
        if not isinstance(item, dict) or "part_id" not in item:
            errors.append({"path": f"[{i}]", "message": "each entry needs a part_id"})
            continue
        pid = item["part_id"]
        if pid not in known:
            unknown.append(pid)
            continue
        body = {k: v for k, v in item.items() if k != "part_id"}
        errs = schema_lite.validate(body, cls_schema, schema)
        if errs:
            errors.extend({"path": f"[{i}] {pid} {e['path']}".strip(), "message": e["message"]} for e in errs)
            continue
        accepted[pid] = body
    if unknown or errors:
        return {"ok": False, "error": "classification refused; nothing was written", "unknown_part_ids": unknown,
                "errors": errors}, 1
    for u in inv["units"]:
        if u["part_id"] in accepted:
            u["classification"] = accepted[u["part_id"]]
    write_json(ctx.inventory_path, inv)
    cls = [u["classification"] for u in inv["units"] if u["classification"]]
    return {
        "ok": True, "applied": len(accepted), "classified": len(cls),
        "unclassified": len(inv["units"]) - len(cls),
        "by_scope": dict(Counter(c["scope"] for c in cls)), "by_kind": dict(Counter(c["kind"] for c in cls)),
        "by_testability": dict(Counter(c["testability"] for c in cls)),
    }, 0


def _abs(p):
    from pathlib import Path
    pp = Path(p)
    return pp if pp.is_absolute() else None


# ------------------------------------------------------------------ unit detail (units + evidence)

def unit_detail(ctx, unit, inv_units, with_code=True):
    mcm = ctx.mcm
    part = mcm.by_id.get(unit["part_id"])
    if part is None:
        raise ToolError(f"unit {unit['part_id']} is no longer in the MCM; run inventory", 1)
    sem = mcm.semantic(part)
    deps, raw = mcm.dependencies(part)
    callees = []
    for tid in mcm.calls.get(part["id"], [])[:60]:
        t = mcm.by_id[tid]
        if tid != part["id"]:
            callees.append({"qualified_name": mcm.qn(t), "intent": _short(mcm.cog(t, "intent"))})
    detail = {
        "part_id": unit["part_id"], "qualified_name": unit["qualified_name"], "name": unit["name"],
        "parent": unit.get("parent"), "mcm_kind": unit["mcm_kind"], "facts": unit["facts"],
        "classification": unit.get("classification"),
        "intent": mcm.cog(part, "intent"), "behavior": mcm.cog(part, "behavior"),
        "inputs": sem["inputs"], "outputs": sem["outputs"], "key_operations": sem["key_operations"],
        "dependencies": deps, "callees": callees[:30],
    }
    if raw:
        detail["dependencies_raw"] = raw
    if with_code:
        detail["code"] = mcm.code_for(part)
    return detail


def resolve_collaborators(ctx, detail, cap_lines=80):
    """For each outside call the MCM records for a unit (called_entity such as "Owner.Member"), find the unit it names
    in the MCM, even when that unit belongs to another feature, and return its description and code. Calls that
    cannot be matched are listed with matched=false so nobody has to guess that a collaborator was looked for."""
    mcm = ctx.mcm
    by_pair = {}
    for part in mcm.parts:
        parent = mcm.by_id.get(part.get("parent_id"))
        if parent is None:
            continue
        by_pair.setdefault((mcm.ident(parent, "name"), mcm.ident(part, "name")), []).append(part)
    out, seen = [], set()
    for dep in detail.get("dependencies") or []:
        called = str(dep.get("called_entity") or "").strip()
        if not called or called in seen:
            continue
        seen.add(called)
        owner, _, member = called.rpartition(".")
        owner = owner.rpartition(".")[2]
        hits = by_pair.get((owner, member)) or []
        entry = {"called_entity": called, "dependency_type": dep.get("dependency_type"), "matched": bool(hits),
                 "purpose": dep.get("purpose"), "data_contract": dep.get("data_contract")}
        if hits:
            hit = hits[0]
            code = mcm.code_for(hit)
            text = code.get("text") or ""
            lines = text.splitlines()
            entry.update({"qualified_name": mcm.qn(hit), "intent": mcm.cog(hit, "intent"),
                          "behavior": mcm.cog(hit, "behavior"),
                          "code": {"file_path": code.get("file_path"), "file_line_start": code.get("file_line_start"),
                                   "file_line_end": code.get("file_line_end"),
                                   "text": "\n".join(lines[:cap_lines]), "truncated": len(lines) > cap_lines}})
        out.append(entry)
    return out


def siblings(ctx, unit, inv_units, cap=25):
    out = []
    for u in inv_units:
        if u["part_id"] != unit["part_id"] and u.get("parent") == unit.get("parent") and unit.get("parent"):
            part = ctx.mcm.by_id.get(u["part_id"])
            out.append({"name": u["name"], "qualified_name": u["qualified_name"],
                        "intent": _short(ctx.mcm.cog(part, "intent") if part else "", 200)})
    return out[:cap]


# ------------------------------------------------------------------ units (read-only)

def cmd_units(ctx, args):
    inv = ctx.inventory()
    rows = [u for u in inv["units"] if u["feature"] == args.feature]
    if args.part_id:
        rows = [u for u in inv["units"] if u["part_id"] == args.part_id]
        if not rows:
            return {"ok": False, "error": f"no unit with part_id {args.part_id}"}, 1
    elif args.unclassified:
        rows = [u for u in rows if not u.get("classification")]
    out = [unit_detail(ctx, u, inv["units"]) for u in rows]
    if args.brief:
        # Smaller output for a first look: no numbered copy of the code, no siblings.
        for d in out:
            (d.get("code") or {}).pop("numbered", None)
    elif not args.part_id:
        for d, u in zip(out, rows):
            d["siblings_summary"] = siblings(ctx, u, inv["units"])
    return {"ok": True, "feature": args.feature, "count": len(out), "units": out}, 0


# ------------------------------------------------------------------ evidence

def cmd_evidence(ctx, args):
    fid = args.feature
    inv = ctx.inventory()
    rows = [u for u in inv["units"] if u["feature"] == fid]
    pending = [u["qualified_name"] for u in rows if not u.get("classification")]
    if pending:
        return {"ok": False, "error": "units are not classified yet; run the classifier first",
                "unclassified": pending}, 1
    chosen = [u for u in rows if u["classification"]["scope"] in SCOPES_FOR_TESTS]
    if not chosen:
        return {"ok": True, "feature": fid, "skipped": True, "written": None,
                "warnings": [{"code": "no_units_in_scope", "message": "no canonical or collaborator-only units in this feature"}]}, 0
    prefixes = case_prefixes(inv["units"])
    units, parents = [], {}
    for u in chosen:
        d = unit_detail(ctx, u, inv["units"])
        d["id_prefix"] = prefixes[u["part_id"]]
        d["collaborators"] = resolve_collaborators(ctx, d)
        d["siblings_summary"] = siblings(ctx, u, inv["units"])
        units.append(d)
        if u.get("parent") and u["parent"] not in parents:
            pp = ctx.mcm.by_qn.get(u["parent"])
            parents[u["parent"]] = {"qualified_name": u["parent"], "intent": _short(ctx.mcm.cog(pp, "intent") if pp else "", 500)}
    feat = ctx.features.by_id.get(fid, {})
    doc = {"schema_version": SCHEMA_VERSION, "feature": fid, "feature_name": feat.get("name"),
           "mcm_sha256": ctx.mcm.sha256, "units": units, "parent_classes": list(parents.values())}
    path = ctx.fpath(fid, "evidence.json")
    write_json(path, doc)
    missing_code = [d["qualified_name"] for d in units if not d["code"]["text"]]
    estimated = [d["qualified_name"] for d in units if d["code"]["basis"] in ("estimated", "unknown")]
    out = {"ok": True, "feature": fid, "written": ctx.rel(path), "units": len(units),
           "canonical": sum(1 for u in chosen if u["classification"]["scope"] == "canonical"),
           "collaborator_only": sum(1 for u in chosen if u["classification"]["scope"] == "collaborator-only"),
           "warnings": [{"code": "code_missing", "unit": q} for q in missing_code] +
                       [{"code": "code_lines_unverified", "unit": q,
                         "message": "file line numbers for this unit are estimated or unknown; cite code: lines only after checking them"}
                        for q in estimated if q not in missing_code]}
    return out, 0
