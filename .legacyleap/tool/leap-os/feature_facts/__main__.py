"""feature_facts — MCM + UI snapshots -> evidence for one feature spec.

Run from the project root (prefix: python3 -B .legacyleap/tool/leap-os/feature_facts):

  features                 write scan_assessment_reports/features/features.json (pointers only), snapshot-map.json,
                           and features-roadmap.md, and refresh the generated section of scan_assessment_reports/features/README.md.
  screens                  per screen: feature, intents, navigation, mapped images (for mapping snapshots)
  status                   spec status per feature, the next feature to write; refreshes README.md
  evaluate                 rule-based checks of features.json against the MCM (read-only; findings with evidence:
                           coverage, dependency evidence, cohesion, split siblings, naming, layering, operations, effort, snapshots)
  review                   grouping review queue (low-confidence memberships, hub objects, large features,
                           related standalones, auth matches to confirm, name clashes, stale overrides)
  evidence --feature ID    write leap-os/specs/features/<ID>/evidence.json (text resolved from the MCM)
  scaffold --feature ID    write the <ID>/<ID>.md skeleton from evidence.json (--force to replace,
                           --sync to refresh only the generated snapshot / API / contract / evidence blocks)
                           Also co-generates <ID>.openapi.json alongside the spec.
  openapi  --feature ID    write <ID>/<ID>.openapi.json (OpenAPI 3.0.3) from evidence.json without
                           touching the spec (safe to run at any time)
  check    --feature ID    mechanical checks of <ID>/<ID>.md against its evidence.json (writes nothing)

Options: --root DIR, --mcm PATH, --profile NAME, --snapshot-folder DIR,
         --features-dir DIR (default scan_assessment_reports/features; index files only),
         --specs-dir DIR (default leap-os/specs/features; evidence/spec/openapi files).
Neo4j backend (primary when NEO4J_PROJECT_ID is set, falls back to --mcm JSON on failure; `features` refuses
to replace a features.json built from Neo4j with the JSON MCM unless --allow-json-fallback; --no-fallback
never falls back; every summary prints mcm_source and neo4j_fallback):
  NEO4J_PROJECT_ID env var or --neo4j-project-id UUID   triggers Neo4j path
  NEO4J_URI / --neo4j-uri                                default bolt://localhost:7687
  NEO4J_USERNAME / --neo4j-user                          default neo4j
  NEO4J_PASSWORD (preferred) / --neo4j-password (visible in ps; warns)
  NEO4J_DATABASE / --neo4j-database                      default neo4j
Every command prints one JSON object. Exit codes: 0 ok, 1 check failed or action needed, 2 error.
The project data and images are only read. See README.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import board  # noqa: E402
import evaluate as _evaluate  # noqa: E402
import facts  # noqa: E402
import features  # noqa: E402
import openapi as _openapi  # noqa: E402
import overrides  # noqa: E402
import roadmap  # noqa: E402
import scaffold  # noqa: E402
import snapmap  # noqa: E402
import verify  # noqa: E402
from mcm import MCM, MCMError  # noqa: E402

DEFAULT_MCM = "scan_assessment_reports/meta_cognitive_model.json"
DEFAULT_FEATURES_DIR = "scan_assessment_reports/features"
DEFAULT_SPECS_DIR = "leap-os/specs/features"
ROADMAP_NAME = "features-roadmap.md"
NEO4J_CACHE_NAME = ".neo4j-mcm-cache.json"
DEFAULT_NEO4J_CACHE_TTL = 3600


def emit(obj, code=0):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=1) + "\n")
    sys.exit(code)


def _write_atomic(path: Path, text: str, mode: int | None = None) -> None:
    """Write *text* to *path* atomically: write a sibling .tmp file, then os.replace().

    Guarantees the target is never left in a partially-written state if the
    process is interrupted (Ctrl-C, disk-full, power loss, network share drop).
    With *mode* (e.g. 0o600) the file is created with exactly those permissions,
    whatever the umask, and is never readable by others at any point.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        if mode is None:
            tmp.write_text(text, encoding="utf-8")
        else:
            tmp.unlink(missing_ok=True)  # a leftover .tmp could carry wider permissions
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                if hasattr(os, "fchmod"):
                    os.fchmod(fh.fileno(), mode)  # the umask may have narrowed or widened it
                fh.write(text)
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def write(path: Path, doc):
    _write_atomic(path, json.dumps(doc, ensure_ascii=False, indent=1) + "\n")


def _load_json(args, root):
    """Load MCM from a JSON file (original path, unchanged)."""
    path = Path(args.mcm) if Path(args.mcm).is_absolute() else root / args.mcm
    if not path.is_file():
        emit({"ok": False, "error": f"MCM not found: {args.mcm}"}, 2)
    try:
        mcm = MCM(path, args.profile)
    except MCMError as exc:
        emit({"ok": False, "error": str(exc)}, 2)
    rel = str(path.relative_to(root)) if path.is_relative_to(root) else str(path)
    return mcm, rel


def _neo4j_cache_ttl(args):
    """Seconds a Neo4j snapshot stays valid (0 turns the cache off)."""
    value = getattr(args, "neo4j_cache_ttl", None)
    if value is None:
        value = os.getenv("NEO4J_CACHE_TTL")
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return DEFAULT_NEO4J_CACHE_TTL


def _read_neo4j_cache(path, key, ttl):
    """(raw, age in seconds) from the snapshot file, or None when it is missing, expired, unreadable or for another source."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        age = time.time() - float(doc["cached_at"])
        if doc["key"] == key and 0 <= age <= ttl:
            return doc["raw"], age
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


GITIGNORE_HEADER = "# feature_facts: local Neo4j snapshot (the full MCM); never commit it"


def _ensure_gitignored(directory: Path, names) -> None:
    """Add *names* to ``directory/.gitignore`` (created if missing), keeping every line already there.

    The Neo4j snapshot holds the whole MCM (intent, behaviour and file path of every part), so it must not be
    committed by accident in a project repo. Failure only warns: the cache itself is still written with 0600.
    """
    path = directory / ".gitignore"
    try:
        existing = path.read_text(encoding="utf-8") if path.is_file() else ""
        present = {line.strip() for line in existing.splitlines()}
        missing = [n for n in names if n not in present]
        if not missing:
            return
        lines = ([] if not existing else [existing.rstrip("\n"), ""]) + \
            ([GITIGNORE_HEADER] if GITIGNORE_HEADER not in present else []) + missing
        _write_atomic(path, "\n".join(lines) + "\n")
    except OSError as exc:
        print(f"[feature_facts] could not add the Neo4j snapshot cache to {path} ({exc}); "
              "keep it out of version control yourself", file=sys.stderr)


def _write_neo4j_cache(path, key, raw):
    _ensure_gitignored(path.parent, [path.name, path.name + ".tmp"])
    try:
        _write_atomic(path, json.dumps({"key": key, "cached_at": time.time(), "raw": raw},
                                      ensure_ascii=False, default=str), mode=0o600)
    except (OSError, TypeError, ValueError) as exc:
        print(f"[feature_facts] could not write the Neo4j snapshot cache ({exc})", file=sys.stderr)


def _load_neo4j(args, project_id, root):
    """(mcm, rel) from Neo4j, or None when it cannot be read and the JSON fallback is allowed.

    `features` (/feature-identify) always reads Neo4j and rewrites the snapshot file in the features dir; every
    other command reuses that snapshot until its TTL runs out, then reads Neo4j again and refreshes it.
    """
    uri  = getattr(args, "neo4j_uri", None)      or os.getenv("NEO4J_URI",      "bolt://localhost:7687")
    user = getattr(args, "neo4j_user", None)     or os.getenv("NEO4J_USERNAME", "neo4j")
    pw   = getattr(args, "neo4j_password", None) or os.getenv("NEO4J_PASSWORD", "")
    db   = getattr(args, "neo4j_database", None) or os.getenv("NEO4J_DATABASE", "neo4j")
    rel = f"neo4j://{uri}/{db}?project={project_id}"
    key = {"project": project_id, "uri": uri, "database": db}
    ttl = _neo4j_cache_ttl(args)
    cache = root / args.features_dir / NEO4J_CACHE_NAME
    if ttl and getattr(args, "command", None) != "features":
        hit = _read_neo4j_cache(cache, key, ttl)
        if hit:
            try:
                mcm = MCM.from_dict(hit[0], args.profile)
            except MCMError:
                mcm = None
            if mcm:
                print(f"[feature_facts] using the Neo4j snapshot cached {int(hit[1])}s ago "
                      f"(valid for {ttl}s; `features` refreshes it).", file=sys.stderr)
                return mcm, rel
    if getattr(args, "neo4j_password", None):
        print("[feature_facts] warning: --neo4j-password puts the password in the process list (ps), "
              "where other local users can read it. Prefer NEO4J_PASSWORD.", file=sys.stderr)
    try:
        from neo4j_mcm import load as _neo4j_load  # noqa: PLC0415
        mcm = _neo4j_load(project_id, uri, (user, pw), db, args.profile)
    except Exception as exc:  # noqa: BLE001
        if args.no_fallback:
            emit({"ok": False, "error": f"Neo4j unavailable ({exc}) and --no-fallback is set"}, 2)
        built_from = _index_source(args, root) if getattr(args, "command", None) == "features" else None
        if str(built_from).startswith("neo4j://") and not getattr(args, "allow_json_fallback", False):
            emit({"ok": False, "error": f"Neo4j unavailable ({exc}), and features.json was built from Neo4j "
                                        f"({built_from}). Rebuilding it from the JSON MCM would replace it with a "
                                        "different grouping and make specs written meanwhile stale once Neo4j is back. "
                                        "Restore the Neo4j connection and run `features` again, or pass "
                                        "--allow-json-fallback to rebuild from the JSON MCM on purpose"}, 2)
        args.neo4j_fallback = str(exc)
        print(f"[feature_facts] Neo4j unavailable ({exc}); falling back to JSON backend.", file=sys.stderr)
        return None
    raw = getattr(mcm, "raw", None)
    if ttl and raw:
        _write_neo4j_cache(cache, key, raw)
    return mcm, rel


def load(args, root):
    """The MCM from Neo4j when NEO4J_PROJECT_ID is set (JSON file otherwise or on failure), then grouped."""
    project_id = getattr(args, "neo4j_project_id", None) or os.getenv("NEO4J_PROJECT_ID")
    neo4j = _load_neo4j(args, project_id, root) if project_id else None
    mcm, rel = neo4j or _load_json(args, root)
    feats, broken = features.group(mcm, _overrides(args, root))
    return mcm, feats, broken, rel


def _overrides(args, root):
    """feature-overrides.json from the features dir ({} when absent); its digest goes into features.json."""
    try:
        doc = overrides.load(root / args.features_dir)
    except overrides.OverridesError as exc:
        emit({"ok": False, "error": str(exc)}, 2)
    args.overrides_sha256 = hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest() if doc else None
    return doc


def _index_source(args, root):
    """The mcm_path recorded in the existing features.json, or None when it is absent or unreadable."""
    try:
        doc = json.loads((root / args.features_dir / "features.json").read_text(encoding="utf-8"))
        return doc.get("mcm_path")
    except (OSError, ValueError, AttributeError):
        return None


def _source_fields(args, rel):
    """Which data source a command used, so agents can see a fallback in the JSON it prints."""
    return {"mcm_source": rel, "neo4j_fallback": getattr(args, "neo4j_fallback", None)}


def _fallback_note(args):
    reason = getattr(args, "neo4j_fallback", None)
    return f" (Neo4j was unavailable this run: {reason}; the JSON MCM was read instead)" if reason else ""


def _require_same_mcm(index, mcm, rel, args):
    # Checked first: a JSON MCM that did not change keeps its SHA, so only the version shows the file is old.
    if index.get("schema_version") != facts.SCHEMA_VERSION:
        emit({"ok": False, "error": f"features.json is from an older tool version (schema "
                                    f"{index.get('schema_version')}, now {facts.SCHEMA_VERSION}); "
                                    "run `features` again"}, 1)
    if index.get("mcm_sha256") != mcm.sha256:
        emit({"ok": False, "error": f"features.json was built from a different MCM (built from "
                                    f"{index.get('mcm_path')}, now {rel}){_fallback_note(args)}; "
                                    "run `features` again"}, 1)


def snaps(args, root, mcm):
    out = root / args.features_dir
    try:
        folder = snapmap.resolve_folder(root, args.snapshot_folder)
        doc = snapmap.build(root, folder, mcm.screens, out / "snapshot-map.json")
    except snapmap.SnapshotError as exc:
        emit({"ok": False, "error": str(exc)}, 2)
    return doc


def refresh_readme(args, root, index, doc):
    rows = board.rows(root, args.features_dir, index, specs_dir=args.specs_dir)
    path = root / args.features_dir / "README.md"
    board.write_readme(path, board.render(index, doc, rows))
    return rows, str(path.relative_to(root)) if path.is_relative_to(root) else str(path)


def cmd_features(args, root):
    mcm, feats, broken, rel = load(args, root)
    doc = snaps(args, root, mcm)
    out = root / args.features_dir
    write(out / "snapshot-map.json", doc)
    index = facts.index(mcm, feats, broken, doc, rel)
    index["grouping"] = {**mcm.grouping, "overrides_sha256": args.overrides_sha256, "name_clashes": _name_clashes(mcm)}
    write(out / "features.json", index)
    # Write features-roadmap.md alongside features.json — endpoint QNs per feature.
    # Preserve any [x] ticks the user has already set.
    endpoints = _write_roadmap(args, root, mcm, index)
    _, readme = refresh_readme(args, root, index, doc)
    unmatched, unconfirmed = snapmap.unmatched(doc), snapmap.unconfirmed(doc)
    emit({"ok": True, **_source_fields(args, rel), "features_file": f"{args.features_dir}/features.json",
          "roadmap": f"{args.features_dir}/{ROADMAP_NAME}", "endpoints": endpoints,
          "snapshot_map": f"{args.features_dir}/snapshot-map.json", "readme": readme,
          "profile": mcm.profile.name, "counts": index["counts"], "snapshots": snapmap.counts(doc),
          "features": [{"id": f["id"], "screens": [s["key"] for s in f["screens"]], "depends_on": f["depends_on"],
                        "grouped_by": [{"screen": m["screen"], "rule": m["rule"], "reason": m["reason"]}
                                       for m in next(g for g in feats if g["id"] == f["id"])["membership"]],
                        "effort": f["effort"], "images": sum(len(s["images"]) for s in f["screens"])}
                       for f in index["features"]],
          "broken_dependency_cycles": broken,
          "strategy": mcm.grouping["strategy"],
          "hub_objects": mcm.grouping["hub_objects"],
          "shared_code": mcm.grouping["shared_code"],
          "overrides_applied": len(mcm.grouping["overrides_applied"]),
          "stale_overrides": mcm.grouping["stale_overrides"],
          "name_clashes": _name_clashes(mcm),
          "screen_collisions": mcm.screen_collisions,  # P2: parts from different namespaces sharing a key
          "unmatched_images": unmatched,
          "unconfirmed_images": [{"image": i, **doc["images"][i]} for i in unconfirmed],
          "next": "open each unmatched and unconfirmed image, set its entry in snapshot-map.json to how=manual, "
                  "then run features again" if unmatched or unconfirmed else "run evidence --feature ID"})


def _name_clashes(mcm):
    return [{"screen": k, "framework_type": mcm.name_clash(k)} for k in mcm.screens if mcm.name_clash(k)]


def cmd_review(args, root):
    """Grouping review queue for the feature-identifier agent: low-confidence memberships, hub objects,
    oversized features, standalones that look related, authentication matches to confirm, name clashes."""
    mcm, feats, _, _ = load(args, root)
    g, cfg = mcm.grouping, mcm.profile.get
    low, big = float(cfg("features.review_confidence", 0.75)), int(cfg("features.review_max_screens", 12))
    queue = []
    for f in feats:
        for m in f["membership"]:
            if m.get("confidence") is not None and m["confidence"] < low:
                queue.append({"type": "low_confidence", "feature": f["id"], "screen": m["screen"],
                              "detail": f"confidence {m['confidence']}; candidates {m.get('candidates')}",
                              "reason": m["reason"]})
        if len(f["screens"]) > big and f["kind"] != "platform":
            queue.append({"type": "large_feature", "feature": f["id"],
                          "detail": f"{len(f['screens'])} screens; consider a split", "screens": f["screens"]})
        if f["kind"] == "authentication":
            for m in f["membership"]:
                if not features.tokens(m["screen"]) & {"login", "logon", "signin", "signon", "logout", "signout"}:
                    queue.append({"type": "confirm_authentication", "feature": f["id"], "screen": m["screen"],
                                  "reason": m["reason"]})
    keys = {k: f["id"] for f in feats for k in f["screens"]}
    for f in feats:
        if f["kind"] != "standalone":
            continue
        k = f["screens"][0].split("/")[-1]
        near = sorted({keys[o] for o in keys if keys[o] != f["id"] and
                       features.prefix_len(k, o.split("/")[-1]) >= 4 and
                       2 * features.prefix_len(k, o.split("/")[-1]) >= min(len(k), len(o.split("/")[-1]))})
        if near:
            queue.append({"type": "standalone_related", "feature": f["id"], "screen": f["screens"][0],
                          "detail": f"shares a name prefix with {', '.join(near)}"})
    queue += [{"type": "hub_object", "detail": f"{h['object']} is written by {h['written_by_entries']} entry points; "
                                               "ignored for grouping"} for h in g["hub_objects"]]
    queue += [{"type": "name_clash", "screen": c["screen"],
               "detail": f"shares its name with framework type {c['framework_type']}; specs must describe the "
                         "project's own class"} for c in _name_clashes(mcm)]
    queue += [{"type": "stale_override", "detail": s.get("problem"), "override": s} for s in g["stale_overrides"]]
    emit({"ok": True, "strategy": g["strategy"], "profile": mcm.profile.name, "queue": queue,
          "overrides_file": f"{args.features_dir}/{overrides.FILE_NAME}",
          "next": "decide each item: keep, or record move / merge / split / rename / platform in the overrides file "
                  "with by and reason, then run features again" if queue else "nothing to review"})


def cmd_screens(args, root):
    mcm, feats, _, _ = load(args, root)
    doc = snaps(args, root, mcm)
    emit({"ok": True, "screens": board.screens(mcm, feats, doc),
          "unmatched_images": snapmap.unmatched(doc),
          "unconfirmed_images": [{"image": i, **doc["images"][i]} for i in snapmap.unconfirmed(doc)]})


def cmd_evaluate(args, root):
    """Rule-based checks of the current features.json against the project data. Writes nothing."""
    out = root / args.features_dir
    index_path, map_path = out / "features.json", out / "snapshot-map.json"
    if not index_path.is_file() or not map_path.is_file():
        emit({"ok": False, "error": "features.json not found; run `features` (or /feature-identify) first"}, 1)
    mcm, _, _, rel = load(args, root)
    index = json.loads(index_path.read_text(encoding="utf-8"))
    _require_same_mcm(index, mcm, rel, args)
    if (index.get("grouping") or {}).get("overrides_sha256") != args.overrides_sha256:
        emit({"ok": False, "error": f"{overrides.FILE_NAME} changed since features.json was built; "
                                    "run `features` again"}, 1)
    doc = json.loads(map_path.read_text(encoding="utf-8"))
    emit({"ok": True, **_source_fields(args, rel), "profile": mcm.profile.name,
          "overrides_applied": len(mcm.grouping.get("overrides_applied", [])),
          **_evaluate.evaluate(mcm, index, doc)})


def cmd_status(args, root):
    out = root / args.features_dir
    index_path, map_path = out / "features.json", out / "snapshot-map.json"
    if not index_path.is_file() or not map_path.is_file():
        emit({"ok": False, "error": "features.json not found; run `features` (or /feature-identify) first"}, 1)
    mcm, _, _, rel = load(args, root)
    index = json.loads(index_path.read_text(encoding="utf-8"))
    _require_same_mcm(index, mcm, rel, args)
    doc = json.loads(map_path.read_text(encoding="utf-8"))
    rows, readme = refresh_readme(args, root, index, doc)
    emit({"ok": True, **_source_fields(args, rel), "readme": readme, "snapshots": snapmap.counts(doc),
          "orphaned_specs": board.orphaned_specs(root, args.specs_dir, index),
          "unmatched_images": snapmap.unmatched(doc), "unconfirmed_images": snapmap.unconfirmed(doc),
          "features": rows, "next": board.next_feature(rows),
          "to_draft": [r["id"] for r in rows if r["status"] in ("not written", "stale")]})


def cmd_evidence(args, root):
    mcm, feats, _, rel = load(args, root)
    out = root / args.features_dir
    index_path = out / "features.json"
    if not index_path.is_file():
        emit({"ok": False, "error": "features.json not found; run `features` first"}, 1)
    index = json.loads(index_path.read_text(encoding="utf-8"))
    _require_same_mcm(index, mcm, rel, args)
    if (index.get("grouping") or {}).get("overrides_sha256") != args.overrides_sha256:
        emit({"ok": False, "error": f"{overrides.FILE_NAME} changed since features.json was built; "
                                    "run `features` again"}, 1)
    doc = snaps(args, root, mcm)
    unmatched = snapmap.unmatched(doc)
    if unmatched:
        emit({"ok": False, "error": "some snapshots are not mapped to a screen; map them in snapshot-map.json "
                                    "(how=manual) and run `features` again", "unmatched_images": unmatched}, 1)
    f = next((x for x in feats if x["id"] == args.feature), None)
    if f is None:
        emit({"ok": False, "error": f"unknown feature '{args.feature}'", "available": [x["id"] for x in feats]}, 2)
    ev = facts.evidence(mcm, f, feats, doc, rel, root)
    ev["specs_dir"] = args.specs_dir  # image links in the spec are relative to <specs_dir>/<ID>/
    path = verify.paths(root, args.specs_dir, f["id"])["evidence"]
    write(path, ev)
    b = ev["backend"]
    emit({"ok": True, **_source_fields(args, rel),
          "evidence": str(path.relative_to(root)) if path.is_relative_to(root) else str(path),
          "feature_id": f["id"],
          "screens": [s["key"] for s in ev["screens"]], "images": ev["images"],
          "operations": len(b["operations"]), "methods": len(ev["methods"]),
          "open_items": {k: len(v) for k, v in b["open_items"].items()},
          "depends_on": [d["id"] for d in ev["depends_on"]]})


def _write_openapi(p: dict, ev: dict, root: "Path") -> str:
    """Write <ID>.openapi.json alongside the spec; return the relative path string."""
    oa_path = p["openapi"]
    _write_atomic(oa_path, json.dumps(_openapi.build(ev), indent=2) + "\n")
    return str(oa_path.relative_to(root)) if oa_path.is_relative_to(root) else str(oa_path)


def cmd_scaffold(args, root):
    p = verify.paths(root, args.specs_dir, args.feature)
    if not p["evidence"].is_file():
        emit({"ok": False, "error": f"{p['evidence'].name} not found; run `evidence --feature {args.feature}` first"}, 1)
    if p["spec"].is_file() and not (args.force or args.sync):
        emit({"ok": False, "error": f"{p['spec'].name} exists; pass --sync to refresh the generated blocks "
                                    "or --force to replace it with a fresh skeleton"}, 1)
    if args.sync and not p["spec"].is_file():
        emit({"ok": False, "error": f"{p['spec'].name} not found; run scaffold without --sync"}, 1)
    ev = json.loads(p["evidence"].read_text(encoding="utf-8"))
    if ev.get("schema_version") != facts.SCHEMA_VERSION:
        emit({"ok": False, "error": "evidence.json is from an older tool version; run `evidence` again"}, 1)
    spec = str(p["spec"].relative_to(root)) if p["spec"].is_relative_to(root) else str(p["spec"])
    if args.sync:
        text, missing, fixed = scaffold.sync(p["spec"].read_text(encoding="utf-8"), ev)
        _write_atomic(p["spec"], text)
        oa_rel = _write_openapi(p, ev, root)
        result = verify.run(root, args.specs_dir, args.feature)
        emit({"ok": not missing, "spec": spec, "openapi": oa_rel,
              "synced": [n for n in scaffold.GENERATORS if n not in missing],
              "separators_repaired": fixed,
              "missing_headings": {n: scaffold.OWNERS[n] for n in missing},
              "errors_left": len(result["errors"]),
              "next": "run check" if not missing else "add the missing headings (or scaffold --force), then --sync"},
             0 if not missing else 1)
    _write_atomic(p["spec"], scaffold.build(ev, args.specs_dir))
    oa_rel = _write_openapi(p, ev, root)
    result = verify.run(root, args.specs_dir, args.feature)
    emit({"ok": True, "spec": spec, "openapi": oa_rel,
          "todo_left": sum(1 for e in result["errors"] if e["check"] == "todo_left"),
          "next": "replace every TODO, then run check"})


def cmd_openapi(args, root):
    """Regenerate <ID>.openapi.json from evidence.json without touching the spec."""
    p = verify.paths(root, args.specs_dir, args.feature)
    if not p["evidence"].is_file():
        emit({"ok": False, "error": f"{p['evidence'].name} not found; run `evidence --feature {args.feature}` first"}, 1)
    ev = json.loads(p["evidence"].read_text(encoding="utf-8"))
    if ev.get("schema_version") != facts.SCHEMA_VERSION:
        emit({"ok": False, "error": "evidence.json is from an older tool version; run `evidence` again"}, 1)
    oa_rel = _write_openapi(p, ev, root)
    apis = ev["backend"].get("apis", [])
    emit({"ok": True, "openapi": oa_rel,
          "feature_id": ev["feature_id"], "endpoints": len(apis),
          "paths": [f"{a['method']} {a['path']}" for a in apis],
          "next": f"open {oa_rel} in Swagger UI or import into Postman"})


def _endpoint_inputs(args, root, mcm):
    """(endpoint qnames or None, source label, warnings, override entries) for the roadmap.

    Source order: the parser's endpoint list file, then `is_endpoint` flags on MCM parts, then none
    (legacy mode: endpoints derived from MCM data operations). A file that exists but cannot be read
    is an error rather than a silent fallback.
    """
    path = Path(getattr(args, "endpoints_file", None) or roadmap.ENDPOINTS_FILE)
    path = path if path.is_absolute() else root / path
    try:
        qns, warnings = roadmap.load_endpoint_qns(path)
        entries = roadmap.load_endpoint_overrides(root / args.features_dir)
    except roadmap.EndpointsError as exc:
        emit({"ok": False, "error": str(exc)}, 2)
    if qns is not None:
        source = f"`{path.relative_to(root) if path.is_relative_to(root) else path}`"
    else:
        qns = roadmap.mcm_endpoint_qns(mcm)
        source = "is_endpoint flags in the MCM" if qns is not None else "MCM data operations"
    return qns, source, warnings, entries


def _write_roadmap(args, root, mcm, index):
    """Rebuild features-roadmap.md (keeping ticks) and return the endpoint consistency summary."""
    qns, source, warnings, entries = _endpoint_inputs(args, root, mcm)
    p = roadmap.plan(mcm, index, endpoint_qns=qns, overrides=entries, source=source, warnings=warnings)
    path = root / args.features_dir / ROADMAP_NAME
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    _write_atomic(path, roadmap.render(mcm, index, p, existing_text=existing))
    return p["summary"]


def cmd_check(args, root):
    result = verify.run(root, args.specs_dir, args.feature)
    emit(result, 0 if result["ok"] else 1)


def cmd_roadmap(args, root):
    """(Re-)generate features-roadmap.md from the current features.json + project data."""
    out = root / args.features_dir
    index_path = out / "features.json"
    if not index_path.is_file():
        emit({"ok": False, "error": "features.json not found; run `features` first"}, 1)
    index = json.loads(index_path.read_text(encoding="utf-8"))
    # Load MCM via the unified load() so Neo4j is tried first when configured
    mcm, _, _, source = load(args, root)
    _require_same_mcm(index, mcm, source, args)
    roadmap_path = out / ROADMAP_NAME
    endpoints = _write_roadmap(args, root, mcm, index)
    rel = str(roadmap_path.relative_to(root)) if roadmap_path.is_relative_to(root) else str(roadmap_path)
    emit({"ok": True, **_source_fields(args, source), "roadmap": rel,
          "features": len(index.get("features", [])),
          "total_endpoint_qns": endpoints["on_roadmap"],
          "endpoints": endpoints,
          "next": f"tick a checkbox in {ROADMAP_NAME} once the corresponding API endpoint is implemented"})


def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=".")
    common.add_argument("--mcm", default=DEFAULT_MCM, help="JSON MCM path (fallback when Neo4j is unavailable)")
    common.add_argument("--profile", default="auto", help="stack profile (default: auto)")
    common.add_argument("--snapshot-folder", default=None, help="default: the only **/snapshots/ folder")
    common.add_argument("--allow-json-fallback", action="store_true", dest="allow_json_fallback",
                        help="let `features` rebuild a features.json that was built from Neo4j from the JSON MCM "
                             "when Neo4j cannot be read (refused by default)")
    common.add_argument("--no-fallback", action="store_true", dest="no_fallback",
                        help="fail when Neo4j cannot be read instead of falling back to the JSON MCM")
    common.add_argument("--features-dir", default=DEFAULT_FEATURES_DIR)
    common.add_argument("--endpoints-file", default=roadmap.ENDPOINTS_FILE, dest="endpoints_file",
                        help="the parser's endpoint method list (default: %(default)s); when it is missing the "
                             "MCM's is_endpoint flags are used, then the MCM data operations")
    common.add_argument("--specs-dir", default=DEFAULT_SPECS_DIR)
    # Neo4j backend options (primary source; falls back to --mcm JSON on any failure)
    common.add_argument("--neo4j-project-id", default=None, dest="neo4j_project_id",
                        metavar="UUID", help="projectId in Neo4j (also: NEO4J_PROJECT_ID env var)")
    common.add_argument("--neo4j-uri", default=None, dest="neo4j_uri",
                        metavar="URI", help="Neo4j bolt URI (also: NEO4J_URI, default bolt://localhost:7687)")
    common.add_argument("--neo4j-user", default=None, dest="neo4j_user",
                        metavar="USER", help="Neo4j username (also: NEO4J_USERNAME, default neo4j)")
    common.add_argument("--neo4j-password", default=None, dest="neo4j_password",
                        metavar="PASS", help="Neo4j password; visible in ps, prefer NEO4J_PASSWORD")
    common.add_argument("--neo4j-database", default=None, dest="neo4j_database",
                        metavar="DB", help="Neo4j database name (also: NEO4J_DATABASE, default neo4j)")
    common.add_argument("--neo4j-cache-ttl", default=None, dest="neo4j_cache_ttl", type=int, metavar="SECONDS",
                        help="seconds the Neo4j snapshot written by `features` stays valid for the other commands "
                             f"(also: NEO4J_CACHE_TTL, default {DEFAULT_NEO4J_CACHE_TTL}; 0 reads Neo4j every time)")
    ap = argparse.ArgumentParser(prog="feature_facts", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("features", "screens", "status", "roadmap", "review", "evaluate"):
        sub.add_parser(name, parents=[common])
    for name in ("evidence", "check", "scaffold", "openapi"):
        sub.add_parser(name, parents=[common]).add_argument("--feature", required=True)
    mode = sub.choices["scaffold"].add_mutually_exclusive_group()
    mode.add_argument("--force", action="store_true", help="replace an existing spec")
    mode.add_argument("--sync", action="store_true", help="refresh only the generated blocks of an existing spec")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    {"features": cmd_features, "screens": cmd_screens, "status": cmd_status, "evidence": cmd_evidence,
     "scaffold": cmd_scaffold, "check": cmd_check, "roadmap": cmd_roadmap,
     "openapi": cmd_openapi, "review": cmd_review, "evaluate": cmd_evaluate}[args.command](args, root)


if __name__ == "__main__":
    main()
