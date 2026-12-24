"""seal-tests, freeze-check, check-results and gate."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import schema_lite
from ctc import ctc_hash, load_ctc, load_frozen, record_freeze, save_frozen
from facts_common import ToolError, load_schema, now_iso, read_json_if, sha256_file, write_json
from tbs import tbs_hash


def _err(code, message, **kw):
    d = {"code": code, "message": message}
    d.update(kw)
    return d


# ------------------------------------------------------------------ seal / freeze

def cmd_seal_tests(ctx, args):
    fid, side = args.feature, args.side
    frozen = load_frozen(ctx, fid)
    sealed = frozen.setdefault("tests", {}).setdefault(side, {})
    missing, outside, added, changed = [], [], [], []
    pending = {}
    for raw in args.path or []:
        p = Path(raw)
        full = (p if p.is_absolute() else ctx.root / p).resolve()
        try:
            rel = full.relative_to(ctx.root).as_posix()
        except ValueError:
            outside.append(raw)
            continue
        if not full.is_file():
            missing.append(rel)
            continue
        sha = sha256_file(full)
        if rel in sealed and sealed[rel] != sha and not args.reseal:
            changed.append(rel)
            continue
        pending[rel] = sha
        added.append(rel)
    if changed:
        return {"ok": False, "error": "these tests are already sealed with different content; nothing was sealed. Re-sealing replaces "
                "what the implementer must not change, so pass --reseal only when the user has asked for it.",
                "already_sealed_changed": changed}, 1
    if missing or outside or not added:
        return {"ok": False, "error": "nothing was sealed" if not added else "some paths could not be sealed; nothing was written",
                "missing": missing, "outside_root": outside}, 1
    for rel, sha in pending.items():
        if sealed.get(rel) != sha:
            record_freeze(frozen, f"tests:{side}", rel, sealed.get(rel), sha, "seal-tests", rel in sealed)
        sealed[rel] = sha
    save_frozen(ctx, fid, frozen)
    return {"ok": True, "feature": fid, "side": side, "sealed": added, "total_sealed": len(sealed)}, 0


def freeze_problems(ctx, fid):
    frozen = load_frozen(ctx, fid)
    problems = []
    if not frozen:
        return [_err("not_frozen", "nothing is frozen yet; approve the cases and the binding first")]
    ctc, _ = load_ctc(ctx, fid)
    if "ctc_sha256" not in frozen:
        problems.append(_err("ctc_not_frozen", "the cases were never approved"))
    elif ctc_hash(ctc.get("cases", [])) != frozen["ctc_sha256"]:
        problems.append(_err("ctc_changed", "the canonical cases changed after approval"))
    tbs = read_json_if(ctx.fpath(fid, "tbs.json"))
    if "tbs_sha256" not in frozen:
        problems.append(_err("tbs_not_frozen", "the binding was never approved"))
    elif tbs is None or tbs_hash(tbs.get("bindings", [])) != frozen["tbs_sha256"]:
        problems.append(_err("tbs_changed", "the binding changed after approval"))
    for side, files in (frozen.get("tests") or {}).items():
        for rel, sha in files.items():
            f = ctx.root / rel
            if not f.is_file():
                problems.append(_err(f"test_missing:{rel}", f"sealed {side} test file is missing", path=rel))
            elif sha256_file(f) != sha:
                problems.append(_err(f"test_changed:{rel}", f"sealed {side} test file changed", path=rel))
    return problems


def cmd_freeze_check(ctx, args):
    problems = freeze_problems(ctx, args.feature)
    return {"ok": not problems, "feature": args.feature, "problems": problems}, (1 if problems else 0)


# ------------------------------------------------------------------ results

def validate_results(ctx, fid, side):
    """Return (doc or None, errors, info). legacy: every case needs a result; modern: every approved case does."""
    path = ctx.fpath(fid, f"results/{side}.json")
    doc = read_json_if(path)
    if doc is None:
        return None, [_err("results_missing", f"{ctx.rel(path)} not found")], {}
    errors = [_err("schema", e["message"], path=e["path"]) for e in schema_lite.validate(doc, load_schema("result"))]
    if errors:
        return doc, errors, {}
    if doc["feature"] != fid:
        errors.append(_err("feature_mismatch", f"results are for feature {doc['feature']}"))
    if doc["side"] != side:
        errors.append(_err("side_mismatch", f"results are for side {doc['side']}"))
    ctc, _ = load_ctc(ctx, fid)
    cases = {c.get("id"): c for c in ctc.get("cases", []) if isinstance(c, dict)}
    expected = {i for i, c in cases.items() if side == "legacy" or c.get("status") == "approved"}
    got = Counter(r["ctc_id"] for r in doc["results"])
    for cid, n in got.items():
        if n > 1:
            errors.append(_err("duplicate_result", f"{cid} has {n} results", ctc_id=cid))
    unknown = sorted(set(got) - set(cases))
    missing = sorted(expected - set(got))
    if unknown:
        errors.append(_err("unknown_ids", "results for cases that do not exist: " + ", ".join(unknown), ids=unknown))
    if missing:
        errors.append(_err("missing_ids", "cases without a result: " + ", ".join(missing), ids=missing))
    info = {"counts": dict(Counter(r["status"] for r in doc["results"])),
            "failure_classes": dict(Counter(r.get("failure_class") or "unclassified" for r in doc["results"] if r["status"] in ("fail", "error"))),
            "build": doc.get("build"), "unknown_ids": unknown, "missing_ids": missing}
    return doc, errors, info


def cmd_check_results(ctx, args):
    doc, errors, info = validate_results(ctx, args.feature, args.side)
    return {"ok": not errors, "feature": args.feature, "side": args.side, **info, "errors": errors}, (1 if errors else 0)


# ------------------------------------------------------------------ gate

def cmd_gate(ctx, args):
    fid = args.feature
    ctc, _ = load_ctc(ctx, fid)
    approved = {c["id"]: c for c in ctc.get("cases", []) if isinstance(c, dict) and c.get("status") == "approved"}
    problems = []
    if not approved:
        problems.append(_err("no_approved_cases", "there are no approved cases to check"))
    doc, errors, info = validate_results(ctx, fid, "modern")
    problems += [e for e in errors if e["code"] != "unknown_ids"]
    freeze = freeze_problems(ctx, fid)
    problems += freeze
    results = {r["ctc_id"]: r for r in (doc or {}).get("results", [])} if doc and not any(e["code"] == "schema" for e in errors) else {}
    failing = {}
    counts = Counter()
    for cid in approved:
        r = results.get(cid)
        if r is None:
            counts["missing"] += 1
            failing.setdefault("missing", []).append(cid)
        elif r["status"] == "pass":
            counts["pass"] += 1
        else:
            counts[r["status"]] += 1
            failing.setdefault(r.get("failure_class") or r["status"], []).append(cid)
    build = (doc or {}).get("build")
    if build is not None and not build.get("ok"):
        problems.append(_err("build_failed", build.get("summary") or "the build failed"))
    passed = bool(approved) and not failing and not problems
    gpath = ctx.fpath(fid, "gate.json")
    gate = read_json_if(gpath) or {"feature": fid, "history": []}
    # The attempt number is counted from what gate.json recorded, never taken from the caller, so repeating
    # `gate --attempt 1` cannot postpone the escalation. --attempt, when given, is only a cross-check.
    attempt = len(gate["history"]) + 1
    if args.attempt is not None and int(args.attempt) != attempt:
        return {"ok": False, "error": f"this is attempt {attempt} (gate.json has {len(gate['history'])} recorded); "
                f"--attempt {args.attempt} does not match. Drop --attempt or pass {attempt}.", "attempt": attempt}, 1
    # When every failing case failed only because the tests could not run (no runtime, no tool), the code was never
    # exercised. That is not an attempt: it is recorded nowhere, never escalates, and is reported as blocked.
    blocked = bool(failing) and set(failing) == {"environment"}
    verdict = "pass" if passed else ("fail" if blocked else ("escalate" if attempt >= int(args.max_attempts) else "fail"))
    out = {"ok": passed, "feature": fid, "verdict": verdict, "attempt": attempt, "max_attempts": int(args.max_attempts),
           "approved_cases": len(approved), "counts": dict(counts),
           "failing_by_class": {k: sorted(v) for k, v in failing.items()}, "problems": problems}
    if blocked:
        out["blocked_by"] = "environment"
        out["attempt_recorded"] = False
        out["note"] = "the tests could not run, so nothing was tested; no attempt was recorded. Fix the environment and run again."
        return out, 1
    record = {"attempt": attempt, "verdict": verdict, "counts": dict(counts), "ran_at": now_iso()}
    gate["history"].append(record)
    gate["latest"] = record
    write_json(gpath, gate)
    out["attempt_recorded"] = True
    return out, (0 if passed else 1)
