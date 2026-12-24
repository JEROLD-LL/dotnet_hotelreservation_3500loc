"""legacy-prefix and build-legacy-ctc: the legacy-first path (`/unit-test-legacy`) without an MCM.

legacy-prefix    names the unit, picks its case id prefix (collision-aware, stable once chosen) and writes
                 <ID>/evidence.json with origin "legacy-tests". The renderer uses the prefix it prints.
build-legacy-ctc builds <ID>/ctc.json from the renderer's case-map.json and the runner's results/legacy.json.
                 The agents describe each test; ids, categories, outcome kinds and the legacy verification
                 status are decided here, so check-ctc, approve-ctc and the gate accept the file.
"""

from __future__ import annotations

import re
from pathlib import Path

from facts_common import ToolError, case_prefixes, now_iso, read_json, read_json_if, sha256_file, write_json

ORIGIN = "legacy-tests"
CATEGORIES = ("happy-path", "validation", "boundary", "error", "state-change", "invariant")
_THROWS = re.compile(r"throw|exception|error|fail", re.I)
_RULES = (  # first match wins; looked up in scenario + expected outcome
    ("validation", re.compile(r"null|nothing|empty|missing|invalid|blank", re.I)),
    ("error", re.compile(r"throw|exception|error", re.I)),
    ("boundary", re.compile(r"\bmax|\bmin|boundary|limit|zero|negative|overflow", re.I)),
    ("state-change", re.compile(r"state|change|update|reset", re.I)),
    ("invariant", re.compile(r"invariant", re.I)),
)
_FAILURE_KINDS = (
    ("not-found", re.compile(r"not found|no such|does not exist", re.I)),
    ("unauthorized", re.compile(r"unauthori|denied|forbid|permission", re.I)),
    ("conflict", re.compile(r"conflict|duplicate|already exists", re.I)),
    ("validation", re.compile(r"valid|requir|must|range|empty|blank|null|missing", re.I)),
)


def qualified_name(ctx, source_file):
    """Namespace.Path.Unit from the file's location below the legacy code root."""
    sf = str(source_file).replace("\\", "/")
    sf = sf[2:] if sf.startswith("./") else sf
    lr = ctx.rel(ctx.legacy_root)
    parts = sf.split("/")
    if lr not in (".", "") and sf.startswith(lr + "/"):
        parts = sf[len(lr) + 1:].split("/")
    elif len(parts) > 1:
        parts = parts[1:]
    unit = Path(parts[-1]).stem
    return ".".join(parts[:-1] + [unit]), unit


def _other_units(ctx, fid):
    out = []
    if ctx.specs.is_dir():
        for p in sorted(ctx.specs.glob("*/evidence.json")):
            if p.parent.name == fid:
                continue
            doc = read_json_if(p) or {}
            if doc.get("origin") == ORIGIN:
                out += [u for u in doc.get("units", []) if u.get("id_prefix")]
    return out


def choose_prefix(unit, others):
    """Prefix for *unit* among the legacy units that already have one. Existing prefixes never change."""
    used = {o["id_prefix"] for o in others if o["part_id"] != unit["part_id"]}
    prefix = case_prefixes([unit] + [{"part_id": o["part_id"], "name": o["name"], "parent": o.get("parent")} for o in others
                                      if o["part_id"] != unit["part_id"]])[unit["part_id"]]
    base, n = prefix, 1
    while prefix in used:
        n += 1
        prefix = f"{base}-V{n}"
    return prefix


def cmd_legacy_prefix(ctx, args):
    fid = args.feature
    src = Path(args.file)
    full = src if src.is_absolute() else ctx.root / src
    if not full.is_file():
        raise ToolError(f"source file not found: {args.file}", 1)
    qn, name = qualified_name(ctx, args.file)
    parent = qn.rsplit(".", 1)[0] if "." in qn else None
    path = ctx.fpath(fid, "evidence.json")
    old = read_json_if(path) or {}
    keep = next((u for u in old.get("units", []) if u.get("part_id") == qn and u.get("id_prefix")), None)
    unit = {"part_id": qn, "qualified_name": qn, "name": args.unit or name, "parent": parent,
            "source_file": ctx.rel(full), "classification": {"scope": "canonical"}}
    unit["id_prefix"] = keep["id_prefix"] if keep else choose_prefix(unit, _other_units(ctx, fid))
    doc = {"schema_version": "1.0", "feature": fid, "origin": ORIGIN, "mcm_sha256": sha256_file(full), "units": [unit]}
    write_json(path, doc)
    return {"ok": True, "feature": fid, "unit": qn, "id_prefix": unit["id_prefix"], "written": ctx.rel(path)}, 0


def infer_category(m):
    text = f"{m.get('scenario') or ''} {m.get('expected_outcome') or ''}"
    for name, rx in _RULES:
        if rx.search(text):
            return name
    return "happy-path"


def infer_outcome(m):
    expected = str(m.get("expected_outcome") or "")
    if _THROWS.search(expected):
        kind = next((k for k, rx in _FAILURE_KINDS if rx.search(f"{expected} {m.get('scenario') or ''}")), "unexpected")
        return {"kind": "failure", "failure": {"kind": kind}}
    if str(m.get("return_type") or "").strip().lower() in ("void", "sub", "none"):
        return {"kind": "no-result"}
    return {"kind": "success"}


def legacy_status(m, result):
    if m.get("isolatable") is False or m.get("skipped"):
        return {"status": "specified", "reason": m.get("reason") or "not isolatable: the unit cannot be run on its own"}
    if result is None:
        return {"status": "pending"}
    if result["status"] in ("pass", "fail"):
        return {"status": "executed"}
    return {"status": "specified", "reason": result.get("reason") or "the test could not be executed"}


def cmd_build_legacy_ctc(ctx, args):
    fid = args.feature
    ev = read_json_if(ctx.fpath(fid, "evidence.json"))
    if not ev or ev.get("origin") != ORIGIN or not ev.get("units"):
        return {"ok": False, "error": f"run legacy-prefix for {fid} first; it writes the evidence this command reads"}, 1
    unit = ev["units"][0]
    ut = ctx.legacy_root / "unit-tests"
    cmap = read_json_if(ut / "case-map.json")
    if cmap is None:
        return {"ok": False, "error": f"{ctx.rel(ut / 'case-map.json')} not found; run the renderer first"}, 1
    res = read_json_if(ctx.fpath(fid, "results/legacy.json")) or {}
    results = {r["ctc_id"]: r for r in res.get("results", []) if isinstance(r, dict) and "ctc_id" in r}
    maps = sorted(cmap.get("mappings", []), key=lambda m: (str(m.get("source_method")), str(m.get("test_method"))))
    prefix = unit["id_prefix"]
    wrong = [m.get("ctc_id") for m in maps if not re.fullmatch(re.escape(prefix) + r"-[0-9]{3}", str(m.get("ctc_id") or ""))]
    if wrong:
        return {"ok": False, "error": f"case ids must be {prefix}-NNN, as legacy-prefix reported; these are not: "
                + ", ".join(map(str, wrong)), "id_prefix": prefix}, 1
    ids = [m["ctc_id"] for m in maps]
    if len(set(ids)) != len(ids):
        return {"ok": False, "error": "case-map.json uses the same ctc_id twice"}, 1
    ref = f"code:{unit['source_file']}:1"
    cases = []
    for m in maps:
        title = str(m.get("description") or "").strip()
        if len(title) < 5:
            title = f"{m.get('source_method')}: {m.get('scenario') or m['ctc_id']}"
        cat = m.get("category") if m.get("category") in CATEGORIES else infer_category(m)
        cases.append({"id": m["ctc_id"], "unit": {"part_id": unit["part_id"], "qualified_name": unit["qualified_name"]},
                      "title": title, "category": cat, "given": {}, "then": {"outcome": infer_outcome(m)},
                      "legacy_verification": legacy_status(m, results.get(m["ctc_id"])),
                      "source_evidence": [{"ref": ref}], "status": "draft"})
    path = ctx.fpath(fid, "ctc.json")
    old = read_json_if(path)
    if old and any(c.get("status") == "approved" for c in old.get("cases", []) if isinstance(c, dict)):
        return {"ok": False, "error": f"{ctx.rel(path)} has approved cases; they are frozen and are not rebuilt"}, 1
    write_json(path, {"schema_version": "1.0", "feature": fid, "mcm_sha256": ev["mcm_sha256"], "cases": cases})
    count = {}
    for c in cases:
        count[c["legacy_verification"]["status"]] = count.get(c["legacy_verification"]["status"], 0) + 1
    return {"ok": True, "feature": fid, "written": ctx.rel(path), "cases": len(cases), "legacy_verification": count,
            "without_result": [c["id"] for c in cases if c["legacy_verification"]["status"] == "pending"]}, 0
