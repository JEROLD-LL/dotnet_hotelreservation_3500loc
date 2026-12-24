#!/usr/bin/env python3
"""fsd_inventory.py: deterministic inventories for the universal FSD refine pipeline (no model).

Read from the application's code, in any of the stacks the pipeline supports (PHP/Laravel, Java/Spring/servlets/EJB,
C# and VB.NET (MVC, WebForms, services), Node/Express, Python/Django/Flask/Celery, Angular/React/Vue front ends):

- roles: role enums and constants, role seeders, `[Authorize(Roles=...)]`, `@PreAuthorize`/`hasRole`, `@RolesAllowed`,
  `@Secured`, `IsInRole`, spatie roles and role middleware, Django groups and role choices, with each role's on-screen
  label when the code has one. Entries that are obviously not people (a duplicate, a test or system account, a
  recipient list) are kept with `excluded` set to the reason.
- jobs: Laravel console commands (`$signature`, `$description`; the generator's default "Command description" is
  empty), the console schedule (Kernel, routes/console.php, schedules kept in config files), queued jobs; Spring
  `@Scheduled`, EJB `@Schedule`, Quartz; Hangfire, Quartz.NET, hosted and Windows services, timers; node-cron, cron,
  node-schedule, agenda, bull; Celery tasks and beat, APScheduler, Django management commands; crontab files. Each
  job has its schedule when the code schedules it ("not scheduled in code" otherwise), what it does to users
  (notifications, records), and a scope: functional, mixed or technical, with the reason (`classify_job`).
- navigation: menu entries from layout and menu templates (Blade, Razor, WebForms, JSP, Angular/React/Vue nav
  components, menu config arrays) with each entry's target (an internal route, an external site, a form opened on
  the page), and the screens (views, pages, routes) no menu entry leads to.
- desktop (WinForms in C# and VB.NET, WPF): the menu items and toolbar buttons of each form or window, with their menu,
  shortcut key and click handler, marked `does_nothing` (with the reason) when no handler runs or the handler has no
  statements; and the forms and windows themselves (`forms`), each one no code outside its own files creates or shows
  listed with the screens no menu opens.

    python3 fsd_inventory.py <source_root> [out.json]
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

SCHEMA_VERSION = 1
SKIP_DIRS = {".git", ".svn", ".hg", "node_modules", "vendor", "bower_components", "obj", "coverage", ".idea", ".vscode",
             "__pycache__", ".venv", "venv", "site-packages", ".angular", ".next", ".nuxt", "test", "tests", "__tests__",
             "spec", "specs", "e2e", "testing", "fixtures", "migrations_backup", "wwwroot"}
# Folders that are build output, packages or runtime data at the top of the tree, but can hold application code deeper
# down (Node and Ruby keep jobs and roles in lib/, a monorepo keeps its apps in packages/).
ROOT_SKIP_DIRS = {"dist", "build", "target", "bin", "out", "env", "packages", "storage", "cache", "tmp", "temp", "logs",
                  "assets", "lib", "libs"}
BUILD_OUTPUT_DIRS = {"dist", "build", "target", "bin", "out"}   # skipped at any depth beside a build manifest
BUILD_MANIFEST_RE = re.compile(r"(?i)^(?:.+\.(?:csproj|vbproj|fsproj)|pom\.xml|build\.gradle(?:\.kts)?|package\.json|angular\.json)$")
TEST_SEGMENT_RE = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")


def is_test_dir(name: str) -> bool:
    """A test project or folder by whole name segment: App.Tests, app-test, app_tests, UnitTests; not Contests."""
    if name.lower() in SKIP_DIRS:
        return False
    segments = re.split(r"[.\-_]", name)
    words = TEST_SEGMENT_RE.findall(segments[-1])
    return bool(words) and words[-1].lower() in ("test", "tests") and (len(segments) > 1 or len(words) > 1)


def skip_dir(name: str, depth: int, siblings: List[str]) -> bool:
    low = name.lower()
    if low in SKIP_DIRS or name.startswith(".") or is_test_dir(name):
        return True
    if depth == 0 and low in ROOT_SKIP_DIRS:
        return True
    if low in BUILD_OUTPUT_DIRS and any(BUILD_MANIFEST_RE.match(f) for f in siblings):
        return True
    return False
# A test class by whole word (UserServiceTest.java, Tests.cs, App.Test.cs), not a name ending in "test" (Contest.cs).
TEST_FILE_RE = re.compile(r"(?:(?:^|(?<=[a-z0-9._-]))Tests?\.(?:java|cs|vb|kt|php)$|(?i:^tests?\.(?:java|cs|vb|kt|php)$)|"
                          r"(?i:_test\.(?:py|go)$|^test_[^/]*\.py$|\.(?:spec|test)\.[jt]sx?$))")
TEXT_SUFFIXES = (".php", ".java", ".kt", ".groovy", ".scala", ".cs", ".vb", ".fs", ".js", ".jsx", ".mjs", ".cjs", ".ts",
                 ".tsx", ".vue", ".svelte", ".py", ".rb", ".go", ".cshtml", ".vbhtml", ".razor", ".aspx", ".ascx",
                 ".master", ".jsp", ".jspf", ".html", ".htm", ".xhtml", ".erb", ".twig", ".ftl", ".ejs", ".hbs", ".pug",
                 ".xml", ".json", ".yml", ".yaml", ".config", ".cron", ".crontab", ".sql", ".xaml", ".myapp")
MAX_FILE_BYTES = 1_000_000
MAX_FILES = 40_000
LIST_LIMIT = 400          # items per inventory kept in the JSON (the counts are always complete)
UNLINKED_LIMIT = 60

# ---------------------------------------------------------------------------------------------------------------- files


class Source:
    """The application's files (tests, vendored and built code left out), read once each."""

    def __init__(self, root: Path):
        self.root = root
        self.files: List[Tuple[str, Path]] = []
        self._text: Dict[str, str] = {}
        for current, dirs, names in os.walk(root):
            depth = len(Path(current).relative_to(root).parts)
            dirs[:] = sorted(d for d in dirs if not skip_dir(d, depth, names)
                             and not (d.lower() == "env" and (Path(current) / d / "pyvenv.cfg").is_file()))
            for name in sorted(names):
                if not name.lower().endswith(TEXT_SUFFIXES) and name.lower() not in ("crontab",):
                    continue
                if TEST_FILE_RE.search(name):
                    continue
                path = Path(current) / name
                self.files.append((path.relative_to(root).as_posix(), path))
                if len(self.files) >= MAX_FILES:
                    return

    def text(self, rel: str) -> str:
        if rel not in self._text:
            path = self.root / rel
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    self._text[rel] = ""
                else:
                    self._text[rel] = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                self._text[rel] = ""
        return self._text[rel]

    def matching(self, *suffixes: str) -> Iterable[Tuple[str, str]]:
        for rel, _ in self.files:
            if rel.lower().endswith(suffixes):
                text = self.text(rel)
                if text:
                    yield rel, text


def line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def ref(rel: str, text: str, index: int) -> str:
    return f"{rel}:{line_of(text, index)}"


def strip_comments(text: str, suffix: str) -> str:
    """Block and line comments blanked (lengths kept, so offsets and line numbers stay right)."""
    blank = lambda m: re.sub(r"[^\n]", " ", m.group(0))
    if suffix in (".py", ".rb", ".yml", ".yaml", ".cron", ".crontab"):
        return re.sub(r"(?m)^[ \t]*#[^\n]*", blank, text)
    if suffix == ".vb":
        return re.sub(r"(?m)^[ \t]*'[^\n]*", blank, text)
    text = re.sub(r"/\*[\s\S]*?\*/", blank, text)
    return re.sub(r"(?m)^[ \t]*//[^\n]*", blank, text)


def matching_brace(text: str, start: int, open_ch: str = "{", close_ch: str = "}") -> int:
    """Index of the bracket closing the one at `start` (strings skipped), or the end of the text."""
    depth, i, quote = 0, start, ""
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "'\"`":
            quote = ch
        elif ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return len(text)


# ----------------------------------------------------------------------------------------------------------- words

ACRONYMS = {"api", "sms", "vp", "hr", "it", "id", "ceo", "cfo", "qa", "rn", "lpn", "ppec", "nth", "ipea", "ccr", "neo",
            "url", "pdf", "csv", "gp", "rcm", "cdc", "ui", "db"}


def split_identifier(name: str) -> List[str]:
    """Words of a code identifier: camelCase, PascalCase, snake_case, kebab-case, dotted and colon names."""
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    name = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", name)
    return [w for w in re.split(r"[^A-Za-z0-9]+", name) if w]


def humanize(name: str) -> str:
    """A code identifier in words: SUPER_ADMIN -> Super Admin, sendDueCcrEmail -> Send Due CCR Email."""
    words = split_identifier(name)
    out = []
    for w in words:
        lw = w.lower()
        out.append(w.upper() if lw in ACRONYMS or (w.isupper() and len(w) <= 3 and len(words) > 1 and lw not in ("and", "of", "to", "the"))
                   else ("of" if lw == "of" else "and" if lw == "and" else w.capitalize() if w.isupper() or w.islower() else w))
    return " ".join(out)


def string_literals(text: str) -> List[str]:
    return [a or b for a, b in re.findall(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"", text)]


# ----------------------------------------------------------------------------------------------------------- roles

ROLE_CONTAINER_RE = re.compile(r"(?i)(?:roles?|usertypes?|user_types?|accounttypes?|persona)")
NOT_PERSON_RES = (
    (re.compile(r"(?i)(?:^|_)(?:duplicate|dup|deprecated|unused|legacy|old|obsolete|test|testing|dummy|demo|sample)(?:_|$)"),
     "marked duplicate, deprecated or test in its name"),
    (re.compile(r"(?i)^(?:role_)?(?:system|sys|api|bot|service|service_account|cron|scheduler|daemon|machine|webhook|"
                r"integration|internal|root|superuser|none|null|unknown|default)(?:_?(?:user|account|role))?$"),
     "a system account, not a person"),
    (re.compile(r"(?i)(?:^|_)(?:notifications?|alerts?|mailing_?list|recipients?|distribution)$"),
     "a notification recipient list, not a person"),
)


def role_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", re.sub(r"(?i)^role_", "", name.strip()).lower()).strip("_")


class Roles:
    def __init__(self):
        self.items: Dict[str, dict] = {}

    def add(self, name: str, source: str, how: str, label: str = "") -> None:
        name = name.strip().strip("'\"")
        if not name or len(name) > 60 or not re.search(r"[A-Za-z]", name) or re.search(r"[$\\{}()<>]", name):
            return
        key = role_key(name)
        if not key:
            return
        item = self.items.get(key)
        if item is None:
            item = self.items[key] = {"name": re.sub(r"(?i)^ROLE_", "", name), "label": "", "sources": [], "found_by": []}
        if label and not item["label"]:
            item["label"] = label.strip()
        if source not in item["sources"] and len(item["sources"]) < 4:
            item["sources"].append(source)
        if how not in item["found_by"]:
            item["found_by"].append(how)

    def result(self) -> List[dict]:
        out, by_label = [], {}
        # an enum or constant list is the authority; a name found only in a check is kept when no list exists, or when it
        # names a role the lists do not hold
        for item in self.items.values():
            label = item["label"] or humanize(item["name"])
            entry = {"name": item["name"], "label": label, "label_from_code": bool(item["label"]),
                     "source": item["sources"][0], "found_by": item["found_by"], "fsd_scope": True}
            for pattern, reason in NOT_PERSON_RES:
                if pattern.search(item["name"]):
                    entry.update(fsd_scope=False, excluded=reason)
                    break
            first = by_label.get(label.lower())
            if entry["fsd_scope"] and first is not None:
                entry.update(fsd_scope=False, excluded=f"same on-screen label as {first['name']}")
            if entry["fsd_scope"]:
                by_label.setdefault(label.lower(), entry)
            out.append(entry)
        return out


PHP_ENUM_RE = re.compile(r"\benum\s+(\w+)\s*(?::\s*\w+)?\s*(?:implements[^{]+)?\{")
PHP_CASE_RE = re.compile(r"^\s*case\s+(\w+)\s*(?:=\s*([^;]+))?;", re.M)
LABEL_PAIR_RES = (
    re.compile(r"(?:self|static|\w+)::(\w+)(?:->value)?\s*=>\s*(?:__\(\s*)?['\"]([^'\"\n]{2,60})['\"]"),     # PHP match/array
    re.compile(r"case\s+(?:self::|static::)?(\w+)\s*:\s*return\s+(?:__\(\s*)?['\"]([^'\"\n]{2,60})['\"]"),   # switch
)
CLASS_RE = re.compile(r"\b(?:class|interface|object)\s+(\w+)")
CONST_RE = re.compile(r"^\s*(?:public\s+|final\s+|static\s+|private\s+|protected\s+)*const\s+(?:string\s+|int\s+)?(\w+)\s*=\s*['\"]?([^'\";\n]*)['\"]?\s*;", re.M)
JAVA_ENUM_RE = re.compile(r"\benum\s+(\w+)\s*(?:implements[^{]+)?\{")
CS_ENUM_RE = re.compile(r"\benum\s+(\w+)\s*(?::\s*\w+)?\s*\{")
VB_ENUM_RE = re.compile(r"(?im)^\s*(?:Public\s+|Friend\s+|Private\s+)?Enum\s+(\w+)[^\n]*\n([\s\S]*?)^\s*End\s+Enum")
VB_CONST_RE = re.compile(r"(?im)^\s*(?:Public\s+|Friend\s+)?(?:Shared\s+)?Const\s+(\w+)\s+As\s+String\s*=\s*\"([^\"]+)\"")
PY_ENUM_RE = re.compile(r"^class\s+(\w+)\s*\(([^)]*)\)\s*:\s*\n((?:[ \t]+[^\n]*\n|\s*\n)+)", re.M)
CHECK_RES = (  # (pattern, how, group holding one or more names)
    (re.compile(r"\b(?:has|is)(?:Any)?Role\s*\(\s*([^)]{1,200})\)"), "role check"),
    (re.compile(r"\bhasAuthority\s*\(\s*['\"]ROLE_([^'\"]+)['\"]"), "role check"),
    (re.compile(r"\bhasAnyAuthority\s*\(\s*([^)]{1,200})\)"), "role check"),
    (re.compile(r"@RolesAllowed\s*\(\s*\{?([^)}]{1,200})"), "@RolesAllowed"),
    (re.compile(r"@Secured\s*\(\s*\{?([^)}]{1,200})"), "@Secured"),
    (re.compile(r"\bisUserInRole\s*\(\s*(['\"][^'\"]+['\"])"), "role check"),
    (re.compile(r"\bIsInRole\s*\(\s*(\"[^\"]+\")"), "role check"),
    (re.compile(r"\bAuthorize\s*\(\s*Roles\s*:?=\s*(\"[^\"]+\")"), "[Authorize(Roles)]"),
    (re.compile(r"\.roles\s*\(\s*((?:\"[^\"]+\"\s*,?\s*)+)\)"), "configured users"),
    (re.compile(r"<role-name>\s*([^<\s]+)\s*</role-name>"), "web.xml security role"),
    (re.compile(r"['\"]role:([\w|,\-]+)['\"]"), "role middleware"),
    (re.compile(r"@role\s*\(\s*'([^']+)'"), "Blade @role"),
    (re.compile(r"\b(?:assignRole|syncRoles|removeRole)\s*\(\s*((?:['\"][^'\"]+['\"]\s*,?\s*)+)\)"), "spatie role"),
    (re.compile(r"\bRole::(?:create|findOrCreate|firstOrCreate|updateOrCreate)\s*\(\s*(?:\[\s*['\"]name['\"]\s*=>\s*)?(['\"][^'\"]+['\"])"), "role seeder"),
    (re.compile(r"new\s+IdentityRole(?:<\w+>)?\s*\(\s*(\"[^\"]+\")"), "role seeder"),
    (re.compile(r"\bRoles\.CreateRole\s*\(\s*(\"[^\"]+\")"), "role seeder"),
    (re.compile(r"\bGroup\.objects\.(?:get_or_create|create)\s*\(\s*name\s*=\s*(['\"][^'\"]+['\"])"), "Django group"),
    (re.compile(r"\bgroups__name(?:__in)?\s*=\s*\[?((?:['\"][^'\"]+['\"]\s*,?\s*)+)"), "Django group"),
    (re.compile(r"@(?:roles_required|roles_accepted|role_required|requires_roles?)\s*\(\s*((?:['\"][^'\"]+['\"]\s*,?\s*)+)"), "role decorator"),
    (re.compile(r"\b(?:authorize|requireRole|checkRole|requireRoles|allowRoles|permit)\s*\(\s*\[?((?:['\"][\w\-]+['\"]\s*,?\s*)+)\]?\s*\)"), "role middleware"),
    (re.compile(r"\broles?\s*:\s*\[((?:\s*['\"][\w\-]+['\"]\s*,?)+)\s*\]"), "route roles"),
    (re.compile(r"\.role\s*(?:===|==|!==|!=)\s*(['\"][\w\-]+['\"])"), "role check"),
    (re.compile(r"\brole\s*:\s*\{[^}]{0,200}?\benum\s*:\s*\[([^\]]{1,300})\]"), "role field values"),
)


def _names_in(group: str) -> List[str]:
    found = string_literals(group)
    if not found:   # `hasRole(ADMIN)` or `RolesAllowed(ADMIN)` without quotes: an enum constant or a role constant
        found = [w.split(".")[-1].split("::")[-1] for w in re.findall(r"[\w.:]+", group)]
        found = [w for w in found if re.fullmatch(r"[A-Z][A-Z0-9_]{2,}", w)]
    out = []
    for s in found:
        out += [x.strip() for x in re.split(r"[,|]", s) if x.strip()]
    return out


def extract_roles(src: Source) -> List[dict]:
    roles = Roles()
    for rel, raw in src.matching(".php", ".java", ".kt", ".cs", ".vb", ".ts", ".tsx", ".js", ".jsx", ".py", ".xml",
                                 ".cshtml", ".vbhtml", ".aspx", ".jsp", ".blade.php", ".html", ".config"):
        suffix = Path(rel).suffix.lower()
        text = strip_comments(raw, suffix)
        is_seeder = bool(re.search(r"(?i)seed", rel))
        # role enums (PHP, Java, C#, TS) and enum-like classes
        for pattern in (PHP_ENUM_RE, JAVA_ENUM_RE, CS_ENUM_RE) if suffix in (".php", ".java", ".kt", ".cs", ".ts", ".tsx") else ():
            for m in pattern.finditer(text):
                if not ROLE_CONTAINER_RE.search(m.group(1)) or re.search(r"(?i)status|state|permission", m.group(1)):
                    continue
                end = matching_brace(text, m.end() - 1)
                body = text[m.end():end]
                labels = {a: b for pattern2 in LABEL_PAIR_RES for a, b in pattern2.findall(text)}
                for shown, member in re.findall(r"\[Display\(Name\s*=\s*\"([^\"]+)\"[^\]]*\]\s*(\w+)", body):
                    labels[member] = shown
                if suffix == ".php":
                    names = [(c.group(1), c.start()) for c in PHP_CASE_RE.finditer(body)]
                elif suffix in (".java", ".kt"):
                    head = body.split(";", 1)[0]
                    names = []
                    for entry in re.finditer(r"(?:^|,)\s*(?:@\w+(?:\([^)]*\))?\s*)*([A-Z][A-Z0-9_]*)\s*(\(([^)]*)\))?", head):
                        names.append((entry.group(1), entry.start(1)))
                        lit = string_literals(entry.group(3) or "")
                        if lit and entry.group(1) not in labels:
                            labels[entry.group(1)] = lit[0]
                else:   # C# / TS enums: NAME [= value],
                    names = []
                    for entry in re.finditer(r"(?:^|,|\])\s*([A-Za-z_]\w*)\s*(?:=\s*([^,\n}]+))?\s*(?=,|$|\n|})", body):
                        names.append((entry.group(1), entry.start(1)))
                        lit = string_literals(entry.group(2) or "")
                        if suffix in (".ts", ".tsx") and lit and entry.group(1) not in labels and " " in lit[0]:
                            labels[entry.group(1)] = lit[0]
                for name, at in names:
                    roles.add(name, ref(rel, text, m.end() + at), "role list", labels.get(name, ""))
        if suffix in (".php", ".cs", ".java", ".ts"):
            for m in CLASS_RE.finditer(text):
                if not re.search(r"(?i)^(?:user)?roles?(?:constants?|names?|types?)?$", m.group(1)):
                    continue
                end = matching_brace(text, text.find("{", m.end()))
                body = text[m.end():end]
                labels = {a: b for pattern2 in LABEL_PAIR_RES for a, b in pattern2.findall(body)}
                for c in CONST_RE.finditer(body):
                    if c.group(2) and len(c.group(2)) <= 40:
                        roles.add(c.group(1) if not re.search(r"[a-z]", c.group(1)) else c.group(2),
                                  ref(rel, text, m.end() + c.start()), "role constants", labels.get(c.group(1), ""))
        if suffix == ".vb":
            for m in VB_ENUM_RE.finditer(text):
                if ROLE_CONTAINER_RE.search(m.group(1)) and not re.search(r"(?i)status|state", m.group(1)):
                    for entry in re.finditer(r"(?m)^\s*([A-Za-z_]\w*)\s*(?:=[^\n]*)?$", m.group(2)):
                        roles.add(entry.group(1), ref(rel, text, m.start(2) + entry.start(1)), "role list")
            for m in re.finditer(r"(?im)^\s*(?:Public\s+|Friend\s+)?(?:NotInheritable\s+)?(?:Class|Module)\s+(\w*Roles?\w*)\s*$([\s\S]*?)^\s*End\s+(?:Class|Module)", text):
                for c in VB_CONST_RE.finditer(m.group(2)):
                    roles.add(c.group(2), ref(rel, text, m.start(2) + c.start()), "role constants")
        if suffix == ".py":
            for m in PY_ENUM_RE.finditer(text):
                if not ROLE_CONTAINER_RE.search(m.group(1)) or not re.search(r"Enum|Choices", m.group(2)):
                    continue
                for c in re.finditer(r"(?m)^[ \t]+([A-Z][A-Z0-9_]*)\s*=\s*([^\n]+)", m.group(3)):
                    lits = string_literals(c.group(2))
                    roles.add(c.group(1), ref(rel, text, m.start(3) + c.start()), "role list", lits[1] if len(lits) > 1 else "")
            for m in re.finditer(r"(?m)^\s*\w*ROLE\w*_CHOICES\s*=\s*[\[(]", text):
                end = matching_brace(text, m.end() - 1, text[m.end() - 1], "]" if text[m.end() - 1] == "[" else ")")
                for value, label in re.findall(r"\(\s*['\"]([^'\"]+)['\"]\s*,\s*(?:_\(\s*)?['\"]([^'\"]+)['\"]", text[m.end():end]):
                    roles.add(value, ref(rel, text, m.start()), "role choices", label)
        if is_seeder and suffix == ".php":   # `$roles = [[...'name' => 'x'...]]` or `table('roles')->insert([...])`
            for m in re.finditer(r"(?i)\$\w*roles?\s*=\s*\[|table\(\s*['\"]roles['\"]\s*\)\s*->\s*insert\(\s*\[", text):
                block = text[m.end() - 1:matching_brace(text, m.end() - 1, "[", "]")]
                for n in re.finditer(r"['\"](?:name|title|role|role_name|display_name)['\"]\s*=>\s*['\"]([^'\"]{2,50})['\"]", block):
                    roles.add(n.group(1), ref(rel, text, m.end() + n.start()), "role seeder")
        for pattern, how in CHECK_RES:
            for m in pattern.finditer(text):
                for name in _names_in(m.group(1)):
                    if re.fullmatch(r"[\w .&/-]{2,50}", name) and not re.fullmatch(r"(?i)role|roles|name|user|true|false|null", name):
                        roles.add(name, ref(rel, text, m.start()), how)
    out = roles.result()
    # a role list (enum, constants, choices) is the authority on which roles exist; with one, a name found only by a
    # check is kept only when it is not a near-copy of a listed role
    if any("role list" in r["found_by"] or "role constants" in r["found_by"] or "role choices" in r["found_by"] for r in out):
        for r in out:
            if r["fsd_scope"] and not set(r["found_by"]) & {"role list", "role constants", "role choices"} and not set(
                    r["found_by"]) & {"[Authorize(Roles)]", "@RolesAllowed", "web.xml security role"}:
                r.update(fsd_scope=False, excluded="not in the application's role list (found only in "
                                                   + ", ".join(r["found_by"]) + ")")
    return out


# ------------------------------------------------------------------------------------------------------------ jobs

DEFAULT_DESCRIPTIONS = {"command description", "description", "todo", "", "command"}
NOTIFY_CODE_RE = re.compile(
    r"Mail::|Notification::send|->notify(?:Now)?\(|new\s+\w+(?:Mail|Notification|Mailable)\b|\bMailable\b|MailMessage|"
    r"\bsend(?:_?mail|Mail|Email|_email|Sms|_sms|SMS|Text|Notification|Reminder)\w*\s*\(|EmailService|SmsService|SmtpClient|"
    r"JavaMailSender|MimeMessage|nodemailer|sendgrid|mailgun|twilio|Twilio|messages->create|EmailMultiAlternatives|"
    r"send_mass_mail|PushNotification|FirebaseMessaging|\bnotify\w*\(|\\Notifications\\|\\Mail\\")
NOTIFY_WORDS_RE = re.compile(r"(?i)\b(?:notif\w*|notices?|remind\w*|alerts?|e-?mails?|mails?|sms|texts?|messages?|digest|newsletter|"
                             r"send|sends|sending)\b")
WRITE_CODE_RE = re.compile(
    r"::create\(|->save\(|->update\(|::insert\(|->insert\(|updateOrCreate|firstOrCreate|::upsert|->upsert\(|->delete\(|"
    r"->increment\(|(?i:INSERT\s+INTO)|(?i:\bUPDATE\s+\w+\s+SET\b)|\.save\(|\.saveAll\(|SaveChanges|\.objects\.create|"
    r"\.objects\.update|\.update\(|\.insertOne|\.insertMany|\.updateOne|\.updateMany|executeUpdate|\.persist\(|\.merge\(|"
    r"\.bulk_create|\.bulk_update|session\.add\(|\.Add\(|\.Update\(|ExecuteNonQuery")
EXTERNAL_CODE_RE = re.compile(
    r"Http::|GuzzleHttp|curl_init|RestTemplate|WebClient|HttpClient|\baxios\b|\bfetch\(|requests\.(?:get|post)|urllib|"
    r"SoapClient|DB::connection\(\s*['\"](?!mysql)|sqlsrv|BigQuery|Snowflake|SFTP|\bftp_|Storage::disk\(\s*['\"]s3")
TECH_RES = (   # (pattern on the job's name and description, reason): technical whatever the job writes
    (r"one[\s_-]?time|onetime|one[\s_-]?off", "a one-off task"),
    (r"backfill|\bmigrat\w*|\bconvert\w* (?:old|legacy)", "a backfill or data migration"),
    (r"\bfix\w*|\brepair\w*|\bcorrect\w* (?:data|records)|\bwrong\b|\bcleanup\b|\bclean\w*|\bdedup\w*|\bduplicat\w*|"
     r"\bmerge duplicate|\brestore\w*|\bbackup\w*|\bremove\w* (?:old|zero|orphan|dangling)|\bdangling\b|\borphan\w*",
     "a data fix or clean-up"),
    (r"\btest\w*|\bdebug\w*|\bdev\b|\bsandbox|\bdemo\b|\bseed\w*|\bscaffold|\bmake\b|\bdump\b|\bsample\b", "a test or developer tool"),
    (r"\bcache\w*|\bwarm\w*|\bre-?index\w*|\bprune\b|\bpurge\b|\btruncat\w*|\bvacuum\b|\bcompact\w*|\barchive logs?\b|"
     r"\blogs?\b|\bheartbeat\b|\bhealth\s?check", "maintenance (cache, index, logs)"),
    (r"\bencrypt\w*|\bdecrypt\w*|\bsecrets?\b|\bpasswords?\b|\bcredentials?\b|\btokens?\b|\bkeys?\b(?! (?:dates?|people|contacts?))",
     "secrets or credentials"),
    (r"\bdeploy\w*|\bbuild\b|\bci\b|\bpipeline\b", "build or deployment"),
    (r"\bpermissions?\b|\bfeature\s?flags?\b|\bflags?\b|\broles? sync", "permission or feature-flag sync"),
    (r"\bbigquery\b|\bsnowflake\b|\bwarehouse\b|\bdata\s?lake\b|\betl\b|\bexport\w*\b|\bcsv\b|\breport(?:ing)? (?:table|data) sync",
     "a data export or warehouse feed"),
    (r"\bgeo\w*\b|\blat(?:itude)?\b|\blong(?:itude)?\b|\bcoordinates?\b|\bdistance\b|\bzip ?codes?\b", "geographic data upkeep"),
    (r"\bdelet\w*|\bolder th[ae]n\b|\bremov\w*", "a clean-up of old or wrong records"),
    (r"\btables?\b|\bcolumns?\b|\bfields?\b|\bdatabase\b|\bmssql\b|\bsql\b", "table-level data upkeep (its description names tables or fields)"),
)
TECH_RES = tuple((re.compile(p, re.I), reason) for p, reason in TECH_RES) + (
    # Ticket keys are upper case (ABC-123); well-known codes such as COVID-19, ISO-8601 or ICD-10 are not tickets.
    (re.compile(r"\bPD-?\d+\b|\b(?!(?:COVID|SARS|MERS|ISO|ICD|UTF|SHA|MD|RFC|PCI|HL|CVE|IPV|TLS|SSL|HTTP|GDPR|SOC|"
                r"NIST|IEC|ANSI|ASCII|ECMA|ES|PSR|PEP|JSR|WCAG|EN|BS|DIN)-)[A-Z]{2,6}-\d{2,6}\b"), "a ticket-numbered one-off"),)
SYNC_WORDS_RE = re.compile(r"(?i)\b(?:sync\w*|import\w*|pull\w*|fetch\w*|download\w*|integrat\w*|feed|resync\w*)\b")
BUSINESS_VERBS_RE = re.compile(r"(?i)\b(?:generat\w*|creat\w*|set|sets|updat\w*|assign\w*|calculat\w*|mark\w*|"
                               r"clos\w*|expir\w*|renew\w*|status\w*|bucket\w*|escalat\w*|follow-?ups?|attempts?|schedul\w*|"
                               r"track\w*|bonus\w*|reports?|refresh\w*|tracker|reminders?|calls?|requests?)\b")


def classify_job(job: dict, override: Optional[dict] = None) -> Tuple[str, str]:
    """(scope, reason): functional, mixed or technical, from the job's name, description and what its code does
    (`effects`). Technical first (one-off fixes, backfills, migrations, clean-ups, caches, test and developer tools,
    secrets, builds, permission and flag syncs, warehouse exports, table-level upkeep), then functional when it sends a
    notification, mail or SMS, then mixed for an outside-system sync that changes the application's records, functional
    for a job that creates or changes business records, technical when no user-visible effect is found. An `override`
    ({scope, reason}, from the evidence collector) wins."""
    if override and override.get("scope") in ("functional", "mixed", "technical"):
        return override["scope"], str(override.get("reason") or "set by the evidence collector")
    words = " ".join(split_identifier(job.get("name", ""))) + " " + " ".join(split_identifier(job.get("class", ""))) + " " + (
        job.get("description") or "")
    effects = job.get("effects") or {}
    if effects.get("notifies"):   # people see what it sends, whatever its name says (a password-expiry reminder)
        return "functional", f"sends a notification, mail or SMS ('{effects.get('notify_hint', '')}' in its code)"
    for pattern, reason in TECH_RES:
        m = pattern.search(words)
        if m:
            return "technical", f"{reason} ('{m.group(0).strip()}')"
    notify_words = NOTIFY_WORDS_RE.search(words)
    if notify_words:
        return "functional", f"its name or description says it notifies people ('{notify_words.group(0)}')"
    sync = SYNC_WORDS_RE.search(words)
    if sync or effects.get("external"):
        if effects.get("writes"):
            return "mixed", "an outside-system sync that changes records users see in the application"
        return "technical", "a sync with no change to the application's records found in its code"
    verb = BUSINESS_VERBS_RE.search(words)
    if effects.get("writes") and verb:
        return "functional", f"creates or changes business records ('{verb.group(0)}')"
    if effects.get("writes"):
        return "technical", "changes records, but neither its name nor its description says what users see of it"
    return "technical", "no user-visible effect found in its code"


CRON_DAYS = {"0": "Sunday", "1": "Monday", "2": "Tuesday", "3": "Wednesday", "4": "Thursday", "5": "Friday", "6": "Saturday",
             "7": "Sunday", "mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday", "fri": "Friday",
             "sat": "Saturday", "sun": "Sunday", "1-5": "weekdays", "mon-fri": "weekdays"}


def cron_words(expr: str) -> str:
    """A cron expression in plain words (5 or 6 fields; Quartz's leading seconds field dropped)."""
    fields = expr.split()
    if len(fields) in (6, 7) and re.fullmatch(r"[0-9*/?,-]+", fields[0]):
        fields = fields[1:6]
    if len(fields) != 5:
        return f"on its own schedule ({expr})"
    minute, hour, dom, month, dow = [f.replace("?", "*") for f in fields]

    def at(h: str, m: str) -> str:
        return f"{int(h):02d}:{int(m):02d}" if h.isdigit() and m.isdigit() else ""

    if all(f == "*" for f in (dom, month, dow)):
        if minute == "*" and hour == "*":
            return "every minute"
        if re.fullmatch(r"\*/\d+", minute) and hour == "*":
            return f"every {minute[2:]} minutes"
        if re.fullmatch(r"(?:0|\*)/\d+|\d+(?:,\d+)+", minute) and hour == "*":
            return f"at minutes {minute} of every hour"
        if minute.isdigit() and hour == "*":
            return "every hour" + (f" at minute {int(minute)}" if int(minute) else "")
        if minute.isdigit() and re.fullmatch(r"\*/\d+", hour):
            return f"every {hour[2:]} hours"
        if minute.isdigit() and hour.isdigit():
            return f"daily at {at(hour, minute)}"
        if minute.isdigit() and re.fullmatch(r"[\d,\-]+", hour):
            return f"daily at minute {int(minute)} of the hours {hour}"
        if minute in ("*",) and re.fullmatch(r"[\d,\-]+", hour):
            return f"every minute during the hours {hour}"
        if re.fullmatch(r"\*/\d+", minute) and re.fullmatch(r"[\d,\-]+", hour):
            return f"every {minute[2:]} minutes during the hours {hour}"
    if dom == "*" and month == "*" and dow.lower() in CRON_DAYS and minute.isdigit() and hour.isdigit():
        day = CRON_DAYS[dow.lower()]
        return f"{'on ' + day if day == 'weekdays' else 'every ' + day} at {at(hour, minute)}"
    if dom.isdigit() and month == "*" and dow == "*" and minute.isdigit() and hour.isdigit():
        return f"monthly on day {dom} at {at(hour, minute)}"
    return f"on its own schedule ({expr})"


LARAVEL_FREQ = {"everyMinute": "every minute", "everyTwoMinutes": "every 2 minutes", "everyThreeMinutes": "every 3 minutes",
                "everyFourMinutes": "every 4 minutes", "everyFiveMinutes": "every 5 minutes", "everyTenMinutes": "every 10 minutes",
                "everyFifteenMinutes": "every 15 minutes", "everyThirtyMinutes": "every 30 minutes", "hourly": "every hour",
                "everyTwoHours": "every 2 hours", "everyThreeHours": "every 3 hours", "everyFourHours": "every 4 hours",
                "everySixHours": "every 6 hours", "daily": "daily at midnight", "weekly": "weekly (Sunday at midnight)",
                "monthly": "monthly (day 1 at midnight)", "quarterly": "quarterly", "yearly": "yearly", "weekdays": "on weekdays",
                "weekends": "on weekends", "mondays": "on Mondays", "tuesdays": "on Tuesdays", "wednesdays": "on Wednesdays",
                "thursdays": "on Thursdays", "fridays": "on Fridays", "saturdays": "on Saturdays", "sundays": "on Sundays"}


def laravel_frequency(chain: str) -> str:
    out = []
    for method, args in re.findall(r"->\s*(\w+)\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)", chain):
        lits = string_literals(args)
        if method == "cron":
            out.append(cron_words(lits[-1]) if lits and len(lits[-1].split()) >= 5 else "on a cron schedule read from configuration")
        elif method in LARAVEL_FREQ:
            out.append(LARAVEL_FREQ[method])
        elif method == "at" and lits:
            if out and "at midnight" in out[-1]:
                out[-1] = out[-1].replace("at midnight", f"at {lits[0]}")
            elif out:
                out[-1] += f" at {lits[0]}"
            else:
                out.append(f"daily at {lits[0]}")
        elif method == "dailyAt":
            out.append(f"daily at {lits[0]}" if lits else "daily")
        elif method == "hourlyAt":
            out.append(f"every hour at minute {args.strip()}")
        elif method == "twiceDaily":
            hours = re.findall(r"\d+", args) or ["1", "13"]
            out.append("twice a day at " + " and ".join(f"{int(h):02d}:00" for h in hours[:2]))
        elif method in ("weeklyOn", "monthlyOn"):
            nums = re.findall(r"\d+", args.split(",")[0])
            day = CRON_DAYS.get(nums[0], nums[0]) if nums and method == "weeklyOn" else (nums[0] if nums else "")
            time = lits[0] if lits else ""
            out.append(("every " + day if method == "weeklyOn" else f"monthly on day {day}") + (f" at {time}" if time else ""))
        elif method == "between" and len(lits) >= 2:
            out.append(f"between {lits[0]} and {lits[1]}")
        elif method in ("timezone",) and lits:
            out.append(f"({lits[0]} time)")
    return ", ".join(out)


def looks_like_cron(text: str) -> bool:
    fields = text.split()
    return 5 <= len(fields) <= 7 and all(re.fullmatch(r"[\d*/,\-?LW#A-Za-z]+", f) for f in fields) and any(
        c.isdigit() or c == "*" for c in text)


def millis_literal(expr: str) -> Optional[int]:
    """A Java millisecond expression: 60000, 60_000L or 5 * 60 * 1000 (a plain product); None otherwise."""
    expr = expr.strip().strip('"')
    if not re.fullmatch(r"[\d_lL\s*]+", expr) or not re.search(r"\d", expr):
        return None
    total = 1
    for part in expr.split("*"):
        digits = part.strip().rstrip("lL").replace("_", "")
        if not digits.isdigit():
            return None
        total *= int(digits)
    return total


def interval_words(ms: Optional[int]) -> str:
    if not ms:
        return "on a fixed interval"
    for unit, size in (("hours", 3_600_000), ("minutes", 60_000), ("seconds", 1000)):
        if ms >= size and ms % size == 0:
            return f"every {ms // size} {unit if ms // size != 1 else unit[:-1]}"
    return f"every {ms / 1000:g} seconds" if ms >= 1000 else f"every {ms} milliseconds"


HANGFIRE_DAYS = {"sunday": "0", "monday": "1", "tuesday": "2", "wednesday": "3", "thursday": "4", "friday": "5", "saturday": "6"}


def hangfire_cron_words(method: str, args: str) -> str:
    """Hangfire's Cron helpers with their arguments: Daily(14, 30) is 14:30, Weekly(DayOfWeek.Friday, 9) Friday 09:00."""
    day = re.search(r"DayOfWeek\.(\w+)", args)
    nums = [int(n) for n in re.findall(r"\b\d+\b", re.sub(r"DayOfWeek\.\w+", "", args))]
    method = method.lower()
    if not nums and not day and method in ("daily", "weekly", "monthly"):
        return {"daily": "daily at midnight", "weekly": "weekly (Monday at midnight)",   # Hangfire's defaults
                "monthly": "monthly (day 1 at midnight)"}[method]
    pick = lambda i, default: str(nums[i]) if len(nums) > i else default
    if method == "minutely":
        return "every minute"
    if method == "hourly":
        return f"every hour at minute {pick(0, '0')}"
    if method == "daily":
        return cron_words(f"{pick(1, '0')} {pick(0, '0')} * * *")
    if method == "weekly":
        dow = HANGFIRE_DAYS.get(day.group(1).lower(), "1") if day else "1"
        return cron_words(f"{pick(1, '0')} {pick(0, '0')} * * {dow}")
    if method == "monthly":
        return cron_words(f"{pick(2, '0')} {pick(1, '0')} {pick(0, '1')} * *")
    if method == "yearly":
        return "yearly"
    if method == "never":
        return "never (only started by hand)"
    return "on a recurring schedule"


class Jobs:
    def __init__(self, src: Source):
        self.src = src
        self.items: List[dict] = []
        self.by_key: Dict[str, dict] = {}

    def add(self, name: str, kind: str, source: str, description: str = "", cls: str = "", code: str = "", deep: str = "",
            **extra) -> dict:
        """One job; `code` is its own code (and its parent class's), `deep` the code of the classes it uses."""
        key = (cls or name).lower()
        placeholder = self.by_key.get(key)
        if placeholder is not None and not placeholder.get("_from_schedule"):
            return placeholder
        if placeholder is None and name and (self.by_key.get(name.lower()) or {}).get("_from_schedule"):
            placeholder = self.by_key[name.lower()]   # scheduled by its signature, defined by its class
        description = re.sub(r"\s+", " ", description or "").strip()
        if description.lower().strip(" .") in DEFAULT_DESCRIPTIONS:
            description = ""
        item = {"name": name, "class": cls, "label": humanize(re.sub(r"(?i)(?:Command|Job|Task|Handler|Worker|Cron)$", "", cls or name.split(":")[-1]) or name),
                "kind": kind, "description": description, "schedule": "", "schedule_source": "", "source": source,
                "effects": {"notifies": False, "writes": bool(WRITE_CODE_RE.search(code) or WRITE_CODE_RE.search(deep)),
                            "external": bool(EXTERNAL_CODE_RE.search(code))}, **extra}
        notify = NOTIFY_CODE_RE.search(code)
        if notify:
            item["effects"].update(notifies=True, notify_hint=notify.group(0).strip(" (\\"))
        if placeholder is not None:
            # a schedule entry read before its definition (a Celery beat entry in celery.py before tasks.py): the job
            # is the definition, with its code and effects, and keeps the schedule (PR #102 review: scan order hid jobs)
            item.update(schedule=placeholder["schedule"], schedule_source=placeholder["schedule_source"])
            placeholder.clear()
            placeholder.update(item)
            item = placeholder
            self.by_key[key] = item
            if name:
                self.by_key[name.lower()] = item
            return item
        self.items.append(item)
        self.by_key[key] = item
        if name:
            self.by_key.setdefault(name.lower(), item)
        return item

    def schedule(self, target: str, when: str, source: str, enabled: bool = True) -> None:
        key = target.strip().lower().split(" ")[0]
        key = key.split("\\")[-1].replace("::class", "")
        item = self.by_key.get(key) or next((j for j in self.items if (j["class"] or "").lower() == key), None)
        if item is None:
            item = self.add(target.split(" ")[0], "scheduled command", source)
            item["_from_schedule"] = True   # its definition, read later, replaces it (see add)
        if not enabled:
            item["schedule"] = item["schedule"] or f"scheduled in code but switched off ({when})"
        else:
            item["schedule"] = when or "scheduled in code"
        item["schedule_source"] = source


def _php_class(text: str) -> str:
    m = re.search(r"\bclass\s+(\w+)", text)
    return m.group(1) if m else ""


def _php_string_expr(text: str, prop: str) -> str:
    m = re.search(r"\$" + prop + r"\s*=\s*((?:['\"][^;]*?['\"]\s*\.?\s*)+);", text)
    if not m:
        return ""
    return "".join(string_literals(m.group(1)))


def _php_related(index: Dict[str, str], src: Source, text: str) -> Tuple[str, str]:
    """(parent code, used code) of a PHP class: the class it extends (its code is the job's own), and the application
    classes it imports with `use`, one level (a command that delegates to a service is judged by what the service
    does). An import from a Mail or Notifications namespace counts as sending mail."""
    parent = ""
    m = re.search(r"\bclass\s+\w+\s+extends\s+\\?(?:[\w\\]+\\)?(\w+)", text)
    if m and m.group(1) in index and not m.group(1).endswith("Command"):
        parent = src.text(index[m.group(1)])[:80_000]
    used = []
    for full in re.findall(r"^use\s+([\w\\]+)\s*;", text, re.M):
        name = full.split("\\")[-1]
        if re.search(r"(?:^|\\)(?:Mail|Notifications?|Mailables?|Sms)\\", full):
            parent += "\nMail::  // imports " + name
        if name in index and full.startswith("App"):
            used.append(src.text(index[name])[:60_000])
    return parent, "\n".join(used[:20])


def extract_jobs(src: Source) -> List[dict]:
    jobs = Jobs(src)
    php = [(rel, strip_comments(t, ".php")) for rel, t in src.matching(".php")]
    index: Dict[str, str] = {}
    for rel, text in php:
        for m in re.finditer(r"^\s*(?:final\s+|abstract\s+)*class\s+(\w+)", text, re.M):
            index.setdefault(m.group(1), rel)
    # Laravel console commands
    for rel, text in php:
        if "$signature" not in text and not re.search(r"protected\s+\$name\s*=", text):
            continue
        if not re.search(r"extends\s+\w*Command\b", text):
            continue
        signature = _php_string_expr(text, "signature") or _php_string_expr(text, "name")
        name = signature.split()[0] if signature.split() else _php_class(text)
        parent, used = _php_related(index, src, text)
        jobs.add(name, "command", ref(rel, text, text.find("$signature") if "$signature" in text else 0),
                 _php_string_expr(text, "description"), _php_class(text), text + "\n" + parent, used)
    # queued jobs: classes that implement ShouldQueue, or concrete classes in a Jobs folder
    for rel, text in php:
        cls = re.search(r"^\s*(?:final\s+)?(abstract\s+)?class\s+(\w+)([^{]*)", text, re.M)
        if not cls or cls.group(1):
            continue
        if "ShouldQueue" in (cls.group(3) or "") or ("/Jobs/" in "/" + rel and re.search(r"function\s+handle\s*\(", text)):
            parent, used = _php_related(index, src, text)
            jobs.add(cls.group(2), "queued job", ref(rel, text, cls.start()), "", cls.group(2), text + "\n" + parent, used)
    # schedules: the console Kernel, routes/console.php, bootstrap/app.php
    for rel, text in php:
        # $schedule->command(...) in the console Kernel, or the Schedule::command(...) facade (Laravel 11 routes/console.php)
        if not re.search(r"(?:->|Schedule::)\s*(?:command|job|call)\s*\(", text):
            continue
        if not re.search(r"Schedule\b|\$schedule", text):
            continue
        for m in re.finditer(r"(?:\$schedule\s*->|Schedule::)\s*(command|job|call)\s*\(", text):
            start = m.end() - 1
            end = matching_brace(text, start, "(", ")")
            arg = text[start + 1:end]
            stmt_end = text.find(";", end)
            chain = text[end + 1:stmt_end if stmt_end > 0 else end + 400]
            lits = string_literals(arg)
            if not re.match(r"\s*(?:['\"]|new\b|\\?[\w\\]+::class)", arg):
                continue   # a command named by a variable (a loop over configuration) is read where it is configured
            cls_ref = re.search(r"(\w+)::class|new\s+([\w\\]+)", arg)
            target = lits[0] if lits else ((cls_ref.group(1) or cls_ref.group(2) or "").split("\\")[-1] if cls_ref else "")
            if not target or m.group(1) == "call":
                continue
            gated = re.search(r"if\s*\(([^)]*config\([^)]*\)[^)]*)\)\s*\{[^}]*$", text[:m.start()][-300:])
            when = laravel_frequency(chain) or "scheduled in code"
            if gated:
                when += " (when a configuration setting turns it on)"
            jobs.schedule(target, when, ref(rel, text, m.start()))
    # schedules kept in config files: 'name' => ['job' => X::class or 'command' => 'sig', 'cron' => '...', 'enabled' => bool]
    for rel, text in php:
        if "'cron'" not in text and '"cron"' not in text:
            continue
        for m in re.finditer(r"['\"]([\w:.\-]+)['\"]\s*=>\s*\[", text):
            end = matching_brace(text, m.end() - 1, "[", "]")
            block = text[m.end():end]
            if re.search(r"=>\s*\[", block) or not re.search(r"['\"]cron['\"]\s*=>", block):
                continue
            job = re.search(r"['\"]job['\"]\s*=>\s*\\?([\w\\]+)::class", block)
            command = re.search(r"['\"]command['\"]\s*=>\s*['\"]([^'\"]+)['\"]", block)
            cron = re.search(r"['\"]cron['\"]\s*=>\s*([^,\n]+)", block)
            cron_lits = string_literals(cron.group(1)) if cron else []
            enabled = not re.search(r"['\"]enabled['\"]\s*=>\s*false", block)
            target = (job.group(1).split("\\")[-1] if job else command.group(1) if command else "")
            if target:
                when = cron_words(cron_lits[-1]) if cron_lits else "on a schedule read from configuration"
                jobs.schedule(target, when, ref(rel, text, m.start()), enabled)
    # Java / Kotlin: @Scheduled (Spring), @Schedule (EJB), Quartz jobs
    for rel, raw in src.matching(".java", ".kt"):
        text = strip_comments(raw, ".java")
        cls_m = re.search(r"\bclass\s+(\w+)", text)
        cls = cls_m.group(1) if cls_m else ""
        for m in re.finditer(r"@Scheduled\s*\(([^)]*)\)|@Schedules?\s*\(([^)]*)\)", text):
            attrs = m.group(1) if m.group(1) is not None else m.group(2)
            method = re.search(r"(?:public|private|protected|void|fun)\s+[\w<>\[\]]*\s*(\w+)\s*\(", text[m.end():m.end() + 400])
            name = f"{cls}.{method.group(1)}" if method else cls
            item = jobs.add(name, "scheduled method", ref(rel, text, m.start()), "", "", text)
            item["label"] = humanize(method.group(1) if method else cls)
            cron = re.search(r"cron\s*=\s*\"([^\"]+)\"", attrs)
            rate = re.search(r"fixed(?:Rate|Delay)(?:String)?\s*=\s*([^,)]+)", attrs)
            if cron:
                when = cron_words(cron.group(1)) if not cron.group(1).startswith("${") else "on a cron schedule read from configuration"
            elif rate:
                when = interval_words(millis_literal(rate.group(1)))
            elif re.search(r"\b(?:hour|minute|dayOfWeek|dayOfMonth|second)\s*=", attrs):
                parts = dict(re.findall(r"(\w+)\s*=\s*\"([^\"]*)\"", attrs))
                when = cron_words(" ".join([parts.get("minute", "0"), parts.get("hour", "0"), parts.get("dayOfMonth", "*"),
                                            parts.get("month", "*"), parts.get("dayOfWeek", "*")]))
            else:
                when = "on a schedule read from configuration"
            item["schedule"], item["schedule_source"] = when, ref(rel, text, m.start())
        if cls and re.search(r"\bimplements\s+[\w, ]*\bJob\b|extends\s+QuartzJobBean", text) and "org.quartz" in text:
            jobs.add(cls, "Quartz job", ref(rel, text, text.find("class " + cls)), "", cls, text)
        for m in re.finditer(r"newJob\(\s*(\w+)\.class\)[\s\S]{0,600}?cronSchedule\(\s*\"([^\"]+)\"", text):
            jobs.schedule(m.group(1), cron_words(m.group(2)), ref(rel, text, m.start()))
        if cls and re.search(r"extends\s+TimerTask\b", text):
            jobs.add(cls, "timer task", ref(rel, text, text.find("class " + cls)), "", cls, text)
    # .NET (C#, VB.NET): Hangfire, Quartz.NET, hosted and Windows services, timers
    for rel, raw in src.matching(".cs", ".vb"):
        suffix = Path(rel).suffix.lower()
        text = strip_comments(raw, suffix)
        cls_m = re.search(r"(?i)\bclass\s+(\w+)", text)
        cls = cls_m.group(1) if cls_m else Path(rel).stem
        for m in re.finditer(r"RecurringJob\.AddOrUpdate(?:<(\w+)>)?\s*\(", text):
            end = matching_brace(text, m.end() - 1, "(", ")")
            args = text[m.end():end]
            lits = string_literals(args)
            call = re.search(r"=>\s*(?:\w+\.)?(\w+)\s*\(", args)
            target = m.group(1) or (call.group(1) if call else "")
            ids = [lit for lit in lits if not looks_like_cron(lit)]
            crons = [lit for lit in lits if looks_like_cron(lit)]
            name = ids[0] if ids and args.lstrip().startswith(('"', "@", "$")) else target or (ids[0] if ids else "")
            cron = re.search(r"Cron\.(\w+)\s*\(([^)]*)\)", args)
            when = (cron_words(crons[-1]) if crons else hangfire_cron_words(cron.group(1), cron.group(2)) if cron
                    else "on a recurring schedule")
            item = jobs.add(name, "recurring job", ref(rel, text, m.start()), "", target, text)
            item["schedule"], item["schedule_source"] = when, ref(rel, text, m.start())
        if re.search(r"(?i)(?::|Implements)\s*[\w., ]*\bIJob\b", text) and re.search(r"(?i)\bExecute\s*\(", text):
            jobs.add(cls, "Quartz.NET job", ref(rel, text, cls_m.start() if cls_m else 0), "", cls, text)
        for m in re.finditer(r"(?i)WithIdentity\s*\(\s*\"([^\"]+)\"[\s\S]{0,400}?WithCronSchedule\s*\(\s*\"([^\"]+)\"", text):
            jobs.schedule(m.group(1), cron_words(m.group(2)), ref(rel, text, m.start()))
        for m in re.finditer(r"(?i)JobBuilder\.Create(?:<|\(Of\s+)(\w+)[\s\S]{0,600}?WithCronSchedule\s*\(\s*\"([^\"]+)\"", text):
            jobs.schedule(m.group(1), cron_words(m.group(2)), ref(rel, text, m.start()))
        if re.search(r"(?i)(?::|Inherits|Implements)\s*[\w., ]*\b(?:BackgroundService|IHostedService|ServiceBase)\b", text):
            interval = re.search(r"TimeSpan\.From(Seconds|Minutes|Hours|Days)\s*\(\s*(\d+)", text)
            item = jobs.add(cls, "background service", ref(rel, text, cls_m.start() if cls_m else 0), "", cls, text)
            if interval and not item["schedule"]:
                item["schedule"] = f"every {interval.group(2)} {interval.group(1).lower()} while the service runs"
                item["schedule_source"] = item["source"]
        for m in re.finditer(r"(?i)New\s+(?:System\.Timers\.|System\.Threading\.)?Timer\s*\(\s*([^)]*)\)", text):
            if re.search(r"(?i)Windows\.Forms|\.Designer\.|Inherits\s+(?:System\.Windows\.Forms\.)?Form\b|:\s*Form\b", text + rel):
                break
            item = jobs.add(cls, "timer", ref(rel, text, m.start()), "", cls, text)
            ms = re.findall(r"\b(\d{4,})\b", m.group(1))
            if ms and not item["schedule"]:
                item["schedule"] = f"every {int(ms[-1]) // 60000} minutes" if int(ms[-1]) >= 60000 else f"every {int(ms[-1]) // 1000} seconds"
                item["schedule_source"] = item["source"]
    # Node: node-cron, cron, node-schedule, agenda, bull / bullmq, server-side setInterval
    for rel, raw in src.matching(".js", ".mjs", ".cjs", ".ts"):
        if re.search(r"(?i)(?:^|/)(?:src/app|public|client|frontend|static)/", rel) or rel.endswith(".d.ts"):
            continue
        text = strip_comments(raw, ".js")
        stem = Path(rel).stem
        for m in re.finditer(r"\b(?:cron\.schedule|schedule\.scheduleJob|new\s+CronJob)\s*\(\s*(?:(['\"`])([^'\"`]+)\1\s*,\s*)?(['\"`])([^'\"`]+)\3", text):
            expr = m.group(4) if len(m.group(4).split()) >= 5 else (m.group(2) or "")
            name_lit = m.group(2) if m.group(2) and len(m.group(2).split()) < 5 else ""
            near = re.search(r"(?:function\s+|const\s+|async\s+)(\w+)", text[m.end():m.end() + 300])
            name = name_lit or (near.group(1) if near else f"{stem} schedule {line_of(text, m.start())}")
            item = jobs.add(f"{stem}:{name}", "cron job", ref(rel, text, m.start()), "", "", text)
            item["label"] = humanize(name)
            item["schedule"], item["schedule_source"] = cron_words(expr) if expr else "on a schedule", ref(rel, text, m.start())
        for m in re.finditer(r"\bagenda\.define\s*\(\s*['\"`]([^'\"`]+)['\"`]", text):
            jobs.add(m.group(1), "agenda job", ref(rel, text, m.start()), "", "", text)
        for m in re.finditer(r"\bagenda\.every\s*\(\s*['\"`]([^'\"`]+)['\"`]\s*,\s*['\"`]([^'\"`]+)['\"`]", text):
            jobs.schedule(m.group(2), cron_words(m.group(1)) if len(m.group(1).split()) >= 5 else f"every {m.group(1)}", ref(rel, text, m.start()))
        for m in re.finditer(r"\bnew\s+(?:Queue|Worker)\s*\(\s*['\"`]([^'\"`]+)['\"`]", text):
            item = jobs.add(m.group(1), "queue worker", ref(rel, text, m.start()), "", "", text)
            rep = re.search(r"repeat\s*:\s*\{[^}]*cron\s*:\s*['\"`]([^'\"`]+)", text)
            if rep:
                item["schedule"], item["schedule_source"] = cron_words(rep.group(1)), item["source"]
        for m in re.finditer(r"\bsetInterval\s*\(", text):
            end = matching_brace(text, m.end() - 1, "(", ")")
            ms = re.findall(r"(\d[\d_]*)\s*(?:\*\s*(\d+))?(?:\s*\*\s*(\d+))?(?:\s*\*\s*(\d+))?\s*\)?\s*$", text[m.end():end])
            if re.search(r"(?i)express|require\(['\"]http|app\.listen|module\.exports|mongoose|sequelize", text):
                item = jobs.add(f"{stem}:interval{line_of(text, m.start())}", "timer", ref(rel, text, m.start()), "", "", text)
                item["label"] = humanize(stem) + " timer"
                if ms:
                    total = 1
                    for n in ms[0]:
                        if n:
                            total *= int(n.replace("_", ""))
                    item["schedule"] = (f"every {total // 60000} minutes" if total >= 60000 else f"every {max(1, total // 1000)} seconds")
                    item["schedule_source"] = item["source"]
    # Python: Celery tasks and beat, APScheduler, Django management commands
    for rel, raw in src.matching(".py"):
        text = strip_comments(raw, ".py")
        for m in re.finditer(r"^@(?:shared_task|\w+\.task|celery\.task|app\.task|periodic_task)\b[^\n]*\n(?:@[^\n]*\n)*\s*def\s+(\w+)", text, re.M):
            jobs.add(m.group(1), "Celery task", ref(rel, text, m.start()), "", m.group(1), text)
        for m in re.finditer(r"['\"]([\w.\- ]+)['\"]\s*:\s*\{\s*['\"]task['\"]\s*:\s*['\"]([\w.]+)['\"]\s*,\s*['\"]schedule['\"]\s*:\s*"
                             r"(\w+\([^)]*\)|[^,}]+)", text):
            sched = m.group(3)
            cron = re.search(r"crontab\(([^)]*)\)", sched)
            if cron:
                parts = dict(re.findall(r"(\w+)\s*=\s*['\"]?([^,'\")]+)", cron.group(1)))
                when = cron_words(" ".join([parts.get("minute", "*"), parts.get("hour", "*"), parts.get("day_of_month", "*"),
                                            parts.get("month_of_year", "*"), parts.get("day_of_week", "*")]))
            else:
                secs = re.search(r"(\d+(?:\.\d+)?)", sched)
                unit = re.search(r"(seconds|minutes|hours|days)\s*=", sched)
                when = f"every {secs.group(1)} {unit.group(1) if unit else 'seconds'}" if secs else "on a schedule"
            jobs.schedule(m.group(2).split(".")[-1], when, ref(rel, text, m.start()))
        for m in re.finditer(r"\.add_job\s*\(\s*(\w+)\s*,\s*['\"](cron|interval)['\"]\s*,?([^)]*)\)", text):
            parts = dict(re.findall(r"(\w+)\s*=\s*['\"]?([^,'\")]+)", m.group(3)))
            when = (cron_words(" ".join([parts.get("minute", "0"), parts.get("hour", "*"), parts.get("day", "*"), parts.get("month", "*"),
                                         parts.get("day_of_week", "*")])) if m.group(2) == "cron"
                    else "every " + ", ".join(f"{v} {k}" for k, v in parts.items() if k in ("seconds", "minutes", "hours", "days", "weeks")))
            item = jobs.add(m.group(1), "scheduled function", ref(rel, text, m.start()), "", m.group(1), text)
            item["schedule"], item["schedule_source"] = when, ref(rel, text, m.start())
        for m in re.finditer(r"@\w+\.scheduled_job\s*\(\s*['\"](cron|interval)['\"]\s*,?([^)]*)\)\s*\n\s*def\s+(\w+)", text):
            parts = dict(re.findall(r"(\w+)\s*=\s*['\"]?([^,'\")]+)", m.group(2)))
            when = (cron_words(" ".join([parts.get("minute", "0"), parts.get("hour", "*"), parts.get("day", "*"), parts.get("month", "*"),
                                         parts.get("day_of_week", "*")])) if m.group(1) == "cron"
                    else "every " + ", ".join(f"{v} {k}" for k, v in parts.items() if k in ("seconds", "minutes", "hours", "days", "weeks")))
            item = jobs.add(m.group(3), "scheduled function", ref(rel, text, m.start()), "", m.group(3), text)
            item["schedule"], item["schedule_source"] = when, ref(rel, text, m.start())
        if "/management/commands/" in "/" + rel and not Path(rel).name.startswith("_") and re.search(r"class\s+Command\s*\(", text):
            help_m = re.search(r"\bhelp\s*=\s*((?:[rRuU]?['\"][^'\"\n]*['\"]\s*)+)", text)
            jobs.add(Path(rel).stem, "management command", ref(rel, text, 0), "".join(string_literals(help_m.group(1))) if help_m else "",
                     Path(rel).stem, text)
    # crontab files
    for rel, _ in src.files:
        name = Path(rel).name.lower()
        if not (name in ("crontab",) or name.endswith((".cron", ".crontab")) or "/cron.d/" in "/" + rel.lower()):
            continue
        text = src.text(rel)
        for i, line in enumerate(text.splitlines(), 1):
            m = re.match(r"^\s*((?:[\d*/,\-]+\s+){4}[\d*/,\-A-Za-z]+)\s+(?:\w+\s+)?(.+)$", line)
            if m and not line.lstrip().startswith("#"):
                command = m.group(2).strip()
                words = [w for w in re.findall(r"[A-Za-z][\w:\-]+", command) if w.lower() not in
                         ("php", "python", "python3", "node", "java", "bash", "sh", "cd", "artisan", "usr", "bin", "var", "www", "dev", "null")]
                target = next((w for w in words if ":" in w), words[-1] if words else command[:40])
                if target.lower() in jobs.by_key:
                    jobs.schedule(target, cron_words(m.group(1)), f"{rel}:{i}")
                else:
                    item = jobs.add(target, "crontab entry", f"{rel}:{i}", "", "", "")
                    item["schedule"], item["schedule_source"] = cron_words(m.group(1)), f"{rel}:{i}"
    out = []
    for item in jobs.items:
        item.pop("_from_schedule", None)
        if not item["schedule"]:
            item["schedule"] = "not scheduled in code"
        item["scope"], item["scope_reason"] = classify_job(item)
        item["fsd_scope"] = item["scope"] in ("functional", "mixed")
        out.append(item)
    return out


# ------------------------------------------------------------------------------------------------------ navigation

NAV_FILE_RE = re.compile(r"(?i)(?:side-?bar|side-?nav|nav-?bar|navigation|(?:^|[/_.\-])nav(?:[/_.\-]|menu|$)|menu|top-?bar|header|"
                         r"_layout|layouts?/|(?:^|/)layout|\.master$|master\.|app\.component\.html$|shell)")
NAV_SUFFIXES = (".blade.php", ".php", ".cshtml", ".vbhtml", ".razor", ".aspx", ".ascx", ".master", ".jsp", ".jspf", ".html",
                ".htm", ".xhtml", ".vue", ".tsx", ".jsx", ".js", ".ts", ".erb", ".twig", ".ftl", ".ejs", ".hbs", ".pug", ".json",
                ".sitemap", ".xml")
TAG_RE = re.compile(r"<(a|Link|NavLink|router-link|RouterLink|asp:HyperLink|h:link|h:outputLink|html:link|s:a|mat-list-item|"
                    r"Nav\.Link|NavDropdown\.Item|Menu\.Item)\b([^>]*?)(/?)>([\s\S]*?)(?:</\1\s*>|(?=<\1\b))", re.I)
MARKUP_SUFFIXES = (".blade.php", ".cshtml", ".vbhtml", ".razor", ".aspx", ".ascx", ".master", ".jsp", ".jspf", ".html", ".htm",
                   ".xhtml", ".vue", ".tsx", ".jsx", ".erb", ".twig", ".ftl", ".ejs", ".hbs", ".pug")
NAV_MARKUP_RE = re.compile(r"(?i)<(nav|mat-sidenav|v-navigation-drawer)\b|<(\w+)\b[^>]*?(?:role=[\"']navigation|class=[\"'][^\"']*"
                           r"\b(?:sidebar|side-?nav|navbar|nav|nav-?links|main-?menu|nav-?menu|top-?menu|site-?menu)\b)")
NOT_A_MENU_RE = re.compile(r"(?i)tab|pill|dropdown|breadcrumb|pagination|pager|filter|toolbar")


def nav_blocks(text: str) -> str:
    """The menu containers of a page that is not itself a menu file: each `<nav>` (or element whose class names a nav,
    menu or sidebar) up to its closing tag, other text blanked (line numbers kept)."""
    keep = [False] * len(text)
    for m in NAV_MARKUP_RE.finditer(text):
        tag = (m.group(1) or m.group(2) or "").lower()
        if NOT_A_MENU_RE.search(text[m.start():text.find(">", m.start()) + 1]):
            continue   # tabs, dropdowns and filters inside a page are not the application's menu
        depth, end = 0, len(text)
        for t in re.finditer(r"<(/?)" + re.escape(tag) + r"\b[^>]*?(/?)>", text[m.start():], re.I):
            if t.group(2):
                continue
            depth += -1 if t.group(1) else 1
            if depth == 0:
                end = m.start() + t.end()
                break
        for i in range(m.start(), end):
            keep[i] = True
    return "".join(ch if keep[i] or ch == "\n" else " " for i, ch in enumerate(text))
ATTR_RE = re.compile(r"([:\[\]\w.\-@]+)\s*=\s*(\"[^\"]*\"|'[^']*'|\{[^}]*\})")
ASP_MENU_ITEM_RE = re.compile(r"<asp:MenuItem\b([^>]*)/?>", re.I)
SITEMAP_NODE_RE = re.compile(r"<siteMapNode\b([^>]*)/?>", re.I)
ACTIONLINK_RE = re.compile(r"Html\.ActionLink\s*\(\s*\"([^\"]+)\"\s*,\s*\"(\w+)\"\s*(?:,\s*\"(\w+)\")?")
MENU_OBJECT_RE = re.compile(r"\{([^{}]{0,400})\}")
MENU_LABEL_KEYS = ("title", "label", "name", "text", "caption", "displayName", "menuName")
MENU_LINK_KEYS = ("path", "url", "route", "link", "href", "to", "routerLink", "routeName", "uri")


def _attrs(raw: str) -> Dict[str, str]:
    out = {}
    for key, value in ATTR_RE.findall(raw):
        out[key.strip("[]").lower()] = value[1:-1].strip()
    return out


def _clean_label(inner: str) -> str:
    text = re.sub(r"\{expr\}|<\?php[\s\S]*?\?>|\{\{[\s\S]*?\}\}|\{!![\s\S]*?!!\}|@\w+(?:\([^)]*\))?|<%[\s\S]*?%>|\$\{[^}]*\}", " ", inner)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;|&amp;", lambda m: " " if m.group(0) == "&nbsp;" else "&", text)
    text = re.sub(r"\(\s*\)", " ", text)
    return re.sub(r"\s+", " ", text).strip(" -|:")


def classify_target(target: str) -> Tuple[str, str]:
    """(kind, where): external site, form or dialog on the page, group toggle, internal route name, internal path."""
    t = re.sub(r"\$\{[^}]*\}|#\{[^}]*\}|^~|@Url\.Content\(\s*\"~?([^\"]*)\"\s*\)", lambda m: m.group(1) or "", target.strip())
    if "{expr}" in t and not re.search(r"route\(|url\(", t):
        return "internal", "a page chosen when the menu is drawn"
    t = re.sub(r"^@\{([^}]*)\}$", r"\1", t)   # Thymeleaf @{/path}
    route = (re.search(r"(?:route|url_for|path)\(\s*['\"]([^'\"]+)['\"]", t) or re.search(r"\{%\s*url\s+['\"]([^'\"]+)['\"]", t)
             or re.search(r"Url\.(?:Action|RouteUrl)\(\s*\"([^\"]+)\"(?:\s*,\s*\"([^\"]+)\")?", t))
    if route:
        groups = [g for g in route.groups() if g]
        return "internal", "route " + ("/".join(reversed(groups)) if len(groups) > 1 else groups[0])
    url = re.search(r"(?:url|asset|action)\(\s*['\"]([^'\"]+)['\"]", t)
    if url:
        t = url.group(1)
    if re.match(r"(?i)^(?:https?:)?//", t):
        host = re.sub(r"(?i)^(?:https?:)?//", "", t).split("/")[0]
        return "external", host
    if re.match(r"(?i)^mailto:", t):
        return "external", "e-mail " + t[7:]
    if re.match(r"(?i)^tel:", t):
        return "external", "phone " + t[4:]
    if re.match(r"(?i)^javascript:|^$", t) or t in ("#", "void(0)"):
        return "action", "opens a form or dialog on the page"
    if t.startswith("#"):
        return "group", t
    return "internal", t


def extract_navigation(src: Source) -> dict:
    entries: List[dict] = []
    seen = set()

    def add(label: str, target: str, source: str, how: str, onclick: str = "") -> None:
        label = label.strip()
        if not label or len(label) > 80 or not re.search(r"[A-Za-z]", label) or re.fullmatch(r"(?i)(?:x|close|toggle navigation|menu|#)", label) \
                or re.search(r"['\"`+$;()]|\{\{|\$\{", label):
            return   # a label built by a script at run time is not a menu entry
        kind, where = classify_target(target or ("javascript:" if onclick else ""))
        if kind == "group":
            return
        key = (label.lower(), kind, where.lower())
        if key in seen:
            return
        seen.add(key)
        entries.append({"label": label, "target": where, "kind": kind, "source": source, "found_by": how, "fsd_scope": True})

    nav_files = [(rel, path) for rel, path in src.files if rel.lower().endswith(NAV_SUFFIXES)
                 and not re.search(r"(?i)(?:^|/)(?:emails?|mail|pdf|print|errors?)/|datatables?", rel)
                 and (NAV_FILE_RE.search(rel) or (rel.lower().endswith(MARKUP_SUFFIXES) and NAV_MARKUP_RE.search(src.text(rel))))]
    keep_lines = lambda m: "{expr}" + "\n" * m.group(0).count("\n")
    for rel, _ in nav_files:
        text = src.text(rel)
        if not text:
            continue
        # server expressions inside attributes (`href="<?php echo $url; ?>"`) would end the tag early
        text = re.sub(r"<\?(?:php|=)[\s\S]*?\?>|<%[\s\S]*?%>", keep_lines, text)
        if not NAV_FILE_RE.search(rel):
            text = nav_blocks(text)
        lower = rel.lower()
        if lower.endswith((".js", ".ts", ".json", ".php")) and not lower.endswith(".blade.php") and "<a" not in text:
            # a menu kept as data: objects holding a label and a link
            for m in MENU_OBJECT_RE.finditer(text):
                body = m.group(1)
                label = next((v for k in MENU_LABEL_KEYS for v in re.findall(r"['\"]?\b" + k + r"\b['\"]?\s*(?::|=>)\s*['\"`]([^'\"`\n]{2,60})['\"`]", body)), "")
                link = next((v for k in MENU_LINK_KEYS for v in re.findall(r"['\"]?\b" + k + r"\b['\"]?\s*(?::|=>)\s*['\"`]([^'\"`\n]{1,200})['\"`]", body)), "")
                if label and link:
                    add(label, link, ref(rel, text, m.start()), "menu data")
            continue
        for m in TAG_RE.finditer(text):
            tag, attrs, inner = m.group(1), _attrs(m.group(2)), m.group(4)
            target = next((attrs[k] for k in ("href", "th:href", ":href", "v-bind:href", "ng-href", "to", ":to", "routerlink",
                                              "navigateurl", "asp-page", "outcome") if attrs.get(k)), None)
            if attrs.get("asp-action") or attrs.get("asp-controller"):
                target = f"{attrs.get('asp-controller', '')}/{attrs.get('asp-action', 'Index')}".strip("/")
            label = _clean_label(inner if "<a" not in inner[:3] else "") or attrs.get("title", "") or attrs.get("aria-label", "")
            if re.search(r"(?i)brand|logo", attrs.get("class", "") + " " + attrs.get("id", "")):
                continue   # the logo or product name at the top: not a menu entry
            if target is None and not attrs.get("onclick") and not attrs.get("(click)") and not attrs.get("@click"):
                continue
            add(label, target or "", ref(rel, text, m.start()), "menu link", attrs.get("onclick") or attrs.get("(click)") or attrs.get("@click") or "")
        for m in ASP_MENU_ITEM_RE.finditer(text):
            attrs = _attrs(m.group(1))
            add(attrs.get("text", ""), attrs.get("navigateurl", ""), ref(rel, text, m.start()), "menu item")
        for m in SITEMAP_NODE_RE.finditer(text):
            attrs = _attrs(m.group(1))
            if attrs.get("url"):
                add(attrs.get("title", ""), attrs["url"], ref(rel, text, m.start()), "site map")
        for m in ACTIONLINK_RE.finditer(text):
            add(m.group(1), f"{m.group(3) or ''}/{m.group(2)}".strip("/"), ref(rel, text, m.start()), "action link")
    targets = [e for e in entries if e["kind"] == "internal"]
    routes = laravel_page_routes(src)
    if routes:   # pages by route name: a menu entry names the route it opens
        named = {e["target"][6:].lower() for e in targets if e["target"].startswith("route ")}
        paths = {e["target"].strip("/").lower() for e in targets}
        unlinked = [r for r in routes if r["route"].lower() not in named and r["uri"].strip("/").lower() not in paths]
        return {"entries": entries, "screens": len(routes), "unlinked_screens": unlinked}
    screens = extract_screens(src)
    target_words = [set(_words(e["target"])) | set(_words(e["label"])) for e in targets]
    unlinked = []
    for screen in screens:
        words = set(_words(screen["name"])) - {"index", "list", "show", "view", "page", "default", "home", "main", "create", "edit"}
        if not words or any(words <= tw for tw in target_words):
            continue
        unlinked.append(screen)
    return {"entries": entries, "screens": len(screens), "unlinked_screens": unlinked}


LARAVEL_ROUTE_RE = re.compile(r"Route::get\(\s*['\"]([^'\"]*)['\"]\s*,\s*(\[[^\]]*\]|['\"][^'\"]*['\"])")


def laravel_page_routes(src: Source) -> List[dict]:
    """Named GET routes whose controller method returns a whole view (not JSON, not a partial rendered for a script):
    the application's pages, by route name."""
    route_files = [(rel, t) for rel, t in src.matching(".php") if re.search(r"(?:^|/)routes/(?!api|console|channels)[\w/]*\.php$", rel)]
    if not route_files:
        return []
    index: Dict[str, str] = {}
    for rel, _ in src.files:
        if rel.endswith(".php") and "/Controllers/" in "/" + rel:
            index.setdefault(Path(rel).stem, rel)
    out, seen = [], set()
    for rel, text in route_files:
        text = strip_comments(text, ".php")
        for m in LARAVEL_ROUTE_RE.finditer(text):
            end = text.find(";", m.end())
            name = re.search(r"->name\(\s*['\"]([^'\"]+)['\"]", text[m.end():end if end > 0 else m.end() + 300])
            if not name or name.group(1) in seen:
                continue
            handler = m.group(2)
            ctrl = re.search(r"(\w+)::class\s*,\s*['\"](\w+)['\"]", handler) or re.search(r"['\"](?:[\w\\]*\\)?(\w+)@(\w+)['\"]", handler)
            if not ctrl or ctrl.group(1) not in index:
                continue
            body_text = strip_comments(src.text(index[ctrl.group(1)]), ".php")
            fn = re.search(r"function\s+" + re.escape(ctrl.group(2)) + r"\s*\([^)]*\)[^{]*\{", body_text)
            if not fn:
                continue
            body = body_text[fn.end() - 1:matching_brace(body_text, fn.end() - 1)]
            if not re.search(r"\bview\(|View::make|Inertia::render", body) or re.search(r"->render\(\)|json\(|->download\(|stream", body):
                continue
            seen.add(name.group(1))
            out.append({"name": humanize(name.group(1)), "route": name.group(1), "uri": m.group(1), "source": ref(rel, text, m.start())})
    return out


def _words(text: str) -> List[str]:
    return [w.lower() for w in split_identifier(re.sub(r"(?i)route\s+", "", text)) if len(w) > 1]


def extract_screens(src: Source) -> List[dict]:
    """Pages people open: views that extend a layout (Blade, Razor), WebForms and JSP pages, front-end routes, Django
    and Flask page routes."""
    out, seen = [], set()

    def add(name: str, source: str) -> None:
        key = name.lower()
        if key and key not in seen:
            seen.add(key)
            out.append({"name": name, "source": source})

    for rel, _ in src.files:
        lower = rel.lower()
        if re.search(r"(?i)(?:^|/)(?:layouts?|partials?|components?|shared|includes?|emails?|mail|pdf|errors?|vendor|fragments?)/", rel):
            continue
        name = Path(rel).name
        if lower.endswith(".blade.php"):
            text = src.text(rel)
            if "@extends" in text and not name.startswith("_"):
                view = rel.split("views/", 1)[-1][:-len(".blade.php")]
                add(view, rel)
        elif lower.endswith((".cshtml", ".vbhtml")) and not name.startswith("_") and ("/views/" in "/" + lower or "/pages/" in "/" + lower):
            add(re.sub(r"(?i)\.(?:cshtml|vbhtml)$", "", rel.split("Views/", 1)[-1].split("Pages/", 1)[-1]), rel)
        elif lower.endswith(".html") and "/templates/" in "/" + lower and not re.search(r"(?i)fragment|layout|base\.html$|_", name):
            add(rel.split("templates/", 1)[-1][:-5], rel)
        elif lower.endswith(".aspx") or (lower.endswith(".jsp") and "/web-inf/" not in "/" + lower):
            add(re.sub(r"(?i)\.(?:aspx|jsp)$", "", re.split(r"(?i)(?:^|/)(?:webapp|webcontent|web|www|public|pages)/", rel)[-1]), rel)
    for rel, raw in src.matching(".ts", ".tsx", ".js", ".jsx", ".vue"):
        if not re.search(r"(?i)rout", rel) and "<Route" not in raw:
            continue
        for m in re.finditer(r"\bpath\s*[:=]\s*['\"`]([^'\"`]*)['\"`]", raw):
            if m.group(1) not in ("", "*", "**") and ":" not in m.group(1)[:1]:
                add(m.group(1).strip("/"), ref(rel, raw, m.start()))
    for rel, raw in src.matching(".py"):
        if Path(rel).name == "urls.py":
            for m in re.finditer(r"\b(?:path|re_path|url)\s*\(\s*r?['\"]\^?([^'\"$]*)\$?['\"]", raw):
                if m.group(1) and not re.search(r"(?i)^api/|\.json", m.group(1)):
                    add(m.group(1).strip("/"), ref(rel, raw, m.start()))
        for m in re.finditer(r"@\w+\.route\s*\(\s*['\"]([^'\"]+)['\"][^)]*\)\s*\n(?:@[^\n]*\n)*\s*def\s+\w+[^\n]*\n[\s\S]{0,600}?render_template", raw):
            add(m.group(1).strip("/") or "home", ref(rel, raw, m.start()))
    return out


# --------------------------------------------------------------------------------------------------- desktop menus

WF_TYPES = {"toolstripmenuitem": "menu", "toolstripsplitbutton": "toolbar", "toolstripdropdownbutton": "toolbar",
            "toolstripbutton": "toolbar", "menuitem": "menu", "menustrip": "menu bar", "mainmenu": "menu bar",
            "contextmenustrip": "context menu", "contextmenu": "context menu", "statusstrip": "status bar", "toolstrip": "toolbar"}
WF_CONTAINERS = {"menustrip", "mainmenu", "contextmenustrip", "contextmenu", "statusstrip", "toolstrip"}
WF_NEW_RE = re.compile(r"(?i)\b(?:Me|this)\.(\w+)\s*=\s*new\s+(?:[\w.]*\.)?(" + "|".join(WF_TYPES) + r")\s*\(")
WF_PROP_RE = re.compile(r"\b(?:Me|this)\.(\w+)\.(Text|ShortcutKeys|ShortcutKeyDisplayString|Shortcut|CheckOnClick)\s*=\s*([^\n;]+)")
WF_CHILDREN_RE = re.compile(r"\b(?:Me|this)\.(\w+)\.(?:DropDownItems|MenuItems|Items)\.(?:AddRange|Add)\s*\(")
STRING_RE = re.compile(r"\"((?:[^\"\\\n]|\\.|\"\")*)\"")
CLASS_DECL_RE = re.compile(r"(?im)^[ \t]*(?:(?:public|private|internal|protected|partial|sealed|static|abstract|friend|"
                           r"notinheritable|mustinherit)[ \t]+)*class[ \t]+(\w+)([^\n{]*)(?:\s*\n[ \t]*Inherits[ \t]+([\w.]+))?")
VB_SUB_RE = re.compile(r"(?im)^[ \t]*(?:(?:private|public|protected|friend|shared|overrides|overloads|async)[ \t]+)*"
                       r"sub[ \t]+(\w+)[ \t]*\(([^)]*\)[^\n]*)\n([\s\S]*?)^[ \t]*end[ \t]+sub\b")
VB_ADDHANDLER_RE = re.compile(r"(?i)\bAddHandler\s+(?:Me\.)?(\w+)\.(\w+)\s*,\s*AddressOf\s+(?:Me\.)?(\w+)")
CS_METHOD_RE = re.compile(r"\bvoid\s+(\w+)\s*\([^)]*\)\s*\{")
CS_WIRE_RE = re.compile(r"\b(?:this\.)?(\w+)\.(\w+)\s*\+=\s*(?:new\s+[\w.]+\s*\(\s*(?:this\.)?(\w+)\s*\)|(?:this\.)?(\w+)\s*;|"
                        r"(?:\([^)]*\)|\w+)\s*=>\s*(\{?))")
# any other wiring of a control's click (a C# anonymous delegate, a handler passed to the item's constructor, a
# code-behind `Name.Click +=`): the item works, its body is not read, and it is never reported as doing nothing
CLICK_MENTION_RE = re.compile(r"(?i)\b(?:this\.|Me\.)?(\w+)\.(?:Click|ButtonClick)\b")
CTOR_HANDLER_RE = re.compile(r"(?i)\b(?:this\.|Me\.)?(\w+)\s*=\s*New\s+[\w.]+\s*\([^;\n]*\b(?:EventHandler|AddressOf)\b")
CLICK_EVENTS = ("click", "buttonclick")
STRIP_EVENTS = ("itemclicked", "dropdownitemclicked")
# code that creates or shows a form or window: `new X(`, `X.Show()`, the start-up form of a VB or WPF application
OPENS_RE = re.compile(r"(?i)\bnew\s+(?:[\w.]*\.)?(\w+)|\b(\w+)\s*\.\s*Show(?:Dialog)?\b|\b(?:GetType|typeof)\s*\(\s*(?:[\w.]*\.)?(\w+)\s*\)|"
                      r"\bMainForm\s*=\s*(?:[\w.]*\.)?(\w+)|<MainForm>(\w+)</MainForm>|StartupUri\s*=\s*\"(?:[\w/]*/)?(\w+)\.xaml\"")
XAML_ROOT_RE = re.compile(r"<(\w+:)?(Window|\w*Window|Page|UserControl)\b((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>")
XAML_MENU_RE = re.compile(r"<(/?)MenuItem(?=[\s/>])((?:[^>\"']|\"[^\"]*\"|'[^']*')*?)(/?)>")


def _no_comments(text: str, vb: bool) -> str:
    """Comments blanked, strings kept (lengths kept)."""
    pat = r"\"(?:[^\"\n]|\"\")*\"|'[^\n]*" if vb else r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|/\*[\s\S]*?\*/|//[^\n]*"
    keep = lambda m: m.group(0) if m.group(0)[0] == '"' or (not vb and m.group(0)[0] == "'") else re.sub(r"[^\n]", " ", m.group(0))
    return re.sub(pat, keep, text)


def _code_of(texts: List[Tuple[str, str]]) -> Tuple[Dict[Tuple[str, str], Tuple[str, Optional[str]]], Dict[str, str]]:
    """The event wiring ((control, event) -> (handler, inline body or None)) and the method bodies of a form's files."""
    handlers: Dict[Tuple[str, str], Tuple[str, Optional[str]]] = {}
    methods: Dict[str, str] = {}
    for rel, raw in texts:
        vb = rel.lower().endswith(".vb")
        text = _no_comments(raw, vb)
        if vb:
            text = re.sub(r"[ \t]_[ \t]*\r?\n", " ", text)   # line continuations
            for m in VB_SUB_RE.finditer(text):
                methods.setdefault(m.group(1), m.group(3))
                clause = re.search(r"(?i)\bHandles\s+(.+)$", m.group(2))
                for ctl, event in re.findall(r"(?:\w+\.)?(\w+)\.(\w+)", clause.group(1) if clause else ""):
                    handlers[(ctl, event.lower())] = (m.group(1), None)
            for ctl, event, fn in VB_ADDHANDLER_RE.findall(text):
                handlers[(ctl, event.lower())] = (fn, None)
            continue
        for m in CS_METHOD_RE.finditer(text):
            methods.setdefault(m.group(1), text[m.end():matching_brace(text, m.end() - 1)])
        for m in CS_WIRE_RE.finditer(text):
            if m.group(3) or m.group(4):
                handlers[(m.group(1), m.group(2).lower())] = (m.group(3) or m.group(4), None)
            else:   # a lambda: its body is the handler
                body = text[m.end():matching_brace(text, m.end() - 1)] if m.group(5) else text[m.end():text.find(";", m.end())]
                handlers[(m.group(1), m.group(2).lower())] = ("inline code", body)
    for rel, raw in texts:
        for ctl in CLICK_MENTION_RE.findall(raw) + CTOR_HANDLER_RE.findall(raw):
            if not any((ctl, e) in handlers for e in CLICK_EVENTS):
                handlers[(ctl, "click")] = ("wired in code", None)
    return handlers, methods


def _shortcut(props: Dict[str, str]) -> str:
    """ShortcutKeyDisplayString, else ShortcutKeys (Keys.Control Or Keys.S) or the old Shortcut.CtrlS, as Ctrl+S."""
    shown = STRING_RE.search(props.get("ShortcutKeyDisplayString", ""))
    if shown and shown.group(1):
        return shown.group(1)
    keys = re.findall(r"Keys\.(\w+)", props.get("ShortcutKeys", ""))
    old = re.search(r"Shortcut\.((?:Ctrl|Shift|Alt)*)(\w+)", props.get("Shortcut", ""))
    if old and old.group(2) != "None":
        keys = re.findall(r"Ctrl|Shift|Alt", old.group(1)) + [old.group(2)]
    names = {"Control": "Ctrl", "Ctrl": "Ctrl", "Shift": "Shift", "Alt": "Alt"}
    mods = [names[k] for k in ("Control", "Ctrl", "Shift", "Alt") if k in keys]
    rest = [re.sub(r"^D(\d)$", r"\1", k) for k in keys if k not in names and k != "None"]
    return "+".join(mods + rest)


def _literal(value: str) -> Optional[str]:
    m = STRING_RE.search(value or "")
    return m.group(1).replace('""', '"').replace('\\"', '"') if m else None


def extract_desktop(src: Source) -> dict:
    """WinForms (C#, VB.NET) and WPF: the forms and windows (screens) with their titles, each one no code outside its own
    files creates or shows, and the menu items and toolbar buttons with their menu, shortcut, click handler and whether
    the command does nothing (no click handler, or a handler with no statements)."""
    code = list(src.matching(".cs", ".vb"))
    files_of: Dict[str, List[str]] = {}   # class -> the files declaring it (partial classes: code-behind and designer)
    first_class: Dict[str, str] = {}
    bases: Dict[str, str] = {}
    for rel, text in code:
        for m in CLASS_DECL_RE.finditer(text):
            files_of.setdefault(m.group(1), []).append(rel)
            first_class.setdefault(rel, m.group(1))
            base = m.group(3) or next(iter(re.findall(r":\s*([\w.]+)", m.group(2))), "")
            if base:
                bases.setdefault(m.group(1), base.split(".")[-1])
    forms: Dict[str, dict] = {}
    for _ in range(3):   # a form may inherit another form of the application
        for cls, base in bases.items():
            if cls not in forms and (re.fullmatch(r"\w*Form", base) or base in forms):
                files = files_of[cls]
                title = next((_literal(m.group(1)) for rel in files for m in
                              re.finditer(r"\b(?:Me|this)\.Text\s*=\s*(\"[^\n]*)", src.text(rel))), None)
                forms[cls] = {"name": cls, "title": title or "", "source": sorted(files, key=lambda r: ".designer." in r.lower())[0],
                              "found_by": "WinForms form", "files": files}
    xaml = list(src.matching(".xaml"))
    for rel, text in xaml:
        root = XAML_ROOT_RE.search(text)
        attrs = _attrs(root.group(3)) if root else {}
        if root and "Window" in root.group(2) and attrs.get("x:class"):
            cls = attrs["x:class"].split(".")[-1]
            forms[cls] = {"name": cls, "title": attrs.get("title", "") if not attrs.get("title", "").startswith("{") else "",
                          "source": rel, "found_by": "WPF window", "files": [rel] + files_of.get(cls, [])}
    shown: Dict[str, set] = {}   # form -> files that create or show it
    for rel, text in code + xaml + list(src.matching(".myapp")):
        for m in OPENS_RE.finditer(_no_comments(text, rel.lower().endswith(".vb")) if not rel.endswith((".xaml", ".myapp")) else text):
            name = next(g for g in m.groups() if g)
            if name in forms:
                shown.setdefault(name, set()).add(rel)
    title_of = lambda cls: forms[cls]["title"] or humanize(cls)
    cache: Dict[str, tuple] = {}

    def context(cls: str, extra: List[str]) -> tuple:
        if cls not in cache:
            cache[cls] = _code_of([(r, src.text(r)) for r in sorted(set(files_of.get(cls, []) + extra))])
        return cache[cls]

    entries: List[dict] = []

    def add(label: str, form: str, menu: List[str], place: str, shortcut: str, handler: Tuple[str, Optional[str]],
            methods: Dict[str, str], why_not: str, source: str, how: str, from_code: bool = True) -> None:
        """One menu item or toolbar button; `why_not` is the reason it does nothing when no handler runs."""
        name, body = handler
        if name and body is None:
            body = methods.get(name)
        called = " ".join(methods.get(c, "") for c in set(re.findall(r"\b(\w+)\s*\(", body or "")) if c != name)   # one call deep
        opens = sorted({g for m in OPENS_RE.finditer((body or "") + " " + called) for g in m.groups() if g in forms and g != form})
        reason = why_not
        if name and body is not None and not re.sub(r"\s", "", body):
            reason = "handler has no statements"
        entries.append({"label": label, "target": title_of(opens[0]) if opens else "does nothing" if reason
                        else "a command in the window", "kind": "internal" if opens else "action", "source": source,
                        "found_by": how, "fsd_scope": True, "form": form, "form_title": forms.get(form, {}).get("title", ""),
                        "menu": " > ".join(menu), "in": place, "shortcut": shortcut, "handler": name,
                        "opens": opens[0] if opens else "", "does_nothing": bool(reason), "does_nothing_reason": reason,
                        "label_from_code": from_code})

    for rel, raw in code:
        if "Windows.Forms" not in raw or not WF_NEW_RE.search(raw):
            continue
        text = _no_comments(raw, rel.lower().endswith(".vb"))
        types = {m.group(1): (m.group(2).lower(), m.start()) for m in WF_NEW_RE.finditer(text)}
        props: Dict[str, Dict[str, str]] = {}
        for m in WF_PROP_RE.finditer(text):
            props.setdefault(m.group(1), {})[m.group(2)] = m.group(3)
        parent: Dict[str, str] = {}
        for m in WF_CHILDREN_RE.finditer(text):
            inner = text[m.end():matching_brace(text, m.end() - 1, "(", ")")]
            for child in re.findall(r"\b(?:Me|this)\.(\w+)", inner):
                parent.setdefault(child, m.group(1))
        form = first_class.get(rel, "")
        handlers, methods = context(form, [rel])
        for item, (kind, pos) in types.items():
            if kind in WF_CONTAINERS or item in parent.values():
                continue   # a menu bar, a toolbar, or a menu that only holds other items
            chain, up = [], parent.get(item)
            while up and up not in chain:
                chain.append(up)
                up = parent.get(up)
            place = next((WF_TYPES[types[c][0]] for c in chain if c in types and types[c][0] in WF_CONTAINERS), WF_TYPES[kind])
            label_of = lambda n: re.sub(r"&(&?)", r"\1", _literal(props.get(n, {}).get("Text", "")) or "").strip()
            label = label_of(item)
            if label == "-":
                continue   # an old-style separator
            from_code = bool(label)
            if not label:
                label = humanize(re.sub(r"(?i)(?:ToolStripMenuItem|ToolStripButton|MenuItem)\d*$|^(?:tsmi|tsb|mnu|mi)(?=[A-Z_])", "", item))
            handler = next((handlers[(item, e)] for e in CLICK_EVENTS if (item, e) in handlers), ("", None))
            why_not = ""
            if not handler[0]:
                strip = next((handlers[(c, e)] for c in chain for e in STRIP_EVENTS if (c, e) in handlers), None)
                if strip:
                    handler = strip   # the menu's ItemClicked handler runs the item
                elif "true" not in props.get(item, {}).get("CheckOnClick", "").lower():
                    why_not = "no click handler"
            add(label, form, [label_of(c) for c in reversed(chain) if c in types and types[c][0] not in WF_CONTAINERS],
                place, _shortcut(props.get(item, {})), handler, methods, why_not, ref(rel, raw, pos),
                "WinForms menu item" if WF_TYPES[kind] == "menu" else "WinForms toolbar button", from_code)
    for rel, text in xaml:
        root = XAML_ROOT_RE.search(text)
        cls = (_attrs(root.group(3)).get("x:class", "") if root else "").split(".")[-1]
        behind = [r for r in (rel + ".cs", rel + ".vb") if (src.root / r).is_file()]
        handlers, methods = context(cls, behind)
        stack: List[dict] = []
        header = lambda a: re.sub(r"_(_?)", r"\1", a.get("header", "")) if not a.get("header", "").startswith("{") else ""

        shared_click = "menuitem.click=" in text.lower()   # one handler on a container (Menu MenuItem.Click=...) runs every item

        def leaf(item: dict) -> None:
            attrs = item["attrs"]
            label = header(attrs)
            if not label or attrs.get("itemssource"):
                return
            name = attrs.get("click") or attrs.get("command", "")
            wired = (attrs.get("x:name", ""), "click") in handlers or shared_click
            why_not = "" if name or wired or attrs.get("ischeckable") or any(v.startswith("{") for v in attrs.values()) \
                else "no click handler or command"
            add(label, cls, [header(s["attrs"]) for s in stack], "menu", attrs.get("inputgesturetext", ""),
                (name, None if attrs.get("click") else name), methods, why_not,   # a bound command is not checked
                ref(rel, text, item["pos"]), "WPF menu item")

        for m in XAML_MENU_RE.finditer(text):
            if m.group(1):
                item = stack.pop() if stack else None
                if item and not item["children"]:
                    leaf(item)
                continue
            if stack:
                stack[-1]["children"] = True
            item = {"attrs": _attrs(m.group(2)), "pos": m.start(), "children": False}
            if m.group(3):
                leaf(item)
            else:
                stack.append(item)
    screens, unlinked = [], []
    for cls, form in forms.items():
        mine = [e for e in entries if e["form"] == cls]
        outside = sorted(shown.get(cls, set()) - set(form["files"]))
        screens.append({"name": title_of(cls), "form": cls, "title": form["title"], "source": form["source"],
                        "found_by": form["found_by"], "shown_from": outside, "commands": len(mine),
                        "commands_doing_nothing": sum(1 for e in mine if e["does_nothing"]),
                        "working_commands": [e["label"] for e in mine if not e["does_nothing"]][:20]})
        if not outside:
            unlinked.append({"name": title_of(cls), "form": cls, "source": form["source"], "found_by": form["found_by"]})
    return {"entries": entries, "screens": screens, "unlinked_screens": unlinked}


# ----------------------------------------------------------------------------------------------------- placeholders

PLACEHOLDER_RE = re.compile(r"\b(?:DESCRIBE_HERE|ADD_HERE|TODO_FILL|FILL_ME|FILL_HERE|INSERT_HERE|TO_BE_FILLED)\b|(?i:lorem ipsum)"
                            r"|(?i:\(\s*shown as[- ]is\b|\bany text\s*\))"
                            # legacyleap-ai #673: a section the CLI failed to write holds this note instead of content
                            r"|(?i:this section could not be generated)"
                            r"|\{\{\s*[\w.\- ]*\s*\}\}|\{\{|\{%\s*(?:if|for|block)\b")


def _brace_norm(text: str) -> str:
    """Whitespace collapsed and `{{ name }}` written `{{name}}`, so a quote matches its verified text."""
    text = re.sub(r"\{\{\s*([\w.\- ]*?)\s*\}\}", r"{{\1}}", text)
    return re.sub(r"\s+", " ", text)


def _quote_pattern(verified: str) -> str:
    """A regex for a quote of `verified` in the raw text: any run of spaces, and `{{ name }}` with or without the
    inner spaces."""
    parts = re.split(r"(\{\{[\w.\- ]*?\}\})", _brace_norm(verified).strip().rstrip(" .!?;:"))
    out = []
    for part in parts:
        if part.startswith("{{"):
            out.append(r"\{\{\s*" + re.escape(part[2:-2].strip()) + r"\s*\}\}")
        else:
            out.append(r"\s+".join(re.escape(w) for w in part.split(" ")))
    return "".join(out)


def placeholder_lines(text: str, skip_fences: bool = True, allowed: Iterable[str] = ()) -> List[Tuple[int, str]]:
    """(line number, token) for each line holding an unfilled template placeholder; code fences (Mermaid uses `{{`)
    are skipped. `allowed` holds verified user-facing texts that contain `{{name}}` (an e-mail or SMS the code sends as
    written): a token is not a placeholder only where the line quotes such a text whole, never elsewhere (PR #102
    review: 'Application name: {{name}}' must not pass because a verified e-mail says 'Hello {{name}}')."""
    quotes = [re.compile(_quote_pattern(t), re.I) for t in allowed if "{{" in str(t) and _brace_norm(str(t)).strip(" .!?;:")]
    out, fence = [], False
    for number, line in enumerate(text.split("\n"), 1):
        if re.match(r"^\s*(```|~~~)", line):
            fence = not fence
            continue
        if fence and skip_fences:
            continue
        spans = [(m.start(), m.end()) for q in quotes for m in q.finditer(line)]
        m = next((m for m in PLACEHOLDER_RE.finditer(line)
                  if not any(a <= m.start() and m.end() <= b for a, b in spans)), None)
        if m:
            out.append((number, m.group(0)))
    return out


def verified_template_texts(values) -> List[str]:
    """The verified texts (fact messages, rules, screen text) that hold a `{{name}}` token: user-facing wording such as
    'Hello {{name}}, your booking is confirmed' that the code sends as written."""
    found: List[str] = []
    stack = [values]
    while stack:
        v = stack.pop()
        if isinstance(v, str):
            if re.search(r"\{\{\s*[\w.\- ]*\s*\}\}", v):
                found.append(v)
        elif isinstance(v, dict):
            stack.extend(v.values())
        elif isinstance(v, (list, tuple)):
            stack.extend(v)
    return list(dict.fromkeys(found))


def strip_placeholders(text: str) -> Tuple[str, List[Tuple[int, str]]]:
    """The text without the lines that hold a placeholder, and those lines (number, token)."""
    found = placeholder_lines(text)
    if not found:
        return text, []
    drop = {n for n, _ in found}
    return "\n".join(line for n, line in enumerate(text.split("\n"), 1) if n not in drop), found


def placeholder_fields(config, path: str = "") -> List[str]:
    """Dotted paths of the values of a JSON config (system_config.json) that are unfilled placeholders."""
    out = []
    if isinstance(config, dict):
        for k, v in config.items():
            out += placeholder_fields(v, f"{path}.{k}" if path else str(k))
    elif isinstance(config, list):
        for i, v in enumerate(config):
            out += placeholder_fields(v, f"{path}[{i}]")
    elif isinstance(config, str) and PLACEHOLDER_RE.search(config):
        out.append(path)
    return out


def drop_placeholder_values(config):
    """The config with every placeholder value removed (a list keeps its other items)."""
    if isinstance(config, dict):
        return {k: drop_placeholder_values(v) for k, v in config.items()
                if not (isinstance(v, str) and PLACEHOLDER_RE.search(v))}
    if isinstance(config, list):
        return [drop_placeholder_values(v) for v in config if not (isinstance(v, str) and PLACEHOLDER_RE.search(v))]
    return config


# -------------------------------------------------------------------------------------------------------- inventory


def build_inventory(root: Path) -> dict:
    src = Source(Path(root))
    roles = extract_roles(src)
    jobs = extract_jobs(src)
    nav = extract_navigation(src)
    desktop = extract_desktop(src)
    nav["entries"] += desktop["entries"]
    nav["screens"] += len(desktop["screens"])
    nav["unlinked_screens"] += desktop["unlinked_screens"]
    by_scope: Dict[str, int] = {}
    for job in jobs:
        by_scope[job["scope"]] = by_scope.get(job["scope"], 0) + 1
    counts = {"files": len(src.files), "roles": len(roles), "roles_fsd": sum(1 for r in roles if r["fsd_scope"]),
              "jobs": len(jobs), "jobs_by_scope": by_scope,
              "jobs_scheduled": sum(1 for j in jobs if j["schedule"] != "not scheduled in code"),
              "nav_entries": len(nav["entries"]), "nav_external": sum(1 for e in nav["entries"] if e["kind"] == "external"),
              "screens": nav["screens"], "unlinked_screens": len(nav["unlinked_screens"]),
              "forms": len(desktop["screens"]), "nav_does_nothing": sum(1 for e in nav["entries"] if e.get("does_nothing"))}
    return {"schema_version": SCHEMA_VERSION, "root": str(root), "counts": counts, "roles": roles[:LIST_LIMIT],
            "jobs": jobs[:LIST_LIMIT], "navigation": nav["entries"][:LIST_LIMIT],
            "unlinked_screens": nav["unlinked_screens"][:UNLINKED_LIMIT], "forms": desktop["screens"][:LIST_LIMIT]}


def main(argv: List[str]) -> int:
    if len(argv) < 2:
        print("usage: fsd_inventory.py <source_root> [out.json]", file=sys.stderr)
        return 2
    inventory = build_inventory(Path(argv[1]))
    data = json.dumps(inventory, indent=2, ensure_ascii=False)
    if len(argv) > 2:
        Path(argv[2]).write_text(data + "\n", encoding="utf-8")
        print(json.dumps(inventory["counts"]))
    else:
        print(data)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
