"""Group screens into features using MCM evidence only, then derive ids, order, dependencies and effort.

The profile's `features.strategy` picks the grouping; both record rule, reason and evidence per membership.

screen_rules (default; WinForms-style apps where each form writes its own tables), first match wins:
  1. platform        screen has no Designer part (no user surface) while other screens do
  2. authentication  screen key names an authentication surface (login / sign-in / logon / splash / auth)
  3. shell           screen opens >= 3 other screens (navigation evidence) and writes no data object
  4. data            screens that write (INSERT/UPDATE/DELETE) the same data object, transitively
  5. attach          a remaining screen joins the single data feature it opens, else the single data
                     feature it is opened from, else the single feature sharing a >= 4 char name prefix
  6. standalone      anything left gets its own feature

entry_footprint (layered and web apps where writes happen in services / repositories):
  1. entries         UI entry points from the profile; without UI evidence, the CALLS graph roots
  2. footprint       each entry's reach over CALLS; code reached by many entries is shared (platform)
  3. platform        shared code and code no entry reaches
  4. authentication  entry key names an authentication surface
  5. shell           entry opens >= 3 entries over CALLS and its footprint writes nothing
  6. affinity        entries joined by weighted evidence: shared written objects (rarer objects weigh more,
                     hub objects written by most entries are dropped), shared non-shared code, navigation,
                     name prefix; edges at or above `features.merge_threshold` merge, strongest first
  7. support         non-entry code joins the single feature whose entries call it most, else platform

Both strategies then apply `feature-overrides.json` (rule `override`), so a reviewed correction replays
deterministically.
"""

from __future__ import annotations

import math
import re
from collections import Counter, OrderedDict, defaultdict

import overrides as _overrides
from mcm import WRITE_OPS, cog, metric, qn
EFFORT_LOC = ((100, "XS"), (250, "S"), (700, "M"), (1600, "L"))
EFFORT_METHODS = ((5, "XS"), (15, "S"), (40, "M"), (90, "L"))
TOKEN_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")


def kebab(s):
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", str(s))
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def title(s):
    return " ".join(w.capitalize() for w in kebab(s).split("-") if w)


def _effort(loc, methods, limits=None):
    limits = limits or {}
    by_loc = [tuple(x) for x in limits.get("loc", EFFORT_LOC)]
    by_methods = [tuple(x) for x in limits.get("methods", EFFORT_METHODS)]
    for limit, size in (by_loc if loc > 0 else by_methods):
        if (loc if loc > 0 else methods) < limit:
            return size
    return "XL"


def tokens(key):
    """Words of a screen key plus each adjacent pair joined: SignInForm -> sign, in, form, signin, inform."""
    words = [w.lower() for w in TOKEN_RE.findall(str(key).split("/")[-1])]
    return set(words) | {a + b for a, b in zip(words, words[1:])}


def auth_token(mcm, key):
    """The token that makes `key` an authentication surface, or None. Whole words, so Author is not auth."""
    wanted = mcm.profile.get("features.authentication_tokens")
    if wanted:
        hit = sorted(tokens(key) & {t.lower() for t in wanted})
        return hit[0] if hit else None
    m = mcm.profile.regex("features.authentication_key_regex").search(key)
    return m.group(0) if m else None


def prefix_len(a, b):
    n = 0
    while n < min(len(a), len(b)) and a[n].lower() == b[n].lower():
        n += 1
    return n


class _Features:
    def __init__(self):
        self.feats, self.member = OrderedDict(), {}

    def add(self, slug, name, kind, entries, rule=None):
        base, n = slug, 2
        while slug in self.feats:
            slug, n = f"{base}-{n}", n + 1
        self.feats[slug] = {"slug": slug, "name": name, "kind": kind, "membership": []}
        for entry in entries:
            self.join(slug, *entry, rule=rule or kind)
        return slug

    def join(self, slug, key, reason, evidence, rule=None, **extra):
        self.feats[slug]["membership"].append({"screen": key, "rule": rule or self.feats[slug]["kind"],
                                               "reason": reason, "evidence": evidence, **extra})
        self.member[key] = slug


def group(mcm, overrides=None):
    """Features with ids, order and dependencies; also sets `mcm.grouping` (strategy, hubs, overrides report)."""
    strategy = mcm.profile.get("features.strategy", "screen_rules")
    fs = _Features()
    report = {"strategy": strategy, "hub_objects": [], "shared_code": []}
    if strategy == "entry_footprint":
        _group_footprint(mcm, fs, report)
    else:
        _group_screen_rules(mcm, fs)
    report.update(_overrides.apply(mcm, fs, overrides or {}, kebab, title))
    keys = list(mcm.screens)
    for f in fs.feats.values():
        f["membership"].sort(key=lambda m: keys.index(m["screen"]))
        f["screens"] = [m["screen"] for m in f["membership"]]
    mcm.grouping = report
    return _plan(mcm, fs.feats, fs.member)


def _group_screen_rules(mcm, fs):
    keys = list(mcm.screens)
    nav = {k: sorted({e["to_screen"] for e in mcm.navigation(k)}) for k in keys}
    feats, member, add = fs.feats, fs.member, fs.add

    platform = [k for k in keys if not mcm.is_ui(k)]
    if platform:
        reason = mcm.profile.get("features.platform_reason", "not a user-facing entry point")
        add("platform", "Platform", "platform",
            [(k, reason, [qn(mcm.screens[k]["primary"])]) for k in platform])
    auth = [(k, auth_token(mcm, k)) for k in keys if k not in member and auth_token(mcm, k)]
    if auth:
        add("authentication", "Authentication", "authentication",
            [(k, f"screen key '{k}' names an authentication surface ('{t}')", [qn(mcm.screens[k]["primary"])])
             for k, t in auth])
    for k in keys:
        if k not in member and not mcm.owned(k) and len(nav[k]) >= 3:
            add(kebab(k), title(k), "shell",
                [(k, f"opens {len(nav[k])} screens ({', '.join(nav[k])}) and writes no data object",
                  sorted({e["via"] for e in mcm.navigation(k)}))])

    parent, owner = {}, {}

    def find(x):
        while parent.setdefault(x, x) != x:
            x = parent[x]
        return x

    for k in keys:
        if k in member or not mcm.owned(k):
            continue
        find(k)
        for obj in mcm.owned(k):
            if obj in owner:
                parent[find(k)] = find(owner[obj])
            else:
                owner[obj] = k
    clusters = OrderedDict()
    for k in keys:
        if k in parent:
            clusters.setdefault(find(k), []).append(k)
    for members in clusters.values():
        writes = defaultdict(int)
        for k in members:
            for o in mcm.screen_operations(k):
                if o["operation"] in WRITE_OPS:
                    writes[o["object"]] += 1
        primary = sorted(writes, key=lambda o: (-writes[o], o))[0]
        table = primary.split(".", 1)[-1]
        entries = []
        for k in members:
            ops = [o for o in mcm.screen_operations(k) if o["operation"] in WRITE_OPS]
            entries.append((k, "writes " + ", ".join(sorted({f"{o['object']} ({o['operation']})" for o in ops})),
                            sorted({o["method"] for o in ops})))
        add(kebab(table), title(table), "data", entries)

    data_slugs = {s for s, f in feats.items() if f["kind"] == "data"}

    changed = True
    while changed:
        changed = False
        for k in keys:
            if k in member:
                continue
            opens = sorted({member[t] for t in nav[k] if member.get(t) in data_slugs})
            opened_by = sorted({member[s] for s in keys if k in nav[s] and member.get(s) in data_slugs})
            named = sorted({member[t] for t in member if prefix_len(k, t) >= 4 and 2 * prefix_len(k, t) >= min(len(k), len(t))})
            for cands, why in ((opens, "opens"), (opened_by, "is opened from"), (named, "shares a name prefix with")):
                if len(cands) == 1:
                    slug = cands[0]
                    if why == "shares a name prefix with":
                        peers = [t for t in member if member[t] == slug and prefix_len(k, t) >= 4]
                        reason, ev = f"{why} {', '.join(sorted(peers))}", [qn(mcm.screens[k]["primary"])]
                    elif why == "opens":
                        peers = [t for t in nav[k] if member.get(t) == slug]
                        reason = f"{why} {', '.join(peers)}"
                        ev = sorted({e["via"] for e in mcm.navigation(k) if e["to_screen"] in peers})
                    else:
                        peers = [s for s in keys if k in nav[s] and member.get(s) == slug]
                        reason = f"{why} {', '.join(peers)}"
                        ev = sorted({e["via"] for s in peers for e in mcm.navigation(s) if e["to_screen"] == k})
                    fs.join(slug, k, reason, ev, rule="attach")
                    changed = True
                    break
    for k in keys:
        if k not in member:
            add(kebab(k), title(k), "standalone", [(k, "no grouping rule matched", [qn(mcm.screens[k]["primary"])])])


def _roots(mcm, keys):
    """Screens no other screen calls, that call something themselves."""
    out = []
    for k in keys:
        ids = [p.get("id") for p in mcm.screen_parts(k)] + [m.get("id") for m in mcm.screens[k]["methods"]]
        callers = {mcm.part_screen.get(c) for i in ids for c in mcm.in_calls.get(i, [])} - {k, None}
        calls = any(mcm.out_calls.get(i) for i in ids)
        if not callers and calls:
            out.append(k)
    return out


def _group_footprint(mcm, fs, report):
    keys = list(mcm.screens)

    def cfg(name, default):
        return mcm.profile.get(f"features.{name}", default)

    if mcm.has_ui_evidence():
        entries, entry_kind = [k for k in keys if mcm.is_ui(k)], "UI entry point"
    else:
        entries, entry_kind = (_roots(mcm, keys) or keys), "CALLS graph root"
    entry_set = set(entries)
    n = max(1, len(entries))
    max_hops = int(cfg("max_hops", 8))
    first = {e: mcm.reach(e, entry_set, max_hops=max_hops)[0] for e in entries}
    callers_of = Counter(t for e in entries for t in first[e] if t not in entry_set)
    shared = {t for t, c in callers_of.items()
              if c >= int(cfg("shared_min_entries", 4)) and c > float(cfg("shared_ratio", 0.4)) * n}
    reach, walked = {}, {}
    for e in entries:
        reach[e], ids = mcm.reach(e, entry_set, frozenset(shared), max_hops)
        walked[e] = {qn(mcm.by_id[i]) for i in ids if mcm.part_screen.get(i) not in shared}
    support = {e: sorted(t for t in reach[e] if t not in entry_set and t not in shared) for e in entries}
    reached = {t for e in entries for t in support[e]}
    use_text = bool(mcm.profile.get("navigation.use_text", False))
    nav = {e: sorted({x["to_screen"] for x in mcm.navigation(e)
                      if x["to_screen"] in entry_set and (use_text or x["evidence"] == "CALLS relationship")})
           for e in entries}

    def ops_of(e):
        """The entry's own operations plus those of the support methods its calls actually reach."""
        return mcm.screen_operations(e) + [o for k in support[e] for o in mcm.screen_operations(k)
                                           if o["method"] in walked[e]]

    writes = {e: Counter(o["object"] for o in ops_of(e) if o["operation"] in WRITE_OPS) for e in entries}
    report["shared_code"] = [{"screen": t, "called_from_entries": callers_of[t]} for t in sorted(shared)]

    # platform: shared code and code no entry point reaches
    platform = [k for k in keys if k not in entry_set and (k in shared or k not in reached)]
    if platform:
        fs.add("platform", "Platform", "platform",
               [(k, f"shared code: reached from {callers_of[k]} of {n} entry points" if k in shared
                 else "no entry point reaches it over CALLS", [qn(mcm.screens[k]["primary"])]) for k in platform])

    auth = [(e, auth_token(mcm, e)) for e in entries if auth_token(mcm, e)]
    if auth:
        fs.add("authentication", "Authentication", "authentication",
               [(e, f"entry key '{e}' names an authentication surface ('{t}')", [qn(mcm.screens[e]["primary"])])
                for e, t in auth])
    for e in entries:
        if e not in fs.member and not writes[e] and len(nav[e]) >= 3:
            fs.add(kebab(e), title(e), "shell",
                   [(e, f"opens {len(nav[e])} entry points ({', '.join(nav[e])}) and its footprint writes nothing",
                     sorted({x["via"] for x in mcm.navigation(e) if x["to_screen"] in nav[e]}))])

    rest = [e for e in entries if e not in fs.member]
    df = Counter(o for e in rest for o in writes[e])
    hubs = sorted(o for o, c in df.items()
                  if c >= int(cfg("hub_min_entries", 3)) and c > float(cfg("hub_ratio", 0.3)) * max(1, len(rest)))
    report["hub_objects"] = [{"object": o, "written_by_entries": df[o]} for o in hubs]
    weights = {"write": 1.0, "shared_code": 1.0, "navigation": 0.6, "name_prefix": 0.5, **(cfg("weights", {}) or {})}
    edges = {}

    def bump(a, b, w, why):
        e = edges.setdefault((a, b), [0.0, []])
        e[0] += w
        e[1].append(why)

    for i, a in enumerate(rest):
        for b in rest[i + 1:]:
            for o in sorted((set(writes[a]) & set(writes[b])) - set(hubs)):
                bump(a, b, weights["write"] * (1.0 + math.log(len(rest) / df[o])), f"both write {o}")
            for s in sorted(set(support[a]) & set(support[b])):
                common = sorted(q for q in walked[a] & walked[b] if mcm.part_screen.get(mcm.by_qn[q].get("id")) == s)
                if common:
                    bump(a, b, weights["shared_code"], f"both call {common[0]}")
            if b in nav[a] or a in nav[b]:
                bump(a, b, weights["navigation"], f"{a if b in nav[a] else b} opens {b if b in nav[a] else a}")
            ka, kb = a.split("/")[-1], b.split("/")[-1]
            pl = prefix_len(ka, kb)
            if pl >= 4 and 2 * pl >= min(len(ka), len(kb)):
                bump(a, b, weights["name_prefix"], f"name prefix '{ka[:pl]}'")

    threshold = float(cfg("merge_threshold", 1.0))
    parent = {e: e for e in rest}

    def find(x):
        while parent[x] != x:
            x = parent[x]
        return x

    for (a, b), (w, _) in sorted(edges.items(), key=lambda kv: (-kv[1][0], kv[0])):
        if w >= threshold and find(a) != find(b):
            ra, rb = sorted((find(a), find(b)), key=rest.index)
            parent[rb] = ra
    clusters = OrderedDict()
    for e in rest:
        clusters.setdefault(find(e), []).append(e)

    def link(a, b):
        return edges.get((a, b)) or edges.get((b, a)) or [0.0, []]

    for members in clusters.values():
        total = Counter()
        for e in members:
            total.update(writes[e])
        if total:
            primary = sorted(total, key=lambda o: (-total[o], o))[0].split(".", 1)[-1]
            slug, name, kind = kebab(primary), title(primary), "data"
        else:
            last = members[0].split("/")[-1]
            slug, name, kind = kebab(members[0]), title(last), "group" if len(members) > 1 else "standalone"
        entries_in = []
        for e in members:
            peers = sorted((p for p in members if p != e), key=lambda p: (-link(e, p)[0], rest.index(p)))
            if peers and link(e, peers[0])[0] > 0:
                reason = f"{'; '.join(link(e, peers[0])[1])} (with {peers[0]}, weight {link(e, peers[0])[0]:.2f})"
            elif writes[e]:
                reason = "footprint writes " + ", ".join(sorted(writes[e]))
            else:
                reason = f"{entry_kind} with no affinity to other entry points"
            ev = sorted({o["method"] for o in ops_of(e) if o["operation"] in WRITE_OPS}) or [qn(mcm.screens[e]["primary"])]
            entries_in.append((e, reason, ev))
        fs.add(slug, name, kind, entries_in, rule="affinity")

    # confidence: share of an entry's affinity that points into its own feature
    by_feature = defaultdict(list)
    for e in rest:
        by_feature[fs.member[e]].append(e)
    for slug, members in by_feature.items():
        for m in fs.feats[slug]["membership"]:
            e = m["screen"]
            scores = {s: round(sum(link(e, p)[0] for p in ps if p != e), 2) for s, ps in by_feature.items()}
            own = scores.get(slug, 0.0)
            best = max((v for s, v in scores.items() if s != slug), default=0.0)
            m["confidence"] = round(own / (own + best), 2) if own + best > 0 else 1.0
            m["candidates"] = [{"feature": s, "score": v} for s, v in
                               sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:2] if v > 0]

    # support code joins the feature whose entries call it most (an entry that writes through it counts twice);
    # a tie goes to platform
    for t in [k for k in keys if k not in fs.member]:
        votes = Counter()
        for e in entries:
            if t in support[e] and e in fs.member:
                votes[fs.member[e]] += 2 if any(o["method"] in walked[e] and o["operation"] in WRITE_OPS
                                                for o in mcm.screen_operations(t)) else 1
        ranked = votes.most_common()
        callers = sorted(e for e in entries if t in support[e])
        if ranked and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]):
            fs.join(ranked[0][0], t, f"called from {', '.join(callers)}", [qn(mcm.screens[t]["primary"])], rule="support")
        else:
            if "platform" not in fs.feats:
                fs.add("platform", "Platform", "platform", [])
            fs.join("platform", t, "called equally from features " + ", ".join(sorted(votes)),
                    [qn(mcm.screens[t]["primary"])], rule="platform")


def _plan(mcm, feats, member):
    owners = defaultdict(set)
    for f in feats.values():
        f["behavior_loc"] = sum(metric(mcm.screens[k]["primary"], "loc")
                                + sum(metric(x, "loc") for x in mcm.screens[k]["extras"]) for k in f["screens"])
        f["designer_loc"] = sum(metric(mcm.screens[k]["designer"], "loc") if mcm.screens[k]["designer"] else 0
                                for k in f["screens"])
        f["method_count"] = sum(len(mcm.screens[k]["methods"]) for k in f["screens"])
        f["owned_objects"] = sorted({o for k in f["screens"] for o in mcm.owned(k)})
        f["lookup_objects"] = sorted({o for k in f["screens"] for o in mcm.looked_up(k)} - set(f["owned_objects"]))
        for obj in f["owned_objects"]:
            owners[obj].add(f["slug"])

    platform = sorted(s for s, f in feats.items() if f["kind"] == "platform")
    auth = sorted(s for s, f in feats.items() if f["kind"] == "authentication")
    deps = {s: {} for s in feats}
    for s, f in feats.items():
        if f["kind"] == "authentication":
            deps[s].update({p: "platform" for p in platform})
        elif f["kind"] != "platform":
            deps[s].update({a: "authentication" for a in auth})
            for k in f["screens"]:
                for c in mcm.calls_to_platform(k):
                    p = member.get(c["screen"])
                    if p and p != s:
                        deps[s].setdefault(p, f"calls {c['screen']}")
            if f["owned_objects"]:
                for obj in f["lookup_objects"]:
                    for o in sorted(owners.get(obj, ())):
                        if o == s:
                            continue
                        prev = deps[s].get(o)
                        if prev is None:
                            deps[s][o] = f"reads {obj}"
                        elif prev.startswith("reads "):
                            deps[s][o] = f"{prev}, {obj}"

    broken = []
    while True:
        cycle = _cycle({s: set(d) for s, d in deps.items()})
        if not cycle:
            break
        edges = [(cycle[i], cycle[i + 1]) for i in range(len(cycle) - 1)]

        def weight(e):
            reads = deps[e[0]][e[1]].replace("reads ", "").split(", ")
            return sum(1 for o in mcm.operations.values() if o["object"] in reads and o["operation"] in WRITE_OPS
                       and member.get(o["screen"]) == e[1])

        victim = min(edges, key=lambda e: (not deps[e[0]][e[1]].startswith("reads "), weight(e), e))
        broken.append({"cycle": cycle, "removed": {"from": victim[0], "to": victim[1]}, "owner_writes": weight(victim)})
        del deps[victim[0]][victim[1]]

    depth = {}

    def d(s):
        if s not in depth:
            depth[s] = 1 + max((d(x) for x in deps[s]), default=-1)
        return depth[s]

    order = sorted(feats, key=lambda s: (d(s), -(feats[s]["behavior_loc"] + feats[s]["designer_loc"]), s))
    width = max(2, len(str(len(order))))
    ids = {s: f"F{i + 1:0{width}d}-{s}" for i, s in enumerate(order)}
    out = []
    for s in order:
        f = feats[s]
        loc = f["behavior_loc"] + f["designer_loc"]
        screen_parts = sorted((p for k in f["screens"] for p in mcm.screen_parts(k)), key=lambda p: mcm.order[p.get("id")])
        methods = sorted((m for k in f["screens"] for m in mcm.screens[k]["methods"] + mcm.screens[k]["designer_methods"]),
                         key=lambda p: mcm.order[p.get("id")])
        out.append({
            "id": ids[s], "slug": s, "name": f["name"], "kind": f["kind"],
            "intent": cog(mcm.screens[f["screens"][0]]["primary"], "intent"),
            "screens": f["screens"], "membership": f["membership"],
            "depends_on": [{"id": ids[x], "reason": deps[s][x]} for x in sorted(deps[s], key=lambda x: ids[x])],
            "dependency_depth": depth[s],
            "effort": {"size": _effort(loc, f["method_count"], mcm.profile.get("features.effort")), "basis": "loc" if loc > 0 else "method_count",
                       "behavior_loc": f["behavior_loc"], "designer_loc": f["designer_loc"],
                       "method_count": f["method_count"]},
            "owned_objects": f["owned_objects"], "lookup_objects": f["lookup_objects"],
            "qualified_names": [qn(p) for p in screen_parts] + [qn(m) for m in methods],
        })
    return out, broken


def _cycle(graph):
    color, stack = {}, []

    def visit(n):
        color[n] = 1
        stack.append(n)
        for m in sorted(graph[n]):
            if color.get(m) == 1:
                return stack[stack.index(m):] + [m]
            if m not in color:
                c = visit(m)
                if c:
                    return c
        stack.pop()
        color[n] = 2
        return None

    for n in sorted(graph):
        if n not in color:
            c = visit(n)
            if c:
                return c
    return None
