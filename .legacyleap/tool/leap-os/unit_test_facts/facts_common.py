"""Shared helpers: JSON output, atomic writes, hashing, case-id slugs, paths and schema loading.

Nothing in this package knows a programming language. Language words only ever come from the MCM
(identity.language) or from an adapter manifest.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

SCHEMA_VERSION = "1.0"
SCHEMAS_DIR = Path(__file__).resolve().parent / "schemas"
FEATURE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
CASE_ID_RE = re.compile(r"^CTC-[A-Z0-9][A-Z0-9-]*-[0-9]{3}$")


class ToolError(Exception):
    """A problem the caller can fix (code 1) or an environment error (code 2)."""

    def __init__(self, message, code=1, **extra):
        super().__init__(message)
        self.message = message
        self.code = code
        self.extra = extra


def emit(obj, code=0):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=1) + "\n")
    sys.exit(code)


def now_iso():
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def today():
    return _dt.date.today().isoformat()


# ------------------------------------------------------------------ files

def write_atomic(path: Path, text: str) -> None:
    """Write *text* to *path* through a sibling .tmp file and os.replace()."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def write_json(path: Path, doc) -> None:
    write_atomic(path, json.dumps(doc, ensure_ascii=False, indent=1) + "\n")


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ToolError(f"file not found: {path}", 2)
    except json.JSONDecodeError as exc:
        raise ToolError(f"not valid JSON: {path}: {exc}", 2)


def read_json_if(path: Path):
    return read_json(path) if path.is_file() else None


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_dumps(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical_sha(obj) -> str:
    return sha256_bytes(canonical_dumps(obj).encode("utf-8"))


def load_schema(name: str) -> dict:
    return json.loads((SCHEMAS_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ case-id slugs

def slug(text: str) -> str:
    """Upper-case, every run of characters outside A-Z 0-9 becomes one dash, dashes trimmed."""
    s = re.sub(r"[^A-Za-z0-9]+", "-", text or "").strip("-").upper()
    return s or "UNIT"


def _last_segment(qn):
    return (qn or "").split(".")[-1] if qn else ""


def _arity(unit):
    """The number that follows the unit name in a qualified name (a parameter count), if any."""
    name = re.escape(unit.get("name") or "")
    m = re.search(r"(?:^|\.)" + name + r"\.([0-9]+)(?:\.|$)", unit.get("qualified_name") or "")
    return m.group(1) if m else None


def case_prefixes(units):
    """Map part_id -> case id prefix ("CTC-<SLUG>") for a list of unit dicts.

    Rule: slug(unit name). Units that end up with the same slug are told apart in three steps,
    each applied only to units still colliding: add "-" + slug(last segment of the parent's
    qualified name); add "-A" + arity (the parameter count in the qualified name); add "-V" + a
    position (1-based, by part_id order). The result depends on the units given, so it is computed
    from the whole inventory and copied into evidence.json (id_prefix) when evidence is written.
    """
    by_id = {u["part_id"]: u for u in units}
    slugs = {pid: slug(u.get("name")) for pid, u in by_id.items()}

    def parent_step(pid, cur):
        seg = _last_segment(by_id[pid].get("parent"))
        return f"{cur}-{slug(seg)}" if seg else cur

    def arity_step(pid, cur):
        a = _arity(by_id[pid])
        return f"{cur}-A{a}" if a is not None else cur

    steps = [parent_step, arity_step]
    for step in steps:
        counts = Counter(slugs.values())
        for pid in sorted(by_id):
            if counts[slugs[pid]] > 1:
                slugs[pid] = step(pid, slugs[pid])
    counts = Counter(slugs.values())
    seen = Counter()
    for pid in sorted(by_id):
        if counts[slugs[pid]] > 1:
            seen[slugs[pid]] += 1
            slugs[pid] = f"{slugs[pid]}-V{seen[slugs[pid]]}"
    return {pid: f"CTC-{s}" for pid, s in slugs.items()}


# ------------------------------------------------------------------ context

class Ctx:
    """Paths and lazily loaded inputs for one run."""

    def __init__(self, args):
        self.root = Path(args.root).resolve()
        self.mcm_path = self._rp(args.mcm)
        self.features_path = self._rp(args.features)
        self.specs = self._rp(args.specs_dir)
        self.config_dir = self._rp(args.config_dir)
        if getattr(args, "legacy_root", None):
            self.legacy_root = self._rp(args.legacy_root)
        else:
            lc = self._meta_legacy_code()
            self.legacy_root = self._rp(lc) if lc else self.root
        self._mcm = None
        self._features = None

    def _meta_legacy_code(self):
        """Return the legacy_code value from .legacyleap/metadata.json, or None."""
        for rel in (".legacyleap/metadata.json", "metadata.json"):
            p = self.root / rel
            if p.is_file():
                try:
                    meta = json.loads(p.read_text(encoding="utf-8"))
                    lc = meta.get("legacy_code")
                    if lc and isinstance(lc, str) and not Path(lc).is_absolute():
                        return lc
                except Exception:
                    pass
        return None

    def _rp(self, p):
        p = Path(p)
        return p if p.is_absolute() else self.root / p

    @property
    def mcm(self):
        if self._mcm is None:
            import mcm_reader
            if not self.mcm_path.is_file():
                raise ToolError(f"MCM not found: {self.mcm_path}", 2)
            self._mcm = mcm_reader.MCM(self.mcm_path, self)
        return self._mcm

    @property
    def features(self):
        if self._features is None:
            import mcm_reader
            self._features = mcm_reader.Features(self.features_path)
        return self._features

    # --- spec files
    @property
    def inventory_path(self):
        return self.specs / "inventory.json"

    def fdir(self, fid):
        if not FEATURE_ID_RE.match(fid or ""):
            raise ToolError(f"invalid feature id: {fid!r}", 2)
        return self.specs / fid

    def fpath(self, fid, name):
        return self.fdir(fid) / name

    def rel(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.root).as_posix()
        except ValueError:
            return str(path)

    def inventory(self):
        doc = read_json_if(self.inventory_path)
        if doc is None:
            raise ToolError(f"inventory not found: {self.rel(self.inventory_path)}; run inventory first", 1,
                            code_name="inventory_missing")
        return doc
