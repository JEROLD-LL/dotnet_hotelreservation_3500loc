"""Generate a product roadmap markdown from the MCM feature index.

Each roadmap item is one feature. Under each item the REST endpoints the
feature needs are listed — one checkbox line per unique (verb, path), with the
legacy qualified names that implement it in parentheses (the first one is the
method the modernization orchestrator transpiles).

Which methods are endpoints
---------------------------
Two modes, chosen by ``plan()``:

1. **Endpoint list available** (the normal case after a scan). The list comes
   from ``modernize/endpoints_qualified_names.json`` — the methods the parser
   flagged ``is_endpoint`` — or, when that file is absent, from parts that carry
   ``is_endpoint: true`` in the MCM itself. The roadmap then lists exactly those
   methods, so the two files always agree:

   - Each method is placed in the feature that owns its screen. A method the
     MCM did not attach to a screen is matched to a screen by its qualified
     name; one that still has no screen, or whose screen is in no feature, is
     reported under *Endpoint consistency* instead of being dropped.
   - Its verb and path come from the data operations it reaches: its own
     DATABASE / HTTP dependencies plus those of the methods it calls (CALLS
     edges, up to ``MAX_HOPS``). The walk stops at other endpoint methods and at
     other UI screens (navigation). When several operations are reached, writes
     beat reads: POST > DELETE > PUT > PATCH > GET, and an operation whose SQL
     verb is unknown ranks last.
   - A method that reaches no operation of its own but calls another endpoint
     method (a Refresh button calling ``LoadBookings``) is a *trigger*: it is
     listed under that endpoint instead of getting a line of its own.
   - A method with no operation and no endpoint to delegate to keeps a backtick
     fallback line, so it is still transpiled and visibly flagged.
   - An endpoint already listed by an earlier feature is not repeated; the later
     feature gets a ``*(uses …)*`` note instead, so the orchestrator never
     transpiles the same endpoint twice.

2. **No endpoint list** (older scans). Legacy behaviour: every method on the
   feature's screens that owns a DATABASE operation (or an HTTP dependency) is an
   endpoint.

In both modes, DATABASE dependencies with no SQL and no operation type whose
"table" is really the name of a method (MCM extraction noise such as
``Sub New()`` → ``loadcustomers``) are ignored.

Endpoint overrides
------------------
``scan_assessment_reports/features/endpoint-overrides.json`` fixes what no rule
can derive (kept separate from ``feature-overrides.json`` so editing it does not
invalidate ``features.json``)::

  {"endpoints": [
    {"qualified_name": "App.LoginForm.BtnLogin_Click", "verb": "POST",
     "path": "/api/auth/login", "by": "user", "reason": "login is not a user lookup"},
    {"qualified_name": "App.MainForm.BtnRefresh_Click", "exclude": true,
     "by": "agent", "reason": "UI-only"}
  ]}

An entry that cannot be applied is listed under *Endpoint consistency* and in
the command output as a stale override, never applied silently.

The format::

  N. [ ] **Feature Name** — intent sentence. `EFFORT`
     - [ ] VERB '/path' (qname1, qname2, ...)
       *(also called by: trigger_qname, ...)*
     - [ ] `qname`                       ← no verb/path could be derived
       *(no data operation found in the MCM for this method)*
     *(uses VERB '/path' from F01-x: qname)*
     *(no endpoint methods — platform / UI-only feature)*

Checkbox preservation
---------------------
``build()`` / ``render()`` accept the current file contents and carry every
``[x]`` / ``[X]`` tick forward:

  Feature-level tick: matched by exact feature name only. It is never inferred
    from endpoint ticks, because the orchestrator keeps a feature unticked while
    its unit test gate fails even when all its endpoints are ticked.
  Endpoint tick: matched by verb+path string (``VERB '/path'``) or backtick QN,
    or by the line's first qualified name (the transpile target), which
    survives a change of verb or path.
  Ticks that cannot be carried are listed under *Endpoint consistency*.

Usage (called from __main__.py)::

    qns, warnings = roadmap.load_endpoint_qns(root / roadmap.ENDPOINTS_FILE)
    p = roadmap.plan(mcm, index, endpoint_qns=qns, overrides=..., source=..., warnings=warnings)
    text = roadmap.render(mcm, index, p, existing_text=existing)
"""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from pathlib import Path

from endpoint_strategies import EndpointStrategyFactory
from mcm import WRITE_OPS, is_sql, qn, sql_tables

ENDPOINTS_FILE = "modernize/endpoints_qualified_names.json"
ENDPOINT_OVERRIDES_FILE = "endpoint-overrides.json"
MAX_HOPS = 6
HTTP_VERBS = ("GET", "POST", "PUT", "PATCH", "DELETE")
_VERB_RANK = {"POST": 0, "DELETE": 1, "PUT": 2, "PATCH": 3, "GET": 4}
_PATH_RE = re.compile(r"^/[^\s'()]*$")
_NO_ENDPOINTS = "   *(no endpoint methods — platform / UI-only feature)*"
_SHARED_ONLY = "   *(no endpoint methods — shared code used by other features' endpoints)*"


class EndpointsError(Exception):
    """The endpoint list or the endpoint overrides file cannot be read."""


# ------------------------------------------------------------------ tick parser

_FEATURE_TICK_RE = re.compile(
    r"^\d+\.\s+\[([xX])\]\s+\*\*(.+?)\*\*",
    re.MULTILINE,
)
_ENDPOINT_TICK_RE = re.compile(
    r"^\s+-\s+\[([xX])\]\s+(\w+\s+'[^']*'|`.+?`)",
    re.MULTILINE,
)


def _parse_checked(text: str) -> tuple[set[str], set[str]]:
    """Return (checked_feature_names, checked_endpoint_keys) from existing text.

    checked_feature_names : set of bold feature name strings (e.g. "Authentication")
    checked_endpoint_keys : set of "VERB '/path'" strings or "`qname`" strings
    """
    feature_names: set[str] = set()
    endpoint_keys: set[str] = set()
    for m in _FEATURE_TICK_RE.finditer(text):
        feature_names.add(m.group(2))
    for m in _ENDPOINT_TICK_RE.finditer(text):
        endpoint_keys.add(m.group(2).strip())
    return feature_names, endpoint_keys


_TICKED_ENDPOINT_LINE_RE = re.compile(
    r"^\s+-\s+\[[xX]\]\s+(?:(\w+\s+'[^']*')(?:\s*\((.*)\))?|`(.+?)`)\s*$",
    re.MULTILINE,
)


def _parse_ticked_endpoints(text: str) -> list[dict]:
    """Every ticked endpoint line as {"key": "VERB '/path'" or "`qname`", "qname": first qualified name or None}.

    The first qualified name is the method the orchestrator transpiled for that line; it stays the same when a
    re-derivation changes the verb or path, so ticks can be carried by it. A line without parentheses (hand
    edited) has no qname and can only be matched by its key.
    """
    out = []
    for m in _TICKED_ENDPOINT_LINE_RE.finditer(text):
        if m.group(3) is not None:
            out.append({"key": f"`{m.group(3)}`", "qname": m.group(3).strip()})
        else:
            first = (m.group(2) or "").split(",")[0].strip()
            out.append({"key": m.group(1).strip(), "qname": first or None})
    return out


# ------------------------------------------------------------------ inputs

def load_endpoint_qns(path) -> tuple[list[str] | None, list[str]]:
    """Read the parser's endpoint list.

    Returns ``(qualified_names, warnings)``. ``qualified_names`` is None when the
    file does not exist or lists no usable name (the caller then falls back to
    the next source). Accepts ``{"qualified_names": [...]}`` or a bare list.
    Blank / non-string entries and duplicates are dropped with a warning.
    Raises ``EndpointsError`` when the file exists but cannot be read or parsed.
    """
    path = Path(path)
    if not path.is_file():
        return None, []
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EndpointsError(f"{path} is not readable UTF-8 JSON: {exc}") from exc
    items = doc.get("qualified_names") if isinstance(doc, dict) else doc
    if not isinstance(items, list):
        raise EndpointsError(f"{path} needs a 'qualified_names' list")
    out, seen, bad, dup = [], set(), 0, 0
    for item in items:
        if not isinstance(item, str) or not item.strip():
            bad += 1
            continue
        item = item.strip()
        if item in seen:
            dup += 1
            continue
        seen.add(item)
        out.append(item)
    warnings = []
    if bad:
        warnings.append(f"{path.name}: ignored {bad} blank or non-string entr{'y' if bad == 1 else 'ies'}")
    if dup:
        warnings.append(f"{path.name}: ignored {dup} duplicate entr{'y' if dup == 1 else 'ies'}")
    if not out:
        warnings.append(f"{path.name} lists no endpoint methods; endpoints are derived from MCM data operations")
        return None, warnings
    return out, warnings


def mcm_endpoint_qns(mcm) -> list[str] | None:
    """Qualified names of parts flagged ``is_endpoint: true`` in the MCM (None when there are none)."""
    out = []
    for p in mcm.parts:
        flag = p.get("is_endpoint")
        if flag is None:
            flag = (p.get("identity") or {}).get("is_endpoint")
        if flag is True and qn(p) and qn(p) not in out:
            out.append(qn(p))
    return out or None


def load_endpoint_overrides(features_dir) -> list:
    """Entries of ``endpoint-overrides.json`` ([] when absent). Raises EndpointsError when malformed."""
    path = Path(features_dir) / ENDPOINT_OVERRIDES_FILE
    if not path.is_file():
        return []
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise EndpointsError(f"{path} is not readable UTF-8 JSON: {exc}") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("endpoints", []), list):
        raise EndpointsError(f"{path} needs an 'endpoints' list")
    return doc.get("endpoints", [])


def _validate_overrides(entries, known) -> tuple[dict, list]:
    """Split override entries into ({qname: entry}, stale) against the known endpoint qnames."""
    valid, stale = {}, []
    for i, o in enumerate(entries or []):
        problem = None
        if not isinstance(o, dict):
            problem, o = "entry is not an object", {}
        elif not isinstance(o.get("qualified_name"), str) or not o["qualified_name"].strip():
            problem = "needs 'qualified_name'"
        elif not o.get("by") or not o.get("reason"):
            problem = "every override needs 'by' and 'reason'"
        elif o.get("exclude") is True:
            if "verb" in o or "path" in o:
                problem = "use either 'exclude' or 'verb' + 'path', not both"
        elif o.get("exclude") not in (None, False):
            problem = "'exclude' must be true or false"
        elif str(o.get("verb") or "").upper() not in HTTP_VERBS:
            problem = f"'verb' must be one of {', '.join(HTTP_VERBS)}"
        elif not isinstance(o.get("path"), str) or not _PATH_RE.match(o["path"]):
            problem = "'path' must start with '/' and contain no spaces, quotes or parentheses"
        if problem is None:
            name = o["qualified_name"].strip()
            if name not in known:
                problem = "not an endpoint method on the roadmap"
            elif name in valid:
                problem = "duplicate override for this method; the first one is used"
            else:
                entry = dict(o, qualified_name=name)
                if entry.get("exclude") is not True:
                    entry["verb"] = entry["verb"].upper()
                valid[name] = entry
        if problem:
            stale.append({"index": i, **o, "problem": problem})
    return valid, stale


# ------------------------------------------------------------------ helpers

def _method_name(qualified: str) -> str:
    """Return the bare method name from a MCM qualified name.

    MCM format: Namespace.ClassName.ClassName.MethodName.N.ParamType...
    The method name is always at index 3 (0-based).
    """
    parts = qualified.split(".")
    return parts[3] if len(parts) > 3 else parts[-1]


def _is_noise(method_name: str) -> bool:
    """Return True for UI-framework callbacks that never map to a REST endpoint.

    These are field-level input handlers (keystroke validators, focus events)
    that fire on every character/focus change and never initiate a backend
    operation — including them adds noise without value.
    """
    NOISE_SUFFIXES = (
        "_KeyPress",
        "_Validating",
        "_Validated",
        "_TextChanged",
        "_FormClosing",
        "_CheckedChanged",
        "_ValueChanged",
    )
    return any(method_name.endswith(s) for s in NOISE_SUFFIXES)


def _norm(text) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def _method_names(mcm) -> set[str]:
    cached = getattr(mcm, "_roadmap_method_names", None)
    if cached is None:
        cached = {_norm((p.get("identity") or {}).get("name")) for p in mcm.parts if p.get("kind") == "Method"}
        cached.discard("")
        mcm._roadmap_method_names = cached
    return cached


def _sql_tables(mcm) -> set[str]:
    """Normalised names of every table that appears in SQL text anywhere in the MCM."""
    cached = getattr(mcm, "_roadmap_sql_tables", None)
    if cached is None:
        cached = set()
        for p in mcm.parts:
            for _, d in mcm.deps(p):
                for f in ("method_type", "data_contract", "called_entity"):
                    if is_sql(d.get(f)):
                        cached |= {_norm(t.split(".")[-1]) for t in sql_tables(str(d.get(f)))}
        cached.discard("")
        mcm._roadmap_sql_tables = cached
    return cached


def _is_spurious(mcm, op) -> bool:
    """MCM extraction noise: a DATABASE op with no SQL whose "table" is the name of a method and never
    appears as a table in any SQL (e.g. ``Sub New()`` → ``loadcustomers`` because the constructor calls
    ``LoadCustomers()``). The operation type is ignored: profiles may infer one from the purpose text."""
    if op.get("sql"):
        return False
    obj = _norm(str(op.get("object") or "").split(".")[-1])
    return bool(obj) and obj in _method_names(mcm) and obj not in _sql_tables(mcm)


def _columns_of(mcm) -> dict:
    cached = getattr(mcm, "_roadmap_columns_of", None)
    if cached is None:
        cached = {}
        for op in mcm.operations.values():
            for c in op.get("columns", []):
                cached.setdefault(op.get("object", ""), set()).add(c)
        mcm._roadmap_columns_of = cached
    return cached


def _best_endpoint(qname: str, all_ops: list, columns_of: dict, mcm=None):
    """Return (verb, path) for a DATABASE-backed qname, or None.

    When a method has both a WRITE op (INSERT/UPDATE/DELETE) and a SELECT op
    in the MCM, the WRITE op wins — e.g. SaveButton2_Click returns POST, not GET.
    Spurious ops (see ``_is_spurious``) are ignored when ``mcm`` is given.
    """
    strategy = EndpointStrategyFactory.get("DATABASE")
    ops = [op for op in all_ops if op.get("method") == qname and not (mcm is not None and _is_spurious(mcm, op))]
    write_ops = [op for op in ops if op.get("operation") in WRITE_OPS]
    for op in (write_ops or ops):
        result = strategy.derive(op, {"columns_of": columns_of})
        if result:
            return result[0], result[1]
    return None


def _best_api_endpoint(dep: dict):
    """Return (verb, path) for a non-DATABASE dep via the registered strategy, or None.

    For WinForms Show() calls, HttpApiEndpointStrategy returns None (no HTTP verb
    pattern) and the dep is silently skipped.  For a web app with real HTTP deps,
    the verb+path are taken verbatim from endpoint_or_identifier.
    """
    strategy = EndpointStrategyFactory.get(dep.get("dep_type", ""))
    result = strategy.derive(dep, {})
    return (result[0], result[1]) if result else None


def _fid(feature, position) -> str:
    """A feature's id, or a positional stand-in for index entries without one."""
    return feature.get("id") or f"#{position}"


def _screen_keys(feature) -> list[str]:
    """Screen keys of a feature (dict from features.json or object with ``screens``); [] when it has none."""
    raw = (feature.get("screens") if isinstance(feature, dict) else getattr(feature, "screens", None)) or []
    return [s["key"] if isinstance(s, dict) else s for s in raw]


# ------------------------------------------------------------------ legacy mode (no endpoint list)

def endpoint_entries(mcm, feature) -> list[tuple[str, str | None, str | None]]:
    """Return [(qname, verb, path), ...] for all endpoint methods in a feature (legacy mode).

    Pass 1 — DATABASE ops via ``mcm.screen_operations()``.
    Pass 2 — non-DATABASE deps via ``mcm.screen_external_apis()``.

    A shared ``seen`` set guarantees each QN appears at most once across both
    passes.  Spurious ops (``_is_spurious``) and noise callbacks are skipped.

    ``feature`` may be a dict (from features.json) or any object with a
    ``screens`` attribute/key that is a list of screen keys (strings) or
    screen dicts with a "key" field.
    """
    columns_of = _columns_of(mcm)
    all_ops = list(mcm.operations.values())

    seen: set[str] = set()
    out: list[tuple[str, str | None, str | None]] = []

    for key in _screen_keys(feature):
        # Pass 1: DATABASE ops
        for op in mcm.screen_operations(key):
            qname = op.get("method", "")
            if not qname or qname in seen or _is_noise(_method_name(qname)) or _is_spurious(mcm, op):
                continue
            seen.add(qname)
            ep = _best_endpoint(qname, all_ops, columns_of, mcm)
            out.append((qname, ep[0] if ep else None, ep[1] if ep else None))

        # Pass 2: non-DATABASE deps (API, CLOUD_SERVICE, etc.)
        for dep in mcm.screen_external_apis(key):
            qname = dep.get("method_qn", "") or dep.get("called_entity", "")
            if not qname or qname in seen:
                continue
            ep = _best_api_endpoint(dep)
            if ep:   # None → ExternalServiceStrategy / no HTTP verb → skip
                seen.add(qname)
                out.append((qname, ep[0], ep[1]))

    return out


def endpoint_qns(mcm, feature) -> list[str]:
    """Backward-compatible wrapper: return just the qualified names (legacy mode)."""
    return [q for q, _, _ in endpoint_entries(mcm, feature)]


def _grouped_entries(mcm, feature) -> list[dict]:
    """Return endpoint groups for one feature, deduped by (verb, path) (legacy mode).

    Each group dict has one of two shapes:
      {"verb": str,  "path": str,  "qnames": [str, ...]}  — resolved endpoint
      {"verb": None, "path": None, "qnames": [str]}        — no endpoint derived
    """
    entries = endpoint_entries(mcm, feature)
    grouped: OrderedDict[tuple, list[str]] = OrderedDict()
    fallback: list[str] = []

    for qname, verb, path in entries:
        if verb and path:
            grouped.setdefault((verb, path), []).append(qname)
        else:
            fallback.append(qname)

    out = [{"verb": v, "path": p, "qnames": qs} for (v, p), qs in grouped.items()]
    out += [{"verb": None, "path": None, "qnames": [q]} for q in fallback]
    return out


# ------------------------------------------------------------------ list mode (endpoint list available)

def _part_ops(mcm, part) -> list:
    """DATABASE operations attributed to one part: from mcm.operations when the part is on a screen,
    otherwise straight from its dependencies (without recording unresolved refs twice)."""
    idx = getattr(mcm, "_roadmap_ops_by_method", None)
    if idx is None:
        idx = {}
        for o in mcm.operations.values():
            idx.setdefault(o["method"], []).append(o)
        mcm._roadmap_ops_by_method = idx
    if part.get("id") in mcm.part_screen:
        return idx.get(qn(part), [])
    saved = list(mcm.unresolved_db_refs)
    try:
        return mcm.raw_operations(part)
    finally:
        mcm.unresolved_db_refs[:] = saved


def _candidates(mcm, part) -> list[tuple]:
    """[(verb, path, op_label), ...] for one part's own data operations and HTTP dependencies."""
    out = []
    db = EndpointStrategyFactory.get("DATABASE")
    for op in _part_ops(mcm, part):
        if _is_spurious(mcm, op):
            continue
        r = db.derive(op, {"columns_of": _columns_of(mcm)})
        if r:
            out.append((r[0], r[1], r[5]))
    for dep in mcm.external_api_deps(part):
        r = EndpointStrategyFactory.get(dep.get("dep_type", "")).derive(dep, {})
        if r:
            out.append((r[0], r[1], r[5] or "HTTP_CALL"))
    return out


def _pick(cands):
    """The candidate that represents the endpoint: known ops first, writes before reads, then walk order."""
    if not cands:
        return None
    ranked = sorted(enumerate(cands), key=lambda t: (t[1][2] is None, _VERB_RANK.get(t[1][0], 5), t[0]))
    return ranked[0][1]


def _owner(part) -> str | None:
    """The class segment just before the method name in a part's qualified name (None when not found)."""
    name = (part.get("identity") or {}).get("name")
    segs = qn(part).split(".")
    if not name or name not in segs[1:]:
        return None
    return segs[segs.index(name, 1) - 1]


def _methods_by_name(mcm) -> dict:
    cached = getattr(mcm, "_roadmap_methods_by_name", None)
    if cached is None:
        cached = {}
        for p in mcm.parts:
            name = (p.get("identity") or {}).get("name")
            if name and p.get("kind") == "Method":
                cached.setdefault(name, []).append(p)
        mcm._roadmap_methods_by_name = cached
    return cached


def _calls(mcm, node, repairs) -> list:
    """CALLS targets of one part, with edges the caller's own code contradicts redirected.

    When the caller's code is in the MCM and calls ``X.Name(`` but the edge points at ``Y.Name`` (a scanner
    that resolved the call by method name alone), the edge is redirected to the single ``X.Name`` method and the
    correction is recorded in ``repairs``. Without code, or when the qualifier is not a known class (an instance
    variable, ``Me``, ``this``), the edge is kept as it is.
    """
    caller = mcm.by_id[node]
    code = caller.get("code")
    out = []
    for target in mcm.out_calls.get(node, []):
        tpart = mcm.by_id[target]
        name, owner = (tpart.get("identity") or {}).get("name"), _owner(tpart)
        if isinstance(code, str) and code and name and owner:
            quals = set(re.findall(rf"\b(\w+)\s*\.\s*{re.escape(name)}\s*\(", code))
            if quals and owner not in quals:
                fixed = {p.get("id") for p in _methods_by_name(mcm).get(name, []) if _owner(p) in quals}
                if len(fixed) == 1:
                    new = fixed.pop()
                    repairs.append({"caller": qn(caller), "mcm_target": qn(tpart), "code_target": qn(mcm.by_id[new])})
                    target = new
        if target not in out:
            out.append(target)
    return out


def _walk(mcm, part, own_screen, endpoint_set, endpoint_screens, repairs):
    """Walk CALLS from one endpoint method.

    Returns (candidates in walk order, delegated endpoint qnames, screens reached). The walk does not enter
    another endpoint method (that is delegation) nor another screen that owns endpoint methods (that is
    navigation to another UI screen). Screens without endpoint methods — services, repositories, helpers —
    are walked through, which is where the data operations live.
    """
    cands = list(_candidates(mcm, part))
    delegates, reached = [], set()
    seen, frontier = {part.get("id")}, [part.get("id")]
    for _ in range(MAX_HOPS):
        nxt = []
        for node in frontier:
            for target in _calls(mcm, node, repairs):
                if target in seen:
                    continue
                seen.add(target)
                tpart = mcm.by_id[target]
                tq = qn(tpart)
                if tq in endpoint_set:
                    if tq not in delegates:
                        delegates.append(tq)
                    continue
                tscreen = mcm.part_screen.get(target)
                if tscreen is not None and tscreen != own_screen:
                    if tscreen in endpoint_screens:
                        continue
                    reached.add(tscreen)
                cands.extend(_candidates(mcm, tpart))
                nxt.append(target)
        frontier = nxt
        if not frontier:
            break
    return cands, delegates, reached


def _attach(mcm, part, screens_in_index):
    """(screen key, note) for an endpoint part; falls back to a qualified-name segment match."""
    key = mcm.part_screen.get(part.get("id"))
    if key is not None:
        return key, None
    for seg in qn(part).split("."):
        if seg in mcm.screens or seg in screens_in_index:
            return seg, "not attached to a screen in the MCM; matched to screen by qualified name"
    return None, None


def _list_plan(mcm, index, endpoint_qns, overrides_by_qn):
    feats = index.get("features", [])
    fids = [_fid(f, i) for i, f in enumerate(feats, start=1)]
    feat_of = {}
    for f, fid in zip(feats, fids):
        for key in _screen_keys(f):
            feat_of.setdefault(key, fid)

    excluded = [{"qualified_name": q, "by": o.get("by"), "reason": o.get("reason")}
                for q, o in overrides_by_qn.items() if o.get("exclude") is True]
    excluded_set = {e["qualified_name"] for e in excluded}
    active = [q for q in endpoint_qns if q not in excluded_set]
    endpoint_set = set(active)

    # Pass 1: place every endpoint method on a screen and a feature.
    info, unassigned, reached_screens, placed, repairs = OrderedDict(), [], set(), [], []
    for q in active:
        part = mcm.by_qn.get(q)
        if part is None:
            unassigned.append({"qualified_name": q, "reason": "not in the MCM"})
            continue
        screen, note = _attach(mcm, part, feat_of)
        if screen is None:
            unassigned.append({"qualified_name": q, "reason": "the MCM does not attach this method to any screen"})
            continue
        fid = feat_of.get(screen)
        if fid is None:
            unassigned.append({"qualified_name": q, "reason": f"screen {screen} is not in any feature"})
            continue
        placed.append((q, part, screen, fid, note))
    endpoint_screens = {screen for _, _, screen, _, _ in placed}

    # Pass 2: derive each method's verb and path from what it reaches.
    for q, part, screen, fid, note in placed:
        rec = {"qualified_name": q, "feature": fid, "screen": screen, "note": note,
               "order": mcm.order.get(part.get("id"), 0)}
        o = overrides_by_qn.get(q)
        if o:
            rec.update(kind="endpoint", verb=o["verb"], path=o["path"], override=True)
        else:
            cands, delegates, reached = _walk(mcm, part, screen, endpoint_set, endpoint_screens, repairs)
            reached_screens |= reached
            best = _pick(cands)
            if best:
                rec.update(kind="endpoint", verb=best[0], path=best[1], op=best[2])
            elif delegates:
                rec.update(kind="trigger", delegates=delegates)
            else:
                rec.update(kind="fallback")
        info[q] = rec

    # Resolve triggers to the endpoint they end up calling (chains followed, cycles become fallbacks).
    for q, rec in info.items():
        if rec["kind"] != "trigger":
            continue
        same = [d for d in rec["delegates"] if d in info and info[d]["screen"] == rec["screen"]]
        target, seen = (same or [d for d in rec["delegates"] if d in info] or [None])[0], {q}
        while target is not None and info[target]["kind"] == "trigger" and target not in seen:
            seen.add(target)
            nxt = [d for d in info[target]["delegates"] if d in info]
            target = nxt[0] if nxt else None
        if target is None or target in seen or info[target]["kind"] == "trigger":
            rec["kind"] = "fallback"
            rec["fallback_reason"] = ("calls only endpoint methods that are not on the roadmap"
                                      if target is None else "calls only other trigger methods (cycle)")
        else:
            rec["trigger_of"] = target

    # Groups: one per (verb, path) or fallback qname, owned by the first feature (in roadmap order) that uses it.
    feature_rank = {fid: i for i, fid in enumerate(fids)}
    groups, by_key, uses = OrderedDict(), {}, OrderedDict((fid, []) for fid in fids)
    owners = sorted((r for r in info.values() if r["kind"] in ("endpoint", "fallback")),
                    key=lambda r: (feature_rank[r["feature"]], r["order"], r["qualified_name"]))
    for rec in owners:
        key = (rec["verb"], rec["path"]) if rec["kind"] == "endpoint" else ("`", rec["qualified_name"])
        g = by_key.get(key)
        if g is None:
            g = {"verb": rec.get("verb"), "path": rec.get("path"), "feature": rec["feature"],
                 "qnames": [], "triggers": [], "override": bool(rec.get("override")),
                 "fallback_reason": rec.get("fallback_reason")}
            by_key[key] = g
            groups.setdefault(rec["feature"], []).append(g)
        g["qnames"].append(rec["qualified_name"])
        g["override"] = g["override"] or bool(rec.get("override"))
        rec["group"] = key
        if g["feature"] != rec["feature"] and key not in [u[0] for u in uses[rec["feature"]]]:
            uses[rec["feature"]].append((key, g))
    for rec in sorted((r for r in info.values() if r["kind"] == "trigger"),
                      key=lambda r: (feature_rank[r["feature"]], r["order"], r["qualified_name"])):
        key = info[rec["trigger_of"]]["group"]
        g = by_key[key]
        g["triggers"].append(rec["qualified_name"])
        rec["group"] = key
        if g["feature"] != rec["feature"] and key not in [u[0] for u in uses[rec["feature"]]]:
            uses[rec["feature"]].append((key, g))

    shared = {fid for key in reached_screens for fid in [feat_of.get(key)] if fid}
    attached_by_name = [r["qualified_name"] for r in info.values() if r["note"]]
    return {"groups": groups, "uses": uses, "unassigned": unassigned, "excluded": excluded,
            "records": info, "shared_features": shared, "attached_by_name": attached_by_name,
            "repaired_calls": [dict(t) for t in dict.fromkeys(tuple(sorted(r.items())) for r in repairs)]}


# ------------------------------------------------------------------ plan / render

def plan(mcm, index: dict, endpoint_qns=None, overrides=None, source=None, warnings=None) -> dict:
    """Decide every roadmap line. ``endpoint_qns`` None → legacy mode (endpoints from MCM data operations)."""
    warnings = list(warnings or [])
    feats = index.get("features", [])
    fids = [_fid(f, i) for i, f in enumerate(feats, start=1)]
    if endpoint_qns is None:
        legacy = {fid: endpoint_entries(mcm, f) for f, fid in zip(feats, fids)}
        known = {q for entries in legacy.values() for q, _, _ in entries}
        by_qn, stale = _validate_overrides(overrides, known)
        groups = OrderedDict()
        for fid in fids:
            grouped: OrderedDict = OrderedDict()
            for q, verb, path in legacy[fid]:
                o = by_qn.get(q)
                if o and o.get("exclude") is True:
                    continue
                if o:
                    verb, path = o["verb"], o["path"]
                key = (verb, path) if verb and path else ("`", q)
                g = grouped.setdefault(key, {"verb": verb if verb and path else None,
                                             "path": path if verb and path else None, "feature": fid,
                                             "qnames": [], "triggers": [], "override": False,
                                             "fallback_reason": None})
                g["qnames"].append(q)
                g["override"] = g["override"] or bool(o)
            # endpoint lines first, then fallbacks (legacy order)
            groups[fid] = ([g for k, g in grouped.items() if k[0] != "`"]
                               + [g for k, g in grouped.items() if k[0] == "`"])
        excluded = [{"qualified_name": q, "by": o.get("by"), "reason": o.get("reason")}
                    for q, o in by_qn.items() if o.get("exclude") is True]
        methods = sum(len(g["qnames"]) for gs in groups.values() for g in gs)
        result = {"mode": "operations", "groups": groups, "uses": OrderedDict((fid, []) for fid in fids),
                  "unassigned": [], "excluded": excluded, "shared_features": set()}
        listed = methods + len(excluded)
    else:
        by_qn, stale = _validate_overrides(overrides, set(endpoint_qns))
        result = {"mode": "list", **_list_plan(mcm, index, list(endpoint_qns), by_qn)}
        listed = len(endpoint_qns)
    all_groups = [g for gs in result["groups"].values() for g in gs]
    on_roadmap = sum(len(g["qnames"]) + len(g["triggers"]) for g in all_groups)
    result["summary"] = {
        "source": source or ("mcm data operations" if endpoint_qns is None else "endpoint list"),
        "mode": result["mode"],
        "endpoint_methods": listed,
        "on_roadmap": on_roadmap,
        "endpoint_lines": sum(1 for g in all_groups if g["verb"]),
        "fallback_lines": sum(1 for g in all_groups if not g["verb"]),
        "triggers": sum(len(g["triggers"]) for g in all_groups),
        "overridden": sum(1 for g in all_groups if g["override"]),
        "excluded": result["excluded"],
        "unassigned": result["unassigned"],
        "attached_by_name": result.get("attached_by_name", []),
        "repaired_calls": result.get("repaired_calls", []),
        "stale_overrides": stale,
        "warnings": warnings,
        "ticks_carried_by_qname": [],
        "ticks_dropped": [],
        "consistent": not result["unassigned"] and not stale,
    }
    return result


def _endpoint_key(g) -> str:
    return f"{g['verb']} '{g['path']}'" if g["verb"] else f"`{g['qnames'][0]}`"


def _carry_ticks(index, p, existing_text):
    """Decide which new lines are ticked, from the ticks in the current file.

    Endpoint line: ticked when its ``VERB '/path'`` (or backtick qname) was ticked, or when its first qualified
    name — the transpile target — was the first qualified name of a ticked line (the verb or path changed).
    Feature: ticked only when a feature of that name was ticked. A ticked name that no longer exists is reported
    as dropped; it is never re-derived from endpoint ticks (the unit test gate decides feature completion).

    Returns (ticked group ids, ticked feature ids, carried-by-qname list, dropped list).
    """
    checked_features, _ = _parse_checked(existing_text)
    old = _parse_ticked_endpoints(existing_text)
    old_keys = {o["key"] for o in old}
    old_first = {o["qname"] for o in old if o["qname"]}
    feats = index.get("features", [])
    groups = [(fid, g) for fid, gs in p["groups"].items() for g in gs]

    ticked, carried, matched = set(), [], set()
    for _, g in groups:
        key, first = _endpoint_key(g), g["qnames"][0]
        if key in old_keys:
            ticked.add(id(g))
            matched |= {i for i, o in enumerate(old) if o["key"] == key}
        if first in old_first:
            ticked.add(id(g))
            for i, o in enumerate(old):
                if o["qname"] == first:
                    matched.add(i)
                    if o["key"] != key:
                        carried.append({"qualified_name": first, "was": o["key"], "now": key})

    where = {}
    for fid, g in groups:
        for q in g["qnames"][1:]:
            where.setdefault(q, f"now listed under {_endpoint_key(g)} after `{g['qnames'][0]}`")
        for q in g["triggers"]:
            where.setdefault(q, f"now a trigger of {_endpoint_key(g)} (`{g['qnames'][0]}`)")
    dropped = [{"kind": "endpoint", "line": o["key"], "qualified_name": o["qname"],
                "reason": where.get(o["qname"]) or ("no longer an endpoint method on the roadmap" if o["qname"]
                                                    else "no line with this verb and path, and the old line names "
                                                         "no qualified name")}
               for i, o in enumerate(old) if i not in matched]

    # Feature ticks are carried by name only. A feature tick is never inferred from its endpoint ticks: the
    # orchestrator leaves a feature [ ] with every endpoint [x] while its canonical unit test gate fails or is
    # escalated, and a rebuild must not turn that into "complete".
    names = {f.get("name") for f in feats}
    ticked_features = {_fid(f, i) for i, f in enumerate(feats, start=1) if f.get("name") in checked_features}
    dropped += [{"kind": "feature", "line": f"**{n}**", "qualified_name": None,
                 "reason": "no feature has this name now (renamed or regrouped); re-tick the feature it became only "
                           "if that feature passed its unit test gate"}
                for n in sorted(checked_features - names)]
    return ticked, ticked_features, carried, dropped


def render(mcm, index: dict, p: dict, existing_text: str = "") -> str:
    """Return the full roadmap markdown for a plan from ``plan()``.

    Ticks in ``existing_text`` are carried forward (see ``_carry_ticks``). The ticks carried by qualified name and
    the ticks that could not be carried are added to ``p["summary"]`` (``ticks_carried_by_qname``,
    ``ticks_dropped``) and listed under *Endpoint consistency*; a dropped tick makes ``consistent`` false.
    """
    ticked, ticked_features, carried, dropped = _carry_ticks(index, p, existing_text)
    s = p["summary"]
    s["ticks_carried_by_qname"], s["ticks_dropped"] = carried, dropped
    s["consistent"] = not s["unassigned"] and not s["stale_overrides"] and not dropped

    lines: list[str] = [
        "# Product Roadmap",
        "",
        "> **Auto-generated** — do not edit the endpoint lines by hand.",
        "> Re-run `features` to refresh this file.",
        "> Tick a checkbox once the corresponding API endpoint is implemented.",
        "",
    ]

    def _intent(f_index_entry: dict) -> str:
        screens = f_index_entry.get("screens", [])
        if not screens:
            return ""
        key = screens[0]["key"] if isinstance(screens[0], dict) else screens[0]
        part = mcm.screens.get(key, {}).get("primary")
        if part is None:
            return ""
        raw = (part.get("cognitive") or {}).get("intent") or ""
        sentence = raw.split(".")[0].strip()
        return sentence + "." if sentence and not sentence.endswith(".") else sentence

    for i, f in enumerate(index.get("features", []), start=1):
        name = f["name"]
        intent = _intent(f)
        intent_part = f" — {intent}" if intent else ""
        depends = f.get("depends_on", [])
        dep_note = (
            f" *(depends on {', '.join(d['id'] if isinstance(d, dict) else d for d in depends)})*"
            if depends else ""
        )
        fid = _fid(f, i)
        feat_tick = "x" if fid in ticked_features else " "
        lines.append(f"{i}. [{feat_tick}] **{name}**{intent_part} `{f['effort']}`{dep_note}")

        groups = p["groups"].get(fid, [])
        uses = p["uses"].get(fid, [])
        for g in groups:
            key = _endpoint_key(g)
            tick = "x" if id(g) in ticked else " "
            if g["verb"]:
                lines.append(f"   - [{tick}] {key} ({', '.join(g['qnames'])})")
            else:
                lines.append(f"   - [{tick}] {key}")
                if p["mode"] == "list":
                    lines.append(f"     *({g.get('fallback_reason') or 'no data operation found in the MCM for this method'})*")
            if g["triggers"]:
                lines.append(f"     *(also called by: {', '.join(g['triggers'])})*")
            if g["override"]:
                lines.append(f"     *(verb and path set in {ENDPOINT_OVERRIDES_FILE})*")
        for _, g in uses:
            what = _endpoint_key(g)
            mine = [q for q in g["qnames"] + g["triggers"] if p.get("records", {}).get(q, {}).get("feature") == fid]
            lines.append(f"   *(uses {what} from {g['feature']}: {', '.join(mine)})*")
        if not groups and not uses:
            lines.append(_SHARED_ONLY if fid in p["shared_features"] else _NO_ENDPOINTS)
        lines.append("")

    lines += _consistency_section(p["summary"])
    return "\n".join(lines)


def _n(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _consistency_section(s: dict) -> list[str]:
    """Footer listing everything that keeps the roadmap from matching the endpoint list. Empty when clean."""
    dropped, carried = s.get("ticks_dropped", []), s.get("ticks_carried_by_qname", [])
    if s["mode"] != "list" and not (s["excluded"] or s["stale_overrides"] or s["warnings"] or dropped or carried):
        return []
    out = ["## Endpoint consistency", ""]
    if s["mode"] == "list":
        out.append(f"Endpoint methods come from {s['source']}: {s['endpoint_methods']} listed, "
                   f"{s['on_roadmap']} on the roadmap ({_n(s['endpoint_lines'], 'endpoint line')}, "
                   f"{s['fallback_lines']} without a verb/path, {s['triggers']} grouped as triggers), "
                   f"{len(s['excluded'])} excluded by override, {len(s['unassigned'])} not on any feature.")
    else:
        out.append(f"Endpoint methods come from {s['source']}: {s['on_roadmap']} on the roadmap.")
    out.append("")
    if s["unassigned"]:
        out += ["**Not on any feature** — fix the MCM or the grouping, then re-run `features`:", ""]
        out += [f"- `{u['qualified_name']}` — {u['reason']}" for u in s["unassigned"]] + [""]
    if s["attached_by_name"]:
        out += ["**Placed by qualified name** — the MCM does not attach these methods to their screen:", ""]
        out += [f"- `{q}`" for q in s["attached_by_name"]] + [""]
    if s["repaired_calls"]:
        out += ["**Call edges corrected from source code** — the MCM links these calls to a same-named method "
                "of another class:", ""]
        out += [f"- `{r['caller']}` → `{r['code_target']}` (MCM: `{r['mcm_target']}`)"
                for r in s["repaired_calls"]] + [""]
    if s["excluded"]:
        out += [f"**Excluded by {ENDPOINT_OVERRIDES_FILE}:**", ""]
        out += [f"- `{e['qualified_name']}` — {e['reason']} ({e['by']})" for e in s["excluded"]] + [""]
    if s["stale_overrides"]:
        out += [f"**Overrides in {ENDPOINT_OVERRIDES_FILE} that were not applied:**", ""]
        out += [f"- entry {o['index']}"
                + (f" (`{o['qualified_name']}`)" if isinstance(o.get("qualified_name"), str) else "")
                + f" — {o['problem']}" for o in s["stale_overrides"]] + [""]
    if dropped:
        out += ["**Ticks not carried forward** — check these by hand; the orchestrator will treat them as not done:",
                ""]
        out += [f"- {d['line']}" + (f" (`{d['qualified_name']}`)" if d["qualified_name"] and d["line"] !=
                                    f"`{d['qualified_name']}`" else "") + f" — {d['reason']}" for d in dropped] + [""]
    if carried:
        out += ["**Ticks carried by qualified name** — the verb or path changed:", ""]
        out += [f"- `{c['qualified_name']}`: {c['was']} → {c['now']}" for c in carried] + [""]
    if s["warnings"]:
        out += ["**Warnings:**", ""] + [f"- {w}" for w in s["warnings"]] + [""]
    return out


def build(mcm, index: dict, existing_text: str = "", endpoint_qns=None, overrides=None,
          source=None, warnings=None) -> str:
    """Return the full roadmap markdown text (``plan()`` + ``render()``).

    Parameters
    ----------
    mcm:
        Loaded MCM object.
    index:
        The features index dict as written to features.json. Uses: id, name,
        effort, screens, depends_on.
    existing_text:
        Current contents of features-roadmap.md (if any); its ticks are kept.
    endpoint_qns:
        The endpoint method list (None → legacy mode, endpoints from data operations).
    overrides:
        Entries of endpoint-overrides.json.
    """
    p = plan(mcm, index, endpoint_qns=endpoint_qns, overrides=overrides, source=source, warnings=warnings)
    return render(mcm, index, p, existing_text=existing_text)
