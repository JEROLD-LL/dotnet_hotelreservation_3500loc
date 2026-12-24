"""Target Binding Spec: scaffold, check, approve."""

from __future__ import annotations

import re

import adapters
import schema_lite
from ctc import load_ctc, load_frozen, reapproval_refusal, record_freeze, save_frozen
from facts_common import ToolError, canonical_sha, load_schema, read_json_if, today, write_json

BASE_TYPES = {"string", "integer", "decimal", "boolean", "date", "datetime", "id", "bytes"}
TODO_RE = re.compile(r"\bTODO\b")


def tbs_hash(bindings):
    """Hash of the bindings, in unit order, so that reordering the array does not unfreeze it."""
    return canonical_sha(sorted(bindings, key=lambda b: str((b.get("unit") or {}).get("part_id"))))


def load_tbs(ctx, fid):
    path = ctx.fpath(fid, "tbs.json")
    doc = read_json_if(path)
    if doc is None:
        raise ToolError(f"{ctx.rel(path)} not found; run scaffold-tbs first", 1)
    return doc, path


def _split_top(text):
    parts, depth, cur = [], 0, []
    for ch in text:
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur).strip())
    return parts


def type_ok(t, records, allow_none=False):
    t = (t or "").strip()
    if not t:
        return False
    if t in BASE_TYPES or t in records or (allow_none and t == "none"):
        return True
    m = re.fullmatch(r"(list|optional)<(.+)>", t)
    if m:
        return type_ok(m.group(2), records)
    m = re.fullmatch(r"map<(.+)>", t)
    if m:
        parts = _split_top(m.group(1))
        return len(parts) == 2 and all(type_ok(p, records) for p in parts)
    return False


def case_units(cases):
    """Distinct units in case order: {part_id: qualified_name}."""
    out = {}
    for c in cases:
        u = c.get("unit") or {}
        out.setdefault(u.get("part_id"), u.get("qualified_name"))
    return out


# ------------------------------------------------------------------ scaffold

def cmd_scaffold_tbs(ctx, args):
    fid = args.feature
    manifest = adapters.require_manifest(ctx, args.adapter, "target")
    path = ctx.fpath(fid, "tbs.json")
    if path.exists() and not args.force:
        return {"ok": False, "error": f"{ctx.rel(path)} already exists; use --force to replace it"}, 1
    doc, _ = load_ctc(ctx, fid)
    cases = [c for c in doc.get("cases", []) if isinstance(c, dict)]
    approved = [c for c in cases if c.get("status") == "approved"]
    use, from_draft = (approved, False) if approved else (cases, True)
    if not use:
        return {"ok": False, "error": "there are no cases to bind"}, 1
    bindings = []
    for pid, qn in case_units(use).items():
        mine = [c for c in use if (c.get("unit") or {}).get("part_id") == pid]
        roles, kinds = {}, []
        for c in mine:
            for col in (c.get("given") or {}).get("collaborators") or []:
                roles.setdefault(col.get("role"), [])
                if col.get("operation") and col["operation"] not in roles[col["role"]]:
                    roles[col["role"]].append(col["operation"])
            out = ((c.get("then") or {}).get("outcome") or {})
            if out.get("kind") == "failure":
                kinds.append((out.get("failure") or {}).get("kind"))
            elif out.get("kind") == "no-result":
                kinds.append("no-result")
        mapping = {"success": "TODO"}
        failure = {k: "TODO" for k in dict.fromkeys(kinds) if k and k != "no-result"}
        if failure:
            mapping["failure"] = failure
        if "no-result" in kinds:
            mapping["no-result"] = "TODO"
        bindings.append({
            "unit": {"part_id": pid, "qualified_name": qn},
            "target": {"module": "TODO", "symbol": "TODO"},
            "signature": {"params": [], "returns": "TODO"},
            "outcome_mapping": mapping,
            "collaborators": [{"role": r, "contract": "TODO", "operations": ops} for r, ops in roles.items()],
        })
    tbs = {"schema_version": "1.0", "feature": fid, "target_adapter": manifest["name"], "status": "draft",
           "approval": None, "bindings": bindings}
    write_json(path, tbs)
    return {"ok": True, "written": ctx.rel(path), "bindings": len(bindings), "from_draft_cases": from_draft,
            "adapter": manifest["name"],
            "structure_rules": manifest.get("structure_rules") or []}, 0


# ------------------------------------------------------------------ check

def _err(code, message, **kw):
    d = {"code": code, "message": message}
    d.update(kw)
    return d


def _walk_strings(node, path=""):
    if isinstance(node, str):
        yield path, node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield from _walk_strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk_strings(v, f"{path}[{i}]")


def check_tbs(ctx, fid):
    tbs, _ = load_tbs(ctx, fid)
    ctc, _ = load_ctc(ctx, fid)
    errors, warnings = [], []
    for e in schema_lite.validate(tbs, load_schema("tbs")):
        errors.append(_err("schema", e["message"], path=e["path"]))
    bindings = [b for b in tbs.get("bindings", []) if isinstance(b, dict)] if isinstance(tbs.get("bindings"), list) else []
    for path, s in _walk_strings(tbs.get("bindings")):
        if TODO_RE.search(s):
            errors.append(_err("todo_left", "a TODO is still in the binding", path=f"bindings.{path}"))
    cases = [c for c in ctc.get("cases", []) if isinstance(c, dict)]
    approved = [c for c in cases if c.get("status") == "approved"]
    basis = approved or cases
    expected = case_units(basis)
    bound = {(b.get("unit") or {}).get("part_id"): b for b in bindings}
    for pid, qn in expected.items():
        if pid not in bound:
            errors.append(_err("binding_missing", f"unit {qn} has cases but no binding", unit=qn))
    for pid, b in bound.items():
        if pid not in {(c.get("unit") or {}).get("part_id") for c in cases}:
            warnings.append(_err("binding_orphan", f"binding for {(b.get('unit') or {}).get('qualified_name')} has no cases",
                                 unit=(b.get("unit") or {}).get("qualified_name")))
    for b in bindings:
        unit = b.get("unit") or {}
        recs = {r.get("name") for r in b.get("records") or [] if isinstance(r, dict)}
        sig = b.get("signature") if isinstance(b.get("signature"), dict) else {}
        types = [(f"{unit.get('qualified_name')} returns", sig.get("returns"), True)]
        types += [(f"{unit.get('qualified_name')} param {p.get('name')}", p.get("type"), False) for p in sig.get("params") or [] if isinstance(p, dict)]
        for r in b.get("records") or []:
            if isinstance(r, dict):
                types += [(f"record {r.get('name')}.{f.get('name')}", f.get("type"), False) for f in r.get("fields") or [] if isinstance(f, dict)]
        for where, t, allow_none in types:
            if isinstance(t, str) and not TODO_RE.search(t) and not type_ok(t, recs, allow_none):
                errors.append(_err("type_unknown", f"{where}: {t!r} is not a neutral type (use string, integer, decimal, boolean, date, "
                                   "datetime, id, bytes, list<T>, map<K,V>, optional<T>, or a record declared in this binding"
                                   + ("; none for no return value" if allow_none else "") + ")", unit=unit.get("qualified_name")))
        mine = [c for c in cases if (c.get("unit") or {}).get("part_id") == unit.get("part_id")]
        mapping = b.get("outcome_mapping") if isinstance(b.get("outcome_mapping"), dict) else {}
        for c in mine:
            out = (c.get("then") or {}).get("outcome") or {}
            if out.get("kind") == "failure":
                fk = (out.get("failure") or {}).get("kind")
                if fk and fk not in (mapping.get("failure") or {}):
                    errors.append(_err("outcome_uncovered", f"failure kind {fk!r} used by {c.get('id')} has no entry in outcome_mapping.failure",
                                       unit=unit.get("qualified_name"), case=c.get("id")))
            elif out.get("kind") == "no-result" and "no-result" not in mapping:
                errors.append(_err("outcome_uncovered", f"no-result used by {c.get('id')} has no entry in outcome_mapping",
                                   unit=unit.get("qualified_name"), case=c.get("id")))
        have = {col.get("role") for col in b.get("collaborators") or [] if isinstance(col, dict)}
        for c in mine:
            for col in (c.get("given") or {}).get("collaborators") or []:
                if col.get("role") not in have:
                    errors.append(_err("collaborator_uncovered", f"collaborator role {col.get('role')!r} used by {c.get('id')} is not in the binding",
                                       unit=unit.get("qualified_name"), case=c.get("id")))
                    have.add(col.get("role"))
    if tbs.get("status") == "approved":
        sha = (tbs.get("approval") or {}).get("sha256")
        if sha != tbs_hash(bindings):
            errors.append(_err("unfrozen", "the binding was changed after approval (hash differs); approve it again"))
    name = tbs.get("target_adapter")
    doc, errs = adapters.load_manifest(adapters.manifest_path(ctx, name or ""))
    if doc is None or errs or doc.get("role") != "target":
        errors.append(_err("adapter_mismatch", f"target_adapter {name!r} is not a valid target adapter manifest in {ctx.rel(ctx.config_dir)}"))
    return errors, warnings, {"bindings": len(bindings), "status": tbs.get("status")}


def cmd_check_tbs(ctx, args):
    errors, warnings, info = check_tbs(ctx, args.feature)
    return {"ok": not errors, "feature": args.feature, **info, "errors": errors, "warnings": warnings}, (1 if errors else 0)


# ------------------------------------------------------------------ approve

def cmd_approve_tbs(ctx, args):
    errors, warnings, info = check_tbs(ctx, args.feature)
    errors = [e for e in errors if e["code"] != "unfrozen"]
    if errors:
        return {"ok": False, "error": "check-tbs reports errors; nothing was approved", "errors": errors, "warnings": warnings}, 1
    tbs, path = load_tbs(ctx, args.feature)
    sha = tbs_hash(tbs["bindings"])
    frozen = load_frozen(ctx, args.feature)
    previous = frozen.get("tbs_sha256")
    if previous and previous != sha and not args.reapprove:
        return reapproval_refusal("the bindings", previous, sha)
    tbs["status"] = "approved"
    tbs["approval"] = {"by": args.by, "date": today(), "sha256": sha}
    write_json(path, tbs)
    frozen["tbs_sha256"] = sha
    if previous != sha:
        record_freeze(frozen, "tbs", "bindings", previous, sha, args.by, bool(previous))
    save_frozen(ctx, args.feature, frozen)
    return {"ok": True, "feature": args.feature, "tbs_sha256": sha, "bindings": len(tbs["bindings"]), "warnings": warnings}, 0
