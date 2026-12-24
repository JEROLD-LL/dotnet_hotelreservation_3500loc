"""status, parity and review-pack."""

from __future__ import annotations

import json
import re
from collections import Counter

from ctc import ctc_hash, load_frozen
from facts_common import ToolError, now_iso, read_json_if, write_atomic, write_json
from tbs import tbs_hash


def _cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ").strip()


def _j(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


# ------------------------------------------------------------------ per-feature snapshot

def _results_summary(ctx, fid, side):
    doc = read_json_if(ctx.fpath(fid, f"results/{side}.json"))
    if not doc:
        return None
    c = Counter(r.get("status") for r in doc.get("results", []))
    return {"pass": c["pass"], "fail": c["fail"], "error": c["error"], "not_executable": c["not-executable"],
            "total": sum(c.values()),
            "by_status": {"fail": c["fail"], "error": c["error"], "not-executable": c["not-executable"]}}


def feature_snapshot(ctx, fid, inv_units):
    units = [u for u in inv_units if u["feature"] == fid]
    in_scope = [u for u in units if (u.get("classification") or {}).get("scope") == "canonical"]
    unclassified = [u for u in units if not u.get("classification")]
    ctc = read_json_if(ctx.fpath(fid, "ctc.json"))
    cases = [c for c in (ctc or {}).get("cases", []) if isinstance(c, dict)]
    if ctc is None:
        ctc_state = "none"
    elif ctc.get("mcm_sha256") != ctx.mcm.sha256:
        ctc_state = "stale"
    elif cases and all(c.get("status") == "approved" for c in cases):
        ctc_state = "approved"
    else:
        ctc_state = "draft"
    tbs = read_json_if(ctx.fpath(fid, "tbs.json"))
    frozen = load_frozen(ctx, fid)
    if tbs is None:
        tbs_state = "none"
    elif tbs.get("status") != "approved":
        tbs_state = "draft"
    elif tbs_hash(tbs.get("bindings", [])) != (tbs.get("approval") or {}).get("sha256") or \
            ("tbs_sha256" in frozen and tbs_hash(tbs.get("bindings", [])) != frozen["tbs_sha256"]):
        tbs_state = "unfrozen"
    else:
        tbs_state = "approved"
    gate = (read_json_if(ctx.fpath(fid, "gate.json")) or {}).get("latest")
    verdict = gate["verdict"] if gate else "none"
    if not units or (not in_scope and not unclassified):
        phase = "out-of-scope"
    elif unclassified:
        phase = "classify"
    elif ctc_state in ("none", "stale", "draft"):
        phase = "design-ctc"
    elif tbs_state != "approved":
        phase = "design-binding"
    elif verdict != "pass":
        phase = "modernize-and-gate"
    else:
        phase = "done"
    return {"id": fid, "units_in_scope": len(in_scope), "units_unclassified": len(unclassified),
            "ctc": {"state": ctc_state, "cases": len(cases), "approved": sum(1 for c in cases if c.get("status") == "approved")},
            "tbs": {"state": tbs_state}, "legacy": _results_summary(ctx, fid, "legacy"),
            "modern": _results_summary(ctx, fid, "modern"), "gate": {"verdict": verdict, "attempt": (gate or {}).get("attempt")},
            "phase": phase}


def cmd_status(ctx, args):
    inv = ctx.inventory()
    feats = ctx.features
    order = feats.order() if feats.exists else sorted({u["feature"] for u in inv["units"] if u["feature"]})
    rows = []
    for fid in order:
        row = feature_snapshot(ctx, fid, inv["units"])
        row["name"] = feats.by_id.get(fid, {}).get("name")
        row["depends_on"] = list(feats.by_id.get(fid, {}).get("depends_on") or [])
        rows.append(row)
    unfinished = {r["id"] for r in rows if r["phase"] not in ("done", "out-of-scope")}
    for r in rows:
        r["waiting_on"] = [d for d in r["depends_on"] if d in unfinished]
    nxt = next((r for r in rows if r["id"] in unfinished), None)
    return {"ok": True, "mcm_changed": inv.get("mcm_sha256") != ctx.mcm.sha256,
            "unclassified_units": sum(1 for u in inv["units"] if not u.get("classification")),
            "features": rows, "next": nxt["id"] if nxt else None, "next_phase": nxt["phase"] if nxt else None,
            "waiting_on": nxt["waiting_on"] if nxt else []}, 0


# ------------------------------------------------------------------ parity

def _frozen_state(ctx, fid):
    """intact / changed / n/a, from the same check the gate uses."""
    if not ctx.fpath(fid, "frozen.json").exists():
        return "n/a"
    from freeze import freeze_problems
    return "changed" if freeze_problems(ctx, fid) else "intact"


def cmd_parity(ctx, args):
    inv = ctx.inventory()
    feats = ctx.features
    order = feats.order() if feats.exists else sorted(p.name for p in ctx.specs.iterdir() if p.is_dir()) if ctx.specs.is_dir() else []
    rows = []
    for fid in order:
        ctc = read_json_if(ctx.fpath(fid, "ctc.json"))
        if ctc is None:
            continue
        cases = [c for c in ctc.get("cases", []) if isinstance(c, dict)]
        lv = Counter(((c.get("legacy_verification") or {}).get("status")) for c in cases)
        deltas = [c["behavior_delta"] for c in cases if c.get("behavior_delta")]
        supp = read_json_if(ctx.fpath(fid, "results/supplemental.json")) or {}
        gate = (read_json_if(ctx.fpath(fid, "gate.json")) or {}).get("latest")
        rows.append({
            "feature": fid, "name": feats.by_id.get(fid, {}).get("name"), "cases": len(cases),
            "approved": sum(1 for c in cases if c.get("status") == "approved"),
            "executed": lv["executed"], "specified": lv["specified"], "pending": lv["pending"],
            "legacy": _results_summary(ctx, fid, "legacy"), "modern": _results_summary(ctx, fid, "modern"),
            "deltas": {"total": len(deltas), "preserve": sum(1 for d in deltas if d.get("decision") == "preserve"),
                       "fix": sum(1 for d in deltas if d.get("decision") == "fix")},
            "gate": gate["verdict"] if gate else "not run",
            "frozen": _frozen_state(ctx, fid),
            "supplemental": ({"total": supp.get("total"), "passed": supp.get("passed")} if supp else None),
        })
    tot = {k: sum(r[k] for r in rows) for k in ("cases", "approved", "executed", "specified", "pending")}
    tot["deltas"] = sum(r["deltas"]["total"] for r in rows)
    ex_sp = tot["executed"] + tot["specified"]
    tot["executed_ratio"] = round(tot["executed"] / ex_sp, 3) if ex_sp else None
    doc = {"generated_at": now_iso(), "mcm_changed": inv.get("mcm_sha256") != ctx.mcm.sha256, "features": rows, "totals": tot}
    write_json(ctx.specs / "parity.json", doc)
    write_atomic(ctx.specs / "parity.md", _parity_md(doc))
    return {"ok": True, "written": [ctx.rel(ctx.specs / "parity.json"), ctx.rel(ctx.specs / "parity.md")],
            "totals": tot, "gates": dict(Counter(r["gate"] for r in rows)), "features": len(rows)}, 0


def _fmt(s):
    if not s:
        return "-"
    bad = {k: v for k, v in (s.get("by_status") or {}).items() if k != "pass" and v}
    extra = " (" + ", ".join(f"{v} {k}" for k, v in sorted(bad.items())) + ")" if bad else ""
    return f"{s['pass']}/{s['total']}{extra}"


def _parity_md(doc):
    t = doc["totals"]
    lines = ["# Unit test parity", "", f"_Generated {doc['generated_at']}._", "",
             "| Feature | Cases | Approved | Executed | Specified | Pending | Legacy pass | Modern pass | Deltas (preserve/fix) | Gate | Frozen files | Supplemental |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in doc["features"]:
        d = r["deltas"]
        supp = f"{r['supplemental']['passed']}/{r['supplemental']['total']}" if r["supplemental"] else "-"
        lines.append(f"| {r['feature']} | {r['cases']} | {r['approved']} | {r['executed']} | {r['specified']} | {r['pending']} | "
                     f"{_fmt(r['legacy'])} | {_fmt(r['modern'])} | {d['total']} ({d['preserve']}/{d['fix']}) | {r['gate']} | {r['frozen']} | {supp} |")
    share = "n/a" if not t["cases"] else f"{t['executed'] / t['cases']:.0%}"
    ratio = "n/a" if t["executed_ratio"] is None else f"{t['executed_ratio']:.0%}"
    lines += ["", f"**Totals:** {t['cases']} cases, {t['approved']} approved, {t['executed']} executed on legacy, "
              f"{t['specified']} specified only, {t['pending']} pending (not yet run); {t['deltas']} behavior deltas. "
              "Executed, specified and pending do not overlap.",
              f"**Proven on legacy:** {t['executed']} of {t['cases']} cases ({share}). "
              f"Among the cases whose legacy run is settled (executed or specified), {ratio} were executed.", ""]
    return "\n".join(lines)


# ------------------------------------------------------------------ review pack

BLOCKS = ("summary", "cases", "deltas", "binding")


def _marker(name, side):
    return f"<!-- generated:{name}:{side} -->"


def _given(case):
    g = case.get("given") or {}
    parts = []
    if g.get("inputs"):
        parts.append("inputs " + _j(g["inputs"]))
    if g.get("state"):
        parts.append("state: " + "; ".join(g["state"]))
    for col in g.get("collaborators") or []:
        if "fails_with" in col:
            f = col["fails_with"]
            parts.append(f"{col['role']}.{col['operation']} fails {f.get('kind')}" + (f" {_j(f['message'])}" if f.get("message") else ""))
        else:
            parts.append(f"{col['role']}.{col['operation']} → {_j(col.get('returns'))}")
    return "; ".join(parts) or "-"


def _then(case):
    t = case.get("then") or {}
    o = t.get("outcome") or {}
    s = o.get("kind", "?")
    if o.get("kind") == "success" and "value" in o:
        s += " " + _j(o["value"])
    if o.get("kind") == "failure":
        f = o.get("failure") or {}
        s += f" {f.get('kind')}" + (f" {_j(f['message'])}" if f.get("message") else "")
    for v in t.get("verifies") or []:
        s += f"; {v['effect']} {v['target']}" + (f" ×{v['times']}" if "times" in v else "")
    return s


def _legacy(case):
    lv = case.get("legacy_verification") or {}
    return lv.get("status", "?") + (f" ({lv['reason']})" if lv.get("reason") else "")


def _summary_block(cases, units, ctc):
    ex = sum(1 for c in cases if (c.get("legacy_verification") or {}).get("status") == "executed")
    sp = sum(1 for c in cases if (c.get("legacy_verification") or {}).get("status") == "specified")
    pe = len(cases) - ex - sp
    de = sum(1 for c in cases if c.get("behavior_delta"))
    lines = [f"{len(cases)} cases: {ex} executed, {sp} specified, {pe} pending; {de} with a behavior delta", "",
             "| Unit | Kind | Testability | Cases | Categories |", "|---|---|---|---|---|"]
    for qn, info in units.items():
        mine = [c for c in cases if (c.get("unit") or {}).get("qualified_name") == qn]
        cats = ", ".join(f"{k} ×{v}" for k, v in sorted(Counter(c.get("category") for c in mine).items())) or "-"
        lines.append(f"| {_cell(qn)} | {info.get('kind', '-')} | {info.get('testability', '-')} | {len(mine)} | {cats} |")
    qs = ctc.get("open_questions") or []
    if qs:
        lines += ["", "**Open questions**", ""] + [f"- {_cell(q['unit'])}: {_cell(q['question'])}" for q in qs]
    return "\n".join(lines)


def _cases_block(cases):
    by_unit = {}
    for c in cases:
        by_unit.setdefault((c.get("unit") or {}).get("qualified_name", "?"), []).append(c)
    if not by_unit:
        return "_No cases yet._"
    out = []
    for qn, mine in by_unit.items():
        out += [f"#### {qn}", "", "| id | title | category | given | then | legacy verification | evidence |", "|---|---|---|---|---|---|---|"]
        for c in mine:
            ev = "<br>".join(_cell(e.get("ref", "")) for e in c.get("source_evidence") or [])
            out.append(f"| {c.get('id')} | {_cell(c.get('title'))} | {c.get('category')} | {_cell(_given(c))} | {_cell(_then(c))} | "
                       f"{_cell(_legacy(c))} | {ev} |")
        out.append("")
    return "\n".join(out).rstrip()


def _deltas_block(cases):
    ds = [c for c in cases if c.get("behavior_delta")]
    if not ds:
        return "_No behavior deltas._"
    out = []
    for c in ds:
        d = c["behavior_delta"]
        out.append(f"- **{c.get('id')}** ({(c.get('unit') or {}).get('qualified_name')}): {d['description']} "
                   f"Decision: **{d['decision']}**. Rationale: {d['rationale']}")
    return "\n".join(out)


def _binding_block(tbs):
    if not tbs:
        return "_Not designed yet._"
    out = []
    for b in tbs.get("bindings", []):
        t, sig, om = b.get("target") or {}, b.get("signature") or {}, b.get("outcome_mapping") or {}
        name = ".".join(x for x in (t.get("module"), t.get("symbol"), t.get("member")) if x)
        params = ", ".join(f"{p['name']}: {p['type']}" for p in sig.get("params") or [])
        out.append(f"- `{(b.get('unit') or {}).get('qualified_name')}` → `{name}`")
        out.append(f"  - signature: ({params}) → {sig.get('returns')}" + (" (async)" if sig.get("async") else ""))
        mapping = [f"success: {om.get('success')}"] + [f"{k}: {v}" for k, v in (om.get("failure") or {}).items()]
        if "no-result" in om:
            mapping.append(f"no-result: {om['no-result']}")
        out.append("  - outcomes: " + "; ".join(mapping))
    return "\n".join(out) or "_No bindings._"


def cmd_review_pack(ctx, args):
    from ctc import load_ctc
    fid = args.feature
    ctc, _ = load_ctc(ctx, fid)
    cases = [c for c in ctc.get("cases", []) if isinstance(c, dict)]
    inv = ctx.inventory()
    units = {}
    for u in inv["units"]:
        if u["feature"] == fid and (u.get("classification") or {}).get("scope") == "canonical":
            units[u["qualified_name"]] = u["classification"]
    for c in cases:
        qn = (c.get("unit") or {}).get("qualified_name")
        if qn and qn not in units:
            u = next((x for x in inv["units"] if x["qualified_name"] == qn), None)
            units[qn] = (u or {}).get("classification") or {}
    tbs = read_json_if(ctx.fpath(fid, "tbs.json"))
    bodies = {"summary": _summary_block(cases, units, ctc), "cases": _cases_block(cases),
              "deltas": _deltas_block(cases), "binding": _binding_block(tbs)}
    path = ctx.fpath(fid, "review-pack.md")
    if path.is_file():
        text = path.read_text(encoding="utf-8")
        missing = [n for n in BLOCKS if _marker(n, "start") not in text or _marker(n, "end") not in text]
        if missing:
            return {"ok": False, "error": "the review pack is missing generated markers for: " + ", ".join(missing) +
                    "; restore them, or move the file away and run again (the Decisions needed section is only kept while the file exists)"}, 1
        for n, body in bodies.items():
            pat = re.compile(re.escape(_marker(n, "start")) + r".*?" + re.escape(_marker(n, "end")), re.S)
            text = pat.sub(lambda _m, n=n, body=body: f"{_marker(n, 'start')}\n{body}\n{_marker(n, 'end')}", text, count=1)
        first = False
    else:
        name = ctx.features.by_id.get(fid, {}).get("name") or ""
        blk = lambda n: f"{_marker(n, 'start')}\n{bodies[n]}\n{_marker(n, 'end')}"
        text = "\n".join([f"# Unit test review pack: {fid}" + (f" {name}" if name else ""), "",
                          "## Summary", "", blk("summary"), "", "## Cases", "", blk("cases"), "",
                          "## Behavior deltas", "", blk("deltas"), "", "## Target binding", "", blk("binding"), "",
                          "## Decisions needed", "", "<!-- agent: fill in -->", ""])
        first = True
    write_atomic(path, text)
    return {"ok": True, "feature": fid, "written": ctx.rel(path), "first_write": first, "cases": len(cases),
            "binding": "designed" if tbs else "not designed yet"}, 0
