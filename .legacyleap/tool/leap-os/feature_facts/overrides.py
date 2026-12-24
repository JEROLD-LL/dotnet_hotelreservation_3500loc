"""Reviewed corrections to the feature grouping, replayed deterministically after the grouping rules.

`scan_assessment_reports/features/feature-overrides.json`:

  {"overrides": [
    {"op": "move",     "screen": "ChangeCourse", "with": "Courses",      "by": "agent", "reason": "..."},
    {"op": "move",     "screen": "Help",         "to": "dashboard",      "by": "user",  "reason": "..."},
    {"op": "merge",    "screens": ["Orders", "OrderLines"],             "by": "user",  "reason": "..."},
    {"op": "split",    "screens": ["Reports", "Export"], "name": "Reporting", "by": "user", "reason": "..."},
    {"op": "rename",   "screen": "Orders", "name": "Order Management",  "by": "agent", "reason": "..."},
    {"op": "platform", "screen": "AuditLogger",                         "by": "agent", "reason": "..."}
  ]}

Operations name screens (not feature ids, which shift when membership changes); `to` takes a feature slug.
Every entry needs `by` and `reason`. An entry naming a screen or feature that no longer exists is reported
in `stale_overrides` and skipped, never applied silently. Moved screens carry rule `override`.
"""

from __future__ import annotations

import json
from pathlib import Path

FILE_NAME = "feature-overrides.json"
OPS = ("move", "merge", "split", "rename", "platform")


class OverridesError(Exception):
    pass


def load(features_dir: Path):
    path = Path(features_dir) / FILE_NAME
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OverridesError(f"{path} is not valid UTF-8 JSON: {exc}")
    if not isinstance(doc, dict) or not isinstance(doc.get("overrides", []), list):
        raise OverridesError(f"{path} needs an 'overrides' list")
    return doc


def apply(mcm, fs, doc, kebab, title):
    applied, stale = [], []
    for i, o in enumerate(doc.get("overrides", []) or []):
        problem = _apply_one(mcm, fs, o, kebab, title) if isinstance(o, dict) else "entry is not an object"
        (stale if problem else applied).append({"index": i, **(o if isinstance(o, dict) else {}),
                                                **({"problem": problem} if problem else {})})
    for slug in [s for s, f in fs.feats.items() if not f["membership"]]:
        del fs.feats[slug]
    return {"overrides_applied": applied, "stale_overrides": stale}


def _apply_one(mcm, fs, o, kebab, title):
    op = o.get("op")
    if op not in OPS:
        return f"unknown op {op!r}; use one of {', '.join(OPS)}"
    if not o.get("by") or not o.get("reason"):
        return "every override needs 'by' and 'reason'"
    named = [o["screen"]] if o.get("screen") else list(o.get("screens") or [])
    if not named:
        return "names no screen"
    missing = [k for k in named if k not in fs.member]
    if missing:
        return f"screen(s) not in the MCM any more: {', '.join(missing)}"
    note = f"override by {o['by']}: {o['reason']}"

    def move(key, slug):
        old = fs.member[key]
        if old == slug:
            return
        fs.feats[old]["membership"] = [m for m in fs.feats[old]["membership"] if m["screen"] != key]
        fs.join(slug, key, note, [], rule="override", previous_feature=old)

    if op == "move":
        if o.get("with"):
            if o["with"] not in fs.member:
                return f"screen {o['with']!r} not in the MCM any more"
            target = fs.member[o["with"]]
        elif o.get("to") in fs.feats:
            target = o["to"]
        else:
            return f"move needs 'with' (a screen) or 'to' (an existing feature slug); got to={o.get('to')!r}"
        move(named[0], target)
    elif op == "merge":
        target = fs.member[named[0]]
        for slug in dict.fromkeys(fs.member[k] for k in named[1:]):
            for m in list(fs.feats[slug]["membership"]):
                move(m["screen"], target)
    elif op == "split":
        if not o.get("name"):
            return "split needs 'name'"
        source = fs.feats[fs.member[named[0]]]["kind"]
        kind = source if source not in ("platform", "authentication", "shell") else "group"
        slug = fs.add(kebab(o["name"]), o["name"], kind, [])
        for k in named:
            move(k, slug)
    elif op == "rename":
        if not o.get("name"):
            return "rename needs 'name'"
        fs.feats[fs.member[named[0]]]["name"] = o["name"]
    elif op == "platform":
        if "platform" not in fs.feats:
            fs.add("platform", "Platform", "platform", [])
        for k in named:
            move(k, "platform")
    return None
