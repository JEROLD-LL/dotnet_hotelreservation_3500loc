"""Read the MCM, features.json and the legacy code. Everything here is read-only.

Only generic MCM fields are used: identity (name, qualified_name, language, file_path, line_start,
line_end), kind, parent_id, structural.metrics, cognitive (intent, behavior, external_dependencies,
semantic_profile) and CALLS relationships.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from facts_common import ToolError, sha256_file

# Kinds that only ever contain other parts, whatever the language calls them.
CONTAINER_KINDS = {"class", "form", "module", "interface", "struct", "enum", "namespace", "trait", "package",
                   "file", "assembly", "library", "type", "record", "mixin", "object"}
# Kinds that are members of a unit, not units.
MEMBER_KINDS = {"field", "property", "variable", "constant", "enummember", "attribute", "import", "parameter",
                "event"}


def _g(d, *keys):
    for k in keys:
        d = (d or {}).get(k) if isinstance(d, dict) else None
    return d


class MCM:
    def __init__(self, path: Path, ctx):
        self.path = path
        self.ctx = ctx
        self.sha256 = sha256_file(path)
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ToolError(f"MCM is not valid JSON: {exc}", 2)
        nodes = doc.get("nodes") or {}
        self.parts = list(nodes.get("parts") or [])
        self.by_id = {p["id"]: p for p in self.parts if "id" in p}
        self.by_qn = {}
        for p in self.parts:
            self.by_qn.setdefault(self.qn(p), p)
        self.other_ids = {n.get("id") for key in ("assemblies", "boundary_calls") for n in (nodes.get(key) or [])}
        self.metadata = doc.get("metadata") or {}
        self.children = defaultdict(list)
        for p in self.parts:
            pid = p.get("parent_id")
            if pid in self.by_id:
                self.children[pid].append(p["id"])
        self.calls = defaultdict(list)
        self.callers = Counter()
        for r in doc.get("relationships") or []:
            if r.get("type") == "CALLS" and r.get("from") in self.by_id and r.get("to") in self.by_id:
                self.calls[r["from"]].append(r["to"])
                if r["from"] != r["to"]:
                    self.callers[r["to"]] += 1
        self._container_kinds = None

    # --- accessors
    @staticmethod
    def ident(p, key):
        return (p.get("identity") or {}).get(key)

    def qn(self, p):
        return self.ident(p, "qualified_name") or ""

    @staticmethod
    def cog(p, key):
        return (p.get("cognitive") or {}).get(key)

    @staticmethod
    def metric(p, key):
        return int(_g(p, "structural", "metrics", key) or 0)

    # --- units
    def container_kinds(self):
        """Kinds whose parts mostly contain other parts (plus the well-known container names)."""
        if self._container_kinds is None:
            total, with_kids = Counter(), Counter()
            for p in self.parts:
                k = (p.get("kind") or "").lower()
                total[k] += 1
                if p["id"] in self.children:
                    with_kids[k] += 1
            found = {k for k in total if with_kids[k] / total[k] >= 0.5}
            self._container_kinds = found | CONTAINER_KINDS
        return self._container_kinds

    def is_unit(self, p):
        k = (p.get("kind") or "").lower()
        return k not in self.container_kinds() and k not in MEMBER_KINDS

    def container_of(self, p):
        """Nearest ancestor that is a container (the class or module a unit lives in)."""
        seen, cur = set(), p
        while cur is not None and cur["id"] not in seen:
            seen.add(cur["id"])
            parent = self.by_id.get(cur.get("parent_id"))
            if parent is None:
                return None
            if (parent.get("kind") or "").lower() in self.container_kinds():
                return parent
            cur = parent
        return None

    def ancestors(self, p, limit=12):
        out, cur = [], p
        for _ in range(limit):
            cur = self.by_id.get(cur.get("parent_id"))
            if cur is None:
                break
            out.append(cur)
        return out

    def dependencies(self, p):
        """The parsed external_dependencies list, or (None, raw text) when it cannot be parsed."""
        raw = self.cog(p, "external_dependencies")
        if raw in (None, "", []):
            return [], None
        if isinstance(raw, list):
            return [d for d in raw if isinstance(d, dict)], None
        if isinstance(raw, dict):
            return [raw], None
        try:
            val = json.loads(raw)
        except (TypeError, ValueError):
            return [], str(raw)
        if isinstance(val, dict):
            val = [val]
        return [d for d in val if isinstance(d, dict)] if isinstance(val, list) else [], None

    def dependency_types(self, p):
        deps, _ = self.dependencies(p)
        return sorted({str(d.get("dependency_type")).upper() for d in deps if d.get("dependency_type")})

    def semantic(self, p):
        sp = self.cog(p, "semantic_profile") or {}
        return {k: list(sp.get(k) or []) for k in ("inputs", "outputs", "key_operations")}

    def knows(self, ref):
        """True when ref names a part id, an assembly or boundary-call id, or a part's qualified name."""
        ref = ref.split("#", 1)[0]
        return ref in self.by_id or ref in self.other_ids or ref in self.by_qn

    # --- code
    def code_dirs(self):
        root, leg = self.ctx.root, self.ctx.legacy_root
        out = []
        for d in (leg, leg / "legacy_code", root, root / "legacy_code"):
            if d not in out:
                out.append(d)
        return out

    def find_code_file(self, rel):
        if not rel:
            return None
        for base in self.code_dirs():
            cand = base / rel
            if cand.is_file():
                return cand
        return None

    def snapshot_file(self, p):
        """The exact text the scan kept for a part. code_file may hold a path from the machine that ran the scan,
        so only its file name is used, looked up under scan_assessment_reports/code/part/."""
        base = self.ctx.root / "scan_assessment_reports" / "code" / "part"
        names = []
        cf = p.get("code_file")
        if cf:
            names.append(str(cf).replace("\\", "/").rsplit("/", 1)[-1])
        names.append(f"{p['id']}.txt")
        for n in names:
            if (base / n).is_file():
                return base / n
        return None

    def code_for(self, p):
        """The unit's code with file line numbers where they can be found.

        The MCM's line_start / line_end are relative to the part's own text, not to the file, so they are kept
        under mcm_line_start / mcm_line_end and not used for citations. basis tells how the file lines were found:
        "file" (the text was located in the file), "estimated" (the unit was found by name), "unknown".
        """
        info = {"file_path": self.ident(p, "file_path"), "mcm_line_start": self.ident(p, "line_start"),
                "mcm_line_end": self.ident(p, "line_end"), "file_line_start": None, "file_line_end": None,
                "basis": "unknown", "text": None, "numbered": None}
        f = self.find_code_file(info["file_path"])
        flines = f.read_text(encoding="utf-8", errors="replace").splitlines() if f else None
        snap = self.snapshot_file(p)
        if snap is not None:
            info["text"] = snap.read_text(encoding="utf-8", errors="replace")
            if flines is not None:
                at = _locate(flines, info["text"].splitlines())
                if at is not None:
                    info["file_line_start"], info["file_line_end"], info["basis"] = at + 1, at + len(info["text"].splitlines()), "file"
        elif flines is not None:
            name = self.ident(p, "name") or ""
            span = max(int(info["mcm_line_end"] or 1) - int(info["mcm_line_start"] or 1), 0)
            pat = re.compile(r"\b" + re.escape(name) + r"\b\s*\(") if name else None
            at = next((i for i, ln in enumerate(flines) if pat and pat.search(ln)), None)
            if at is not None:
                end = min(at + span, len(flines) - 1)
                info["text"] = "\n".join(flines[at:end + 1])
                info["file_line_start"], info["file_line_end"], info["basis"] = at + 1, end + 1, "estimated"
        if info["text"] is not None and info["file_line_start"] is not None:
            a = info["file_line_start"]
            info["numbered"] = "\n".join(f"{a + i:>5} | {ln}" for i, ln in enumerate(info["text"].splitlines()))
        return info

    def line_count(self, rel):
        f = self.find_code_file(rel)
        if f is None:
            return None
        return len(f.read_text(encoding="utf-8", errors="replace").splitlines())


class Features:
    """features.json reduced to what this tool needs."""

    def __init__(self, path: Path):
        self.path = path
        self.exists = path.is_file()
        self.doc = {}
        if self.exists:
            try:
                self.doc = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise ToolError(f"features.json is not valid JSON: {exc}", 2)
        self.list = list(self.doc.get("features") or [])
        self.by_id = {f["id"]: f for f in self.list if "id" in f}
        self.owner = {}
        for f in self.list:
            names = list(f.get("qualified_names") or []) + [s.get("qualified_name") for s in f.get("screens") or []]
            for qn in names:
                if qn:
                    self.owner.setdefault(qn, f["id"])

    def order(self):
        """Feature ids, every feature after the ones it depends on (list order otherwise)."""
        done, out, visiting = set(), [], set()

        def visit(fid):
            if fid in done or fid in visiting or fid not in self.by_id:
                return
            visiting.add(fid)
            for dep in self.by_id[fid].get("depends_on") or []:
                visit(dep)
            visiting.discard(fid)
            done.add(fid)
            out.append(fid)

        for f in self.list:
            visit(f["id"])
        return out

    def feature_of(self, mcm: MCM, part):
        fid = self.owner.get(mcm.qn(part))
        if fid:
            return fid
        for anc in mcm.ancestors(part):
            fid = self.owner.get(mcm.qn(anc))
            if fid:
                return fid
        return None


def _locate(file_lines, snippet_lines):
    """Index of the first file line where snippet_lines appear in order (compared without surrounding space), or None."""
    want = [ln.strip() for ln in snippet_lines]
    while want and not want[0]:
        want.pop(0)
    while want and not want[-1]:
        want.pop()
    if not want:
        return None
    n = len(want)
    for i in range(len(file_lines) - n + 1):
        if file_lines[i].strip() == want[0] and all(file_lines[i + k].strip() == want[k] for k in range(1, n)):
            return i
    return None
