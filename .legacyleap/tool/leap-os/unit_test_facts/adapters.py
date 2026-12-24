"""Adapter manifests: list, validate and resolve which adapter a project uses."""

from __future__ import annotations

import json
from pathlib import Path

import schema_lite
from facts_common import ToolError, load_schema, read_json_if
from miniyaml import YamlError, load_yaml

PREFIX = "unit-test-adapter-"

SOURCE_KEYS = ("legacy_backend", "legacy_framework", "legacy_frontend", "legacy_application_type")
TARGET_KEYS = ("target_backend", "target_language", "target_backend_technology", "target_technology")


def manifest_path(ctx, name):
    return ctx.config_dir / f"{PREFIX}{name}.yml"


def load_manifest(path: Path):
    """Return (manifest or None, errors)."""
    try:
        doc = load_yaml(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, [{"path": "$", "message": f"manifest not found: {path.name}"}]
    except (YamlError, UnicodeDecodeError) as exc:
        return None, [{"path": "$", "message": f"cannot read the manifest: {exc}"}]
    if not isinstance(doc, dict):
        return None, [{"path": "$", "message": "the manifest must be a map"}]
    errs = schema_lite.validate(doc, load_schema("adapter-manifest"))
    expected = path.name[len(PREFIX):-len(".yml")] if path.name.startswith(PREFIX) else None
    if expected and doc.get("name") != expected:
        errs.append({"path": "name", "message": f"name {doc.get('name')!r} does not match the file name ({expected})"})
    return doc, errs


def all_manifests(ctx):
    out = []
    if ctx.config_dir.is_dir():
        for p in sorted(ctx.config_dir.glob(f"{PREFIX}*.yml")):
            doc, errs = load_manifest(p)
            out.append({"path": p, "manifest": doc, "errors": errs})
    return out


def require_manifest(ctx, name, role=None):
    p = manifest_path(ctx, name)
    doc, errs = load_manifest(p)
    if doc is None or errs:
        raise ToolError(f"adapter {name!r} is not usable: " + "; ".join(f"{e['path']}: {e['message']}" for e in errs), 1, errors=errs)
    if role and doc.get("role") != role:
        raise ToolError(f"adapter {name!r} has role {doc.get('role')}, expected {role}", 1)
    return doc


def cmd_adapters(ctx, args):
    if args.resolve:
        return _resolve(ctx, args)
    items = all_manifests(ctx)
    rows = []
    for it in items:
        m = it["manifest"] or {}
        rows.append({"name": m.get("name") or it["path"].name[len(PREFIX):-4], "role": m.get("role"), "language": m.get("language"),
                     "valid": not it["errors"], "errors": it["errors"], "path": ctx.rel(it["path"])})
    if args.check:
        rows = [r for r in rows if r["name"] == args.check]
        if not rows:
            return {"ok": False, "error": f"no adapter manifest named {args.check!r} in {ctx.rel(ctx.config_dir)}"}, 1
        return {"ok": rows[0]["valid"], "adapters": rows}, (0 if rows[0]["valid"] else 1)
    return {"ok": True, "adapters": rows}, 0


# ------------------------------------------------------------------ resolve

def _inside(root: Path, rel):
    """A path given relative to root that stays inside root; None for absolute, empty or escaping values."""
    if not isinstance(rel, str) or not rel.strip():
        return None
    p = Path(rel)
    if p.is_absolute():
        return None
    full = (root / p).resolve()
    try:
        full.relative_to(root)
    except ValueError:
        return None
    return full


def _metadata(ctx):
    for rel in (".legacyleap/metadata.json", "metadata.json"):
        p = ctx.root / rel
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8")), p
            except json.JSONDecodeError as exc:
                raise ToolError(f"{rel} is not valid JSON: {exc}", 2)
    return {}, None


def _target_tech_values(ctx, meta):
    plugin, cfg = meta.get("legacyleap_plugin"), meta.get("migration_config")
    if not plugin or not cfg:
        return []
    base = _inside(ctx.root, plugin)
    if base is None or not isinstance(cfg, str) or Path(cfg).is_absolute() or ".." in Path(cfg).parts:
        return []
    f = base / "configs" / cfg / "target_tech.json"
    if not f.is_file():
        return []
    try:
        tt = json.loads(f.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    vals = [tt.get("target_backend_technology"), tt.get("target_technology")]
    stack = (tt.get("stacks") or {}).get(meta.get("migration_complexity") or "")
    if isinstance(stack, dict):
        vals.append(((stack.get("backend") or {}).get("backend_core")))
    return vals


def _resolve(ctx, args):
    role = args.role
    if role not in ("source", "target"):
        raise ToolError("--resolve needs --role source or --role target", 2)
    meta, meta_path = _metadata(ctx)
    manifests = [it for it in all_manifests(ctx) if not it["errors"] and (it["manifest"] or {}).get("role") == role]
    explicit = meta.get(f"unit_test_{role}_adapter")
    if explicit:
        names = {it["manifest"]["name"]: it for it in manifests}
        if explicit not in names:
            return {"ok": False, "error": f"metadata names the {role} adapter {explicit!r} but no valid {role} manifest has that name",
                    "candidates": sorted(names)}, 1
        return {"ok": True, "adapter": explicit, "role": role, "via": "explicit",
                "manifest_path": ctx.rel(names[explicit]["path"])}, 0
    keys = SOURCE_KEYS if role == "source" else TARGET_KEYS
    values = [meta.get(k) for k in keys]
    if role == "target":
        values += _target_tech_values(ctx, meta)
    haystack = " ".join(str(v).lower() for v in values if v)
    scored = []
    for it in manifests:
        words = [str(w).lower() for w in (it["manifest"].get("match") or []) if str(w).strip()]
        hits = [w for w in words if w in haystack]
        scored.append({"adapter": it["manifest"]["name"], "matches": len(hits), "matched": hits,
                       "match_words": words, "manifest_path": ctx.rel(it["path"])})
    best = max((s["matches"] for s in scored), default=0)
    winners = [s for s in scored if s["matches"] == best and best > 0]
    if len(winners) == 1:
        w = winners[0]
        return {"ok": True, "adapter": w["adapter"], "role": role, "via": "match", "manifest_path": w["manifest_path"],
                "matched": w["matched"]}, 0
    why = "several adapters match equally well" if winners else "no adapter matches the project's stack values"
    return {"ok": False, "error": f"cannot resolve the {role} adapter: {why}; set {'unit_test_' + role + '_adapter'} in the project metadata",
            "metadata": ctx.rel(meta_path) if meta_path else None, "values_read": [v for v in values if v],
            "candidates": scored}, 1
