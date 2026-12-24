"""Canonical test cases: scaffold, assign-ids, check, approve, apply-legacy-results."""

from __future__ import annotations

import re

import schema_lite
from facts_common import (CASE_ID_RE, ToolError, canonical_dumps, canonical_sha, case_prefixes, load_schema, now_iso,
                          read_json, read_json_if, sha256_file, today, write_json)

NEGATIVE_WORDS = re.compile(
    r"valid|reject|error|fail|must |requir|not found|exception|exceed|limit|range|denied|unauthori|forbid|missing",
    re.I)
HASH_DROP = ("legacy_verification", "status", "approval")


def ctc_hash(cases):
    """Hash of what the cases say, not of where they are in review: status, approval and legacy verification are left out."""
    stripped = [{k: v for k, v in c.items() if k not in HASH_DROP} for c in cases]
    stripped.sort(key=lambda c: str(c.get("id")))
    return canonical_sha(stripped)


def load_ctc(ctx, fid):
    path = ctx.fpath(fid, "ctc.json")
    doc = read_json_if(path)
    if doc is None:
        raise ToolError(f"{ctx.rel(path)} not found; run scaffold-ctc first", 1)
    return doc, path


def load_frozen(ctx, fid):
    return read_json_if(ctx.fpath(fid, "frozen.json")) or {}


def record_freeze(frozen, kind, key, previous, sha, by, reapproved):
    """Append one entry to the freeze history in frozen.json (who froze what, replacing which hash, and when)."""
    frozen.setdefault("history", []).append({"kind": kind, "key": key, "previous": previous, "sha256": sha,
                                             "by": by, "at": now_iso(), "reapproved": reapproved})


def reapproval_refusal(what, previous, sha):
    """The refusal returned when something already frozen would be frozen again with different content."""
    return {"ok": False, "error": f"{what} are already frozen with a different hash; nothing was written. A changed freeze "
            "needs a person's decision: pass --reapprove only when the user has asked for the change.",
            "frozen_sha256": previous, "current_sha256": sha}, 1


def save_frozen(ctx, fid, frozen):
    frozen["updated_at"] = now_iso()
    write_json(ctx.fpath(fid, "frozen.json"), frozen)


# ------------------------------------------------------------------ scaffold / assign-ids

def cmd_scaffold_ctc(ctx, args):
    path = ctx.fpath(args.feature, "ctc.json")
    if path.exists() and not args.force:
        return {"ok": False, "error": f"{ctx.rel(path)} already exists; use --force to replace it"}, 1
    doc = {"schema_version": "1.0", "feature": args.feature, "mcm_sha256": ctx.mcm.sha256, "cases": []}
    write_json(path, doc)
    return {"ok": True, "written": ctx.rel(path)}, 0


def _prefix_map(ctx, fid):
    ev = read_json_if(ctx.fpath(fid, "evidence.json"))
    out = {u["part_id"]: u["id_prefix"] for u in (ev or {}).get("units", []) if u.get("id_prefix")}
    if ctx.inventory_path.is_file():
        inv = read_json(ctx.inventory_path)
        for pid, pre in case_prefixes(inv["units"]).items():
            out.setdefault(pid, pre)
    return out


def cmd_assign_ids(ctx, args):
    doc, path = load_ctc(ctx, args.feature)
    cases = doc.get("cases")
    if not isinstance(cases, list):
        return {"ok": False, "error": "ctc.json has no cases list"}, 1
    prefixes = _prefix_map(ctx, args.feature)
    highest = {}
    # Ids of removed cases stay reserved: a number is never handed out twice, even when the highest case was deleted.
    reserved = [x for x in (doc.get("retired_ids") or []) if isinstance(x, str)]
    for c in [{"id": x} for x in reserved] + [c for c in cases if isinstance(c, dict)]:
        cid = c.get("id") if isinstance(c, dict) else None
        if isinstance(cid, str):
            m = re.fullmatch(r"(CTC-[A-Z0-9][A-Z0-9-]*)-([0-9]{3})", cid)
            if m:
                highest[m.group(1)] = max(highest.get(m.group(1), 0), int(m.group(2)))
    assigned, unresolved = [], []
    for i, c in enumerate(cases):
        if not isinstance(c, dict):
            continue
        cid = c.get("id")
        if isinstance(cid, str) and cid.strip() and cid.strip().upper() != "TBD":
            continue
        pid = (c.get("unit") or {}).get("part_id") if isinstance(c.get("unit"), dict) else None
        prefix = prefixes.get(pid)
        if not prefix:
            unresolved.append({"index": i, "title": c.get("title"), "part_id": pid,
                               "reason": "the unit has no known case id prefix (not in evidence.json or the inventory)"})
            continue
        highest[prefix] = highest.get(prefix, 0) + 1
        if highest[prefix] > 999:
            unresolved.append({"index": i, "title": c.get("title"), "part_id": pid, "reason": "more than 999 cases for one unit"})
            continue
        c["id"] = f"{prefix}-{highest[prefix]:03d}"
        assigned.append({"index": i, "id": c["id"], "title": c.get("title")})
    if assigned:
        write_json(path, doc)
    return {"ok": not unresolved, "feature": args.feature, "assigned": assigned, "unresolved": unresolved}, (1 if unresolved else 0)


# ------------------------------------------------------------------ check

def _err(code, message, **kw):
    d = {"code": code, "message": message}
    d.update(kw)
    return d


def _parse_code_ref(ref):
    m = re.fullmatch(r"code:([^\s:]+):([0-9]+)(?:-([0-9]+))?", ref)
    if not m:
        return None
    a = int(m.group(2))
    b = int(m.group(3)) if m.group(3) else a
    return m.group(1), a, b


def _legacy_lines(ctx, rel):
    for base in (ctx.root, ctx.legacy_root):
        f = base / rel
        if f.is_file():
            return len(f.read_text(encoding="utf-8", errors="replace").splitlines())
    return None


def check_ctc(ctx, fid):
    """Return (errors, warnings, info). Reads ctc.json, evidence.json and the MCM; writes nothing."""
    doc, _ = load_ctc(ctx, fid)
    errors, warnings = [], []
    for e in schema_lite.validate(doc, load_schema("ctc")):
        errors.append(_err("schema", e["message"], path=e["path"]))
    cases = doc.get("cases") if isinstance(doc, dict) and isinstance(doc.get("cases"), list) else []
    cases = [c for c in cases if isinstance(c, dict)]
    ev = read_json_if(ctx.fpath(fid, "evidence.json"))
    # Legacy-first features (`/unit-test-legacy`) have no MCM: their evidence says so, and the cases are tied to the
    # hash of the source file instead. Everything else is checked as before.
    legacy = isinstance(ev, dict) and ev.get("origin") == "legacy-tests"
    mcm = None if legacy else ctx.mcm
    if legacy:
        src = [ctx.root / u["source_file"] for u in ev.get("units", []) if u.get("source_file")]
        current = sha256_file(src[0]) if src and src[0].is_file() else None
        if isinstance(doc, dict) and doc.get("mcm_sha256") != current:
            errors.append(_err("stale", "the legacy source file changed since the cases were built; run the legacy flow again"))
    elif isinstance(doc, dict) and doc.get("mcm_sha256") != mcm.sha256:
        errors.append(_err("stale", "the cases were designed from a different MCM; redesign or re-verify them"))
    ev_units = {u["part_id"]: u for u in (ev or {}).get("units", [])}
    if ev is None:
        errors.append(_err("evidence_missing", f"{ctx.rel(ctx.fpath(fid, 'evidence.json'))} not found; run evidence first"))

    seen = {}
    dup_keys = {}
    for i, c in enumerate(cases):
        cid = c.get("id")
        where = {"case": cid if isinstance(cid, str) else f"[{i}]"}
        if isinstance(cid, str):
            seen.setdefault(cid, []).append(i)
        unit = c.get("unit") if isinstance(c.get("unit"), dict) else {}
        pid = unit.get("part_id")
        if ev is not None:
            if pid not in ev_units:
                errors.append(_err("unit_unknown", f"unit {pid!r} is not in evidence.json for this feature", **where))
            elif isinstance(cid, str):
                prefix = ev_units[pid].get("id_prefix") or ""
                if not re.fullmatch(re.escape(prefix) + r"-[0-9]{3}", cid):
                    errors.append(_err("id_unit_mismatch", f"id {cid} does not start with {prefix}- for unit {unit.get('qualified_name')}", **where))
        if isinstance(cid, str) and not CASE_ID_RE.match(cid):
            pass  # the schema already reported it
        then = c.get("then") if isinstance(c.get("then"), dict) else {}
        outcome = then.get("outcome") if isinstance(then.get("outcome"), dict) else {}
        kind = outcome.get("kind")
        if kind == "failure" and not isinstance(outcome.get("failure"), dict):
            errors.append(_err("outcome_failure_missing", "outcome kind is failure but no failure object is given", **where))
        if kind != "failure" and "failure" in outcome:
            errors.append(_err("failure_message_misuse", "a failure object (with its message) is only allowed when the outcome kind is failure; "
                               "use collaborators.fails_with for failures of collaborators", **where))
        lv = c.get("legacy_verification") if isinstance(c.get("legacy_verification"), dict) else {}
        if lv.get("status") == "specified" and not str(lv.get("reason") or "").strip():
            errors.append(_err("specified_without_reason", "legacy_verification is specified but gives no reason", **where))
        if c.get("status") == "approved" and not c.get("approval"):
            errors.append(_err("approved_without_approval", "status is approved but there is no approval record", **where))
        delta = c.get("behavior_delta")
        if isinstance(delta, dict) and delta.get("decision") == "fix" and not str(delta.get("rationale") or "").strip():
            errors.append(_err("delta_fix_without_rationale", "behavior_delta decision is fix but the rationale is empty", **where))
        for ev_item in c.get("source_evidence") or []:
            ref = ev_item.get("ref") if isinstance(ev_item, dict) else None
            if not isinstance(ref, str):
                continue
            if ref.startswith("mcm:"):
                if mcm is None or not mcm.knows(ref[4:]):
                    errors.append(_err("evidence_ref_unresolved", f"{ref} is not in the MCM", **where))
            elif ref.startswith("code:"):
                parsed = _parse_code_ref(ref)
                if parsed is None:
                    continue
                rel, a, b = parsed
                n = _legacy_lines(ctx, rel) if legacy else mcm.line_count(rel)
                if n is None:
                    errors.append(_err("evidence_ref_unresolved", f"{ref}: file {rel} not found under the legacy code", **where))
                elif not (1 <= a <= b <= n):
                    errors.append(_err("evidence_ref_unresolved", f"{ref}: lines must satisfy 1 <= start <= end <= {n}", **where))
        key = canonical_dumps([pid, (c.get("given") or {}), then])
        dup_keys.setdefault(key, []).append(where["case"])

    for cid, idxs in seen.items():
        if len(idxs) > 1:
            errors.append(_err("duplicate_id", f"id {cid} is used {len(idxs)} times", case=cid))
    retired = {x for x in (doc.get("retired_ids") or []) if isinstance(x, str)}
    for cid in seen:
        if cid in retired:
            errors.append(_err("retired_id_reused", f"id {cid} belongs to a case that was removed and must not be reused", case=cid))
    for key, ids in dup_keys.items():
        if len(ids) > 1:
            warnings.append(_err("duplicate_case", f"cases {', '.join(map(str, ids))} have the same unit, given and then"))
    covered = {(c.get("unit") or {}).get("part_id"): [] for c in cases if isinstance(c.get("unit"), dict)}
    for c in cases:
        if isinstance(c.get("unit"), dict):
            covered[c["unit"].get("part_id")].append(c.get("category"))
    for pid, u in ev_units.items():
        scope = (u.get("classification") or {}).get("scope")
        if scope == "canonical" and pid not in covered:
            warnings.append(_err("unit_uncovered", f"canonical unit {u['qualified_name']} has no case", unit=u["qualified_name"]))
        elif pid in covered:
            text = " ".join([str(u.get("behavior") or ""), str(u.get("intent") or "")] + [str(x) for x in u.get("key_operations") or []])
            if NEGATIVE_WORDS.search(text) and not ({"validation", "error", "boundary"} & set(covered[pid])):
                warnings.append(_err("no_negative_case", f"the evidence for {u['qualified_name']} talks about validation or failure, "
                                     "but no validation, error or boundary case covers it", unit=u["qualified_name"]))
    info = {"cases": len(cases), "approved": sum(1 for c in cases if c.get("status") == "approved"),
            "open_questions": len(doc.get("open_questions") or []) if isinstance(doc, dict) else 0}
    return errors, warnings, info


def cmd_check_ctc(ctx, args):
    errors, warnings, info = check_ctc(ctx, args.feature)
    out = {"ok": not errors, "feature": args.feature, **info, "errors": errors, "warnings": warnings}
    return out, (1 if errors else 0)


# ------------------------------------------------------------------ approve

def cmd_approve_ctc(ctx, args):
    errors, warnings, info = check_ctc(ctx, args.feature)
    if errors:
        return {"ok": False, "error": "check-ctc reports errors; nothing was approved", "errors": errors, "warnings": warnings}, 1
    doc, path = load_ctc(ctx, args.feature)
    if not doc["cases"]:
        return {"ok": False, "error": "there are no cases to approve"}, 1
    pending = [q["question"] for q in doc.get("open_questions") or []]
    date = args.date or today()
    n = 0
    for c in doc["cases"]:
        if c["status"] == "draft":
            c["status"] = "approved"
            c["approval"] = {"by": args.by, "date": date}
            n += 1
    frozen = load_frozen(ctx, args.feature)
    previous, sha = frozen.get("ctc_sha256"), ctc_hash(doc["cases"])
    if previous and previous != sha and not args.reapprove:
        return reapproval_refusal("the canonical cases", previous, sha)
    write_json(path, doc)
    frozen["ctc_sha256"] = sha
    if previous != sha:
        record_freeze(frozen, "ctc", "cases", previous, sha, args.by, bool(previous))
    save_frozen(ctx, args.feature, frozen)
    return {"ok": True, "feature": args.feature, "approved_now": n, "approved_total": len(doc["cases"]),
            "ctc_sha256": frozen["ctc_sha256"], "open_questions_left": pending, "warnings": warnings}, 0


# ------------------------------------------------------------------ legacy results

def cmd_apply_legacy_results(ctx, args):
    fid = args.feature
    rpath = ctx.fpath(fid, "results/legacy.json")
    res = read_json_if(rpath)
    if res is None:
        return {"ok": False, "error": f"{ctx.rel(rpath)} not found"}, 1
    errs = schema_lite.validate(res, load_schema("result"))
    if errs:
        return {"ok": False, "error": "legacy results do not match the result schema", "errors": [
            {"code": "schema", **e} for e in errs]}, 1
    if res["feature"] != fid or res["side"] != "legacy":
        return {"ok": False, "error": f"results are for feature {res['feature']} side {res['side']}, expected {fid} legacy"}, 1
    doc, path = load_ctc(ctx, fid)
    by_id = {c.get("id"): c for c in doc.get("cases", []) if isinstance(c, dict)}
    unknown, mismatch, executed, specified, not_run, build_errors = [], [], [], [], [], []
    for r in res["results"]:
        c = by_id.get(r["ctc_id"])
        if c is None:
            unknown.append(r["ctc_id"])
        elif r["status"] == "pass":
            c["legacy_verification"] = {"status": "executed"}
            executed.append(r["ctc_id"])
        elif r["status"] == "not-executable":
            c["legacy_verification"] = {"status": "specified", "reason": r.get("reason") or "not executable in isolation"}
            specified.append(r["ctc_id"])
        else:
            item = {"ctc_id": r["ctc_id"], "status": r["status"], "failure_class": r.get("failure_class"),
                    "reason": r.get("reason")}
            # A run that never happened, or code that did not build, says nothing about the case or the legacy
            # behavior, so it must not be mistaken for a mismatch. The case stays as it was.
            if r.get("failure_class") == "environment":
                not_run.append(item)
            elif r.get("failure_class") == "build-error":
                build_errors.append(item)
            else:
                mismatch.append(item)
    write_json(path, doc)
    problems = bool(mismatch or unknown or not_run or build_errors)
    out = {"ok": not problems, "feature": fid, "executed": len(executed), "specified": len(specified),
           "legacy_mismatch": mismatch, "not_run": not_run, "build_errors": build_errors, "unknown_ids": unknown}
    if not_run:
        out["error"] = (f"{len(not_run)} case(s) could not be run (environment); they are unchanged. "
                        "This is a tooling problem, not a mismatch. First reason: " + str(not_run[0].get("reason")))
    elif build_errors:
        out["error"] = f"{len(build_errors)} case(s) did not build; they are unchanged. Fix the test or harness, not the case."
    return out, (1 if problems else 0)
