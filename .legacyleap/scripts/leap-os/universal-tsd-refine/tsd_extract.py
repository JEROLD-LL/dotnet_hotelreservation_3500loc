#!/usr/bin/env python3
"""Deterministic technical fact extraction for TSD refinement (no LLM, seconds).

Generic for any repository: languages, build manifests and their dependencies, CI/CD and deployment
files, environment keys, tests, documentation, external libraries used in code, risk signals.
Framework adapters add exact inventories; the Laravel adapter (PHP) reads routes (with group prefixes and
middleware), the HTTP kernel, service providers, models, the schema dump plus later migrations, Artisan
commands, the scheduler, queued jobs, events/listeners/observers and config drivers.

Every fact carries a `ref` ("<repo>/<path>:<line>") so writers and judges can check it.

    python3 tsd_extract.py <source_root> <out_dir>
writes <out_dir>/facts.json, <out_dir>/identifiers.txt (every name found in the code) and
<out_dir>/corpus.txt (the code text the grounding check searches).
"""
from __future__ import annotations

import bisect
import calendar
import datetime as _dtm
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

try:
    import yaml  # optional; CI files are read with a fallback without it
except Exception:  # pragma: no cover
    yaml = None

SKIP_DIRS = {".git", "node_modules", "vendor", "bower_components", "dist", "build", "target", "bin", "obj",
             ".idea", ".vscode", "__pycache__", ".venv", "venv", "storage", ".next", "coverage", "packages"}
LANG_BY_EXT = {
    ".php": "PHP", ".java": "Java", ".kt": "Kotlin", ".cs": "C#", ".vb": "VB.NET", ".py": "Python",
    ".js": "JavaScript", ".mjs": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".jsx": "JavaScript",
    ".vue": "Vue", ".rb": "Ruby", ".go": "Go", ".cbl": "COBOL", ".cob": "COBOL", ".pas": "Delphi",
    ".dpr": "Delphi", ".scala": "Scala", ".sql": "SQL", ".scss": "SCSS", ".css": "CSS",
    ".jsp": "JSP", ".cshtml": "Razor", ".aspx": "ASP.NET Web Forms", ".bas": "VB6", ".cls": "VB6", ".frm": "VB6",
}
TEXT_EXTS = set(LANG_BY_EXT) | {".json", ".yml", ".yaml", ".xml", ".env", ".example", ".md", ".sh", ".ini",
                                ".neon", ".properties", ".toml", ".conf", ".txt", ".html", ".twig",
                                # build and runtime configuration (.NET Web.config/App.config, project files, Gradle)
                                ".config", ".csproj", ".vbproj", ".fsproj", ".sln", ".props", ".targets", ".gradle",
                                ".kts", ".cfg", ".settings", ".resx"}
MAX_FILE_BYTES = 2_000_000
REF_LIMIT = 8


# ----------------------------------------------------------------------------------------------- helpers
BUILD_OUTPUT_EXTS = {".dll", ".exe", ".pdb", ".class", ".jar", ".war", ".o", ".obj", ".pyc"}


def _is_build_output(path: str) -> bool:
    """bin/ and obj/ are skipped only when they hold build output (a Node app keeps its sources in bin/)."""
    try:
        return any(os.path.splitext(n)[1].lower() in BUILD_OUTPUT_EXTS for n in os.listdir(path))
    except OSError:
        return True


def walk(root: Path) -> Iterable[Path]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if (d not in SKIP_DIRS or (d in ("bin", "obj") and not _is_build_output(os.path.join(dirpath, d))))
                             and not d.startswith(".") or d in (".github",))
        for name in sorted(filenames):
            yield Path(dirpath) / name


# Line-level redaction: names stay, secret values become <redacted>. Used for every raw line that reaches facts.json
# (CI and deploy commands, signal snippets, configuration values) and for corpus.txt.
REDACTED = "<redacted>"
_SECRET_WORDS = (r"(?:password|passwd|pwd|(?<![A-Za-z])pass(?![A-Za-z])|secret|token|api[_\-.]?key|access[_\-.]?key|signing[_\-.]?key|"
                 r"encryption[_\-.]?key|app[_\-.]?key|client[_\-.]?secret|private[_\-.]?key|credential|(?<=[\"'])key(?=[\"']\s*:))")
_KV_RE = re.compile(r"(?i)(" + _SECRET_WORDS + r"[\w.\-]*[\"']?\s*[=:]\s*[\"']?)(?![\"']?(?:\$|<redacted>|env\b|process\.env|os\.environ|os\.getenv|getenv))"
                    r"([^\s\"',;`)}\]]+)")
_KV_LIT_RE = re.compile(r"(?i)(" + _SECRET_WORDS + r"[\w.\-]*[\"']?\s*[=:]\s*[\"'])([^\"'\n]+)([\"'])")  # quoted literals only (source code)
_XML_ATTR_RE = re.compile(r"(?i)(\b(?:name|key)\s*=\s*[\"'][^\"']*(?:pass|pwd|secret|token|key|credential)[^\"']*[\"']\s+value\s*=\s*[\"'])[^\"']+")
_URL_CRED_RE = re.compile(r"(://[^/\s:@\"']+:)[^@\s\"']+(@)")
_FLAG_RE = re.compile(r"(?i)(\s--?(?:password|passwd|pass|token|secret|api-?key)(?:\s+|=))(?!\$|<redacted>)[^\s\"']+")
_P_FLAG_RE = re.compile(r"(\s-p)(\s*)(?!\$|<redacted>)[^\s\"'-][^\s\"']*")
_P_CONTEXT_RE = re.compile(r"(?i)\b(?:login|mysql\w*|sshpass|htpasswd|psql|mongo\w*|redis-cli)\b")
_AWS_SPACE_RE = re.compile(r"(?i)(\b(?:aws_secret_access_key|aws_access_key_id|aws_session_token|secret_access_key)\s+)[^\s\"']+")
_TOKEN_RE = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b|\b(?:ghp|gho|ghs|ghu|github_pat|glpat|xox[abprs])[_\-][A-Za-z0-9_\-]{6,}|(?i:bearer)\s+[\w.~+/\-]{12,}=*")
_PEM_RE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)")
_HINT_RE = re.compile(r"(?i)pass|pwd|secret|token|key|credential")
MAX_REDACT_LINE = 20000


def redact_line(line: str, literals_only: bool = False) -> str:
    """The line with secret values replaced by <redacted>; the names around them are kept.
    literals_only (source code): only quoted literal values, so `token = tokenService.issue(user)` stays readable."""
    if not line or len(line) < 6:
        return line
    if "://" in line:
        line = _URL_CRED_RE.sub(r"\1" + REDACTED + r"\2", line)
    if len(line) > MAX_REDACT_LINE:  # minified bundles: only the cheap, linear patterns
        return _TOKEN_RE.sub(REDACTED, line)
    if "aws_" in line.lower() or "secret_access_key" in line.lower():
        line = _AWS_SPACE_RE.sub(r"\1" + REDACTED, line)
    if "-" in line:
        line = _FLAG_RE.sub(r"\1" + REDACTED, line)
        if " -p" in line and _P_CONTEXT_RE.search(line):
            line = _P_FLAG_RE.sub(r"\1\2" + REDACTED, line)
    if _HINT_RE.search(line):
        if "value" in line:
            line = _XML_ATTR_RE.sub(lambda m: m.group(1) + REDACTED, line)
        if literals_only:
            line = _KV_LIT_RE.sub(lambda m: m.group(1) + REDACTED + m.group(3), line)
        else:
            line = _KV_RE.sub(lambda m: m.group(1) + REDACTED, line)
    return _TOKEN_RE.sub(REDACTED, line)


def redact_text(text: str, literals_only: bool = False) -> str:
    """redact_line over a whole file (private-key blocks first); the line count and every name are unchanged."""
    if "PRIVATE KEY-----" in text:
        text = _PEM_RE.sub(lambda m: "-----BEGIN PRIVATE KEY-----" + "\n" * m.group(0).count("\n") + REDACTED, text)
    return "\n".join(redact_line(ln, literals_only) for ln in text.split("\n"))


def read(path: Path) -> str:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
    except OSError:
        return ""


def line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


class Ctx:
    """Source root with repo detection; refs are '<repo>/<relpath>:<line>'."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.files: List[Path] = [p for p in walk(self.root) if p.is_file() and not p.is_symlink()]  # a link may point outside the tree
        self._text: Dict[Path, str] = {}
        markers = ("composer.json", "package.json", "pom.xml", "build.gradle", "build.gradle.kts", "build.xml", "go.mod", "pyproject.toml",
                   "requirements.txt", "setup.py", "Gemfile")
        repos = sorted({p.parent for p in self.files if p.name in markers or p.suffix in (".csproj", ".vbproj", ".sln", ".vbp", ".dpr", ".dproj")},
                       key=lambda p: (len(p.parts), str(p)))  # deterministic order
        top: List[Path] = []
        for r in repos:
            if not any(r != t and str(r).startswith(str(t) + os.sep) for t in top):
                top.append(r)
        self.repos = top or [self.root]

    def text(self, path: Path) -> str:
        if path not in self._text:
            self._text[path] = read(path)
        return self._text[path]

    def rel(self, path: Path) -> str:
        try:
            return str(path.resolve().relative_to(self.root))
        except ValueError:  # outside the source root: keep a stable name instead of failing the run
            return os.path.relpath(str(path), str(self.root))

    def ref(self, path: Path, line: int = 0) -> str:
        return f"{self.rel(path)}:{line}" if line else self.rel(path)

    def repo_of(self, path: Path) -> str:
        p = str(path.resolve())
        best = ""
        for r in self.repos:
            if p.startswith(str(r) + os.sep) and len(str(r)) > len(best):
                best = str(r)
        return Path(best).name if best else ""

    def in_repo(self, repo: Path, suffix: str = "") -> List[Path]:
        pre = str(repo) + os.sep
        return [p for p in self.files if str(p).startswith(pre) and (not suffix or p.name.endswith(suffix))]


def strip_php_comments(src: str) -> str:
    """Blank out comments (keeping offsets and newlines) so regexes do not match commented code."""
    out = list(src)
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c in "'\"":
            q = c
            i += 1
            while i < n and src[i] != q:
                i += 2 if src[i] == "\\" else 1
            i += 1
            continue
        if src.startswith("//", i) or (c == "#" and not src.startswith("#[", i)):
            j = src.find("\n", i)
            j = n if j < 0 else j
            for k in range(i, j):
                out[k] = " "
            i = j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                if out[k] != "\n":
                    out[k] = " "
            i = j
            continue
        i += 1
    return "".join(out)


STR_RE = re.compile(r"""'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)\"""")


def strings_in(s: str) -> List[str]:
    return [a if a or not b else b for a, b in STR_RE.findall(s)]


def matching(src: str, open_index: int, open_ch: str = "[", close_ch: str = "]") -> int:
    """Index of the bracket closing the one at open_index (string-aware); -1 when unbalanced."""
    depth, i, n = 0, open_index, len(src)
    while i < n:
        c = src[i]
        if c in "'\"":
            q = c
            i += 1
            while i < n and src[i] != q:
                i += 2 if src[i] == "\\" else 1
        elif c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def php_array_after(src: str, pattern: str) -> Tuple[str, int]:
    m = re.search(pattern, src)
    if not m:
        return "", -1
    start = src.find("[", m.end() - 1)
    end = matching(src, start)
    return (src[start:end + 1], start) if start >= 0 and end > start else ("", -1)


def short(cls: str) -> str:
    return cls.strip().lstrip("\\").split("\\")[-1].replace("::class", "")


# ----------------------------------------------------------------------------------------------- generic
def manifests(ctx: Ctx) -> List[dict]:
    out = []
    for repo in ctx.repos:
        info: dict = {"repo": repo.name, "path": ctx.rel(repo) or ".", "languages": {}, "files": 0, "loc": {}}
        counts: Counter = Counter()
        loc: Counter = Counter()
        for p in ctx.in_repo(repo):
            lang = LANG_BY_EXT.get(p.suffix.lower())
            if p.name.endswith(".blade.php"):
                lang = "Blade"
            if lang:
                counts[lang] += 1
                if lang not in ("SQL", "CSS", "SCSS"):
                    loc[lang] += ctx.text(p).count("\n")
        info["languages"] = dict(counts.most_common())
        info["loc"] = dict(loc.most_common())
        info["files"] = sum(counts.values())
        comp = repo / "composer.json"
        if comp.is_file():
            try:
                c = json.loads(ctx.text(comp))
                info["composer"] = {"name": c.get("name"), "require": c.get("require", {}),
                                    "require_dev": c.get("require-dev", {}), "ref": ctx.ref(comp),
                                    "scripts": sorted((c.get("scripts") or {}).keys())}
            except ValueError:
                pass
        lock = repo / "composer.lock"
        if lock.is_file():
            try:
                pk = json.loads(ctx.text(lock))
                wanted = set((info.get("composer") or {}).get("require", {})) | set(
                    (info.get("composer") or {}).get("require_dev", {}))
                info["composer_lock"] = {p["name"]: p.get("version") for p in pk.get("packages", []) + pk.get(
                    "packages-dev", []) if p.get("name") in wanted}
                info["composer_lock_ref"] = ctx.ref(lock)
            except (ValueError, KeyError, TypeError):
                pass
        pj = repo / "package.json"
        if pj.is_file():
            try:
                c = json.loads(ctx.text(pj))
                info["npm"] = {"name": c.get("name"), "version": c.get("version"), "private": c.get("private"),
                               "dependencies": c.get("dependencies", {}), "dev_dependencies": c.get("devDependencies", {}),
                               "peer_dependencies": c.get("peerDependencies", {}), "scripts": c.get("scripts", {}),
                               "ref": ctx.ref(pj), "main": c.get("main"), "exports": bool(c.get("exports"))}
            except ValueError:
                pass
        for name in ("pom.xml", "build.gradle", "requirements.txt", "pyproject.toml", "go.mod", "Gemfile"):
            if (repo / name).is_file():
                info.setdefault("other_manifests", []).append(ctx.ref(repo / name))
        info["top_dirs"] = {}
        for child in sorted(repo.iterdir()) if repo.is_dir() else []:
            if child.is_dir() and child.name not in SKIP_DIRS and not child.name.startswith("."):
                n = sum(1 for p in ctx.in_repo(child))
                if n:
                    info["top_dirs"][child.name] = n
        info["root_files"] = sorted(p.name for p in repo.iterdir() if p.is_file()) if repo.is_dir() else []
        out.append(info)
    return out


CI_PATTERNS = (".github/workflows/", "Jenkinsfile", ".gitlab-ci.yml", "bitbucket-pipelines.yml", "azure-pipelines",
               ".circleci/", "buildspec.yml", "appveyor.yml", ".travis.yml")
DEPLOY_NAMES = ("Dockerfile", "docker-compose", "deploy", "Procfile", "serverless.yml", "app.yaml", "Envoy.blade.php",
                ".ebextensions", "k8s", "helm", "kustomization", "terraform", ".tf", "supervisor", "nginx", "Caddyfile",
                "ecosystem.config", "appspec.yml", "Vagrantfile")
QUALITY_FILES = ("phpstan.neon", "phpstan.neon.dist", "phpunit.xml", "phpunit.xml.dist", ".php-cs-fixer.php",
                 "sonar-project.properties", ".eslintrc", "eslint.config.js", "eslint.config.mjs", ".prettierrc",
                 "vitest.config.js", "vite.config.js", "webpack.mix.js", "phpcs.xml", ".editorconfig", "psalm.xml")


def ci_and_deploy(ctx: Ctx) -> dict:
    workflows, deploy, quality = [], [], []
    for p in ctx.files:
        rel = ctx.rel(p)
        if any(k in rel for k in CI_PATTERNS):
            workflows.append(ci_file(ctx, p))
        elif any(k.lower() in p.name.lower() for k in DEPLOY_NAMES) and p.suffix not in (".php",) or p.name == "Envoy.blade.php":
            if p.suffix.lower() in (".md", ".png", ".jpg", ".svg", ".js", ".vue", ".json") and "docker" not in p.name.lower():
                continue
            deploy.append(deploy_file(ctx, p))
        elif p.name in QUALITY_FILES:
            quality.append(quality_file(ctx, p))
    return {"workflows": workflows, "deploy": deploy, "quality": quality,
            "docker": [ctx.ref(p) for p in ctx.files if p.name.startswith("Dockerfile") or "docker-compose" in p.name]}


def ci_file(ctx: Ctx, p: Path) -> dict:
    text = ctx.text(p)
    rel = ctx.rel(p)
    info: dict = {"ref": rel, "repo": ctx.repo_of(p), "file": p.name,
                  "active": not re.search(r"\.(disabled|deprecated)$", p.name)}
    data = None
    if yaml is not None and p.suffix in (".yml", ".yaml"):
        try:
            data = yaml.safe_load(text)
        except Exception:
            data = None
    if isinstance(data, dict):
        info["name"] = data.get("name")
        on = data.get("on", data.get(True))
        if isinstance(on, dict):
            trig = {}
            for k, v in on.items():
                if isinstance(v, dict):
                    trig[str(k)] = {kk: vv for kk, vv in v.items() if kk in ("branches", "types", "paths", "tags")}
                else:
                    trig[str(k)] = v
            info["on"] = trig
        elif on is not None:
            info["on"] = on
        jobs = []
        for jname, job in (data.get("jobs") or {}).items():
            if not isinstance(job, dict):
                continue
            steps = []
            for st in job.get("steps") or []:
                if not isinstance(st, dict):
                    continue
                if st.get("uses"):
                    steps.append({"name": st.get("name"), "uses": st["uses"]})
                elif st.get("run"):
                    run = [redact_line(ln.strip()) for ln in str(st["run"]).splitlines() if ln.strip() and not ln.strip().startswith("#")]
                    steps.append({"name": st.get("name"), "run": run[:6]})
            jobs.append({"job": jname, "runs_on": job.get("runs-on"), "uses": job.get("uses"),
                         "needs": job.get("needs"), "environment": job.get("environment"),
                         "if": job.get("if"), "steps": steps[:25]})
        info["jobs"] = jobs
        secrets = sorted(set(re.findall(r"secrets\.([A-Z0-9_]+)", text)))
        info["secrets"] = secrets
    else:
        info["lines"] = [redact_line(ln.strip()) for ln in text.splitlines() if ln.strip()][:40]
    return info


def deploy_file(ctx: Ctx, p: Path) -> dict:
    text = ctx.text(p)
    cmds = []
    for i, ln in enumerate(text.splitlines(), 1):
        s = ln.strip()
        if not s or s.startswith("#") or s.startswith("echo"):
            continue
        m = re.search(r'execute_command\s+"([^"]+)"', s)
        cmd = m.group(1) if m else s
        if re.search(r"\b(php|artisan|composer|npm|yarn|git|docker|supervisorctl|systemctl|rsync|aws|kubectl|chmod|chown|mix|vite)\b", cmd):
            cmds.append({"line": i, "cmd": redact_line(cmd)[:200]})
    return {"ref": ctx.rel(p), "repo": ctx.repo_of(p), "file": p.name, "commands": cmds[:60]}


def quality_file(ctx: Ctx, p: Path) -> dict:
    text = ctx.text(p)
    info: dict = {"ref": ctx.rel(p), "repo": ctx.repo_of(p), "file": p.name}
    if p.name.startswith("phpstan"):
        m = re.search(r"level:\s*(\S+)", text)
        info["level"] = m.group(1) if m else None
        info["paths"] = re.findall(r"^\s*-\s*(\S+)", text, re.M)[:10]
    elif p.name.startswith("phpunit"):
        info["testsuites"] = re.findall(r'<testsuite name="([^"]+)"', text)
        info["env"] = {k: red(k, v) for k, v in re.findall(r'<env name="([A-Z_]+)" value="([^"]*)"', text)}
    elif p.name == "sonar-project.properties":
        info["props"] = {k: red(k, v) for k, v in re.findall(r"^(sonar\.[\w.]+)=(.*)$", text, re.M)
                         if "token" not in k.lower() and "login" not in k.lower()}
    elif p.name == "webpack.mix.js":
        info["entries"] = re.findall(r"mix\.(\w+)\(\s*['\"]([^'\"]+)['\"]", text)[:30]
    elif p.name.startswith("vite.config"):
        info["plugins"] = re.findall(r"(\w+)\(\)", text)[:10]
        lib = re.search(r"lib\s*:\s*\{[^}]*name\s*:\s*['\"]([^'\"]+)", text, re.S)
        info["library"] = lib.group(1) if lib else None
    return info


ENV_VALUE_KEYS = re.compile(r"(_DRIVER|_CONNECTION|^APP_ENV$|^LOG_CHANNEL$|^LOG_LEVEL$|_MAILER$|^APP_DEBUG$|_QUEUE$|^FILESYSTEM_DISK$|^DB_PORT$)")


def env_examples(ctx: Ctx) -> List[dict]:
    out = []
    for p in ctx.files:
        if p.name in (".env.example", ".env.dist", ".env.sample", "env.example"):
            keys, values = [], {}
            for i, ln in enumerate(ctx.text(p).splitlines(), 1):
                m = re.match(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*(.*)$", ln)
                if m:
                    keys.append(m.group(1))
                    v = m.group(2).strip().strip('"')
                    if ENV_VALUE_KEYS.search(m.group(1)) and re.fullmatch(r"[\w.\-]{1,30}", v or ""):
                        values[m.group(1)] = red(m.group(1), v)
            out.append({"ref": ctx.rel(p), "repo": ctx.repo_of(p), "keys": keys, "values": values})
    return out


def docs(ctx: Ctx) -> List[dict]:
    out = []
    for p in ctx.files:
        rel = ctx.rel(p)
        if p.suffix.lower() == ".md" and rel.count("/") <= 3 and "node_modules" not in rel:
            text = ctx.text(p)
            title = next((ln.lstrip("# ").strip() for ln in text.splitlines() if ln.startswith("#")), p.stem)
            out.append({"ref": rel, "title": title[:100], "words": len(text.split())})
    return out[:60]


# ----------------------------------------------------------------------------------------------- PHP classes
CLASS_RE = re.compile(
    r"^[ \t]*(?:final\s+|abstract\s+|readonly\s+)*(class|interface|trait|enum)\s+(\w+)"
    r"(?:\s*:\s*(\w+))?(?:\s+extends\s+([\w\\]+))?(?:\s+implements\s+([\w\\,\s]+?))?\s*\{", re.M)
NS_RE = re.compile(r"^\s*namespace\s+([\w\\]+)\s*;", re.M)
METHOD_RE = re.compile(r"^[ \t]*((?:public|protected|private|static|final|abstract)\s+)*function\s+(\w+)\s*\(", re.M)
USE_RE = re.compile(r"^\s*use\s+([\w\\]+)(?:\s+as\s+\w+)?\s*;", re.M)


def php_classes(ctx: Ctx) -> List[dict]:
    out = []
    for p in ctx.files:
        if p.suffix != ".php" or p.name.endswith(".blade.php"):
            continue
        raw = ctx.text(p)
        src = strip_php_comments(raw)
        ns = NS_RE.search(src)
        for m in CLASS_RE.finditer(src):
            body_start = m.end() - 1
            body_end = matching(src, body_start, "{", "}")
            body = src[body_start:body_end] if body_end > 0 else src[body_start:]
            methods = []
            for mm in METHOD_RE.finditer(body):
                mods = mm.group(0)
                vis = "private" if "private" in mods else "protected" if "protected" in mods else "public"
                methods.append({"name": mm.group(2), "vis": vis, "static": "static" in mods,
                                "line": line_of(src, body_start + mm.start())})
            out.append({
                "kind": m.group(1), "name": m.group(2), "ns": ns.group(1) if ns else "",
                "backing": m.group(3), "extends": short(m.group(4)) if m.group(4) else None,
                "implements": [short(x) for x in (m.group(5) or "").split(",") if x.strip()],
                "file": p, "ref": ctx.ref(p, line_of(src, m.start())), "repo": ctx.repo_of(p), "file_lines": raw.count("\n") + (0 if raw.endswith("\n") else 1),
                "lines": (raw[body_start:body_end].count("\n") + 1) if body_end > 0 else raw.count("\n"),
                "methods": methods, "body": body, "uses": USE_RE.findall(src[: m.start()]),
                "traits": re.findall(r"^\s*use\s+([\w\\, ]+);", body, re.M),
                "cases": re.findall(r"^\s*case\s+(\w+)\s*(?:=\s*([^;]+))?;", body, re.M) if m.group(1) == "enum" else [],
            })
    return out


def prop(body: str, name: str) -> Optional[str]:
    m = re.search(r"(?:protected|public|private)\s+(?:static\s+)?(?:\??[\w|]+\s+)?\$" + name + r"\s*=\s*([^;]+);", body)
    return m.group(1).strip() if m else None


def prop_str(body: str, name: str) -> Optional[str]:
    v = prop(body, name)
    if v is None:
        return None
    s = strings_in(v)
    return s[0] if s else v


def category(c: dict) -> str:
    path = str(c["file"]).replace("\\", "/")
    name, ext = c["name"], c.get("extends") or ""
    impl = c.get("implements") or []
    if c["kind"] == "enum":
        return "enum"
    if c["kind"] == "interface":
        return "interface"
    if c["kind"] == "trait":
        return "trait"
    if "/database/migrations/" in path:
        return "migration"
    if "/database/seeders/" in path or "/database/seeds/" in path:
        return "seeder"
    if "/database/factories/" in path:
        return "factory"
    if "/tests/" in path:
        return "test"
    if "ShouldQueue" in impl or "/Jobs/" in path:
        return "job"
    if "/Console/Commands/" in path or ext == "Command" or re.search(r"/Commands?/", path) and prop(c["body"], "signature"):
        return "command"
    if "/Http/Controllers/" in path or name.endswith("Controller") or ext.endswith("Controller"):
        return "controller"
    if "/Http/Middleware/" in path:
        return "middleware"
    if "/Http/Requests/" in path or ext in ("FormRequest", "CoreRequest") or name.endswith("Request") and "/Requests/" in path:
        return "form_request"
    if ext.endswith("ServiceProvider") or ext == "ServiceProvider":
        return "provider"
    if name.endswith("Repository") or "/Repositories/" in path and c["kind"] == "class":
        return "repository"
    if "/Listeners/" in path:
        return "listener"
    if "/Events/" in path or "/Event/" in path:
        return "event"
    if "/Observers/" in path:
        return "observer"
    if "/Mail/" in path or ext == "Mailable":
        return "mail"
    if "/Notifications/" in path:
        return "notification"
    if "/Exceptions/" in path or "/Exception/" in path or name.endswith("Exception") or name == "Handler":
        return "exception"
    if "/Policies/" in path:
        return "policy"
    if "/Rules/" in path:
        return "rule"
    if ext in ("Model", "Authenticatable", "Pivot", "Eloquent", "MorphPivot") or "/Models/" in path and ext:
        return "model"
    if "Repositor" in path or name.endswith("Repository"):
        return "repository"
    if "/DTO/" in path or "/Dto/" in path or name.endswith("DTO") or name.endswith("Dto") or "/DataTransfer" in path:
        return "dto"
    if "/Services/" in path or name.endswith("Service"):
        return "service"
    if "/Helpers/" in path or name.endswith("Helper"):
        return "helper"
    if "/Facades/" in path:
        return "facade"
    if "/Transformer" in path:
        return "transformer"
    if "/Criteria/" in path:
        return "criteria"
    if "/UseCases/" in path:
        return "use_case"
    if "/Validators/" in path:
        return "validator"
    if "/Mixins/" in path:
        return "mixin"
    if "/View/" in path:
        return "view_component"
    return "other"


# ----------------------------------------------------------------------------------------------- Laravel
ROUTE_VERBS = ("get", "post", "put", "patch", "delete", "options", "any", "match", "resource", "apiResource",
               "view", "redirect", "permanentRedirect", "resources", "apiResources")
RESOURCE_ACTIONS = [("GET", "", "index"), ("GET", "/create", "create"), ("POST", "", "store"),
                    ("GET", "/{id}", "show"), ("GET", "/{id}/edit", "edit"), ("PUT|PATCH", "/{id}", "update"),
                    ("DELETE", "/{id}", "destroy")]


def chain_context(stmt: str) -> dict:
    ctx: dict = {"prefix": [], "middleware": [], "name": "", "controller": None, "without": []}
    for m in re.finditer(r"(?:->|::)(prefix|middleware|name|as|controller|withoutMiddleware|namespace|domain)\s*\(", stmt):
        start = m.end() - 1
        end = matching(stmt, start, "(", ")")
        arg = stmt[start + 1:end] if end > 0 else ""
        key = m.group(1)
        if key == "prefix":
            ctx["prefix"] += strings_in(arg)[:1]
        elif key == "middleware":
            ctx["middleware"] += strings_in(arg)
            for var in re.findall(r"\$(\w+)", arg):
                ctx["middleware"] += ROUTE_VARS.get(var, [f"${var}"])
        elif key in ("name", "as"):
            ctx["name"] += "".join(strings_in(arg)[:1])
        elif key == "controller":
            cm = re.search(r"([\w\\]+)::class", arg)
            ctx["controller"] = short(cm.group(1)) if cm else (strings_in(arg) or [None])[0]
        elif key == "withoutMiddleware":
            ctx["without"] += strings_in(arg) or [short(x) for x in re.findall(r"([\w\\]+)::class", arg)]
    gm = re.search(r"Route::group\s*\(\s*\[", stmt)
    if gm:
        arr_start = stmt.find("[", gm.start())
        arr = stmt[arr_start:matching(stmt, arr_start) + 1]
        for key, val in re.findall(r"""['"](prefix|middleware|as|namespace)['"]\s*=>\s*(\[[^\]]*\]|'[^']*'|"[^"]*")""", arr):
            if key == "prefix":
                ctx["prefix"] += strings_in(val)[:1]
            elif key == "middleware":
                ctx["middleware"] += strings_in(val)
            elif key == "as":
                ctx["name"] += "".join(strings_in(val)[:1])
    return ctx


def join_uri(parts: List[str]) -> str:
    segs = [s.strip("/") for s in parts if s and s.strip("/")]
    return "/" + "/".join(segs) if segs else "/"


ROUTE_VARS: Dict[str, List[str]] = {}
ROUTE_ALIASES: Dict[str, str] = {}


def parse_routes(ctx: Ctx, path: Path, base: dict) -> List[dict]:
    raw = ctx.text(path)
    src = strip_php_comments(raw)
    ROUTE_VARS.clear()
    for vm in re.finditer(r"\$(\w+)\s*=\s*\[([^\]]*)\]\s*;", src):  # every assignment of a middleware list (union, in order)
        vals = ROUTE_VARS.setdefault(vm.group(1), [])
        vals += [x for x in strings_in(vm.group(2)) if x not in vals]
    ROUTE_ALIASES.clear()
    ROUTE_ALIASES.update({al: (full.split("\\Controllers\\")[-1] if "\\Controllers\\" in full else short(full))
                          for full, al in re.findall(r"^\s*use\s+([\w\\]+)\s+as\s+(\w+)\s*;", src, re.M)})
    routes: List[dict] = []
    stack: List[Tuple[int, dict]] = []  # (brace depth at which the group body closes, context)
    depth = 0
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c in "'\"":
            q = c
            i += 1
            while i < n and src[i] != q:
                i += 2 if src[i] == "\\" else 1
            i += 1
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            while stack and stack[-1][0] > depth:
                stack.pop()
        elif src.startswith("Route::", i) and (i == 0 or not (src[i - 1].isalnum() or src[i - 1] in "_\\$>")):
            # statement until ';' at paren depth 0, or until a group closure opens
            j, pd = i, 0
            group_open = -1
            while j < n:
                ch = src[j]
                if ch in "'\"":
                    q = ch
                    j += 1
                    while j < n and src[j] != q:
                        j += 2 if src[j] == "\\" else 1
                elif ch in "([":
                    pd += 1
                elif ch in ")]":
                    pd -= 1
                elif ch == "{" and re.search(r"function\s*\([^)]*\)\s*(use\s*\([^)]*\)\s*)?$", src[i:j]):
                    group_open = j
                    break
                elif ch == ";" and pd <= 0:
                    break
                j += 1
            stmt = src[i:j]
            merged = merge_ctx([base] + [s[1] for s in stack])
            if group_open >= 0 and re.search(r"(->|::)group\s*\(", stmt):
                g = chain_context(stmt)
                depth += 1
                stack.append((depth, g))
                i = group_open + 1
                continue
            routes += route_from_stmt(stmt, merged, ctx, path, line_of(src, i))
            i = j + 1
            continue
        i += 1
    return routes


def merge_ctx(ctxs: List[dict]) -> dict:
    out = {"prefix": [], "middleware": [], "name": "", "controller": None, "without": []}
    for c in ctxs:
        out["prefix"] += c.get("prefix", [])
        out["middleware"] += c.get("middleware", [])
        out["name"] += c.get("name", "")
        out["controller"] = c.get("controller") or out["controller"]
        out["without"] += c.get("without", [])
    return out


def route_from_stmt(stmt: str, g: dict, ctx: Ctx, path: Path, line: int) -> List[dict]:
    m = re.search(r"(?:Route::|->)(" + "|".join(ROUTE_VERBS) + r")\s*\(", stmt)
    if not m:
        return []
    verb = m.group(1)
    a_start = m.end() - 1
    a_end = matching(stmt, a_start, "(", ")")
    args = stmt[a_start + 1:a_end] if a_end > 0 else stmt[a_start + 1:]
    local = chain_context(stmt[:m.start()] + stmt[a_end + 1 if a_end > 0 else len(stmt):])
    strs = strings_in(args)
    if verb == "match":
        methods = [x.upper() for x in strings_in(args.split("]", 1)[0])]
        strs = strings_in(args.split("]", 1)[1]) if "]" in args else strs[1:]
    else:
        methods = [{"any": "ANY", "view": "GET", "redirect": "ANY", "permanentRedirect": "ANY"}.get(verb, verb.upper())]
    uri_part = strs[0] if strs else ""
    action = None
    am = re.search(r"\[\s*([\w\\]+)::class\s*,\s*['\"](\w+)['\"]\s*\]", args)
    if am:
        cls = short(am.group(1))
        action = f"{ROUTE_ALIASES.get(cls, cls)}@{am.group(2)}"
    else:
        sm = re.search(r"['\"]([\w\\]+@\w+)['\"]", args)
        if sm:
            action = short(sm.group(1).split("@")[0]) + "@" + sm.group(1).split("@")[1]
        else:
            im = re.search(r"([\w\\]+)::class", args)
            if im:
                action = short(im.group(1)) + ("" if verb in ("resource", "apiResource") else "@__invoke")
            elif "function" in args:
                action = "closure"
            elif verb == "view" and len(strs) > 1:
                action = f"view:{strs[1]}"
            elif g.get("controller") and len(strs) > 1:
                action = f"{g['controller']}@{strs[1]}"
    mw = [x for x in g["middleware"] + local["middleware"] if x not in g["without"] + local["without"]]
    name = (g["name"] + local["name"]) or None
    base = {"file": ctx.rel(path), "ref": ctx.ref(path, line), "repo": ctx.repo_of(path),
            "middleware": list(dict.fromkeys(mw)), "name": name}
    if verb in ("resource", "apiResource"):
        ctl = action or "?"
        only = re.search(r"->only\(\s*\[([^\]]*)\]", stmt)
        except_ = re.search(r"->except\(\s*\[([^\]]*)\]", stmt)
        keep = set(strings_in(only.group(1))) if only else None
        drop = set(strings_in(except_.group(1))) if except_ else set()
        out = []
        for meth, suffix, act in RESOURCE_ACTIONS:
            if verb == "apiResource" and act in ("create", "edit"):
                continue
            if (keep is not None and act not in keep) or act in drop:
                continue
            out.append(dict(base, method=meth, uri=join_uri(g["prefix"] + [uri_part]) + suffix, action=f"{ctl}@{act}",
                            resource=True))
        return out
    return [dict(base, method="|".join(methods), uri=join_uri(g["prefix"] + local["prefix"] + [uri_part]), action=action)]


def route_files(ctx: Ctx, repo: Path) -> List[Tuple[Path, dict]]:
    """routes/*.php plus files registered by providers, with the provider's prefix and middleware."""
    found: Dict[Path, dict] = {}
    for p in ctx.in_repo(repo, ".php"):
        if "/Providers/" not in str(p) and not p.name.endswith("ServiceProvider.php"):
            continue
        src = strip_php_comments(ctx.text(p))
        for m in re.finditer(r"(?:->group|loadRoutesFrom)\s*\(\s*(?:base_path\(\s*)?(?:__DIR__\s*\.\s*)?['\"]([^'\"]+\.php)['\"]", src):
            target = m.group(1)
            path = (repo / target) if not target.startswith("/") else None
            if "__DIR__" in src[m.start():m.end()]:
                path = (p.parent / target.lstrip("/")).resolve()
            if path is None or not path.is_file():
                cands = [q for q in ctx.in_repo(repo, ".php") if str(q).endswith(target.lstrip("./"))]
                path = cands[0] if cands else None
            if path is None:
                continue
            stmt_start = src.rfind("Route::", 0, m.start())
            g = chain_context(src[stmt_start:m.start()]) if stmt_start >= 0 else {}
            g["registered_by"] = ctx.ref(p, line_of(src, m.start()))
            found[path] = g
    for p in sorted((repo / "routes").glob("*.php")) if (repo / "routes").is_dir() else []:
        if p not in found and p.name in ("web.php", "api.php"):
            found[p] = {"prefix": ["api"] if p.name == "api.php" else [], "middleware": [p.stem],
                        "registered_by": "framework default"}
    return [(p, g) for p, g in found.items() if p.name not in ("channels.php", "console.php")]


def kernel_middleware(ctx: Ctx, repo: Path) -> dict:
    p = repo / "app" / "Http" / "Kernel.php"
    if not p.is_file():
        return {}
    src = strip_php_comments(ctx.text(p))
    out: dict = {"ref": ctx.ref(p)}
    glob_arr, gi = php_array_after(src, r"protected\s+\$middleware\s*=")
    out["global"] = [short(x) for x in re.findall(r"([\w\\]+)::class", glob_arr)]
    groups_arr, _ = php_array_after(src, r"protected\s+\$middlewareGroups\s*=")
    groups = {}
    for gm in re.finditer(r"['\"](\w+)['\"]\s*=>\s*\[", groups_arr):
        s = groups_arr.find("[", gm.end() - 1)
        body = groups_arr[s:matching(groups_arr, s) + 1]
        groups[gm.group(1)] = [short(x) for x in re.findall(r"([\w\\]+)::class", body)] + \
            [x for x in strings_in(body) if ":" in x or x.isalpha()]
    out["groups"] = groups
    alias_arr, ai = php_array_after(src, r"protected\s+\$(?:routeMiddleware|middlewareAliases)\s*=")
    out["aliases"] = {k: short(v) for k, v in re.findall(r"['\"]([\w.\-]+)['\"]\s*=>\s*([\w\\]+)::class", alias_arr)}
    out["alias_ref"] = ctx.ref(p, line_of(src, ai)) if ai >= 0 else None
    return out


def config_php(ctx: Ctx, repo: Path) -> dict:
    cfgdir = repo / "config"
    if not cfgdir.is_dir():
        return {}
    out: dict = {}

    def block_children(src: str, key: str) -> Dict[str, dict]:
        arr, _ = php_array_after(src, r"['\"]" + key + r"['\"]\s*=>")
        res = {}
        if not arr:
            return res
        depth, i = 0, 0
        while i < len(arr):
            m = re.match(r"\s*['\"]([\w.\-]+)['\"]\s*=>\s*\[", arr[i:]) if depth == 1 else None
            if m:
                s = arr.find("[", i + m.end() - 1)
                e = matching(arr, s)
                body = arr[s:e + 1]
                drv = re.search(r"['\"]driver['\"]\s*=>\s*(?:env\(\s*['\"](\w+)['\"]\s*,\s*)?['\"]([\w\-]+)['\"]", body)
                res[m.group(1)] = {"driver": drv.group(2) if drv else None, "env": drv.group(1) if drv and drv.group(1) else None,
                                   "env_keys": sorted(set(re.findall(r"env\(\s*['\"](\w+)['\"]", body)))[:12]}
                i = e + 1
                continue
            ch = arr[i]
            if ch in "'\"":
                q = ch
                i += 1
                while i < len(arr) and arr[i] != q:
                    i += 2 if arr[i] == "\\" else 1
            elif ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
            i += 1
        return res

    def default(src: str, key: str) -> Optional[str]:
        m = re.search(r"['\"]" + key + r"['\"]\s*=>\s*env\(\s*['\"](\w+)['\"]\s*(?:,\s*['\"]([^'\"]*)['\"])?", src)
        if m:
            return f"env {m.group(1)} (default '{m.group(2)}')" if m.group(2) is not None else f"env {m.group(1)}"
        m = re.search(r"['\"]" + key + r"['\"]\s*=>\s*['\"]([^'\"]+)['\"]", src)
        return m.group(1) if m else None

    spec = {"database": ("default", "connections"), "queue": ("default", "connections"), "cache": ("default", "stores"),
            "logging": ("default", "channels"), "filesystems": ("default", "disks"), "mail": ("default", "mailers"),
            "broadcasting": ("default", "connections"), "session": ("driver", None), "auth": (None, "guards")}
    for name, (dkey, bkey) in spec.items():
        p = cfgdir / f"{name}.php"
        if not p.is_file():
            continue
        src = strip_php_comments(ctx.text(p))
        entry: dict = {"ref": ctx.ref(p)}
        if dkey:
            entry["default"] = default(src, dkey)
        if bkey:
            entry[bkey] = block_children(src, bkey)
        if name == "session":
            for k in ("lifetime", "expire_on_close", "encrypt", "secure", "same_site", "http_only"):
                v = re.search(r"['\"]" + k + r"['\"]\s*=>\s*([^,\n]+)", src)
                if v:
                    entry[k] = v.group(1).strip()
        if name == "auth":
            entry["providers"] = block_children(src, "providers")
            pm = re.search(r"['\"]passwords['\"]\s*=>", src)
            entry["password_reset"] = bool(pm)
        out[name] = entry
    p = cfgdir / "services.php"
    if p.is_file():
        src = strip_php_comments(ctx.text(p))
        arr, _ = php_array_after(src, r"return")
        keys, depth, i = [], 0, 0
        while i < len(arr):
            m = re.match(r"\s*['\"]([\w.\-]+)['\"]\s*=>", arr[i:]) if depth == 1 else None
            if m:
                keys.append(m.group(1))
                i += m.end()
                continue
            ch = arr[i]
            if ch in "'\"":
                q = ch
                i += 1
                while i < len(arr) and arr[i] != q:
                    i += 2 if arr[i] == "\\" else 1
            elif ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
            i += 1
        out["services"] = {"ref": ctx.ref(p), "keys": keys}
    p = cfgdir / "app.php"
    if p.is_file():
        src = strip_php_comments(ctx.text(p))
        arr, _ = php_array_after(src, r"['\"]providers['\"]\s*=>")
        out["app"] = {"ref": ctx.ref(p), "timezone": default(src, "timezone"), "env": default(src, "env"),
                      "debug": default(src, "debug"),
                      "providers_app": [short(x) for x in re.findall(r"(App\\[\w\\]+)::class", arr)],
                      "providers_framework": len(re.findall(r"Illuminate\\[\w\\]+::class", arr)),
                      "providers_packages": [short(x) for x in re.findall(r"((?!App\\|Illuminate\\)[A-Z][\w\\]+)::class", arr)]}
    out["files"] = sorted(p.name for p in cfgdir.rglob("*.php"))
    return out


# --- database schema: schema dump (CREATE TABLE) replayed with migrations newer than the dump
COL_RE = re.compile(r"^\s*`(\w+)`\s+([a-z]+(?:\([^)]*\))?(?:\s+unsigned)?)(.*?),?\s*$", re.I)


def schema_from_dump(ctx: Ctx, path: Path) -> Tuple[Dict[str, dict], List[str]]:
    src = ctx.text(path)
    tables: Dict[str, dict] = {}
    for m in re.finditer(r"CREATE TABLE `([^`]+)` \((.*?)\n\)([^;]*);", src, re.S):
        name, body = m.group(1), m.group(2)
        cols, pk, fks, idx = {}, [], [], []
        for ln in body.split("\n"):
            s = ln.strip().rstrip(",")
            cm = COL_RE.match(s)
            if cm and not s.upper().startswith(("PRIMARY", "KEY", "UNIQUE", "CONSTRAINT", "FULLTEXT", "INDEX")):
                rest = cm.group(3).upper()
                cols[cm.group(1)] = {"type": cm.group(2).lower(), "null": "NOT NULL" not in rest,
                                     "auto": "AUTO_INCREMENT" in rest}
            elif s.upper().startswith("PRIMARY KEY"):
                pk = re.findall(r"`(\w+)`", s)
            elif "FOREIGN KEY" in s.upper():
                fm = re.search(r"FOREIGN KEY \(`(\w+)`\) REFERENCES `(\w+)` \(`(\w+)`\)(.*)", s)
                if fm:
                    fks.append({"column": fm.group(1), "table": fm.group(2), "ref_column": fm.group(3),
                                "on_delete": (re.search(r"ON DELETE (\w+(?: \w+)?)", fm.group(4)) or [None, None])[1]})
            elif re.match(r"(UNIQUE KEY|KEY|FULLTEXT KEY|INDEX)", s, re.I):
                km = re.match(r"(UNIQUE KEY|KEY|FULLTEXT KEY|INDEX)\s+`(\w+)`\s*\(([^)]*)\)", s, re.I)
                if km:
                    idx.append({"name": km.group(2), "unique": km.group(1).upper().startswith("UNIQUE"),
                                "columns": re.findall(r"`(\w+)`", km.group(3))})
        engine = re.search(r"ENGINE=(\w+)", m.group(3))
        tables[name] = {"columns": cols, "pk": pk, "fks": fks, "indexes": idx, "source": "schema dump",
                        "ref": ctx.ref(path, line_of(src, m.start())), "engine": engine.group(1) if engine else None}
    ran = re.findall(r"INSERT INTO `migrations` VALUES \(\d+,'([^']+)'", src)
    return tables, ran


BLUEPRINT_TYPES = {"id": "bigint unsigned auto", "bigIncrements": "bigint unsigned auto", "increments": "int unsigned auto",
                   "string": "varchar", "char": "char", "text": "text", "longText": "longtext", "mediumText": "mediumtext",
                   "integer": "int", "bigInteger": "bigint", "unsignedBigInteger": "bigint unsigned",
                   "unsignedInteger": "int unsigned", "tinyInteger": "tinyint", "unsignedTinyInteger": "tinyint unsigned",
                   "smallInteger": "smallint", "unsignedSmallInteger": "smallint unsigned", "boolean": "tinyint(1)",
                   "decimal": "decimal", "unsignedDecimal": "decimal unsigned", "float": "float", "double": "double",
                   "date": "date", "dateTime": "datetime", "datetime": "datetime", "timestamp": "timestamp", "time": "time",
                   "json": "json", "enum": "enum", "foreignId": "bigint unsigned", "uuid": "char(36)", "year": "year",
                   "binary": "blob", "ipAddress": "varchar(45)", "rememberToken": "varchar(100)"}


def replay_migrations(ctx: Ctx, repo: Path, tables: Dict[str, dict], already: List[str]) -> Tuple[List[dict], int]:
    mdir = repo / "database" / "migrations"
    if not mdir.is_dir():
        return [], 0
    done = set(already)
    applied = []
    files = sorted(mdir.glob("*.php"))
    for p in files:
        if p.stem in done:
            continue
        src = strip_php_comments(ctx.text(p))
        up = re.search(r"function\s+up\s*\(\s*\)[^{]*\{", src)
        if not up:
            continue
        body = src[up.end() - 1:matching(src, up.end() - 1, "{", "}")]
        conn = re.search(r"Schema::connection\(\s*['\"](\w+)['\"]", body)
        changes = []
        for sm in re.finditer(r"Schema::(?:connection\([^)]*\)->)?(create|table|dropIfExists|drop|rename)\(\s*['\"](\w+)['\"](?:\s*,\s*['\"](\w+)['\"])?", body):
            op, t = sm.group(1), sm.group(2)
            if op in ("drop", "dropIfExists"):
                tables.pop(t, None)
                changes.append(f"drop {t}")
                continue
            if op == "rename":
                if t in tables and sm.group(3):
                    tables[sm.group(3)] = tables.pop(t)
                changes.append(f"rename {t} -> {sm.group(3)}")
                continue
            tb = tables.setdefault(t, {"columns": {}, "pk": [], "fks": [], "indexes": [], "source": "migration",
                                       "ref": ctx.ref(p, line_of(src, up.end() + sm.start())), "engine": None})
            if conn:
                tb["connection"] = conn.group(1)
            s = body.find("{", sm.end())
            e = matching(body, s, "{", "}")
            for cm in re.finditer(r"\$table->(\w+)\(\s*(?:['\"](\w+)['\"])?([^;]*);", body[s:e]):
                fn, col, rest = cm.group(1), cm.group(2), cm.group(3)
                if fn in BLUEPRINT_TYPES and (col or fn in ("id", "rememberToken")):
                    col = col or ("id" if fn == "id" else "remember_token")
                    tb["columns"][col] = {"type": BLUEPRINT_TYPES[fn], "null": "nullable" in rest, "auto": "auto" in BLUEPRINT_TYPES[fn]}
                elif fn == "timestamps":
                    tb["columns"].setdefault("created_at", {"type": "timestamp", "null": True})
                    tb["columns"].setdefault("updated_at", {"type": "timestamp", "null": True})
                elif fn == "softDeletes":
                    tb["columns"]["deleted_at"] = {"type": "timestamp", "null": True}
                elif fn in ("dropColumn", "removeColumn"):
                    for c in re.findall(r"['\"](\w+)['\"]", cm.group(0)):
                        tb["columns"].pop(c, None)
                elif fn == "renameColumn" and col:
                    new = strings_in(rest)
                    if new and col in tb["columns"]:
                        tb["columns"][new[0]] = tb["columns"].pop(col)
                elif fn == "foreign" and col:
                    on = re.search(r"->on\(\s*['\"](\w+)['\"]", rest)
                    refs = re.search(r"->references\(\s*['\"](\w+)['\"]", rest)
                    if on:
                        tb["fks"].append({"column": col, "table": on.group(1), "ref_column": refs.group(1) if refs else "id",
                                          "on_delete": "CASCADE" if "cascadeOnDelete" in rest or "'cascade'" in rest else None})
                if "constrained(" in rest and col:
                    cons = re.search(r"constrained\(\s*['\"]?(\w*)", rest)
                    tb["fks"].append({"column": col, "table": (cons.group(1) if cons and cons.group(1) else col.rsplit("_id", 1)[0] + "s"),
                                      "ref_column": "id", "on_delete": "CASCADE" if "cascadeOnDelete" in rest else None})
            changes.append(f"{op} {t}")
        applied.append({"migration": p.stem, "ref": ctx.ref(p), "changes": changes})
    return applied, len(files)


def laravel(ctx: Ctx, classes: List[dict]) -> List[dict]:
    apps = []
    for repo in ctx.repos:
        if not (repo / "artisan").is_file():
            continue
        rname = repo.name
        mine = [c for c in classes if c["repo"] == rname]
        for c in mine:
            c["category"] = category(c)
        app: dict = {"repo": rname}
        # routes
        routes = []
        for path, g in route_files(ctx, repo):
            base = {"prefix": g.get("prefix", []), "middleware": g.get("middleware", []), "name": g.get("name", ""),
                    "controller": None, "without": []}
            got = parse_routes(ctx, path, base)
            for r in got:
                r["registered_by"] = g.get("registered_by")
            routes += got
        app["routes"] = routes
        app["route_files"] = sorted({r["file"] for r in routes})
        app["kernel"] = kernel_middleware(ctx, repo)
        app["config"] = config_php(ctx, repo)
        # models
        models = []
        for c in mine:
            if c["category"] != "model":
                continue
            b = c["body"]
            rels = [{"type": t, "target": short(x)} for t, x in re.findall(
                r"\$this->(hasMany|hasOne|belongsTo|belongsToMany|morphTo|morphMany|morphOne|morphToMany|hasManyThrough|hasOneThrough)\(\s*([\w\\]+)(?:::class)?", b)]
            fillable = prop(b, "fillable")
            table = prop_str(b, "table")
            models.append({"name": c["name"], "ns": c["ns"], "ref": c["ref"],
                           "table": table, "table_inferred": table is None,
                           "connection": prop_str(b, "connection"), "primary_key": prop_str(b, "primaryKey"),
                           "timestamps": prop(b, "timestamps") != "false",
                           "fillable": len(strings_in(fillable)) if fillable else 0,
                           "guarded_open": bool(re.search(r"\$guarded\s*=\s*\[\s*\]", b)),
                           "soft_deletes": "SoftDeletes" in " ".join(c["traits"]),
                           "traits": [short(t) for t in ",".join(c["traits"]).split(",") if t.strip()],
                           "casts": len(re.findall(r"=>", prop(b, "casts") or "")),
                           "relations": rels, "scopes": [m["name"] for m in c["methods"] if m["name"].startswith("scope")],
                           "extends": c["extends"]})
        for m in models:
            if m["table"] is None:
                m["table"] = snake_plural(m["name"])
        app["models"] = models
        # schema
        dump = next((p for p in (repo / "database" / "schema").glob("*.sql")), None) if (repo / "database" / "schema").is_dir() else None
        tables, ran = schema_from_dump(ctx, dump) if dump else ({}, [])
        applied, total = replay_migrations(ctx, repo, tables, ran)
        app["schema"] = {"dump": ctx.ref(dump) if dump else None, "dump_migrations": len(ran),
                         "migrations_total": total, "migrations_after_dump": applied, "tables": tables}
        # commands
        cmds = []
        for c in mine:
            sig = prop_str(c["body"], "signature")
            if sig and c["category"] in ("command", "other", "job"):
                desc = prop_str(c["body"], "description")
                cmds.append({"class": c["name"], "signature": sig.split()[0] if sig.split() else sig,
                             "full_signature": re.sub(r"\s+", " ", sig)[:160],
                             "description": None if is_placeholder(desc) else desc, "description_placeholder": bool(desc) and is_placeholder(desc),
                             "ref": c["ref"]})
        app["commands"] = sorted(cmds, key=lambda x: x["signature"])
        # schedule: console kernel + any class with $schedule->
        sched = []
        for p in ctx.in_repo(repo, ".php"):
            src = strip_php_comments(ctx.text(p))
            # the console Kernel's $schedule->..., or the Schedule:: facade (Laravel 11 routes/console.php)
            if "Schedule $schedule" not in src and "->schedule" not in src and "Schedule::" not in src:
                continue
            for m in re.finditer(r"(?:\$schedule->|\bSchedule::)(command|job|call|exec)\(\s*([^;]*?);", src, re.S):
                stmt = m.group(2)
                target = strings_in(stmt.split(")", 1)[0])
                cls = re.search(r"([\w\\]+)::class|new\s+([\w\\]+)", stmt.split(")", 1)[0])
                freq = re.findall(r"->(cron|everyMinute|everyTwoMinutes|everyFiveMinutes|everyTenMinutes|everyFifteenMinutes|everyThirtyMinutes|hourly|hourlyAt|daily|dailyAt|twiceDaily|weekly|weeklyOn|monthly|monthlyOn|quarterly|yearly|weekdays|weekends|between|timezone|at)\(([^)]*)\)", stmt)
                flags = re.findall(r"->(withoutOverlapping|onOneServer|runInBackground|evenInMaintenanceMode|onQueue|emailOutputOnFailure)\b", stmt)
                sched.append({"kind": m.group(1),
                              "target": target[0] if target else short(cls.group(1) or cls.group(2)) if cls else stmt[:60],
                              "frequency": [f"{a}({b.strip()})" for a, b in freq], "flags": sorted(set(flags)),
                              "ref": ctx.ref(p, line_of(src, m.start()))})
        app["schedule"] = sched
        app["schedule_files"] = sorted({ctx.rel(p) for p in ctx.in_repo(repo, ".php")
                                        if ("Console\\Scheduling\\Schedule" in ctx.text(p) and re.search(r"\$schedule\s*->", ctx.text(p)))
                                        or re.search(r"\bSchedule::(?:command|job|call|exec)\(", ctx.text(p))})
        # jobs
        by_name = {c["name"]: c for c in mine}

        def queued(c, depth=0):
            if "ShouldQueue" in c["implements"]:
                return True
            parent = by_name.get(c.get("extends") or "")
            return bool(parent) and depth < 6 and queued(parent, depth + 1)
        jobs = []
        for c in mine:
            if c["kind"] == "class" and (queued(c) or c["category"] == "job"):
                b = c["body"]
                chain, cur = [], c
                while cur is not None and len(chain) < 6:
                    chain.append(cur)
                    cur = by_name.get(cur.get("extends") or "")

                def inh(name, fn=prop):
                    for k in chain:
                        v = fn(k["body"], name)
                        if v is not None:
                            return v + ("" if k is c else f" (from {k['name']})")
                    return None
                jobs.append({"name": c["name"], "ref": c["ref"], "queued": queued(c),
                             "queue": inh("queue", prop_str), "tries": inh("tries"), "timeout": inh("timeout"),
                             "backoff": prop(b, "backoff") or ("method" if any(m["name"] == "backoff" for k in chain for m in k["methods"]) else None),
                             "unique": "ShouldBeUnique" in c["implements"],
                             "abstract": c["kind"] == "class" and "abstract" in c["ref"],
                             "handles_failure": any(m["name"] == "failed" for k in chain for m in k["methods"]),
                             "extends": c["extends"]})
        app["jobs"] = jobs
        on_queue = Counter()
        for p in ctx.in_repo(repo, ".php"):
            for q in re.findall(r"onQueue\(\s*['\"]([\w\-]+)['\"]", ctx.text(p)):
                on_queue[q] += 1
        app["queues_named"] = dict(on_queue)
        # events
        listen = {}
        observers = []
        for p in ctx.in_repo(repo, ".php"):
            src = strip_php_comments(ctx.text(p))
            if "$listen" in src:
                arr, ai = php_array_after(src, r"protected\s+\$listen\s*=")
                for em in re.finditer(r"([\w\\]+)::class\s*=>\s*\[([^\]]*)\]", arr):
                    listen[short(em.group(1))] = {"listeners": [short(x) for x in re.findall(r"([\w\\]+)::class", em.group(2))],
                                                  "ref": ctx.ref(p, line_of(src, ai + em.start()))}
            for om in re.finditer(r"(\w+)::observe\(\s*([\w\\]+)::class", src):
                observers.append({"model": om.group(1), "observer": short(om.group(2)), "ref": ctx.ref(p, line_of(src, om.start()))})
        app["events"] = listen
        app["observers"] = observers
        # inventory by category
        inv = defaultdict(list)
        for c in mine:
            if c["category"] in ("migration", "test", "seeder", "factory"):
                inv[c["category"]].append(c["name"])
                continue
            inv[c["category"]].append({"name": c["name"], "ns": c["ns"], "ref": c["ref"], "lines": c["file_lines"],
                                       "extends": c["extends"], "implements": c["implements"],
                                       "public": [m["name"] for m in c["methods"] if m["vis"] == "public" and not m["name"].startswith("__")][:40],
                                       "methods": len(c["methods"]),
                                       "cases": [x[0] for x in c["cases"]][:40] if c["cases"] else None,
                                       "backing": c["backing"]})
        app["classes"] = {k: v for k, v in inv.items()}
        app["modules"] = modules_of(ctx, repo, mine)
        # views / frontend
        views = [p for p in ctx.in_repo(repo) if p.name.endswith(".blade.php")]
        vfolders = Counter(ctx.rel(p).split("resources/views/")[-1].split("/")[0] if "/" in ctx.rel(p).split("resources/views/")[-1] else "(root)" for p in views)
        app["views"] = {"blade": len(views), "folders": dict(vfolders.most_common(40)),
                        "vue": len([p for p in ctx.in_repo(repo) if p.suffix == ".vue"]),
                        "vue_folders": dict(Counter(str(Path(ctx.rel(p)).parent) for p in ctx.in_repo(repo) if p.suffix == ".vue").most_common(30)),
                        "js_files": len([p for p in ctx.in_repo(repo) if p.suffix == ".js" and "/public/" not in str(p)])}
        app["tests"] = test_inventory(ctx, repo, mine)
        app["form_requests"] = form_requests(mine)
        apps.append(app)
    return apps


# framework scaffolding text that says nothing (Artisan's make:command default, generator stubs): treated as no description
PLACEHOLDER_TEXT = re.compile(r"(?i)^\s*(?:command description|description|the console command description\.?|todo|tbd|fixme|describe_here|add_here|"
                              r"todo_fill|lorem ipsum.*|n/?a|-+|\.+|a short description|your description here)\s*\.?\s*$")


def is_placeholder(text: Optional[str]) -> bool:
    return text is not None and (not text.strip() or bool(PLACEHOLDER_TEXT.match(text)))


def form_requests(mine: List[dict]) -> List[dict]:
    """Form request classes with their validation rules, and the controller actions that type-hint them."""
    used = defaultdict(list)
    for c in mine:
        if c.get("category") != "controller":
            continue
        for m in re.finditer(r"function\s+(\w+)\s*\(([^)]*)\)", c["body"]):
            for req in re.findall(r"\b(\w+Request)\s+\$\w+", m.group(2)):
                used[req].append(f"{c['name']}@{m.group(1)}")
    out = []
    for c in mine:
        if c.get("category") != "form_request":
            continue
        rules = {}
        m = re.search(r"function\s+rules\s*\([^)]*\)[^{]*\{", c["body"])
        if m:
            body = c["body"][m.end():]
            r = body.find("return")
            arr_start = body.find("[", r) if r >= 0 else -1
            if arr_start >= 0:
                arr = body[arr_start:matching(body, arr_start) + 1]
                for km in re.finditer(r"['\"]([\w.*\-]+)['\"]\s*=>\s*(\[[^\]]*\]|'[^']*'|\"[^\"]*\")", arr):
                    val = km.group(2)
                    parts = strings_in(val) if val.startswith("[") else strings_in(val)[0].split("|") if strings_in(val) else []
                    extra = re.findall(r"(?:new\s+|Rule::)(\w+)", val)
                    rules[km.group(1)] = "|".join([p for p in parts if p] + extra)[:80]
        out.append({"name": c["name"], "ref": c["ref"], "rules": rules, "used_by": sorted(set(used.get(c["name"], [])))})
    return out


def snake_plural(name: str) -> str:
    s = re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()
    if s.endswith("y") and not s.endswith(("ay", "ey", "oy", "uy")):
        return s[:-1] + "ies"
    return s if s.endswith("s") else s + "s"


def modules_of(ctx: Ctx, repo: Path, mine: List[dict]) -> List[dict]:
    """Top-level folders under app/ that are bounded modules (own Http/Providers/Services ...)."""
    app_dir = repo / "app"
    out = []
    if not app_dir.is_dir():
        return out
    std = {"Http", "Console", "Models", "Providers", "Exceptions", "Services", "Repositories", "Enums", "Events",
           "Listeners", "Jobs", "Helpers", "Traits", "Mail", "Observers", "Rules", "Facades", "DTO", "Contracts",
           "Criteria", "Factories", "Mixins", "Transformer", "UseCases", "Validators", "View", "Entity", "SyncProcesses",
           "Notifications", "Policies"}
    for child in sorted(app_dir.iterdir()):
        if child.is_dir() and child.name not in std:
            files = [c for c in mine if str(c["file"]).startswith(str(child) + os.sep)]
            if len(files) < 3:
                continue
            cats = Counter(c["category"] for c in files)
            out.append({"name": child.name, "path": ctx.rel(child), "classes": len(files),
                        "categories": dict(cats.most_common()),
                        "subfolders": sorted(d.name for d in child.iterdir() if d.is_dir())})
    return out


def test_inventory(ctx: Ctx, repo: Path, mine: List[dict]) -> dict:
    tdir = repo / "tests"
    php = [p for p in ctx.in_repo(tdir, ".php")] if tdir.is_dir() else []
    js = [p for p in ctx.in_repo(repo) if re.search(r"\.(spec|test)\.(js|ts)$", p.name)]
    folders = Counter(ctx.rel(p).split("tests/")[-1].split("/")[0] for p in php)
    methods = sum(len(re.findall(r"function\s+test\w*|@test|#\[Test\]", ctx.text(p))) for p in php)
    return {"php_files": len(php), "php_test_methods": methods, "folders": dict(folders), "js_spec_files": len(js)}


# ----------------------------------------------------------------------------------------------- signals
SIGNALS = {
    "security": [
        ("raw_sql_interpolation", r"DB::(?:select|statement|raw|update|insert|delete|unprepared)\(\s*(?:\"[^\"]*\$\w|['\"][^'\"]*['\"]\s*\.\s*\$)|[\"'](?i:select|insert|update|delete)\b[^\"'\n]*[\"']\s*[+&]\s*[A-Za-z_]|f[\"'](?i:select|insert|update|delete)\b[^\"'\n]*\{|String\.Format\(\s*\"(?i:select|insert|update|delete)\b"),
        ("raw_sql_calls", r"DB::(?:select|statement|unprepared|raw)\(|->(?:whereRaw|selectRaw|orderByRaw|havingRaw)\(|\b(?:createStatement|prepareStatement|executeQuery|executeUpdate)\(|\bnew\s+(?:SqlCommand|OleDbCommand|OdbcCommand)\(|\.execute\(\s*[f]?[\"'](?i:select|insert|update|delete)\b"),
        ("md5_or_sha1", r"\b(?:md5|sha1)\s*\(|MessageDigest\.getInstance\(\s*\"(?:MD5|SHA-?1)\"|hashlib\.(?:md5|sha1)\(|\b(?:MD5|SHA1)\.Create\(|createHash\(\s*['\"](?:md5|sha1)['\"]"),
        ("password_hashing", r"Hash::(?:make|check)\(|bcrypt\(|password_hash\(|password_verify\(|\bBCrypt\b|PasswordEncoder|\bbcrypt\.|PasswordHasher|Rfc2898DeriveBytes|\bpbkdf2|\bargon2|\bscrypt\b|generate_password_hash|check_password_hash|make_password\(|check_password\("),
        ("csrf_exemptions", r"protected\s+\$except\s*=\s*\[\s*['\"]"),
        ("open_mass_assignment", r"\$guarded\s*=\s*\[\s*\]"),
        ("authorization_checks", r"Gate::|->authorize\(|@can\b|->can\(|->cannot\(|\$this->authorize|['\"]can:|@RolesAllowed|@PreAuthorize|@Secured\b|isUserInRole\(|\[Authorize\b|\.IsInRole\(|@login_required|@permission_required|\.has_perm\("),
        ("two_factor", r"Google2FA|google2fa"),
        ("encryption", r"Crypt::|encrypt\(|decrypt\(|Cipher\.getInstance\(|\bAes(?:Managed)?\.Create\(|\bFernet\(|createCipheriv\("),
        ("sanctum_tokens", r"HasApiTokens|createToken\(|auth:sanctum"),
        ("throttling", r"throttle:|RateLimiter::|@RateLimit|express-rate-limit|\brateLimit\("),
        ("env_outside_config", r"\benv\(\s*['\"]"),
        ("debug_output", r"\b(?:dd|dump|var_dump|print_r)\s*\(|printStackTrace\(\)|System\.out\.print|\bDebug\.Print\b|Console\.WriteLine\("),
        ("file_uploads", r"->store(?:As)?\(|->file\(|UploadedFile|MultipartFile|@MultipartConfig|\.getPart\(|IFormFile|HttpPostedFile|request\.files\b|\bmulter\("),
        ("ssl_verify_disabled", r"CURLOPT_SSL_VERIFYPEER\s*,\s*(?:false|0)|'verify'\s*=>\s*false|withoutVerifying\("),
        ("ip_restrictions", r"ipaddress|getClientIp\(|->ip\(\)"),
    ],
    "performance": [
        ("cache_usage", r"Cache::|cache\(\)->|->remember\(|@Cacheable|IMemoryCache|IDistributedCache|\[OutputCache|HttpRuntime\.Cache|@(?:functools\.)?lru_cache|CacheManager"),
        ("eager_loading", r"->with\(\s*['\"\[]|::with\(\s*['\"\[]|->load\(\s*['\"\[]"),
        ("chunking_cursor", r"->chunk(?:ById)?\(|->cursor\(|->lazy\(|->lazyById\("),
        ("pagination", r"->paginate\(|->simplePaginate\(|->cursorPaginate\(|LIMIT\s+\?|setFirstResult\(|setMaxResults\(|\bPageable\b|PageRequest\.of\(|\.Skip\(\s*\w+\s*\)\s*\.Take\(|\bOFFSET\s+\?"),
        ("queue_dispatch", r"dispatch\(|::dispatch(?:Sync|Now)?\(|->dispatch\("),
        ("query_logging", r"DB::listen\(|enableQueryLog\("),
        ("bulk_writes", r"->upsert\(|insertOrIgnore\(|->insert\(\s*\$\w*(?:rows|records|data|batch|chunk|items|inserts)\w*\s*\)"),
    ],
    "reliability": [
        ("transactions", r"DB::transaction\(|DB::beginTransaction\(|->beginTransaction\(|->transaction\(\s*(?:function|fn|static)|setAutoCommit\(\s*false\s*\)|\.rollback\(\s*\)|@Transactional\b|\bUserTransaction\b|\bTransactionScope\b|\bBeginTransaction\(|transaction\.atomic\b|sequelize\.transaction\(|\b(?:BEGIN|START)\s+TRANSACTION\b"),
        ("try_catch", r"\btry\s*\{|(?:^|\n)\s*try\s*:|(?:^|\n)\s*Try\s*(?:\n|')|\bOn Error (?:GoTo|Resume)\b"),
        ("report_or_log_errors", r"report\(\s*\$|Log::(?:error|critical|alert|emergency)\(|->error\(|\b(?:logger|log|LOG|_logger|LOGGER)\.(?:error|severe|fatal|exception|LogError)\(|logging\.(?:error|exception)\("),
        ("http_retry_timeout", r"Http::(?:[^;]*?->)?(?:retry|timeout|connectTimeout)\(|CURLOPT_(?:CONNECT)?TIMEOUT|'timeout'\s*=>|setConnectTimeout\(|setReadTimeout\(|\bHttpClient\b[^;\n]*\.Timeout|requests\.(?:get|post|put|delete)\([^)\n]*timeout\s*="),
        ("job_retry_settings", r"public\s+\$(?:tries|backoff|timeout|maxExceptions)\b|function\s+(?:backoff|retryUntil)\("),
        ("without_overlapping", r"withoutOverlapping\(|WithoutOverlapping|onOneServer\(|Cache::lock\("),
        ("health_or_maintenance", r"artisan down|artisan up|/health|healthcheck|maintenance"),
    ],
    "integrations": [
        ("http_client", r"Http::(?:get|post|put|patch|delete|withToken|withHeaders|acceptJson|asForm|baseUrl|timeout|retry|withBasicAuth)\("),
        ("guzzle", r"new\s+(?:\\?GuzzleHttp\\)?Client\(|GuzzleHttp\\Client"),
        ("curl", r"curl_init\(|curl_exec\("),
        ("twilio", r"Twilio\\"),
        ("microsoft_graph", r"Microsoft\\Graph|graph\.microsoft\.com"),
        ("bigquery", r"BigQueryClient|Google\\Cloud\\BigQuery"),
        ("snowflake", r"(?i)snowflake"),
        ("launchdarkly", r"LaunchDarkly|LDClient"),
        ("aws_sdk", r"Aws\\|S3Client|SesClient|SqsClient|Storage::disk\(\s*['\"]s3"),
        ("mail_send", r"Mail::(?:to|send|queue|raw)\("),
        ("odbc", r"(?i)\bodbc\b"),
        ("pdf", r"(?i)\bPDF::|dompdf"),
        ("websocket_broadcast", r"implements[^{;]*\bShouldBroadcast(?:Now)?\b|\bbroadcast\("),
    ],
}


SIGNAL_SUFFIXES = {ext for ext in LANG_BY_EXT if ext not in (".sql", ".scss", ".css")} | {".sh", ".yml", ".yaml"}


def signals(ctx: Ctx) -> dict:
    compiled = {area: [(k, re.compile(p)) for k, p in items] for area, items in SIGNALS.items()}
    out: dict = {area: {} for area in SIGNALS}
    for p in ctx.files:
        if p.suffix not in SIGNAL_SUFFIXES or TEST_PATH_RE.search(str(p)) or "/database/" in str(p) and p.suffix == ".php" and "/migrations/" in str(p):
            continue
        is_config = "/config/" in str(p)
        if is_config:  # configuration declares options; it is not application behaviour
            continue
        src = strip_php_comments(ctx.text(p)) if p.suffix == ".php" else ctx.text(p)
        for area, pats in compiled.items():
            for key, rx in pats:
                if key == "env_outside_config" and (is_config or p.suffix != ".php"):
                    continue
                for m in rx.finditer(src):
                    e = out[area].setdefault(key, {"count": 0, "files": set(), "refs": []})
                    e["count"] += 1
                    e["files"].add(ctx.rel(p))
                    if len(e["refs"]) < REF_LIMIT and not any(r.startswith(ctx.rel(p) + ":") for r in e["refs"]):
                        snippet = src[max(0, src.rfind("\n", 0, m.start()) + 1): src.find("\n", m.end()) if src.find("\n", m.end()) > 0 else len(src)].strip()
                        e["refs"].append(f"{ctx.ref(p, line_of(src, m.start()))}  {redact_line(snippet)[:140]}")
    for area in out.values():
        for e in area.values():
            e["files"] = len(e["files"])
    return out


def external_namespaces(ctx: Ctx, classes: List[dict]) -> List[dict]:
    """Vendor namespaces imported by application code, with file counts (generic library usage map)."""
    cnt: Dict[str, set] = defaultdict(set)
    for c in classes:
        for u in c["uses"]:
            top = u.split("\\")[0]
            if top in ("App", "Tests", "Database", "Illuminate"):
                continue
            key = "\\".join(u.split("\\")[:2])
            cnt[key].add(ctx.rel(c["file"]))
    return [{"namespace": k, "files": len(v), "examples": sorted(v)[:3]} for k, v in sorted(cnt.items(), key=lambda x: -len(x[1]))][:60]


def anomalies(classes: List[dict]) -> dict:
    app = [c for c in classes if c.get("category") not in ("migration", "test", "seeder", "factory") and c["kind"] == "class"]
    big = sorted(app, key=lambda c: -c["file_lines"])[:20]
    ctl = sorted([c for c in app if c.get("category") == "controller"], key=lambda c: -len(c["methods"]))[:15]
    return {"largest_classes": [{"name": c["name"], "category": c.get("category"), "lines": c["file_lines"], "methods": len(c["methods"]), "ref": c["ref"]} for c in big],
            "controllers_most_actions": [{"name": c["name"], "lines": c["file_lines"], "methods": len(c["methods"]), "ref": c["ref"]} for c in ctl],
            "static_helpers": [{"name": c["name"], "static_methods": sum(1 for m in c["methods"] if m["static"]), "ref": c["ref"]}
                               for c in app if c["methods"] and sum(1 for m in c["methods"] if m["static"]) >= max(5, 0.8 * len(c["methods"]))][:15]}


def frontend(ctx: Ctx) -> List[dict]:
    out = []
    for repo in ctx.repos:
        vue = [p for p in ctx.in_repo(repo) if p.suffix == ".vue"]
        if not vue and not (repo / "package.json").is_file():
            continue
        stores = [ctx.rel(p) for p in ctx.in_repo(repo) if re.search(r"store", p.name, re.I) and p.suffix in (".js", ".ts")]
        comps = sorted({p.stem for p in vue})
        entry = []
        for name in ("webpack.mix.js", "vite.config.js", "vite.config.ts", "vite.config.mjs"):
            if (repo / name).is_file():
                entry.append(ctx.ref(repo / name))
        uses_pinia = any("defineStore" in ctx.text(p) for p in ctx.in_repo(repo) if p.suffix in (".js", ".ts"))
        out.append({"repo": repo.name, "vue_files": len(vue), "components_sample": comps[:60], "stores": stores[:30],
                    "build_config": entry, "pinia_stores": uses_pinia,
                    "vuex": any("createStore" in ctx.text(p) and "vuex" in ctx.text(p) for p in ctx.in_repo(repo) if p.suffix == ".js")})
    return out


# ----------------------------------------------------------------------------------------------- polyglot: helpers
# Language-neutral inventory. Two sources: the scanner's model (MCM) when present, and regex detectors over the
# source (endpoints, data model, configuration, stacks). Every item carries a "ref" = "<relpath>:<line>" that exists.
SECRET_RE = re.compile(r"(?i)pass(?:word|wd)?|pwd|secret|token|api[_\-]?key|private[_\-]?key|credential|salt|auth[_\-]?key|"
                       r"connection[_\-]?string|(?:^|[_.\-])key$|^key$|dsn|signature|bearer|cookie[_\-]?secret|license|"
                       r"(?:access|signing|encryption|app|master|hmac|jwt|crypto)[_\-.]?keys?")
SECRET_VALUE_RE = re.compile(r"(?i)(?:password|pwd|pass)\s*=|://[^/\s:@]+:[^@\s]+@|secret|BEGIN [A-Z ]*PRIVATE KEY")
SECRET_CAMEL_RE = re.compile(r"[a-z0-9](?:Key|Keys|Secret|Token|Password|Passwd|Pwd|Pass)(?:[A-Z0-9_.\-]|$)")  # appKey, signingKey, clientSecret ...
HTTP_VERBS = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS")
TEST_PATH_RE = re.compile(r"(?i)(?:^|/)(?:tests?|__tests__|spec|specs|testing|e2e|mocks?|fixtures?)(?:/|$)|(?:Tests?|Spec)\.(?:java|cs|vb|py|js|ts|go)$|"
                          r"(?:^|/)test_[^/]*\.py$|\.(?:test|spec)\.(?:js|ts|jsx|tsx)$|_test\.go$")

_MASK_C = re.compile(r'"""[\s\S]*?"""|//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|`(?:\\.|[^`\\])*`')
_MASK_PY = re.compile(r"'''[\s\S]*?'''|\"\"\"[\s\S]*?\"\"\"|#[^\n]*|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'")
_MASK_VB = re.compile(r"""(?im)'[^\n]*|^[ \t]*Rem\b[^\n]*|"(?:[^"\n]|"")*\"""")
_MASK_SQL = re.compile(r"--[^\n]*|/\*[\s\S]*?\*/|'(?:[^']|'')*'")
_MASK_XML = re.compile(r"<!--[\s\S]*?-->")


def _blank(s: str) -> str:
    return re.sub(r"[^\n]", " ", s)


def mask(src: str, lang: str, strings: bool = False) -> str:
    """Same-length copy of the source with comments (and, if `strings`, string contents) blanked; offsets and lines are preserved."""
    if lang == "py":
        rx, line_c = _MASK_PY, "#"
    elif lang == "vb":
        rx, line_c = _MASK_VB, "'"
    elif lang == "sql":
        rx, line_c = _MASK_SQL, "--"
    elif lang == "xml":
        return _MASK_XML.sub(lambda m: _blank(m.group(0)), src)
    else:
        rx, line_c = _MASK_C, "//"

    def sub(m: "re.Match") -> str:
        t = m.group(0)
        if t.startswith(line_c) or t.startswith("/*") or (lang == "vb" and (t.startswith("'") or t.lstrip().lower().startswith("rem"))):
            return _blank(t)
        if t.startswith("--") and lang == "sql":
            return _blank(t)
        if strings and len(t) >= 2 and t[0] in "\"'`":
            q = t[0] if not t.startswith(('"""', "'''")) else t[:3]
            return q + _blank(t[len(q):len(t) - len(q)]) + q
        return t
    return rx.sub(sub, src)


def lang_key(path: Path) -> str:
    s = path.suffix.lower()
    if s == ".py":
        return "py"
    if s in (".vb", ".bas", ".cls", ".frm"):
        return "vb"
    if s == ".sql":
        return "sql"
    if s in (".xml", ".config", ".csproj", ".vbproj", ".xsd", ".wsdl"):
        return "xml"
    return "c"


def balanced(src: str, open_index: int, open_ch: str = "(", close_ch: str = ")") -> int:
    """Index of the bracket closing the one at open_index (string-aware); -1 when unbalanced."""
    depth, i, n = 0, open_index, len(src)
    quote = ""
    while i < n:
        c = src[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = ""
        elif c in "\"'`":
            quote = c
        elif c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def split_top(s: str, sep: str = ",") -> List[str]:
    """Split on a separator outside brackets and quotes."""
    out, depth, cur, quote = [], 0, [], ""
    for c in s:
        if quote:
            cur.append(c)
            if c == quote:
                quote = ""
            continue
        if c in "\"'`":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        if c == sep and depth <= 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(c)
    out.append("".join(cur))
    return [x.strip() for x in out if x.strip()]


def jpath(*parts: str) -> str:
    """Join URL path pieces with single slashes, keeping a trailing slash the code wrote (Flask '/', Django 'x/')."""
    segs = [p.strip().strip("/") for p in parts if p and p.strip().strip("/")]
    last = next((p for p in reversed(parts) if p and p.strip()), "")
    return "/" + "/".join(segs) + ("/" if segs and last.strip().endswith("/") else "") if segs else "/"


def red(key: str, value) -> str:
    """Configuration value for display: names only for anything secret-looking."""
    v = "" if value is None else str(value).strip()
    if not v:
        return ""
    if SECRET_RE.search(key) or SECRET_CAMEL_RE.search(key) or SECRET_VALUE_RE.search(v):
        return REDACTED
    return redact_line(v)[:80]


class Poly:
    """Per-run helper around Ctx: cached masked text, file lookup by MCM-relative path, ref validation."""

    def __init__(self, ctx: Ctx) -> None:
        self.ctx = ctx
        self._masks: Dict[Tuple[Path, bool], str] = {}
        self.by_base: Dict[str, List[Path]] = defaultdict(list)
        for p in ctx.files:
            self.by_base[p.name.lower()].append(p)
        self.rel_set = {ctx.rel(p) for p in ctx.files}

    def text(self, p: Path) -> str:
        return self.ctx.text(p)

    def code(self, p: Path, strings: bool = False) -> str:
        key = (p, strings)
        if key not in self._masks:
            self._masks[key] = mask(self.ctx.text(p), lang_key(p), strings)
        return self._masks[key]

    def line_count(self, p: Path) -> int:
        return self.ctx.text(p).count("\n") + 1

    def find_file(self, file_path: str, repo: str = "") -> Optional[Path]:
        if not file_path:
            return None
        fp = file_path.replace("\\", "/").lstrip("./")
        cands = [self.ctx.root / fp] + [r / fp for r in self.ctx.repos]
        if repo:
            cands += [r / fp for r in self.ctx.repos if r.name == repo]
        for c in cands:
            if c.is_file():
                return c
        base = Path(fp).name.lower()
        hits = [p for p in self.by_base.get(base, []) if self.ctx.rel(p).lower().endswith("/" + fp.lower()) or self.ctx.rel(p).lower() == fp.lower()]
        if not hits:
            return None
        hits.sort(key=lambda p: (0 if repo and self.ctx.repo_of(p) == repo else 1, len(self.ctx.rel(p))))
        return hits[0]

    def ref(self, p: Path, line: int = 0) -> str:
        n = self.line_count(p)
        if line and 1 <= line <= n:
            return self.ctx.ref(p, line)
        return self.ctx.rel(p)


# ----------------------------------------------------------------------------------------------- polyglot: endpoints
def _ep(P: Poly, out: List[dict], p: Path, line: int, method: str, path: str, handler: str, fw: str, **extra) -> None:
    d = {"method": method, "path": path if path.startswith("/") or path.startswith("(") else "/" + path.lstrip("/"),
         "handler": handler, "file": P.ctx.rel(p), "line": line, "ref": P.ref(p, line), "framework": fw}
    d.update(extra)
    out.append(d)


_ANN_START = re.compile(r"@([A-Za-z_][\w.]*)")


def parse_annotation(code: str, i: int):
    m = _ANN_START.match(code, i)
    if not m:
        return None
    name, j = m.group(1).split(".")[-1], m.end()
    k = j
    while k < len(code) and code[k] in " \t\r\n":
        k += 1
    if k < len(code) and code[k] == "(":
        e = balanced(code, k)
        if e > 0:
            return name, code[k + 1:e], e + 1
    return name, "", j


def java_decls(code: str) -> List[dict]:
    """Annotated declarations (class / method / field) of a Java or Kotlin-like file, in order."""
    out, i, n = [], 0, len(code)
    while True:
        i = code.find("@", i)
        if i < 0 or i >= n:
            break
        if code.startswith("@interface", i) or (i > 0 and (code[i - 1].isalnum() or code[i - 1] in "_.")):
            i += 1
            continue
        anns, j, first = {}, i, i
        while j < n:
            a = parse_annotation(code, j)
            if not a:
                break
            anns.setdefault(a[0], a[1])
            j = a[2]
            while j < n and code[j] in " \t\r\n":
                j += 1
            if j >= n or code[j] != "@" or code.startswith("@interface", j):
                break
        if not anns:
            i += 1
            continue
        end = j
        stop = [x for x in (code.find("{", j), code.find(";", j), code.find("=", j)) if x >= 0]
        e = min(stop) if stop else n
        header = code[j:e]
        pr = header.find("(")
        mcls = re.search(r"\b(class|interface|enum|record)\s+(\w+)", header[:pr] if pr >= 0 else header)
        d = {"anns": anns, "pos": first, "line": line_of(code, first), "header": header.strip(), "after": e}
        if mcls:
            d.update(kind="class", name=mcls.group(2), type=mcls.group(1), brace=code.find("{", j) if code[e:e + 1] == "{" else -1)
        elif pr >= 0:
            mm = re.search(r"(\w+)\s*$", header[:pr])
            d.update(kind="method", name=mm.group(1) if mm else "")
        else:
            mf = re.search(r"([\w<>\[\],.? ]+?)\s+(\w+)\s*$", header.strip())
            d.update(kind="field", name=mf.group(2) if mf else "", type=mf.group(1).strip() if mf else "")
        out.append(d)
        i = max(end, first + 1)
    return out


def _class_end(code: str, brace: int) -> int:
    e = balanced(code, brace, "{", "}") if brace >= 0 else -1
    return e if e > 0 else len(code)


def _spring_paths(args: str) -> Optional[List[str]]:
    """Literal path values of a mapping annotation; [""] when there is none; None when the value is not a literal."""
    a = args.strip()
    if not a:
        return [""]
    m = re.search(r"\b(?:value|path)\s*=\s*(\{[^}]*\}|\"(?:\\.|[^\"\\])*\"|[\w.]+)", a)
    if m:
        v = m.group(1)
        if v.startswith(("{", '"')):
            return strings_in(v) or [""]
        return None
    if a[0] in "\"{":
        m2 = re.match(r"(\{[^}]*\}|\"(?:\\.|[^\"\\])*\")", a)
        return (strings_in(m2.group(1)) or [""]) if m2 else None
    if re.match(r"\w+\s*=", a):
        return [""]
    return None


_SPRING_VERB = {"GetMapping": "GET", "PostMapping": "POST", "PutMapping": "PUT", "DeleteMapping": "DELETE", "PatchMapping": "PATCH"}
_SERVLET_VERB = {"Get": "GET", "Post": "POST", "Put": "PUT", "Delete": "DELETE", "Head": "HEAD", "Options": "OPTIONS"}


def java_endpoints(P: Poly, p: Path, out: List[dict]) -> None:
    code = P.code(p)
    if not re.search(r"@(?:\w+Mapping|Path|WebServlet|RequestMapping)\b", code):
        return
    decls = java_decls(code)
    classes = [d for d in decls if d["kind"] == "class"]
    jaxrs = bool(re.search(r"\b(?:javax|jakarta)\.ws\.rs\b", code))
    for c in classes:
        end = _class_end(code, c["brace"])
        body_methods = [d for d in decls if d["kind"] == "method" and c["after"] <= d["pos"] < end]
        anns = c["anns"]
        if "FeignClient" in anns:
            continue
        if "WebServlet" in anns:
            ws = anns["WebServlet"]
            mu = re.search(r"urlPatterns\s*=\s*(\{[^}]*\}|\"[^\"]*\")", ws)
            pats = strings_in(mu.group(1)) if mu else (_spring_paths(ws) or [])
            pats = [x for x in (pats or []) if x]
            region = code[c["after"]:end]
            verbs = [(_SERVLET_VERB[m.group(1)], c["after"] + m.start()) for m in re.finditer(r"\bvoid\s+do(Get|Post|Put|Delete|Head|Options)\s*\(", region)]
            for pat in pats:
                if verbs:
                    for v, pos in verbs:
                        _ep(P, out, p, line_of(code, pos), v, pat, f"{c['name']}.do{v.capitalize()}", "Servlet (@WebServlet)")
                else:
                    _ep(P, out, p, c["line"], "ANY", pat, f"{c['name']}.service", "Servlet (@WebServlet)")
            continue
        if anns.keys() & {"RestController", "Controller", "RepositoryRestController"}:
            prefixes = _spring_paths(anns.get("RequestMapping", "")) if "RequestMapping" in anns else [""]
            if prefixes is None:
                continue
            for d in body_methods:
                for an, args in d["anns"].items():
                    if an in _SPRING_VERB:
                        verbs = [_SPRING_VERB[an]]
                    elif an == "RequestMapping":
                        mv = re.search(r"method\s*=\s*(\{[^}]*\}|[\w.]+)", args)
                        verbs = re.findall(r"\b(GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS)\b", mv.group(1)) if mv else ["ANY"]
                    else:
                        continue
                    paths = _spring_paths(args)
                    if paths is None:
                        continue
                    for pre in prefixes:
                        for sub in paths:
                            for v in verbs:
                                _ep(P, out, p, d["line"], v, jpath(pre, sub), f"{c['name']}.{d['name']}", "Spring MVC")
        elif jaxrs and "Path" in anns:
            pres = strings_in(anns["Path"]) or [""]
            for d in body_methods:
                verbs = [a for a in d["anns"] if a in HTTP_VERBS]
                if not verbs:
                    continue
                subs = strings_in(d["anns"].get("Path", "")) or [""]
                for pre in pres:
                    for sub in subs:
                        for v in verbs:
                            _ep(P, out, p, d["line"], v, jpath(pre, sub), f"{c['name']}.{d['name']}", "JAX-RS")


def web_xml_endpoints(P: Poly, p: Path, out: List[dict]) -> None:
    src = P.code(p)
    servlets = {}
    for m in re.finditer(r"<servlet>([\s\S]*?)</servlet>", src):
        nm = re.search(r"<servlet-name>\s*([^<\s]+)\s*</servlet-name>", m.group(1))
        cl = re.search(r"<servlet-class>\s*([^<\s]+)\s*</servlet-class>", m.group(1))
        if nm:
            servlets[nm.group(1)] = (cl.group(1) if cl else "", line_of(src, m.start()))
    for m in re.finditer(r"<servlet-mapping>([\s\S]*?)</servlet-mapping>", src):
        nm = re.search(r"<servlet-name>\s*([^<\s]+)\s*</servlet-name>", m.group(1))
        if not nm or nm.group(1) not in servlets:
            continue
        cls, _ = servlets[nm.group(1)]
        short_cls = cls.split(".")[-1]
        verbs = []
        for q in P.by_base.get(short_cls.lower() + ".java", []):
            for mm in re.finditer(r"\bvoid\s+do(Get|Post|Put|Delete|Head|Options)\s*\(", P.code(q)):
                verbs.append(_SERVLET_VERB[mm.group(1)])
        for pat in re.findall(r"<url-pattern>\s*([^<\s]+)\s*</url-pattern>", m.group(1)):
            line = line_of(src, m.start())
            if verbs:
                for v in dict.fromkeys(verbs):
                    _ep(P, out, p, line, v, pat, f"{short_cls}.do{v.capitalize()}", "Servlet (web.xml)")
            else:
                _ep(P, out, p, line, "ANY", pat, short_cls or nm.group(1), "Servlet (web.xml)")


_CS_ATTR = re.compile(r'\[(?:[^\[\]"\n]|"(?:[^"\\\n]|\\.)*")*\]')
_VB_ATTR = re.compile(r'<(?:[^<>"\n]|"(?:[^"\\\n]|\\.)*")*>')


def _attrs_of(text: str, vb: bool = False) -> List[Tuple[str, str]]:
    """(name, argument text) of every C# [Attr(...)] / VB <Attr(...)> in the text, several per list allowed."""
    res = []
    for m in (_VB_ATTR if vb else _CS_ATTR).finditer(text):
        for part in split_top(m.group(0)[1:-1]):
            mm = re.match(r"^(?:\w+:\s*)?(\w+(?:\.\w+)*)\s*(?:\((.*)\))?\s*$", part.strip(), re.S)
            if mm:
                res.append((mm.group(1).split(".")[-1], mm.group(2) or ""))
    return res


def _dotnet_route(tpl: str, ctrl: str, action: str) -> str:
    return tpl.replace("[controller]", ctrl).replace("[action]", action).replace("{controller}", ctrl).replace("{action}", action)


_NET_VERB = {"HttpGet": "GET", "HttpPost": "POST", "HttpPut": "PUT", "HttpDelete": "DELETE", "HttpPatch": "PATCH", "HttpHead": "HEAD", "HttpOptions": "OPTIONS"}


def dotnet_endpoints(P: Poly, p: Path, out: List[dict]) -> None:
    vb = p.suffix.lower() == ".vb"
    code = P.code(p, strings=False)
    if "Controller" not in code and "MapRoute" not in code and "MapHttpRoute" not in code:
        return
    for m in re.finditer(r"\.Map(?:Http)?Route\s*\(([\s\S]*?)\)\s*;?", code):
        lits = strings_in(m.group(1))
        if len(lits) >= 2 and ("{" in lits[1] or "/" in lits[1] or lits[1] == ""):
            _ep(P, out, p, line_of(code, m.start()), "ANY", lits[1] or "/", f"(route '{lits[0]}')", "ASP.NET route table", kind="route-pattern")
    if vb:
        cls_rx = re.compile(r"(?im)^[ \t]*((?:<[^>\n]*>[ \t]*_?\s*)*)(?:Public\s+|Partial\s+|MustInherit\s+|NotInheritable\s+)*Class\s+(\w+)\s*(?:\(Of [^)]*\))?[ \t]*\r?\n?[ \t]*(?:Inherits\s+([\w.()]+))?")
        for m in cls_rx.finditer(code):
            name, base = m.group(2), m.group(3) or ""
            if not (name.endswith("Controller") or "Controller" in base) or re.search(r"MustInherit", m.group(0)):
                continue
            end_m = re.search(r"(?im)^[ \t]*End Class", code[m.end():])
            body_start, body_end = m.end(), m.end() + (end_m.start() if end_m else len(code))
            body = code[body_start:body_end]
            cattrs = _attrs_of(m.group(1), vb=True)
            api = "ApiController" in base or "ControllerBase" in base
            prefix_tpl = next((a for n_, a in cattrs if n_ in ("Route", "RoutePrefix")), "")
            ctrl = name[:-len("Controller")] if name.endswith("Controller") else name
            act_rx = re.compile(r"(?im)^((?:[ \t]*<[^>\n]*>[ \t]*_?[ \t]*\r?\n)*)[ \t]*(?:<[^>\n]*>[ \t]*_?[ \t]*)*Public\s+(?:Overridable\s+|Shared\s+|Overrides\s+|Async\s+)*(?:Function|Sub)\s+(\w+)\s*\(([^)]*)\)(?:\s+As\s+([\w.()]+))?")
            for a in act_rx.finditer(body):
                attrs = _attrs_of(a.group(0), vb=True)
                _action_ep(P, out, p, code, body_start + a.start(), name, ctrl, a.group(2), a.group(4) or "", attrs, prefix_tpl, api, "ASP.NET MVC (VB.NET)")
        return
    cls_rx = re.compile(r"((?:" + _CS_ATTR.pattern + r"[ \t]*\r?\n?[ \t]*)*)(?:public\s+|partial\s+|abstract\s+|sealed\s+)*class\s+(\w+)\s*(?:<[^>]*>)?\s*(?::\s*([\w.<>, ]+?))?\s*(?:where\s+[^{]+)?\{")
    for m in cls_rx.finditer(code):
        name, base = m.group(2), m.group(3) or ""
        cattrs = _attrs_of(m.group(1))
        if not (name.endswith("Controller") or "Controller" in base) or "abstract" in m.group(0).split("class")[0]:
            continue
        brace = m.end() - 1
        end = balanced(code, brace, "{", "}")
        body = code[brace:end if end > 0 else len(code)]
        api = "ApiController" in base or "ControllerBase" in base or any(n_ == "ApiController" for n_, _ in cattrs)
        prefix_tpl = next((a for n_, a in cattrs if n_ in ("Route", "RoutePrefix")), "")
        ctrl = name[:-len("Controller")] if name.endswith("Controller") else name
        act_rx = re.compile(r"((?:[ \t]*" + _CS_ATTR.pattern + r"[ \t]*\r?\n)*)[ \t]*(?:" + _CS_ATTR.pattern + r"[ \t]*)*public\s+(?:virtual\s+|async\s+|override\s+|static\s+|new\s+)*([\w<>\[\],.?]+(?:\s*<[^>]*>)?)\s+(\w+)\s*\(")
        for a in act_rx.finditer(body):
            if a.group(3) == name or "static" in a.group(0).split("(")[0]:
                continue
            attrs = _attrs_of(a.group(0))
            _action_ep(P, out, p, code, brace + a.start(), name, ctrl, a.group(3), a.group(2), attrs, prefix_tpl, api, "ASP.NET MVC / Web API")


def _action_ep(P, out, p, code, pos, cname, ctrl, action, ret, attrs, prefix_tpl, api, fw) -> None:
    names = [n_ for n_, _ in attrs]
    if "NonAction" in names or action in ("Dispose", "OnActionExecuting", "OnException", "Initialize", "Controller"):
        return
    verbs = [_NET_VERB[n_] for n_ in names if n_ in _NET_VERB]
    for n_, a in attrs:
        if n_ == "AcceptVerbs":
            verbs += [v.upper() for v in re.findall(r"(?:HttpVerbs\.)?(Get|Post|Put|Delete|Patch)\b", a)]
    resultish = bool(re.search(r"Result|HttpResponseMessage|IHttpActionResult|Task", ret or "")) or ret.strip().lower() in ("actionresult", "string", "")
    has_route = any(n_ in ("Route", "HttpGet", "HttpPost", "HttpPut", "HttpDelete", "HttpPatch") for n_ in names)
    if not (verbs or has_route or resultish):
        if not api or not re.match(r"(?i)(get|post|put|delete|patch|head|options)", action):
            return
    if api and not verbs and not has_route:
        mv = re.match(r"(?i)(get|post|put|delete|patch|head|options)", action)
        if not mv:
            return
        verbs = [mv.group(1).upper()]
    route = next((a for n_, a in attrs if n_ == "Route"), None)
    if route is None:
        route = next((a for n_, a in attrs if n_ in _NET_VERB and a.strip()), None)
    sub = strings_in(route)[0] if route and strings_in(route) else None
    pre = strings_in(prefix_tpl)[0] if prefix_tpl and strings_in(prefix_tpl) else None
    if sub is not None and sub.startswith("/"):
        path = _dotnet_route(sub, ctrl, action)
    elif sub is not None or pre is not None:
        path = jpath(_dotnet_route(pre or "", ctrl, action), _dotnet_route(sub or "", ctrl, action))
    else:
        path = jpath("api", ctrl) if api else jpath(ctrl, action)
    line = line_of(code, pos)
    # the action name sits after the attributes; point at the declaration line
    m = re.search(r"\b" + re.escape(action) + r"\s*\(", code[pos:pos + 600])
    if m:
        line = line_of(code, pos + m.start())
    for v in (dict.fromkeys(verbs) or ["ANY"]):
        _ep(P, out, p, line, v, path, f"{cname}.{action}", fw)


_PY_DECO = re.compile(r"^[ \t]*@([\w.]+)\.(route|get|post|put|delete|patch|head|options|websocket|api_route)\s*\(", re.M)


def python_prefixes(P: Poly, files: List[Path]) -> Tuple[Dict[Tuple[Path, str], str], Dict[Tuple[str, str], str]]:
    own, reg = {}, {}
    for p in files:
        c = P.code(p, strings=False)
        for m in re.finditer(r"^[ \t]*(\w+)\s*=\s*(?:[\w.]+\.)?(?:Blueprint|APIRouter|Router)\s*\(", c, re.M):
            e = balanced(c, m.end() - 1)
            args = c[m.end():e] if e > 0 else ""
            pm = re.search(r"(?:url_prefix|prefix)\s*=\s*(['\"])(.*?)\1", args)
            own[(p, m.group(1))] = ((pm.group(2) if pm else ""), "Blueprint" in c[m.start():m.end()])
        for m in re.finditer(r"\b(?:register_blueprint|include_router)\s*\(", c):
            e = balanced(c, m.end() - 1)
            args = c[m.end():e] if e > 0 else ""
            first = split_top(args)[0] if args else ""
            pm = re.search(r"(?:url_prefix|prefix)\s*=\s*(['\"])(.*?)\1", args)
            if first and re.match(r"^[\w.]+$", first):
                segs = first.split(".")
                reg[(segs[-2] if len(segs) > 1 else "", segs[-1])] = pm.group(2) if pm else None
    return own, reg


def python_endpoints(P: Poly, files: List[Path], out: List[dict]) -> None:
    own, reg = python_prefixes(P, files)
    for p in files:
        code = P.code(p, strings=False)
        if "urls.py" == p.name or p.name.endswith("_urls.py"):
            continue
        for m in _PY_DECO.finditer(code):
            recv, kind = m.group(1), m.group(2)
            e = balanced(code, m.end() - 1)
            if e < 0:
                continue
            args = code[m.end():e]
            parts = split_top(args)
            lits = strings_in(parts[0]) if parts else []
            if not lits or not (lits[0].startswith("/") or lits[0] == ""):
                continue
            path = lits[0]
            mh = re.compile(r"(?:[ \t]*@[^\n]*\n|[ \t]*\n)*[ \t]*(?:async\s+)?def\s+(\w+)").match(code, e + 1)
            if not mh:
                continue
            handler = mh.group(1)
            if kind in ("route", "api_route"):
                mm = re.search(r"methods\s*=\s*[\[\(]([^\]\)]*)[\]\)]", args)
                verbs = [x.upper() for x in strings_in(mm.group(1))] if mm else ["GET"]
                fw = "Flask" if kind == "route" else "FastAPI"
            elif kind == "websocket":
                verbs, fw = ["WEBSOCKET"], "FastAPI"
            else:
                verbs, fw = [kind.upper()], "Flask/FastAPI"
            var = recv.split(".")[-1]
            pre, is_bp = own.get((p, var), ("", False))
            rp = reg.get((p.stem, var))
            if rp is None:
                rp = reg.get(("", var))
            if rp is not None:  # Flask: the prefix given at registration replaces the blueprint's own; FastAPI: include_router prefixes the router's
                pre = rp if is_bp else rp + pre
            for v in verbs:
                _ep(P, out, p, line_of(code, m.start()), v, jpath(pre, path), f"{p.stem}.{handler}", fw)
    for p in files:  # Tornado: Application([(r"/path", Handler), ...]) with the handler's verbs
        code = P.code(p, strings=False)
        if "tornado" not in code:
            continue
        for m in re.finditer(r"\(\s*r?(['\"])(/[^'\"]*)\1\s*,\s*([\w.]+)\s*[,)]", code):
            h = m.group(3).split(".")[-1]
            cm = re.search(r"^class\s+" + re.escape(h) + r"\b[^\n]*:\n([\s\S]*?)(?=^class\s|\Z)", code, re.M)
            verbs = [v.upper() for v in re.findall(r"^[ \t]+(?:async\s+)?def\s+(get|post|put|delete|patch|head|options)\s*\(", cm.group(1), re.M)] if cm else []
            for v in verbs or ["ANY"]:
                _ep(P, out, p, line_of(code, m.start()), v, m.group(2), h, "Tornado")
    # Django urls.py (+ DRF routers)
    urls = [p for p in files if p.name == "urls.py"]
    includes: List[Tuple[Path, str, Path]] = []
    rows: List[Tuple[Path, int, str, str]] = []
    for p in urls:
        code = P.code(p, strings=False)
        for m in re.finditer(r"\b(path|re_path|url)\s*\(\s*r?(['\"])(.*?)\2\s*,", code):
            e = balanced(code, m.start() + len(m.group(1)) + code[m.start() + len(m.group(1)):].find("("))
            rest = code[m.end():e] if e > 0 else code[m.end():m.end() + 160]
            first = split_top(rest)[0] if split_top(rest) else ""
            inc = re.match(r"include\s*\(\s*(?:['\"]([\w.]+)['\"]|([\w.]+))", first)
            route = m.group(3)
            if inc:
                target = (inc.group(1) or inc.group(2) or "").replace(".", "/")
                tf = next((q for q in urls if str(q).replace(os.sep, "/").endswith(target + ".py") or str(q).replace(os.sep, "/").endswith(target + "/urls.py")), None) if target else None
                if tf is not None:
                    includes.append((p, route, tf))
                continue
            rows.append((p, line_of(code, m.start()), route, first))
        for m in re.finditer(r"\.register\s*\(\s*r?(['\"])(.*?)\1\s*,\s*([\w.]+)", code):
            rows.append((p, line_of(code, m.start()), m.group(2), m.group(3) + " (DRF viewset)"))

    def prefix_of(f: Path, seen: Tuple[Path, ...] = ()) -> List[str]:
        ps = [(pre, par) for par, pre, child in includes if child == f and par not in seen]
        if not ps:
            return [""]
        res = []
        for pre, par in ps:
            for pp in prefix_of(par, seen + (f,)):
                res.append(jpath(pp, pre.replace("^", "").replace("$", "")) if pp or pre else "/")
        return res or [""]
    for p, line, route, handler in rows:
        for pre in prefix_of(p):
            r = route.replace("^", "").replace("$", "")
            _ep(P, out, p, line, "ANY", jpath(pre if pre != "/" else "", r), handler.strip()[:80], "Django")


_EXPRESS_FACTORY = re.compile(r"(?:const|let|var)\s+(\w+)\s*(?::[^=]+)?=\s*(?:await\s+)?(?:new\s+)?(?:express\s*\(\s*\)|(?:express\.)?Router\s*\(|fastify\s*\(|Fastify\s*\(|require\(['\"](?:express|koa-router|@koa/router|fastify)['\"]\)(?:\.Router)?\s*\()")
_JS_ROUTE = re.compile(r"\b(\w+)\.(get|post|put|delete|patch|all|options|head)\s*\(\s*(['\"`])(/[^'\"`]*|\*)\3")
_JS_ROUTE_CHAIN = re.compile(r"\b(\w+)\.route\s*\(\s*(['\"`])(/[^'\"`]*)\2\s*\)((?:\s*\.\s*(?:get|post|put|delete|patch|all)\s*\([^)]*\))+)")
_JS_IMPORT = re.compile(r"(?:const|let|var)\s+(\w+)\s*=\s*require\(\s*['\"](\.[^'\"]*)['\"]\s*\)|import\s+(\w+)\s+from\s+['\"](\.[^'\"]*)['\"]")
_JS_MOUNT = re.compile(r"\b(\w+)\.use\s*\(\s*(['\"`])(/[^'\"`]*)\2\s*,([^;]*?)\)\s*;?\s*$", re.M)


def _handler_of(args_tail: str) -> str:
    parts = split_top(args_tail)
    if not parts:
        return "(inline handler)"
    last = parts[-1].strip()
    if re.match(r"^[\w.$]+$", last):
        return last
    mm = re.match(r"^(?:async\s+)?function\s+(\w+)", last)
    return mm.group(1) if mm else "(inline handler)"


def _js_resolve(P: Poly, frm: Path, spec: str) -> Optional[Path]:
    base = (frm.parent / spec)
    for suf in ("", ".js", ".ts", ".mjs", "/index.js", "/index.ts"):
        c = Path(os.path.normpath(str(base) + suf))
        if c.is_file():
            return c
    return None


def node_endpoints(P: Poly, files: List[Path], out: List[dict]) -> None:
    http_dirs = []
    for p in P.ctx.files:
        if p.name == "package.json":
            t = P.text(p)
            if re.search(r'"(?:express|fastify|koa|koa-router|restify|@nestjs/core|hapi|@hapi/hapi)"', t):
                http_dirs.append(str(p.parent) + os.sep)
    in_http = lambda p: any(str(p).startswith(d) for d in http_dirs)
    mounts: List[Tuple[Path, str, Path]] = []
    recvs: Dict[Path, set] = {}
    for p in files:
        c = P.code(p, strings=False)
        r = {m.group(1) for m in _EXPRESS_FACTORY.finditer(c)}
        if in_http(p) and ("express" in c or "router" in c.lower() or "Router" in c):
            r |= {n_ for n_ in ("app", "router", "routes", "server") if re.search(r"\b" + n_ + r"\.(?:get|post|put|delete|patch|all)\s*\(\s*['\"`]/", c)}
        recvs[p] = r
        imports = {}
        for m in _JS_IMPORT.finditer(c):
            nm, spec = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
            tgt = _js_resolve(P, p, spec)
            if tgt:
                imports[nm] = tgt
        for m in _JS_MOUNT.finditer(c):
            tail = m.group(4).strip()
            args = split_top(tail)
            tgt = None
            if args:
                a = args[-1].strip()
                rq = re.match(r"require\(\s*['\"](\.[^'\"]*)['\"]", a)
                if rq:
                    tgt = _js_resolve(P, p, rq.group(1))
                elif a in imports:
                    tgt = imports[a]
            if tgt is not None:
                mounts.append((p, m.group(3), tgt))

    def prefix_of(f: Path, seen: Tuple[Path, ...] = ()) -> List[str]:
        ps = [(pre, par) for par, pre, child in mounts if child == f and par not in seen]
        if not ps:
            return [""]
        return [jpath(pp, pre) for pre, par in ps for pp in prefix_of(par, seen + (f,))] or [""]
    for p in files:
        r = recvs[p]
        c = P.code(p, strings=False)
        if r:
            for m in _JS_ROUTE.finditer(c):
                if m.group(1) not in r:
                    continue
                e = balanced(c, c.find("(", m.start()))
                tail = c[m.end():e] if e > 0 else ""
                tail = tail[tail.find(",") + 1:] if "," in tail else ""
                parts_ = split_top(tail)
                mw = [x.strip() for x in parts_[:-1] if re.match(r"^[\w.$]+(?:\([^)]*\))?$", x.strip())]
                handler = _handler_of(tail)
                if handler == "(inline handler)":
                    handler = f"inline handler in {p.name}"
                for pre in prefix_of(p):
                    _ep(P, out, p, line_of(c, m.start()), "ANY" if m.group(2) == "all" else m.group(2).upper(),
                        jpath(pre, m.group(4)), handler, "Express/Koa/Fastify", middleware=mw[:4])
            for m in _JS_ROUTE_CHAIN.finditer(c):
                if m.group(1) not in r:
                    continue
                for vm in re.finditer(r"\.\s*(get|post|put|delete|patch|all)\s*\(([^)]*)\)", m.group(4)):
                    for pre in prefix_of(p):
                        _ep(P, out, p, line_of(c, m.start()), "ANY" if vm.group(1) == "all" else vm.group(1).upper(),
                            jpath(pre, m.group(3)), _handler_of(vm.group(2)), "Express")
        # NestJS
        if "@Controller" in c and re.search(r"@(?:Get|Post|Put|Delete|Patch|All)\b", c):
            for cd in java_decls(c):
                if cd["kind"] != "class" or "Controller" not in cd["anns"]:
                    continue
                end = _class_end(c, cd["brace"])
                pre = (strings_in(cd["anns"]["Controller"]) or [""])[0]
                for d in java_decls(c[:end]):
                    if d["kind"] != "method" or d["pos"] < cd["after"]:
                        continue
                    for an, args in d["anns"].items():
                        if an in ("Get", "Post", "Put", "Delete", "Patch", "All"):
                            sub = (strings_in(args) or [""])[0]
                            _ep(P, out, p, d["line"], "ANY" if an == "All" else an.upper(), jpath(pre, sub), f"{cd['name']}.{d['name']}", "NestJS")



def go_endpoints(P: Poly, files: List[Path], out: List[dict]) -> None:
    for p in files:
        c = P.code(p, strings=False)
        if not re.search(r"net/http|gin-gonic|labstack/echo|go-chi|gorilla/mux|gofiber|julienschmidt|hoisie/web|beego|revel", c):
            continue
        groups: Dict[str, str] = {}
        for m in re.finditer(r"(\w+)\s*:?=\s*(\w+)\.(?:Group|Route|PathPrefix|Subrouter)\s*\(\s*\"([^\"]*)\"", c):
            groups[m.group(1)] = jpath(groups.get(m.group(2), ""), m.group(3))
        for m in re.finditer(r"\b(\w+)\.(GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS|Get|Post|Put|Delete|Patch|Head|Options|Any|Handle|HandleFunc)\s*\(\s*\"((?:GET |POST |PUT |DELETE |PATCH )?/[^\"]*)\"\s*,([^\n]*)", c):
            recv, verb, path, tail = m.groups()
            if verb in ("Handle", "HandleFunc", "Any"):
                mv = re.match(r"(GET|POST|PUT|DELETE|PATCH) (/.*)", path)
                v, path = (mv.group(1), mv.group(2)) if mv else ("ANY", path)
                mm = re.search(r"\.Methods\(\s*\"(\w+)\"", tail)
                if mm:
                    v = mm.group(1)
            else:
                v = verb.upper()
            if recv not in groups and recv not in ("http", "web", "r", "router", "mux", "e", "app", "g", "api", "engine", "srv", "server", "m", "rg", "v1", "v2", "group") and not re.match(r"(?i).*(router|mux|group|engine|api|app)$", recv):
                continue
            h = re.match(r"\s*([\w.]+)", tail)
            handler = h.group(1) if h else "(inline handler)"
            if handler in ("func", "http"):
                handler = "(inline handler)"
            _ep(P, out, p, line_of(c, m.start()), v, jpath(groups.get(recv, ""), path), handler, "Go net/http / gin / echo / chi / mux")


_PHP_SUPER = re.compile(r"\$_(GET|POST|REQUEST)\s*\[\s*['\"]([\w\-]+)['\"]\s*\]")


def php_script_endpoints(P: Poly, files: List[Path], out: List[dict], skip_repos: set) -> None:
    for p in files:
        rel = P.ctx.rel(p)
        if P.ctx.repo_of(p) in skip_repos or TEST_PATH_RE.search(rel) or re.search(r"(?i)(?:^|/)(?:vendor|lib|libs|includes?|inc|classes|models|src)/", rel):
            continue
        c = P.code(p, strings=False)
        hits = list(_PHP_SUPER.finditer(c))
        if not hits:
            continue
        verbs = sorted({("GET" if h.group(1) in ("GET", "REQUEST") else "POST") for h in hits} | ({"GET", "POST"} if any(h.group(1) == "REQUEST" for h in hits) else set()))
        params = list(dict.fromkeys(h.group(2) for h in hits))[:8]
        for v in verbs:
            _ep(P, out, p, line_of(c, hits[0].start()), v, "/" + rel, rel.split("/")[-1], "PHP script (superglobals)", params=params)


def detect_endpoints(P: Poly, laravel_repos: set) -> List[dict]:
    out: List[dict] = []
    files = [p for p in P.ctx.files if not TEST_PATH_RE.search(P.ctx.rel(p))]
    java = [p for p in files if p.suffix in (".java", ".kt")]
    for p in java:
        java_endpoints(P, p, out)
    for p in files:
        if p.name == "web.xml":
            web_xml_endpoints(P, p, out)
    for p in files:
        if p.suffix.lower() in (".cs", ".vb"):
            dotnet_endpoints(P, p, out)
    python_endpoints(P, [p for p in files if p.suffix == ".py"], out)
    node_endpoints(P, [p for p in files if p.suffix in (".js", ".ts", ".mjs", ".jsx", ".tsx")], out)
    go_endpoints(P, [p for p in files if p.suffix == ".go"], out)
    php_script_endpoints(P, [p for p in files if p.suffix == ".php" and not p.name.endswith(".blade.php")], out, laravel_repos)
    seen, uniq = set(), []
    for e in out:
        k = (e["method"], e["path"], e["handler"], e["file"], e["line"])
        if k not in seen:
            seen.add(k)
            uniq.append(e)
    uniq.sort(key=lambda e: (e["file"], e["line"], e["method"]))
    return uniq


# ----------------------------------------------------------------------------------------------- polyglot: data model
def sql_ident(s: str) -> str:
    s = s.strip().strip(",;")
    parts = [x.strip().strip("`\"[]") for x in re.split(r"\.(?=(?:[^\"\]`]|\"[^\"]*\"|\[[^\]]*\]|`[^`]*`)*$)", s)]
    return parts[-1] if parts else s


_SQL_STOP = {"select", "from", "where", "set", "values", "dual", "table", "into", "the", "a", "an", "and", "or", "on", "as", "if", "new", "temp",
             "tmp", "this", "that", "it", "each", "all", "any", "one", "rows", "row", "data", "list", "set"}
_COL_STOP = ("CONSTRAINT", "PRIMARY", "FOREIGN", "UNIQUE", "KEY", "INDEX", "CHECK", "FULLTEXT", "SPATIAL", "EXCLUDE", "PERIOD", "LIKE")


def _new_table(name: str, ref: str, source: str, **extra) -> dict:
    d = {"name": name, "columns": {}, "pk": [], "fks": [], "ref": ref, "source": source}
    d.update(extra)
    return d


def _parse_column_def(item: str, t: dict) -> None:
    m = re.match(r"^\s*(`[^`]+`|\"[^\"]+\"|\[[^\]]+\]|[A-Za-z_][\w$]*)\s+([A-Za-z_][\w]*(?:\s*\([^)]*\))?(?:\s+(?:unsigned|varying|precision|zerofill))*(?:\s+with(?:out)?\s+time\s+zone)?)(.*)$", item, re.I | re.S)
    if not m:
        return
    col = m.group(1).strip("`\"[]")
    typ = re.sub(r"\s+", " ", m.group(2)).strip()
    rest = m.group(3)
    d = {"type": typ, "null": not re.search(r"(?i)\bNOT\s+NULL\b", rest) and not re.search(r"(?i)\bPRIMARY\s+KEY\b", rest)}
    if re.search(r"(?i)\bPRIMARY\s+KEY\b", rest):
        t["pk"].append(col)
    mf = re.search(r"(?i)\bREFERENCES\s+([\w.\[\]`\"]+)\s*(?:\(\s*([^)]*)\))?", rest)
    if mf:
        t["fks"].append({"column": col, "table": sql_ident(mf.group(1)), "ref_column": (mf.group(2) or "id").split(",")[0].strip().strip("`\"[]")})
    if re.search(r"(?i)\bUNIQUE\b", rest):
        d["unique"] = True
    t["columns"][col] = d


def sql_ddl(P: Poly, files: List[Path], tables: Dict[str, dict]) -> None:
    for p in files:
        code = P.code(p)
        for m in re.finditer(r"(?i)\bCREATE\s+(?:(?:GLOBAL\s+|LOCAL\s+)?TEMP(?:ORARY)?\s+|UNLOGGED\s+|OR\s+REPLACE\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?((?:[\w$]+|`[^`]+`|\"[^\"]+\"|\[[^\]]+\])(?:\s*\.\s*(?:[\w$]+|`[^`]+`|\"[^\"]+\"|\[[^\]]+\]))*)\s*\(", code):
            name = sql_ident(re.sub(r"\s+", "", m.group(1)))
            close = balanced(code, m.end() - 1)
            if close < 0 or name.lower() in _SQL_STOP:
                continue
            t = _new_table(name, P.ref(p, line_of(code, m.start())), "ddl")
            for item in split_top(code[m.end():close]):
                head = item.lstrip().split(None, 1)[0].upper().strip("`\"[]") if item.strip() else ""
                mp = re.match(r"(?is)^\s*(?:CONSTRAINT\s+\S+\s+)?PRIMARY\s+KEY\s*(?:CLUSTERED\s+|NONCLUSTERED\s+)?\(([^)]*)\)", item)
                mf = re.match(r"(?is)^\s*(?:CONSTRAINT\s+\S+\s+)?FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+([\w.\[\]`\"]+)\s*(?:\(([^)]*)\))?", item)
                if mp:
                    t["pk"] += [c.strip().strip("`\"[]").split()[0] for c in mp.group(1).split(",") if c.strip()]
                elif mf:
                    cols = [c.strip().strip("`\"[]") for c in mf.group(1).split(",")]
                    refs = [c.strip().strip("`\"[]") for c in (mf.group(3) or "id").split(",")]
                    for i, c in enumerate(cols):
                        t["fks"].append({"column": c, "table": sql_ident(mf.group(2)), "ref_column": refs[i] if i < len(refs) else refs[0]})
                elif head in _COL_STOP:
                    continue
                else:
                    _parse_column_def(item, t)
            key = name.lower()
            if key in tables and tables[key]["source"] == "ddl":
                tables[key].setdefault("also", []).append(t["ref"])
            else:
                tables[key] = t
        for m in re.finditer(r"(?is)\bALTER\s+TABLE\s+(?:ONLY\s+)?(?:IF\s+EXISTS\s+)?([\w.\[\]`\"$]+)\s+(.*?);", code):
            t = tables.get(sql_ident(m.group(1)).lower())
            if not t:
                continue
            for part in split_top(m.group(2)):
                mf = re.search(r"(?is)FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+([\w.\[\]`\"]+)\s*(?:\(([^)]*)\))?", part)
                if mf:
                    t["fks"].append({"column": mf.group(1).strip().strip("`\"[]"), "table": sql_ident(mf.group(2)), "ref_column": (mf.group(3) or "id").split(",")[0].strip().strip("`\"[]")})
                    continue
                ma = re.match(r"(?is)^\s*ADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?(?!CONSTRAINT|PRIMARY|FOREIGN|UNIQUE|INDEX|KEY|CHECK)(.+)$", part)
                if ma:
                    _parse_column_def(ma.group(1), t)


_JAVA_FIELD_SKIP = re.compile(r"\b(?:static|transient)\b")


def _tbl_name_from(args: str) -> Optional[str]:
    for part in split_top(args or ""):  # top-level attributes only: @Table(indexes = {@Index(name = ...)}) has no table name
        m = re.match(r"(?:name|value)\s*=\s*\"([^\"]+)\"$", part.strip()) or re.match(r"\"([^\"]+)\"$", part.strip())
        if m:
            return m.group(1)
    return None


def jpa_entities(P: Poly, files: List[Path], tables: Dict[str, dict], entity_table: Dict[str, str]) -> None:
    for p in files:
        code = P.code(p)
        if "@Entity" not in code and "@Table" not in code and "@Document" not in code:
            continue
        decls = java_decls(code)
        for c in [d for d in decls if d["kind"] == "class"]:
            an = c["anns"]
            if not (an.keys() & {"Entity", "Table"}) or "MappedSuperclass" in an or c["type"] != "class":
                continue
            tname = _tbl_name_from(an.get("Table", "")) or _tbl_name_from(an.get("Entity", ""))
            inferred = tname is None
            tname = tname or c["name"]
            end = _class_end(code, c["brace"])
            t = _new_table(tname, P.ref(p, c["line"]), "entity", entity=c["name"], table_inferred=inferred)
            for d in decls:
                if d["kind"] != "field" or not (c["after"] <= d["pos"] < end) or _JAVA_FIELD_SKIP.search(d["header"]) or "Transient" in d["anns"]:
                    continue
                a = d["anns"]
                if a.keys() & {"OneToMany", "ManyToMany"} or not d["name"]:
                    continue
                col = _tbl_name_from(a.get("Column", "")) or _tbl_name_from(a.get("JoinColumn", "")) or d["name"]
                typ = re.sub(r"\b(?:private|protected|public|final|volatile)\b", "", d["type"]).strip()
                e = {"type": typ or "?"}
                if re.search(r"nullable\s*=\s*false", a.get("Column", "") + a.get("JoinColumn", "")):
                    e["null"] = False
                elif "Column" in a or "JoinColumn" in a:
                    e["null"] = True
                if a.keys() & {"Id", "EmbeddedId"}:
                    t["pk"].append(col)
                if a.keys() & {"ManyToOne", "OneToOne"} and "mappedBy" not in a.get("OneToOne", ""):
                    t["fks"].append({"column": col, "table": typ.split("<")[0].split(".")[-1], "ref_column": "", "entity_target": True})
                t["columns"][col] = e
            tables[tname.lower()] = t if tname.lower() not in tables or tables[tname.lower()]["source"] != "ddl" else tables[tname.lower()]
            if tables[tname.lower()] is not t:
                tables[tname.lower()]["entity"] = c["name"]
                if not tables[tname.lower()]["columns"]:
                    tables[tname.lower()]["columns"] = t["columns"]
            entity_table[c["name"]] = tname


def ef_entities(P: Poly, files: List[Path], tables: Dict[str, dict], entity_table: Dict[str, str]) -> None:
    cls_index: Dict[str, Tuple[Path, int, int]] = {}
    for p in files:
        code = P.code(p)
        if p.suffix.lower() == ".cs":
            for m in re.finditer(r"\bclass\s+(\w+)\s*(?:<[^>]*>)?\s*(?::[^{]+)?\{", code):
                cls_index.setdefault(m.group(1), (p, m.start(), m.end() - 1))
        else:
            for m in re.finditer(r"(?i)\bClass\s+(\w+)", code):
                cls_index.setdefault(m.group(1), (p, m.start(), m.end()))
    dbsets = []
    for p in files:
        code = P.code(p)
        if p.suffix.lower() == ".cs":
            for m in re.finditer(r"\bDbSet\s*<\s*([\w.]+)\s*>\s+(\w+)\s*[{;]", code):
                dbsets.append((p, m.start(), m.group(1).split(".")[-1], m.group(2)))
        else:
            for m in re.finditer(r"(?i)\bProperty\s+(\w+)\s+As\s+(?:System\.Data\.Entity\.)?DbSet\s*\(\s*Of\s+([\w.]+)\s*\)", code):
                dbsets.append((p, m.start(), m.group(2).split(".")[-1], m.group(1)))
    entities = {e for _, _, e, _ in dbsets}
    for p, pos, ent, prop in dbsets:
        ci = cls_index.get(ent)
        tname = prop
        t = _new_table(tname, P.ref(p, line_of(P.code(p), pos)), "entity", entity=ent, table_inferred=True)
        if ci:
            cp, cstart, cb = ci
            ccode = P.code(cp)
            if cp.suffix.lower() == ".cs":
                end = balanced(ccode, cb, "{", "}")
                body = ccode[cb:end if end > 0 else len(ccode)]
                pre = ccode[max(0, cstart - 300):cstart]
                tm = re.search(r"\[\s*Table\s*\(\s*\"([^\"]+)\"", pre[pre.rfind("}") + 1:] if "}" in pre else pre)
                if tm:
                    tname = tm.group(1)
                    t["name"], t["table_inferred"] = tname, False
                t["ref"] = P.ref(p, line_of(P.code(p), pos))
                props = []
                for m in re.finditer(r"((?:[ \t]*" + _CS_ATTR.pattern + r"[ \t]*\r?\n)*)[ \t]*(?:" + _CS_ATTR.pattern + r"[ \t]*)*public\s+(?:virtual\s+|override\s+)*([\w<>\[\],.?]+)\s+(\w+)\s*\{\s*get\s*;", body):
                    props.append((m.group(3), m.group(2), _attrs_of(m.group(0)), line_of(ccode, cb + m.start())))
            else:
                end_m = re.search(r"(?i)\bEnd\s+Class\b", ccode[cb:])
                body = ccode[cb:cb + end_m.start()] if end_m else ccode[cb:]
                props = [(m.group(2), m.group(3).strip(), _attrs_of(m.group(0), vb=True), line_of(ccode, cb + m.start()))
                         for m in re.finditer(r"(?im)^[ \t]*((?:<[^>\n]*>[ \t]*_?[ \t]*)*)Public\s+(?:Overridable\s+)?Property\s+(\w+)\s+As\s+([\w.()]+(?:\s*\(Of [^)]*\))?)", body)]
            nav = {}
            for nm, ty, attrs, ln in props:
                base = re.sub(r"[?]|\s", "", ty)
                inner = re.match(r"(?:ICollection|List|IList|IEnumerable|HashSet|ISet)<(\w+)>", base) or re.match(r"(?i)(?:ICollection|List|IList)\(Of(\w+)\)", base)
                if inner:
                    continue  # collection navigation: not a column
                if base in entities and base != ent:
                    nav[nm] = base
                    continue
                an = [a for a, _ in attrs]
                if "NotMapped" in an:
                    continue
                col = next((strings_in(a)[0] for n_, a in attrs if n_ == "Column" and strings_in(a)), nm)
                e = {"type": ty.strip(), "null": ("?" in ty) or (ty.strip() in ("string", "String") and "Required" not in an and "Key" not in an)}
                if "Required" in an or "Key" in an:
                    e["null"] = False
                t["columns"][col] = e
                if "Key" in an or (nm in ("Id", ent + "Id") and not any("Key" in [a for a, _ in x[2]] for x in props)):
                    t["pk"].append(col)
                    t["pk_inferred"] = "Key" not in an
                fk = next((strings_in(a)[0] for n_, a in attrs if n_ == "ForeignKey" and strings_in(a)), None)
                if fk and fk in nav:
                    t["fks"].append({"column": col, "table": nav[fk], "ref_column": "", "entity_target": True})
            for nm, ty in nav.items():
                key = nm + "Id"
                if key in t["columns"] and not any(f["column"] == key for f in t["fks"]):
                    t["fks"].append({"column": key, "table": ty, "ref_column": "", "entity_target": True, "inferred": True})
        key = tname.lower()
        old = tables.get(key)
        if old and old["source"] == "ddl":
            old["entity"] = ent
            if not old["columns"]:
                old["columns"] = t["columns"]
        else:
            tables[key] = t
        entity_table[ent] = tname


def python_models(P: Poly, files: List[Path], tables: Dict[str, dict], entity_table: Dict[str, str]) -> None:
    for p in files:
        code = P.code(p)
        if not re.search(r"models\.Model|\bModel\)|__tablename__|declarative_base|DeclarativeBase|mapped_column|db\.Table|AbstractUser|AbstractBaseUser", code):
            continue
        app = p.parent.name if p.stem in ("models", "model") or p.parent.name != "models" else p.parent.parent.name
        heads = list(re.finditer(r"^class\s+(\w+)\s*\(([^)]*)\)\s*:", code, re.M))
        for i, m in enumerate(heads):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(code)
            body = code[m.end():end]
            bases = m.group(2)
            django = bool(re.search(r"\b(?:models\.)?Model\b|AbstractUser|AbstractBaseUser", bases)) and "models.Model" in code + bases or "models.Model" in bases
            tn = re.search(r"^\s+__tablename__\s*=\s*['\"]([^'\"]+)['\"]", body, re.M)
            if not (django or tn):
                continue
            if re.search(r"abstract\s*=\s*True", body):
                continue
            ent = m.group(1)
            if tn:
                tname, inferred, fw = tn.group(1), False, "sqlalchemy"
            else:
                dt = re.search(r"db_table\s*=\s*['\"]([^'\"]+)['\"]", body)
                tname, inferred, fw = (dt.group(1), False, "django") if dt else (f"{app}_{ent.lower()}", True, "django")
            t = _new_table(tname, P.ref(p, line_of(code, m.start())), "entity", entity=ent, table_inferred=inferred, framework=fw)
            for fm in re.finditer(r"^[ \t]{4}(\w+)\s*(?::\s*[^=\n]+)?=\s*(?:\w+\.)*(\w*(?:Field|ForeignKey|Column|mapped_column))\s*\(", body, re.M):
                e = balanced(body, fm.end() - 1)
                if e < 0:
                    continue
                args = body[fm.end():e]
                kind, col = fm.group(2), fm.group(1)
                if kind == "ManyToManyField":
                    continue
                parts = split_top(args)
                typ = kind
                if kind in ("Column", "mapped_column"):
                    first = parts[0] if parts else ""
                    if first and not re.match(r"^\w+\s*=", first) and not first.startswith("ForeignKey"):
                        typ = re.sub(r"^db\.", "", first)
                    mf = re.search(r"ForeignKey\(\s*['\"](\w+)\.(\w+)['\"]", args)
                    if mf:
                        t["fks"].append({"column": col, "table": mf.group(1), "ref_column": mf.group(2)})
                    if kind == "Column" and parts and re.match(r"^['\"]", parts[0]):
                        col = strings_in(parts[0])[0]
                        typ = parts[1] if len(parts) > 1 else typ
                elif kind in ("ForeignKey", "OneToOneField"):
                    tgt = (strings_in(parts[0]) or [parts[0] if parts else ""])[0].split(".")[-1].strip()
                    if tgt and tgt != "self":
                        t["fks"].append({"column": col + "_id" if "db_column" not in args else col, "table": tgt, "ref_column": "", "entity_target": True})
                        col = col + "_id"
                    typ = kind
                d = {"type": typ[:40]}
                if re.search(r"nullable\s*=\s*False", args):
                    d["null"] = False
                elif "null=True" in args or "nullable=True" in args:
                    d["null"] = True
                if re.search(r"primary_key\s*=\s*True", args):
                    t["pk"].append(col)
                if re.search(r"unique\s*=\s*True", args):
                    d["unique"] = True
                t["columns"][col] = d
            if fw == "django" and not t["pk"] and t["columns"]:
                t["columns"] = dict([("id", {"type": "AutoField", "null": False})] + list(t["columns"].items()))
                t["pk"] = ["id"]
                t["pk_inferred"] = True
            if t["columns"]:
                tables[tname.lower()] = t if tname.lower() not in tables or tables[tname.lower()]["source"] != "ddl" else tables[tname.lower()]
                if tables[tname.lower()] is not t:
                    tables[tname.lower()]["entity"] = ent
                entity_table[ent] = tname


def js_models(P: Poly, files: List[Path], tables: Dict[str, dict], entity_table: Dict[str, str]) -> None:
    for p in files:
        code = P.code(p)
        # TypeORM
        if "@Entity" in code:
            for c in [d for d in java_decls(code) if d["kind"] == "class" and "Entity" in d["anns"]]:
                tname = (strings_in(c["anns"]["Entity"]) or [None])[0] or c["name"]
                end = _class_end(code, c["brace"])
                t = _new_table(tname, P.ref(p, c["line"]), "entity", entity=c["name"], table_inferred=not strings_in(c["anns"]["Entity"]), framework="typeorm")
                for d in java_decls(code[:end]):
                    if d["kind"] != "field" or d["pos"] < c["after"]:
                        continue
                    a = d["anns"]
                    nm = d["name"]
                    if not nm:
                        mm = re.search(r"(\w+)\s*[?!]?\s*:\s*([^=;]+)", d["header"])
                        if not mm:
                            continue
                        nm, ty = mm.group(1), mm.group(2).strip()
                    else:
                        ty = d.get("type", "")
                    if a.keys() & {"OneToMany", "ManyToMany"}:
                        continue
                    if not (a.keys() & {"Column", "PrimaryGeneratedColumn", "PrimaryColumn", "ManyToOne", "OneToOne", "CreateDateColumn", "UpdateDateColumn"}):
                        continue
                    col = (re.search(r"name\s*:\s*['\"]([^'\"]+)", a.get("Column", "") + a.get("JoinColumn", "")) or [None, nm])[1]
                    t["columns"][col] = {"type": ty[:40] or "?", **({"null": True} if "nullable: true" in a.get("Column", "") else {})}
                    if a.keys() & {"PrimaryGeneratedColumn", "PrimaryColumn"}:
                        t["pk"].append(col)
                    if a.keys() & {"ManyToOne", "OneToOne"}:
                        tm = re.search(r"=>\s*(\w+)", a.get("ManyToOne", "") + a.get("OneToOne", ""))
                        if tm:
                            t["fks"].append({"column": col, "table": tm.group(1), "ref_column": "", "entity_target": True})
                if t["columns"]:
                    tables.setdefault(tname.lower(), t)
                    entity_table[c["name"]] = tname
        # Sequelize
        for m in re.finditer(r"\b(?:\w+\.)?define\s*\(\s*['\"](\w+)['\"]\s*,\s*\{", code):
            _sequelize(P, p, code, m, m.group(1), m.end() - 1, tables, entity_table)
        for m in re.finditer(r"\b(\w+)\.init\s*\(\s*\{", code):
            if "Sequelize" in code or "sequelize" in code:
                _sequelize(P, p, code, m, m.group(1), m.end() - 1, tables, entity_table)
        # Mongoose
        if re.search(r"mongoose|Schema\s*\(", code):
            schemas = {}
            for m in re.finditer(r"(?:const|let|var)\s+(\w+)\s*=\s*new\s+(?:mongoose\.)?Schema\s*\(\s*\{", code):
                e = balanced(code, m.end() - 1, "{", "}")
                if e > 0:
                    schemas[m.group(1)] = (m.start(), code[m.end():e])
            for m in re.finditer(r"\bmodel\s*\(\s*['\"](\w+)['\"]\s*,\s*(\w+)", code):
                if m.group(2) in schemas:
                    pos, body = schemas[m.group(2)]
                    t = _new_table(m.group(1), P.ref(p, line_of(code, pos)), "entity", entity=m.group(1), framework="mongoose", table_inferred=True)
                    for item in split_top(body):
                        mk = re.match(r"^\s*['\"]?([\w$]+)['\"]?\s*:\s*(.+)$", item, re.S)
                        if not mk:
                            continue
                        v = mk.group(2).strip()
                        ty = re.match(r"\{?\s*(?:type\s*:\s*)?\[?\s*(?:mongoose\.)?(?:Schema\.)?(?:Types\.)?(\w+)", v)
                        t["columns"][mk.group(1)] = {"type": ty.group(1) if ty else "?"}
                        rf = re.search(r"ref\s*:\s*['\"](\w+)['\"]", v)
                        if rf:
                            t["fks"].append({"column": mk.group(1), "table": rf.group(1), "ref_column": "_id", "entity_target": True})
                    if t["columns"]:
                        tables.setdefault(m.group(1).lower(), t)
                        entity_table[m.group(1)] = m.group(1)


def _sequelize(P, p, code, m, name, brace, tables, entity_table) -> None:
    e = balanced(code, brace, "{", "}")
    if e < 0:
        return
    rest = code[e:e + 400]
    tm = re.search(r"tableName\s*:\s*['\"]([^'\"]+)['\"]", rest)
    tname = tm.group(1) if tm else name
    t = _new_table(tname, P.ref(p, line_of(code, m.start())), "entity", entity=name, framework="sequelize", table_inferred=not tm)
    for item in split_top(code[brace + 1:e]):
        mk = re.match(r"^\s*['\"]?([\w$]+)['\"]?\s*:\s*(.+)$", item, re.S)
        if not mk:
            continue
        v = mk.group(2)
        ty = re.search(r"DataTypes\.(\w+(?:\([^)]*\))?)|Sequelize\.(\w+(?:\([^)]*\))?)|\b(STRING|INTEGER|TEXT|BOOLEAN|DATE|FLOAT|DECIMAL|UUID|BIGINT)\b", v)
        d = {"type": (ty.group(1) or ty.group(2) or ty.group(3)) if ty else "?"}
        if re.search(r"allowNull\s*:\s*false", v):
            d["null"] = False
        t["columns"][mk.group(1)] = d
        if re.search(r"primaryKey\s*:\s*true", v):
            t["pk"].append(mk.group(1))
        rf = re.search(r"references\s*:\s*\{\s*model\s*:\s*['\"]?(\w+)['\"]?\s*,\s*key\s*:\s*['\"](\w+)['\"]", v)
        if rf:
            t["fks"].append({"column": mk.group(1), "table": rf.group(1), "ref_column": rf.group(2)})
    if t["columns"]:
        tables.setdefault(tname.lower(), t)
        entity_table[name] = tname


def prisma_models(P: Poly, files: List[Path], tables: Dict[str, dict], entity_table: Dict[str, str]) -> None:
    for p in files:
        code = P.code(p)
        models = {m.group(1) for m in re.finditer(r"^model\s+(\w+)\s*\{", code, re.M)}
        for m in re.finditer(r"^model\s+(\w+)\s*\{([\s\S]*?)^\}", code, re.M):
            body = m.group(2)
            mp = re.search(r"@@map\(\s*\"([^\"]+)\"", body)
            tname = mp.group(1) if mp else m.group(1)
            t = _new_table(tname, P.ref(p, line_of(code, m.start())), "entity", entity=m.group(1), framework="prisma", table_inferred=not mp)
            for ln in body.split("\n"):
                mf = re.match(r"^\s+(\w+)\s+(\w+)(\[\])?(\?)?\s*(.*)$", ln)
                if not mf or ln.strip().startswith("@@"):
                    continue
                nm, ty, lst, opt, rest = mf.groups()
                rel = re.search(r"@relation\([^)]*fields:\s*\[([^\]]+)\][^)]*references:\s*\[([^\]]+)\]", rest)
                if ty in models:
                    if rel:
                        for c, r in zip(rel.group(1).split(","), rel.group(2).split(",")):
                            t["fks"].append({"column": c.strip(), "table": ty, "ref_column": r.strip(), "entity_target": True})
                    continue
                t["columns"][nm] = {"type": ty + ("[]" if lst else ""), "null": bool(opt)}
                if "@id" in rest:
                    t["pk"].append(nm)
            if t["columns"]:
                tables.setdefault(tname.lower(), t)
                entity_table[m.group(1)] = tname


_SQL_LEAD = r"(?:[\"'`]\s*|\(\s*|\+\s*)"
_SQL_TBL = r"((?:[A-Za-z_][\w$]*|\[[^\]]+\]|`[^`]+`)(?:\.(?:[A-Za-z_][\w$]*|\[[^\]]+\]|`[^`]+`))?)"
_SQL_SEL = re.compile(r"(?i)" + _SQL_LEAD + r"SELECT\b(?P<body>[^;]{0,600}?)\bFROM\s+" + _SQL_TBL + r"(?P<tail>[^;]{0,400})")
_SQL_INS = re.compile(r"(?i)" + _SQL_LEAD + r"INSERT\s+(?:IGNORE\s+)?INTO\s+" + _SQL_TBL)
_SQL_UPD = re.compile(r"(?i)" + _SQL_LEAD + r"UPDATE\s+" + _SQL_TBL + r"\s+SET\b")
_SQL_DEL = re.compile(r"(?i)" + _SQL_LEAD + r"DELETE\s+FROM\s+" + _SQL_TBL)
_SQL_CODE_EXT = {".java", ".kt", ".cs", ".vb", ".bas", ".cls", ".frm", ".py", ".js", ".ts", ".php", ".go", ".pas", ".dfm", ".rb", ".cbl", ".cob", ".sql", ".jsp", ".aspx", ".scala"}


def _is_jpql(code: str, pos: int) -> bool:
    seg = code[max(0, pos - 160):pos]
    ms = list(re.finditer(r"(?:@Query|@NamedQuery|createQuery|@NamedQueries)\s*\(", seg))
    if not ms:
        return False
    start = max(0, pos - 160) + ms[-1].end() - 1
    e = balanced(code, start)
    args = code[start:e] if e > 0 else code[start:start + 700]
    return not re.search(r"nativeQuery\s*=\s*true", args)


def sql_strings(P: Poly, files: List[Path]) -> Dict[str, dict]:
    """Tables named in SQL statements embedded in code (string literals) or in DML .sql files: names and operations only."""
    out: Dict[str, dict] = {}
    ctes: set = set()

    def add(name: str, op: str, p: Path, pos: int, code: str) -> None:
        if p.suffix.lower() in (".java", ".kt") and _is_jpql(code, pos):
            return  # JPQL/HQL names entities, not tables
        n = sql_ident(name)
        if len(n) < 3 or n.lower() in _SQL_STOP or n.lower() in ctes or not re.match(r"^[A-Za-z_][\w$ ]*$", n):
            return
        e = out.setdefault(n.lower(), {"name": n, "ops": Counter(), "files": {}, "ref": P.ref(p, line_of(code, pos))})
        e["ops"][op] += 1
        e["files"].setdefault(P.ctx.rel(p), line_of(code, pos))
    for p in files:
        if p.suffix.lower() not in _SQL_CODE_EXT or TEST_PATH_RE.search(P.ctx.rel(p)):
            continue
        code = P.text(p)
        if not re.search(r"(?i)\b(?:select|insert|update|delete)\b", code):
            continue
        is_sql = p.suffix.lower() == ".sql"
        for m_ in re.finditer(r"(?i)(?:\bWITH\s+(?:RECURSIVE\s+)?|,\s*)(\w+)\s+AS\s*\(\s*SELECT", code):
            ctes.add(m_.group(1).lower())
        if is_sql:
            code = P.code(p)
        # comments out so that prose in comments does not count; strings stay
        masked = code if is_sql else mask(code, lang_key(p), strings=False)
        for m in _SQL_SEL.finditer(masked):
            if "(" in m.group("body")[:0]:
                continue
            add(m.group(2), "SELECT", p, m.start(), masked)
            for j in re.finditer(r"(?i)\bJOIN\s+" + _SQL_TBL, m.group("tail")):
                add(j.group(1), "SELECT", p, m.start(), masked)
        for rx, op in ((_SQL_INS, "INSERT"), (_SQL_UPD, "UPDATE"), (_SQL_DEL, "DELETE")):
            for m in rx.finditer(masked):
                add(m.group(1), op, p, m.start(), masked)
        if is_sql:
            for rx, op in ((re.compile(r"(?im)^[ \t]*INSERT\s+INTO\s+" + _SQL_TBL), "INSERT"), (re.compile(r"(?im)^[ \t]*SELECT\b[^;]{0,400}?\bFROM\s+" + _SQL_TBL), "SELECT"),
                           (re.compile(r"(?im)^[ \t]*UPDATE\s+" + _SQL_TBL + r"\s+SET\b"), "UPDATE"), (re.compile(r"(?im)^[ \t]*DELETE\s+FROM\s+" + _SQL_TBL), "DELETE")):
                for m in rx.finditer(masked):
                    add(m.group(1), op, p, m.start(), masked)
    return out


def detect_schema(P: Poly) -> dict:
    tables: Dict[str, dict] = {}
    entity_table: Dict[str, str] = {}
    files = [p for p in P.ctx.files if not TEST_PATH_RE.search(P.ctx.rel(p))]
    sql_ddl(P, [p for p in files if p.suffix.lower() == ".sql"], tables)
    jpa_entities(P, [p for p in files if p.suffix in (".java", ".kt")], tables, entity_table)
    ef_entities(P, [p for p in files if p.suffix.lower() in (".cs", ".vb")], tables, entity_table)
    python_models(P, [p for p in files if p.suffix == ".py"], tables, entity_table)
    js_models(P, [p for p in files if p.suffix in (".js", ".ts", ".mjs")], tables, entity_table)
    prisma_models(P, [p for p in files if p.suffix == ".prisma"], tables, entity_table)
    # entity foreign keys: entity name -> table name; ref_column -> the target's primary key
    by_lower = {k: v for k, v in tables.items()}
    for t in tables.values():
        for fk in t["fks"]:
            tgt = fk["table"]
            if fk.pop("entity_target", False) or tgt in entity_table:
                tgt = entity_table.get(tgt, tgt)
            if tgt.lower() in by_lower:
                tgt = by_lower[tgt.lower()]["name"]
                if not fk.get("ref_column"):
                    pk = by_lower[tgt.lower()]["pk"]
                    fk["ref_column"] = pk[0] if pk else ""
            fk["table"] = tgt
        t["pk"] = list(dict.fromkeys(t["pk"]))
    # only keep tables with a real definition here; SQL-string tables are merged below
    strs = sql_strings(P, files)
    for key, e in strs.items():
        ops = dict(e["ops"])
        files_ = sorted(e["files"].items())[:6]
        if key in tables:
            tables[key]["operations"] = ops
            tables[key]["used_in"] = [f"{f}:{ln}" for f, ln in files_]
        else:
            tables[key] = _new_table(e["name"], e["ref"], "sql-string", operations=ops, used_in=[f"{f}:{ln}" for f, ln in files_])
    # drop sql-string "tables" that are really column aliases or CTE names: they must appear as a table in at least one INSERT/UPDATE/DELETE or FROM of a known source file
    return {"tables": {t["name"]: t for t in sorted(tables.values(), key=lambda x: x["name"].lower())}}


# ----------------------------------------------------------------------------------------------- polyglot: configuration
CFG_PER_FILE = 150


def _cfg(out: List[dict], P: Poly, p: Path, line: int, kind: str, key: str, value="") -> None:
    counts = P.__dict__.setdefault("cfg_counts", Counter())  # entries per file, reset by detect_config: the cap check is O(1)
    if counts[p] >= CFG_PER_FILE:
        return
    counts[p] += 1
    out.append({"file": P.ctx.rel(p), "line": line, "ref": P.ref(p, line), "kind": kind, "key": key, "value": red(key, value)})


def _flatten(obj, prefix: str = "") -> List[Tuple[str, str]]:
    res = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            res += _flatten(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(obj, list):
        if obj and all(isinstance(x, (str, int, float, bool)) for x in obj):
            res.append((prefix, ", ".join(str(x) for x in obj[:6])))
        elif obj and all(isinstance(x, dict) for x in obj):
            for i, x in enumerate(obj[:5]):
                res += _flatten(x, f"{prefix}[{i}]")
        else:
            res.append((prefix, ""))
    else:
        res.append((prefix, "" if obj is None else str(obj)))
    return res


def _json_loose(text: str):
    t = _MASK_C.sub(lambda m: _blank(m.group(0)) if m.group(0).startswith(("//", "/*")) else m.group(0), text.lstrip("\ufeff"))
    t = re.sub(r",(\s*[}\]])", r"\1", t)
    return json.loads(t)


def _yaml_flat(text: str) -> List[Tuple[str, str, int]]:
    if yaml is not None:
        pass  # own parser keeps line numbers; PyYAML is not needed
    out, stack = [], []
    for i, raw in enumerate(text.split("\n"), 1):
        if re.match(r"^\s*(#|$)", raw) or raw.strip() in ("---", "..."):
            if raw.strip() == "---":
                stack = []
            continue
        m = re.match(r"^(\s*)(?:-\s+)?([\w.\-/\"']+)\s*:\s*(.*?)\s*$", raw)
        if not m:
            continue
        ind, key, val = len(m.group(1)), m.group(2).strip("\"'"), re.sub(r"\s+#.*$", "", m.group(3))
        while stack and stack[-1][0] >= ind:
            stack.pop()
        path = ".".join([s[1] for s in stack] + [key])
        if val == "" or val in ("|", ">"):
            stack.append((ind, key))
            if val == "":
                continue
        out.append((path, val.strip("\"'"), i))
    return out


def _py_setting_value(v: str) -> str:
    v = v.strip()
    if re.search(r"environ|getenv", v):
        e = re.search(r"[\"']([A-Z0-9_]+)[\"']", v)
        return f"env {e.group(1)}" if e else ""
    if len(v) <= 60 and not v.endswith(("(", "{", "[")):
        return v
    return ""


def detect_config(P: Poly) -> List[dict]:
    out: List[dict] = []
    P.cfg_counts = Counter()
    for p in P.ctx.files:
        rel = P.ctx.rel(p)
        if TEST_PATH_RE.search(rel) or "/node_modules/" in rel:
            continue
        low = p.name.lower()
        try:
            if low == "web.xml":
                src = P.code(p)
                for m in re.finditer(r"<context-param>([\s\S]*?)</context-param>", src):
                    k = re.search(r"<param-name>\s*([^<]+?)\s*</param-name>", m.group(1))
                    v = re.search(r"<param-value>\s*([^<]*?)\s*</param-value>", m.group(1))
                    if k:
                        _cfg(out, P, p, line_of(src, m.start()), "context-param", k.group(1), v.group(1) if v else "")
                for m in re.finditer(r"<session-timeout>\s*([^<]+?)\s*</session-timeout>", src):
                    _cfg(out, P, p, line_of(src, m.start()), "session", "session-timeout (minutes)", m.group(1))
                for m in re.finditer(r"<filter>([\s\S]*?)</filter>", src):
                    n_ = re.search(r"<filter-name>\s*([^<]+?)\s*</filter-name>", m.group(1))
                    c_ = re.search(r"<filter-class>\s*([^<]+?)\s*</filter-class>", m.group(1))
                    if n_:
                        _cfg(out, P, p, line_of(src, m.start()), "filter", n_.group(1), c_.group(1) if c_ else "")
                for m in re.finditer(r"<filter-mapping>([\s\S]*?)</filter-mapping>", src):
                    n_ = re.search(r"<filter-name>\s*([^<]+?)\s*</filter-name>", m.group(1))
                    u_ = re.findall(r"<url-pattern>\s*([^<]+?)\s*</url-pattern>", m.group(1))
                    if n_:
                        _cfg(out, P, p, line_of(src, m.start()), "filter-mapping", n_.group(1), ", ".join(u_))
                for m in re.finditer(r"<listener-class>\s*([^<]+?)\s*</listener-class>", src):
                    _cfg(out, P, p, line_of(src, m.start()), "listener", m.group(1), "")
                for m in re.finditer(r"<security-constraint>([\s\S]*?)</security-constraint>", src):
                    u_ = re.findall(r"<url-pattern>\s*([^<]+?)\s*</url-pattern>", m.group(1))
                    r_ = re.findall(r"<role-name>\s*([^<]+?)\s*</role-name>", m.group(1))
                    _cfg(out, P, p, line_of(src, m.start()), "security-constraint", ", ".join(u_), "roles: " + ", ".join(r_))
                for m in re.finditer(r"<error-page>([\s\S]*?)</error-page>", src):
                    c_ = re.search(r"<(?:error-code|exception-type)>\s*([^<]+?)\s*</", m.group(1))
                    l_ = re.search(r"<location>\s*([^<]+?)\s*</location>", m.group(1))
                    if c_:
                        _cfg(out, P, p, line_of(src, m.start()), "error-page", c_.group(1), l_.group(1) if l_ else "")
                for m in re.finditer(r"<welcome-file>\s*([^<]+?)\s*</welcome-file>", src):
                    _cfg(out, P, p, line_of(src, m.start()), "welcome-file", m.group(1), "")
            elif low == "persistence.xml":
                src = P.code(p)
                for m in re.finditer(r"<persistence-unit\s+name=\"([^\"]+)\"", src):
                    _cfg(out, P, p, line_of(src, m.start()), "persistence-unit", m.group(1), "")
                for m in re.finditer(r"<(jta-data-source|non-jta-data-source|provider)>\s*([^<]+?)\s*</", src):
                    _cfg(out, P, p, line_of(src, m.start()), m.group(1), m.group(1), m.group(2))
                for m in re.finditer(r"<property\s+name=\"([^\"]+)\"\s+value=\"([^\"]*)\"", src):
                    _cfg(out, P, p, line_of(src, m.start()), "property", m.group(1), m.group(2))
            elif re.match(r"(?:application|bootstrap)[\w\-]*\.(?:properties|ya?ml)$", low) or (low.endswith(".properties") and "/node_modules/" not in rel and low != "gradle-wrapper.properties"):
                text = P.text(p)
                if low.endswith((".yml", ".yaml")):
                    for k, v, ln in _yaml_flat(text):
                        _cfg(out, P, p, ln, "yaml", k, v)
                else:
                    for i, ln in enumerate(text.split("\n"), 1):
                        m = re.match(r"^\s*([\w.\-\[\]/]+)\s*[=:]\s*(.*?)\s*$", ln)
                        if m and not ln.lstrip().startswith(("#", "!")):
                            _cfg(out, P, p, i, "properties", m.group(1), m.group(2))
            elif re.match(r"appsettings[\w.\-]*\.json$", low) or (low.endswith(".json") and re.search(r"(?:^|/)(?:config|configs|conf|settings)/[^/]+\.json$", rel) and low not in ("package.json", "tsconfig.json")):
                text = P.text(p)
                try:
                    data = _json_loose(text)
                except ValueError:
                    continue
                for k, v in _flatten(data)[:CFG_PER_FILE]:
                    last = re.sub(r"\[\d+\]", "", k).split(".")[-1]
                    mm = re.search(r"\"" + re.escape(last) + r"\"\s*:", text)
                    _cfg(out, P, p, line_of(text, mm.start()) if mm else 1, "json", k, v)
            elif low in ("web.config", "app.config") or low.endswith(".exe.config"):
                src = P.code(p)
                for m in re.finditer(r"<add\s+key=\"([^\"]+)\"\s+value=\"([^\"]*)\"", src):
                    _cfg(out, P, p, line_of(src, m.start()), "appSetting", m.group(1), m.group(2))
                for m in re.finditer(r"<add\s+name=\"([^\"]+)\"\s+connectionString=\"[^\"]*\"(?:\s+providerName=\"([^\"]*)\")?", src):
                    _cfg(out, P, p, line_of(src, m.start()), "connectionString", m.group(1), "")
                    if m.group(2):
                        _cfg(out, P, p, line_of(src, m.start()), "connectionString provider", m.group(1), m.group(2))
                for m in re.finditer(r"<setting\s+name=\"([^\"]+)\"[^>]*>\s*<value>([^<]*)</value>", src):
                    _cfg(out, P, p, line_of(src, m.start()), "setting", m.group(1), m.group(2))
                for m in re.finditer(r"<(authentication|sessionState|compilation|httpRuntime|customErrors|membership|roleManager|forms|identity)\b([^>]*)>", src):
                    for a, v in re.findall(r"\b(mode|timeout|targetFramework|debug|loginUrl|defaultProvider|cookieless|maxRequestLength|impersonate)=\"([^\"]*)\"", m.group(2)):
                        _cfg(out, P, p, line_of(src, m.start()), "web.config", f"{m.group(1)}.{a}", v)
            elif p.suffix == ".py" and (low in ("settings.py", "config.py", "configuration.py", "local_settings.py") or re.match(r"settings[\w]*\.py$", low)):
                text = P.text(p)
                for m in re.finditer(r"^([A-Z][A-Z0-9_]{2,})\s*=\s*(.*)$", text, re.M):
                    v = m.group(2).strip()
                    _cfg(out, P, p, line_of(text, m.start()), "python-setting", m.group(1), _py_setting_value(m.group(2)))
            elif p.suffix in (".js", ".ts", ".mjs") and re.search(r"(?:^|/)(?:config|configs|conf)/[^/]+\.(?:js|ts|mjs)$", rel) and "/node_modules/" not in rel:
                text = P.code(p)
                for m in re.finditer(r"^[ \t]{2,6}([A-Za-z_]\w*)\s*:\s*([^\n]*?),?\s*$", text, re.M):
                    v = m.group(2)
                    env = re.search(r"process\.env\.(\w+)", v)
                    lit = re.match(r"^(['\"`])(.*)\1$", v.strip())
                    val = f"env {env.group(1)}" if env else (lit.group(2) if lit else (v.strip() if re.match(r"^[\d.]+|true|false$", v.strip()) else ""))
                    _cfg(out, P, p, line_of(text, m.start()), "js-config", m.group(1), val)
        except (OSError, ValueError, AttributeError):
            continue
    return out[:900]


_ENV_PATTERNS = (
    (re.compile(r"process\.env\.([A-Za-z_][A-Za-z0-9_]*)|process\.env\[\s*['\"]([\w]+)['\"]\s*\]"), "env"),
    (re.compile(r"os\.environ(?:\.get)?\s*[\[\(]\s*['\"](\w+)['\"]|os\.getenv\s*\(\s*['\"](\w+)['\"]"), "env"),
    (re.compile(r"System\.getenv\s*\(\s*\"(\w+)\"|Environment\.GetEnvironmentVariable\s*\(\s*\"(\w+)\"|os\.Getenv\s*\(\s*\"(\w+)\"|\bgetenv\s*\(\s*['\"](\w+)['\"]"), "env"),
    (re.compile(r"System\.getProperty\s*\(\s*\"([\w.\-]+)\""), "system property"),
    (re.compile(r"(?:Web)?ConfigurationManager\.AppSettings\s*[\[\(]\s*\"([\w.:\-]+)\"|ConfigurationSettings\.AppSettings\s*[\[\(]\s*\"([\w.:\-]+)\""), "appSetting"),
    (re.compile(r"ConfigurationManager\.ConnectionStrings\s*[\[\(]\s*\"([\w.:\-]+)\""), "connectionString"),
)


def detect_env_refs(P: Poly) -> List[dict]:
    refs: Dict[Tuple[str, str], dict] = {}
    for p in P.ctx.files:
        if p.suffix.lower() not in (".js", ".ts", ".mjs", ".py", ".java", ".kt", ".cs", ".vb", ".go", ".php", ".rb") or TEST_PATH_RE.search(P.ctx.rel(p)):
            continue
        text = P.text(p)
        if not re.search(r"environ|getenv|process\.env|getProperty|AppSettings|GetEnvironmentVariable|ConnectionStrings", text):
            continue
        for rx, kind in _ENV_PATTERNS:
            for m in rx.finditer(text):
                name = next((g for g in m.groups() if g), None)
                if not name:
                    continue
                e = refs.setdefault((kind, name), {"name": name, "kind": kind, "files": set(), "ref": P.ref(p, line_of(text, m.start()))})
                e["files"].add(P.ctx.rel(p))
    out = [{"name": e["name"], "kind": e["kind"], "files": len(e["files"]), "ref": e["ref"]} for e in refs.values()]
    out.sort(key=lambda e: (e["kind"], e["name"]))
    return out[:400]


# ----------------------------------------------------------------------------------------------- polyglot: stacks and libraries
def _dep(name: str, version: str = "", scope: str = "") -> dict:
    return {"name": name, "version": (version or "").strip(), "scope": scope}


def _net_runtime(tfm: str) -> str:
    t = tfm.strip()
    m = re.match(r"v(\d)\.(\d)(?:\.(\d))?$", t)
    if m:
        return f".NET Framework {m.group(1)}.{m.group(2)}" + (f".{m.group(3)}" if m.group(3) else "")
    m = re.match(r"net(\d)(\d)(\d)?$", t)
    if m and int(m.group(1)) == 4:
        return f".NET Framework {m.group(1)}.{m.group(2)}" + (f".{m.group(3)}" if m.group(3) else "")
    m = re.match(r"net(\d+)\.(\d+)", t)
    if m:
        return f".NET {m.group(1)}.{m.group(2)}"
    m = re.match(r"netcoreapp(\d+\.\d+)", t)
    if m:
        return f".NET Core {m.group(1)}"
    return t


def _pom_stack(P: Poly, p: Path, text: str) -> dict:
    src = _MASK_XML.sub("", text)
    top = re.sub(r"<(?:dependencyManagement|build|profiles|reporting|pluginManagement)>[\s\S]*?</(?:dependencyManagement|build|profiles|reporting|pluginManagement)>", "", src)
    props_block = re.search(r"<properties>([\s\S]*?)</properties>", src)
    props = dict(re.findall(r"<([\w.\-]+)>([^<]*)</\1>", props_block.group(1))) if props_block else {}
    parent = re.search(r"<parent>([\s\S]*?)</parent>", src)
    pa = dict(re.findall(r"<(groupId|artifactId|version)>([^<]*)</", parent.group(1))) if parent else {}
    res = lambda v: re.sub(r"\$\{([^}]+)\}", lambda m: props.get(m.group(1), pa.get("version", "") if m.group(1) in ("project.version", "project.parent.version") else ""), v or "")
    deps = []
    for m in re.finditer(r"<dependency>([\s\S]*?)</dependency>", top):
        d = dict(re.findall(r"<(groupId|artifactId|version|scope)>([^<]*)</", m.group(1)))
        if d.get("artifactId"):
            deps.append(_dep(f"{d.get('groupId', '')}:{d['artifactId']}", res(d.get("version", "")), d.get("scope", "compile")))
    java = props.get("java.version") or props.get("maven.compiler.source") or props.get("maven.compiler.release") or props.get("maven.compiler.target") or ""
    if not java:
        mj = re.search(r"<(?:source|release)>\s*([\d.]+)\s*</", src)
        java = mj.group(1) if mj else ""
    ids = " ".join(d["name"] for d in deps) + " " + pa.get("artifactId", "")
    fw = ""
    if "spring-boot" in ids:
        fw = "Spring Boot " + (pa.get("version", "") if "spring-boot" in pa.get("artifactId", "") else next((d["version"] for d in deps if "spring-boot" in d["name"] and d["version"]), "")).strip()
    elif "org.springframework" in ids:
        fw = "Spring Framework " + next((d["version"] for d in deps if d["name"].startswith("org.springframework") and d["version"]), "")
    elif re.search(r"javax\.servlet|jakarta\.servlet", ids):
        fw = "Java Servlet API"
    modules = re.findall(r"<module>\s*([^<\s]+)\s*</module>", src)
    pack = re.search(r"<packaging>\s*([^<\s]+)\s*</packaging>", top)
    nm = re.search(r"<artifactId>([^<]+)</artifactId>", top)
    return {"language": "Java", "build_tool": "Maven", "runtime": f"Java {java}".strip() if java else "Java", "framework": fw.strip(), "deps": deps,
            "name": nm.group(1) if nm else "", "modules": modules[:60], "packaging": pack.group(1) if pack else ""}


def _gradle_stack(P: Poly, p: Path, text: str) -> dict:
    src = _MASK_C.sub(lambda m: _blank(m.group(0)) if m.group(0).startswith(("//", "/*")) else m.group(0), text)
    deps = []
    for m in re.finditer(r"\b(implementation|api|compile|compileOnly|runtimeOnly|testImplementation|annotationProcessor|providedCompile)\s*\(?\s*['\"]([\w.\-]+):([\w.\-]+)(?::([\w.\-${}]+))?['\"]", src):
        deps.append(_dep(f"{m.group(2)}:{m.group(3)}", m.group(4) or "", "test" if m.group(1).startswith("test") else m.group(1)))
    boot = re.search(r"id\s*\(?\s*['\"]org\.springframework\.boot['\"]\s*\)?\s*version\s*['\"]([^'\"]+)", src)
    jv = re.search(r"sourceCompatibility\s*=\s*['\"]?([\d.]+)|JavaVersion\.VERSION_(\d+(?:_\d+)?)|jvmTarget\s*=\s*['\"]([\d.]+)", src)
    java = next((g for g in (jv.groups() if jv else ()) if g), "").replace("_", ".")
    fw = ("Spring Boot " + boot.group(1)) if boot else ("Spring Boot" if any("spring-boot" in d["name"] for d in deps) else "")
    return {"language": "Java/Kotlin", "build_tool": "Gradle", "runtime": f"Java {java}".strip() if java else "JVM", "framework": fw, "deps": deps, "name": p.parent.name}


def _ant_stack(P: Poly, p: Path, text: str) -> dict:
    src = _MASK_XML.sub("", text)
    pr = re.search(r"<project\b[^>]*\bname=\"([^\"]*)\"", src)
    targets = re.findall(r"<target\s+name=\"([^\"]+)\"", src)
    jc = re.search(r"<javac\b[^>]*", src)
    src_v = re.search(r"\bsource=\"([^\"]+)\"", jc.group(0)) if jc else None
    tgt_v = re.search(r"\btarget=\"([^\"]+)\"", jc.group(0)) if jc else None
    deps = []
    for q in P.ctx.files:
        if q.suffix == ".jar" and str(q).startswith(str(p.parent) + os.sep):
            m = re.match(r"^(.*?)-(\d[\w.\-]*)\.jar$", q.name)
            deps.append(_dep(m.group(1) if m else q.stem, m.group(2) if m else "", "lib"))
    return {"language": "Java", "build_tool": "Ant", "runtime": f"Java {src_v.group(1)}" if src_v else "Java", "framework": "", "deps": deps,
            "name": pr.group(1) if pr else p.parent.name, "targets": targets[:30], "target_version": tgt_v.group(1) if tgt_v else ""}


def _dotnet_stack(P: Poly, p: Path, text: str) -> dict:
    src = _MASK_XML.sub("", text)
    vb = p.suffix.lower() == ".vbproj"
    tfm = re.search(r"<TargetFrameworks?>\s*([^<]+?)\s*</", src)
    tfv = re.search(r"<TargetFrameworkVersion>\s*([^<]+?)\s*</", src)
    runtime = _net_runtime((tfm.group(1).split(";")[0] if tfm else tfv.group(1) if tfv else ""))
    deps = [_dep(m.group(1), m.group(2) or "", "package") for m in re.finditer(r"<PackageReference\s+Include=\"([^\"]+)\"(?:\s+Version=\"([^\"]*)\")?", src)]
    for m in re.finditer(r"<Reference\s+Include=\"([^\",]+)(?:,\s*Version=([\d.]+))?", src):
        if not m.group(1).startswith("System") or m.group(1) in ("System.Web.Mvc", "System.Web.Routing", "System.Data.Entity", "System.Web.Http"):
            deps.append(_dep(m.group(1), m.group(2) or "", "reference"))
    pc = p.parent / "packages.config"
    if pc.is_file():
        for m in re.finditer(r"<package\s+id=\"([^\"]+)\"\s+version=\"([^\"]+)\"", P.text(pc)):
            same = [d for d in deps if d["name"] == m.group(1)]
            if not same:
                deps.append(_dep(m.group(1), m.group(2), "packages.config"))
            for d in same:   # a <Reference> carries the assembly version (EntityFramework 6.0.0.0); the package version is the one installed (6.4.4)
                d["version"] = m.group(2)
    names = " ".join(d["name"] for d in deps)
    fw = ""
    mvc = next((d for d in deps if d["name"] == "System.Web.Mvc"), None)
    if mvc:
        fw = "ASP.NET MVC " + mvc["version"]
    elif "Microsoft.AspNetCore" in names or re.search(r"Sdk=\"Microsoft\.NET\.Sdk\.Web\"", src):
        fw = "ASP.NET Core"
    elif re.search(r"<MyType>WindowsForms|System\.Windows\.Forms", src):
        fw = "Windows Forms"
    elif "System.Web.Http" in names:
        fw = "ASP.NET Web API"
    if "EntityFramework" in names or "System.Data.Entity" in names:
        fw = (fw + " + " if fw else "") + "Entity Framework " + next((d["version"] for d in deps if d["name"] in ("EntityFramework", "System.Data.Entity") and d["version"]), "").strip()
    ot = re.search(r"<OutputType>\s*([^<]+?)\s*</", src)
    ns = re.search(r"<RootNamespace>\s*([^<]+?)\s*</", src)
    return {"language": "VB.NET" if vb else "C#", "build_tool": "MSBuild", "runtime": runtime or ".NET", "framework": fw.strip(), "deps": deps,
            "name": ns.group(1) if ns else p.stem, "output_type": ot.group(1) if ot else ""}


def _npm_stack(P: Poly, p: Path, text: str) -> dict:
    try:
        c = json.loads(text.lstrip("\ufeff"))
    except ValueError:
        return {}
    deps = [_dep(k, v, "runtime") for k, v in (c.get("dependencies") or {}).items()] + [_dep(k, v, "development") for k, v in (c.get("devDependencies") or {}).items()]
    allv = {**(c.get("devDependencies") or {}), **(c.get("dependencies") or {})}
    fw = ""
    for key, label in (("@nestjs/core", "NestJS"), ("express", "Express"), ("fastify", "Fastify"), ("koa", "Koa"), ("next", "Next.js"), ("@angular/core", "Angular"),
                       ("vue", "Vue"), ("react", "React"), ("svelte", "Svelte")):
        if key in allv:
            fw = f"{label} {allv[key]}"
            break
    eng = (c.get("engines") or {}).get("node", "")
    return {"language": "JavaScript/TypeScript", "build_tool": "npm", "runtime": f"Node {eng}".strip() if eng else "Node.js", "framework": fw, "deps": deps, "name": c.get("name") or p.parent.name}


def _py_stack(P: Poly, p: Path, text: str) -> dict:
    deps = []
    low = p.name.lower()
    if low.startswith("requirements"):
        for ln in text.split("\n"):
            ln = ln.split("#")[0].strip()
            m = re.match(r"^([A-Za-z0-9_.\-]+)(?:\[[^\]]*\])?\s*(?:(==|>=|<=|~=|!=|>|<)\s*([\w.*]+))?", ln)
            if m and not ln.startswith(("-", "git+", "http")):
                deps.append(_dep(m.group(1), (m.group(2) or "") + (m.group(3) or ""), "runtime"))
        pyv = ""
    elif low == "pyproject.toml":
        for m in re.finditer(r"^([A-Za-z0-9_.\-]+)\s*=\s*['\"]([^'\"]+)['\"]", text.split("[tool.poetry.dependencies]")[1].split("\n[")[0] if "[tool.poetry.dependencies]" in text else "", re.M):
            if m.group(1).lower() != "python":
                deps.append(_dep(m.group(1), m.group(2), "runtime"))
        blk = re.search(r"^dependencies\s*=\s*\[([\s\S]*?)\]", text, re.M)
        for s in strings_in(blk.group(1)) if blk else []:
            mm = re.match(r"^([A-Za-z0-9_.\-]+)\s*(.*)$", s)
            if mm:
                deps.append(_dep(mm.group(1), mm.group(2).replace(" ", ""), "runtime"))
        pm = re.search(r"requires-python\s*=\s*['\"]([^'\"]+)|^python\s*=\s*['\"]([^'\"]+)", text, re.M)
        pyv = next((g for g in (pm.groups() if pm else ()) if g), "")
    else:  # setup.py
        blk = re.search(r"install_requires\s*=\s*\[([\s\S]*?)\]", text)
        for s in strings_in(blk.group(1)) if blk else []:
            mm = re.match(r"^([A-Za-z0-9_.\-]+)\s*(.*)$", s)
            if mm:
                deps.append(_dep(mm.group(1), mm.group(2).replace(" ", ""), "runtime"))
        pm = re.search(r"python_requires\s*=\s*['\"]([^'\"]+)", text)
        pyv = pm.group(1) if pm else ""
    names = {d["name"].lower(): d["version"] for d in deps}
    fw = ""
    for key, label in (("django", "Django"), ("fastapi", "FastAPI"), ("flask", "Flask"), ("tornado", "Tornado"), ("pyramid", "Pyramid"), ("aiohttp", "aiohttp")):
        if key in names:
            fw = f"{label} {names[key]}".strip()
            break
    if "sqlalchemy" in names or "flask-sqlalchemy" in names:
        fw = (fw + " + " if fw else "") + "SQLAlchemy " + (names.get("sqlalchemy") or names.get("flask-sqlalchemy") or "")
    return {"language": "Python", "build_tool": "pip" if low.startswith("requirements") else ("poetry/pyproject" if low == "pyproject.toml" else "setuptools"),
            "runtime": f"Python {pyv}".strip() if pyv else "Python", "framework": fw.strip(), "deps": deps, "name": p.parent.name}


def _go_stack(P: Poly, p: Path, text: str) -> dict:
    mod = re.search(r"^module\s+(\S+)", text, re.M)
    gv = re.search(r"^go\s+([\d.]+)", text, re.M)
    deps = []
    for blk in re.findall(r"require\s*\(([\s\S]*?)\)", text):
        for m in re.finditer(r"^\s*(\S+)\s+(v[\w.\-+]+)", blk, re.M):
            deps.append(_dep(m.group(1), m.group(2), "indirect" if "// indirect" in blk.split(m.group(0))[1].split("\n")[0] else "runtime"))
    for m in re.finditer(r"^require\s+(\S+)\s+(v[\w.\-+]+)", text, re.M):
        deps.append(_dep(m.group(1), m.group(2), "runtime"))
    names = " ".join(d["name"] for d in deps)
    fw = next((label for key, label in (("gin-gonic/gin", "Gin"), ("labstack/echo", "Echo"), ("go-chi/chi", "chi"), ("gofiber/fiber", "Fiber"), ("gorilla/mux", "gorilla/mux")) if key in names), "")
    return {"language": "Go", "build_tool": "go modules", "runtime": f"Go {gv.group(1)}" if gv else "Go", "framework": fw, "deps": deps, "name": mod.group(1) if mod else p.parent.name}


def _composer_stack(P: Poly, p: Path, text: str) -> dict:
    try:
        c = json.loads(text.lstrip("\ufeff"))
    except ValueError:
        return {}
    req = c.get("require") or {}
    deps = [_dep(k, v, "runtime") for k, v in req.items()] + [_dep(k, v, "development") for k, v in (c.get("require-dev") or {}).items()]
    fw = next((f"{label} {req[key]}" for key, label in (("laravel/framework", "Laravel"), ("symfony/framework-bundle", "Symfony"), ("codeigniter4/framework", "CodeIgniter"), ("cakephp/cakephp", "CakePHP"), ("yiisoft/yii2", "Yii")) if key in req), "")
    return {"language": "PHP", "build_tool": "Composer", "runtime": f"PHP {req['php']}" if req.get("php") else "PHP", "framework": fw, "deps": deps, "name": c.get("name") or p.parent.name}


def _vbp_stack(P: Poly, p: Path, text: str) -> dict:
    deps = []
    for m in re.finditer(r"^Reference=\*\\G\{[^}]+\}#([\d.]+)#\d+#([^#\r\n]*)#([^\r\n]*)", text, re.M):
        deps.append(_dep(m.group(3).strip() or Path(m.group(2).replace("\\", "/")).name, m.group(1), "reference"))
    for m in re.finditer(r"^Object=\{[^}]+\}#([\d.]+)#\d+#?;?\s*([^\r\n]+)", text, re.M):
        deps.append(_dep(m.group(2).strip().lstrip("; "), m.group(1), "component"))
    ty = re.search(r"^Type=(\w+)", text, re.M)
    forms = re.findall(r"^Form=(\S+)", text, re.M)
    mods = re.findall(r"^Module=[^;\r\n]*;\s*(\S+)", text, re.M)
    cls = re.findall(r"^Class=[^;\r\n]*;\s*(\S+)", text, re.M)
    return {"language": "VB6", "build_tool": "Visual Basic 6.0 project (.vbp)", "runtime": "Visual Basic 6.0", "framework": "VB6 forms",
            "deps": deps, "name": p.stem, "project_type": ty.group(1) if ty else "", "forms": forms[:60], "modules": mods[:60], "classes": cls[:60]}


def _delphi_stack(P: Poly, p: Path, text: str) -> dict:
    deps = []
    uses = re.search(r"(?is)\buses\b([\s\S]*?);", text)
    if uses:
        for u in split_top(uses.group(1)):
            nm = re.match(r"^([\w.]+)", u.strip())
            if nm:
                deps.append(_dep(nm.group(1), "", "unit"))
    ver = re.search(r"<ProjectVersion>([^<]+)", text)
    fw = "VCL" if any(d["name"].startswith(("Vcl.", "Forms", "Windows")) for d in deps) or "Vcl" in text else ""
    return {"language": "Delphi", "build_tool": "Delphi project", "runtime": "Delphi" + (f" (project version {ver.group(1)})" if ver else ""), "framework": fw, "deps": deps, "name": p.stem}


_STACK_PARSERS = {"pom.xml": _pom_stack, "build.gradle": _gradle_stack, "build.gradle.kts": _gradle_stack, "build.xml": _ant_stack,
                  "package.json": _npm_stack, "go.mod": _go_stack, "composer.json": _composer_stack}


def detect_stacks(P: Poly) -> List[dict]:
    out = []
    for p in P.ctx.files:
        rel = P.ctx.rel(p)
        if "/node_modules/" in rel or TEST_PATH_RE.search(rel):
            continue
        low = p.name.lower()
        fn = _STACK_PARSERS.get(p.name)
        if fn is None:
            if p.suffix.lower() in (".csproj", ".vbproj"):
                fn = _dotnet_stack
            elif low.startswith("requirements") and low.endswith(".txt") or low in ("pyproject.toml", "setup.py"):
                fn = _py_stack
            elif p.suffix.lower() == ".vbp":
                fn = _vbp_stack
            elif p.suffix.lower() in (".dpr", ".dproj"):
                fn = _delphi_stack
        if fn is None:
            continue
        if p.name == "build.xml" and "<project" not in P.text(p)[:2000]:
            continue
        if p.name == "build.xml" and not re.search(r"<javac|<target\s", P.text(p)):
            continue
        try:
            s = fn(P, p, P.text(p))
        except (ValueError, AttributeError, IndexError, KeyError):
            continue
        if not s:
            continue
        s.update({"file": rel, "ref": rel, "repo": P.ctx.repo_of(p), "dir": P.ctx.rel(p.parent) or ".", "manifest": p.name})
        out.append(s)
    return out


_NODE_BUILTIN = {"fs", "path", "http", "https", "os", "util", "events", "stream", "crypto", "url", "zlib", "child_process", "buffer", "net", "dns", "readline",
                 "assert", "querystring", "cluster", "tls", "dgram", "vm", "worker_threads", "process", "timers", "module", "perf_hooks"}
_PY_STD = getattr(sys, "stdlib_module_names", None) or {"os", "sys", "re", "json", "datetime", "time", "collections", "functools", "itertools", "typing", "pathlib", "math", "random", "logging",
                                                        "subprocess", "argparse", "unittest", "uuid", "hashlib", "base64", "io", "copy", "string", "threading", "csv", "sqlite3", "urllib", "http"}


def detect_libraries(P: Poly) -> List[dict]:
    agg: Dict[Tuple[str, str], dict] = {}
    own_py = set()
    for p in P.ctx.files:
        if p.suffix == ".py":
            own_py.add(p.stem)
            own_py.add(p.parent.name)
    own_java: set = set()
    own_ns: set = set()
    for p in P.ctx.files:
        if p.suffix in (".java", ".kt"):
            m = re.search(r"^\s*package\s+([\w.]+)", P.text(p), re.M)
            if m:
                own_java.add(".".join(m.group(1).split(".")[:2]))
        elif p.suffix.lower() in (".cs", ".vb"):
            m = re.search(r"(?im)^\s*namespace\s+([\w.]+)", P.text(p))
            if m:
                own_ns.add(m.group(1).split(".")[0])

    def add(lang: str, lib: str, p: Path, text: str, pos: int) -> None:
        e = agg.setdefault((lang, lib), {"language": lang, "library": lib, "files": set(), "ref": P.ref(p, line_of(text, pos))})
        e["files"].add(P.ctx.rel(p))
    for p in P.ctx.files:
        rel = P.ctx.rel(p)
        if TEST_PATH_RE.search(rel) or "/node_modules/" in rel:
            continue
        s = p.suffix.lower()
        if s not in (".java", ".kt", ".cs", ".vb", ".py", ".js", ".ts", ".mjs", ".jsx", ".tsx", ".go"):
            continue
        text = P.text(p)
        if s in (".java", ".kt"):
            for m in re.finditer(r"^\s*import\s+(?:static\s+)?([\w.]+)", text, re.M):
                segs = m.group(1).split(".")
                if segs[0] == "java" or ".".join(segs[:2]) in own_java:
                    continue
                add("Java", ".".join(segs[:2]) if segs[0] in ("org", "com", "io", "net", "javax", "jakarta") else segs[0], p, text, m.start())
        elif s in (".cs", ".vb"):
            for m in re.finditer(r"(?im)^\s*(?:using|Imports)\s+(?:static\s+)?([\w.]+)\s*;?\s*$", text):
                segs = m.group(1).split(".")
                if segs[0] in own_ns or m.group(1) in ("System", "System.Collections", "System.Collections.Generic", "System.Linq", "System.Text", "System.IO", "System.Threading", "System.Threading.Tasks", "System.Diagnostics", "System.Globalization"):
                    continue
                add("C#" if s == ".cs" else "VB.NET", ".".join(segs[:2]), p, text, m.start())
        elif s == ".py":
            for m in re.finditer(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))", text, re.M):
                top = (m.group(1) or m.group(2)).split(".")[0]
                if top in _PY_STD or top in own_py or top.startswith("_"):
                    continue
                add("Python", top, p, text, m.start())
        elif s == ".go":
            for blk in re.finditer(r"import\s*\(([\s\S]*?)\)|import\s+\"([^\"]+)\"", text):
                for q in strings_in(blk.group(1) or blk.group(2) or ""):
                    if "." in q.split("/")[0]:
                        add("Go", "/".join(q.split("/")[:3]), p, text, blk.start())
        else:
            for m in re.finditer(r"require\(\s*['\"]([^./'\"][^'\"]*)['\"]\s*\)|from\s+['\"]([^./'\"][^'\"]*)['\"]|import\s+['\"]([^./'\"][^'\"]*)['\"]", text):
                spec = next(g for g in m.groups() if g)
                segs = spec.split("/")
                pkg = "/".join(segs[:2]) if spec.startswith("@") else segs[0]
                if pkg in _NODE_BUILTIN or pkg.startswith("node:"):
                    continue
                add("JavaScript/TypeScript", pkg, p, text, m.start())
    out = [{"language": e["language"], "library": e["library"], "files": len(e["files"]), "ref": e["ref"]} for e in agg.values()]
    out.sort(key=lambda e: (-e["files"], e["language"], e["library"]))
    return out[:120]


# ----------------------------------------------------------------------------------------------- polyglot: components (MCM first, regex fallback)
LANG_NAMES = {"JAVA": "Java", "KOTLIN": "Kotlin", "C#": "C#", "CSHARP": "C#", "VB.NET": "VB.NET", "VBNET": "VB.NET", "VB6": "VB6", "PYTHON": "Python",
              "JAVASCRIPT": "JavaScript", "TYPESCRIPT": "TypeScript", "GO": "Go", "PHP": "PHP", "RUBY": "Ruby", "DELPHI": "Delphi", "COBOL": "COBOL",
              "SCALA": "Scala", "SQL": "SQL"}
LANG_BY_SUFFIX = {".java": "Java", ".kt": "Kotlin", ".cs": "C#", ".vb": "VB.NET", ".bas": "VB6", ".cls": "VB6", ".frm": "VB6", ".py": "Python", ".js": "JavaScript",
                  ".mjs": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".go": "Go", ".php": "PHP", ".rb": "Ruby", ".pas": "Delphi"}
DECISION_RE = re.compile(r"\b(?:if|for|foreach|while|case|catch|elif|except|when|ElseIf|AndAlso|OrElse)\b|&&|\|\||(?<![?])\?(?![?.:])", re.I)


HEDGE_RE = re.compile(r"(?i)\b(?:likely|inferred|infers?|suggests?|probably|typically|assum(?:ed|es|ption)|common (?:pattern|practice)|may |might |often|not defined in this)\b")


NO_ANALYSIS_RE = re.compile(r"(?i)unable to (?:provide|analy[sz]e)|no (?:actual )?code (?:content|provided|was provided)|code component (?:is empty|content)|content (?:is )?not provided|cannot (?:analy[sz]e|determine)")


def first_sentence(text: str, limit: int = 160) -> str:
    t = re.sub(r"\s+", " ", text or "").strip()
    if not t or NO_ANALYSIS_RE.search(t):  # the scanner could not read the component: no summary is better than a wrong one
        return ""
    m = re.match(r"(.+?[.!?])(?:\s|$)", t)
    s = m.group(1) if m else t
    if len(s) > limit:
        s = s[:limit].rsplit(" ", 1)[0].rstrip(",;:- ")
    return s


def _decl_regexes(p: Path, kind: str, name: str) -> List["re.Pattern"]:
    n = "(?P<n>" + re.escape(name) + ")"
    lk, sfx = lang_key(p), p.suffix.lower()
    if kind == "container":
        if sfx == ".py":
            return [re.compile(r"^[ \t]*class\s+" + n + r"\b", re.M)]
        if lk == "vb":
            return [re.compile(r"(?im)^[ \t]*(?:(?:Public|Private|Friend|Partial|MustInherit|NotInheritable)\s+)*(?:Class|Module|Interface|Structure)\s+" + n + r"\b")]
        if sfx == ".go":
            return [re.compile(r"^type\s+" + n + r"\s+(?:struct|interface)", re.M)]
        return [re.compile(r"\b(?:class|interface|enum|struct|record|trait|object|module)\s+" + n + r"\b")]
    if sfx == ".py":
        return [re.compile(r"^[ \t]*(?:async\s+)?def\s+" + n + r"\s*\(", re.M), re.compile(r"^[ \t]*class\s+" + n + r"\b", re.M)]
    if lk == "vb":
        return [re.compile(r"(?im)^[ \t]*(?:(?:Public|Private|Protected|Friend|Shared|Overrides|Overridable|Overloads|Async|Partial|MustOverride|Shadows|ReadOnly|WriteOnly|Default)\s+)*(?:Sub|Function|Property|Event)\s+\[?" + n + r"\]?\b")]
    if sfx == ".go":
        return [re.compile(r"^func\s+(?:\([^)]*\)\s*)?" + n + r"\s*\(", re.M)]
    if sfx in (".js", ".mjs", ".jsx", ".ts", ".tsx"):
        return [re.compile(r"\bfunction\s*\*?\s+" + n + r"\s*\("), re.compile(r"(?:const|let|var)\s+" + n + r"\s*=\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*=>|\w+\s*=>)"),
                re.compile(r"^[ \t]*(?:static\s+)?(?:async\s+)?(?:get\s+|set\s+)?" + n + r"\s*\([^)]*\)\s*(?::\s*[\w<>\[\]|, ]+)?\s*\{", re.M),
                re.compile(r"(?:exports|module\.exports)\.\s*" + n + r"\s*=|\b" + re.escape(name) + r"\s*:\s*(?:async\s+)?function\b")]
    return [re.compile(r"^[ \t]*(?:@\w+(?:\([^)]*\))?\s*)*(?:(?:public|protected|private|internal|static|final|abstract|virtual|override|async|synchronized|sealed|partial|extern|unsafe|new|default)\s+)*"
                       r"[\w<>\[\],.?*&\s]+?\s+" + n + r"\s*(?:<[^>]*>)?\s*\(", re.M)]


def find_decl_line(P: Poly, p: Path, kind: str, name: str, after: int = 1, used: Optional[set] = None) -> Optional[int]:
    code = P.code(p)
    for rx in _decl_regexes(p, kind, name):
        for m in rx.finditer(code):
            ln = line_of(code, m.start("n") if "n" in m.re.groupindex else m.start())
            first_tok = code[m.start():m.end()].strip().split(None, 1)[0] if code[m.start():m.end()].strip() else ""
            if kind == "method" and first_tok in ("return", "new", "throw", "else", "if", "while", "for", "await", "yield", "case", "using"):
                continue
            if kind == "method" and re.search(r"(?:^|\s)(?:return|new|throw|else)\s", code[m.start():m.end()]):
                continue
            if ln < after or (used is not None and ln in used):
                continue
            # a declaration line has no '=' before the name unless it is a function assignment; skip call statements
            seg = code[m.start():m.end()]
            if kind == "method" and "=" in seg.split(name)[0] and not re.search(r"(?:const|let|var)\s", seg):
                continue
            if used is not None:
                used.add(ln)
            return ln
    return None


def _method_params(qn: str, name: str) -> List[str]:
    m = re.search(r"\." + re.escape(name) + r"\.(\d+)((?:\..+)?)$", qn or "")
    if not m:
        return []
    ps = [x for x in m.group(2).split(".") if x]
    return ps if len(ps) == int(m.group(1)) and all(re.match(r"^[A-Za-z_][\w\[\]<>?,()*&:]*$", x) for x in ps) else []


_LANG_OVERRIDE = {".jsp": "JSP", ".xml": "XML", ".config": "XML", ".cshtml": "Razor", ".aspx": "ASP.NET Web Forms", ".html": "HTML", ".json": "JSON", ".sql": "SQL",
                  ".yml": "YAML", ".yaml": "YAML", ".properties": "Properties"}


def _norm_lang(s: str, path: str) -> str:
    sfx = Path(path or "").suffix.lower()
    return _LANG_OVERRIDE.get(sfx) or LANG_NAMES.get((s or "").upper(), LANG_BY_SUFFIX.get(sfx, (s or "").title()))


def mcm_components(P: Poly, mcm_path: str) -> Optional[dict]:
    try:
        m = json.loads(Path(mcm_path).read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None
    if not isinstance(m, dict):
        return None
    nodes = m.get("nodes") or {}
    parts = [p for p in (nodes.get("parts") or []) if isinstance(p, dict) and p.get("id")]
    asms = {a["id"]: a for a in (nodes.get("assemblies") or []) if isinstance(a, dict) and a.get("id")}
    rels = [r for r in (m.get("relationships") or []) if isinstance(r, dict)]
    pid = {p["id"]: p for p in parts}
    ident = lambda p: p.get("identity") or {}
    external = lambda p: ident(p).get("repository") == "external" or not ident(p).get("file_path")
    internal = {i for i, p in pid.items() if not external(p)}
    is_method: Dict[str, bool] = {}
    for i in internal:
        par = pid[i].get("parent_id")
        is_method[i] = (par in pid and par != i) or pid[i].get("kind") == "Method"
    # a "method" whose qualified name prefixes other methods is a type (the model files Python classes under their module as methods)
    mq = sorted((ident(pid[i]).get("qualified_name") or "", i) for i in internal if is_method[i] and ident(pid[i]).get("qualified_name"))
    keys = [q for q, _ in mq]
    typelike = set()
    for q, i in mq:
        k = bisect.bisect_right(keys, q)
        if k < len(keys) and keys[k].startswith(q + ".") and ident(pid[i]).get("file_path") == ident(pid[mq[k][1]]).get("file_path"):
            typelike.add(i)
    for i in internal:  # Python classes the model lists as plain methods: the file declares `class Name` and no `def Name`
        p_ = pid[i]
        idn_ = ident(p_)
        if is_method[i] and i not in typelike and str(idn_.get("file_path", "")).endswith(".py") and re.match(r"^[A-Z]\w*$", idn_.get("name") or ""):
            f_ = P.find_file(idn_["file_path"], idn_.get("repository", ""))
            if f_ is not None and re.search(r"^class\s+" + re.escape(idn_["name"]) + r"\b", P.code(f_), re.M) and not re.search(r"def\s+" + re.escape(idn_["name"]) + r"\s*\(", P.code(f_)):
                typelike.add(i)
    for i in typelike:
        is_method[i] = False
    cont_qn: Dict[str, str] = {}
    derived_fp: Dict[str, str] = {}
    cont_file: Dict[str, List[str]] = defaultdict(list)
    for i in internal:
        if not is_method[i]:
            qn = ident(pid[i]).get("qualified_name") or ""
            cont_qn.setdefault(qn, i)
            cont_file[ident(pid[i]).get("file_path", "")].append(i)

    def container_of(i: str) -> Optional[str]:
        if i not in internal:
            return None
        if not is_method[i]:
            return i
        if i in container_cache:
            return container_cache[i]
        segs = (ident(pid[i]).get("qualified_name") or "").split(".")
        own_file = ident(pid[i]).get("file_path", "")
        for cut in range(1, min(len(segs), 7)):
            c = cont_qn.get(".".join(segs[:-cut]))
            if c and c != i and (ident(pid[c]).get("file_path", "") if c in pid else derived_fp.get(c, "")) == own_file:  # a type of the same file, not a package marker elsewhere
                return c
        par, hops = pid[i].get("parent_id"), 0
        while par in pid and hops < 5:
            if par in internal and not is_method.get(par, False):
                return par
            par, hops = pid[par].get("parent_id"), hops + 1
        same = cont_file.get(ident(pid[i]).get("file_path", ""), [])
        return same[0] if len(same) == 1 else None

    # layers: an assembly of kind Layer (or named "... Layer ..."); fall back to a domain assembly
    layer_of: Dict[str, str] = {}
    domain_of: Dict[str, str] = {}
    for r in rels:
        if r.get("type") == "BELONGS_TO" and r.get("from") in pid and r.get("to") in asms:
            a = asms[r["to"]]
            nm = re.sub(r"\s*Assembly$", "", ident(a).get("name") or "").strip()
            if a.get("kind") == "Layer" or re.search(r"\bLayer\b", nm):
                layer_of.setdefault(r["from"], nm)
            elif re.search(r"\bDomain\b", nm):
                domain_of.setdefault(r["from"], nm)
    comps: Dict[str, dict] = {}
    order: List[str] = []
    container_cache: Dict[str, str] = {}
    for i in sorted(internal, key=lambda x: (ident(pid[x]).get("file_path", ""), ident(pid[x]).get("line_start") or 0)):
        if is_method[i]:
            continue
        p = pid[i]
        idn = p.get("identity") or {}
        f = P.find_file(idn.get("file_path", ""), idn.get("repository", ""))
        if f is None:
            continue
        met = (p.get("structural") or {}).get("metrics") or {}
        ls = idn.get("line_start") or 0
        line = None
        if ls > 1 and ls <= P.line_count(f) and idn.get("name") and re.search(r"\b" + re.escape(idn["name"].split(".")[-1]) + r"\b", P.code(f).split("\n")[ls - 1] if ls - 1 < len(P.code(f).split("\n")) else ""):
            line = ls
        if line is None and p.get("kind") != "Configuration":
            line = find_decl_line(P, f, "container", (idn.get("name") or "").split(".")[-1])
        line = line or 1
        comps[i] = {"id": i, "name": idn.get("name") or "", "qualified_name": idn.get("qualified_name") or "", "kind": "Class" if i in typelike else (p.get("kind") or ""),
                    "language": _norm_lang(idn.get("language", ""), idn.get("file_path", "")), "file": P.ctx.rel(f), "line": line, "line_end": None,
                    "loc": met.get("loc") or 0, "complexity": met.get("cyclomatic_complexity") or 0,
                    "layer": layer_of.get(i) or domain_of.get(i) or "", "summary": first_sentence((p.get("cognitive") or {}).get("intent", "")),
                    "ref": P.ref(f, line), "repo": P.ctx.repo_of(f), "extends": "", "is_endpoint": bool(p.get("is_endpoint")), "methods": []}
        if ls > 1 and idn.get("line_end") and line == ls and idn["line_end"] <= P.line_count(f):
            comps[i]["line_end"] = idn["line_end"]
        order.append(i)
    used: Dict[Tuple[str, str], set] = defaultdict(set)
    n_methods, dropped = 0, 0
    derived: Dict[Tuple[str, str], str] = {}
    for i in sorted((x for x in internal if is_method[x]), key=lambda x: (ident(pid[x]).get("file_path", ""), ident(pid[x]).get("line_start") or 0)):
        cid = container_of(i)
        if cid is None:  # the model lists the method but not its type (typically an interface): derive the type from the qualified name
            idn_ = ident(pid[i])
            f_ = P.find_file(idn_.get("file_path", ""), idn_.get("repository", ""))
            segs_ = (idn_.get("qualified_name") or "").split(".")
            if f_ is not None and len(segs_) >= 2:
                code_ = P.code(f_)
                km = re.search(r"\b(class|interface|enum|struct|record)\s+" + re.escape(segs_[-2]) + r"\b", code_)
                # a real type declaration gives a type; plain functions of a file (JS, Python, VB modules) give one module named after the file
                key = (P.ctx.rel(f_), ".".join(segs_[:-1]) if km else "")
                if key not in derived:
                    nm_ = segs_[-2] if km else Path(key[0]).stem
                    ln_ = line_of(code_, km.start()) if km else 1
                    did = f"derived:{key[0]}:{key[1]}"
                    comps[did] = {"id": did, "name": nm_, "qualified_name": key[1] or key[0], "kind": (km.group(1).capitalize() if km else "Module"),
                                  "language": _norm_lang(idn_.get("language", ""), idn_.get("file_path", "")), "file": key[0], "line": ln_, "line_end": None,
                                  "loc": 0, "complexity": 0, "layer": "", "summary": "", "ref": P.ref(f_, ln_), "repo": P.ctx.repo_of(f_), "extends": "",
                                  "is_endpoint": False, "methods": [], "derived": True}
                    order.append(did)
                    derived[key] = did
                    if km:
                        cont_qn.setdefault(key[1], did)
                    derived_fp[did] = idn_.get("file_path", "")
                cid = derived[key]
                container_cache[i] = cid
        c = comps.get(cid or "")
        if c is None:
            dropped += 1
            continue
        p = pid[i]
        idn = p.get("identity") or {}
        f = P.find_file(idn.get("file_path", ""), idn.get("repository", "")) or (P.ctx.root / c["file"])
        met = (p.get("structural") or {}).get("metrics") or {}
        nm = idn.get("name") or ""
        ln = find_decl_line(P, f, "method", nm, after=c["line"] if str(P.ctx.rel(f)) == c["file"] else 1, used=used[(P.ctx.rel(f), nm)])
        exact = ln is not None
        ln = ln or c["line"]
        loc = met.get("loc") or 0
        meth = {"name": nm, "params": _method_params(idn.get("qualified_name", ""), nm), "line": ln, "line_end": (min(ln + loc - 1, P.line_count(f)) if exact and loc else None),
                "loc": loc, "complexity": met.get("cyclomatic_complexity") or 0, "summary": first_sentence((p.get("cognitive") or {}).get("intent", "")),
                "ref": P.ref(f, ln), "endpoint": bool(p.get("is_endpoint")), "id": i, "exact": exact}
        c["methods"].append(meth)
        if not c["layer"] and (layer_of.get(i) or domain_of.get(i)):
            c["layer"] = layer_of.get(i) or domain_of.get(i)
        n_methods += 1
    by_file: Dict[str, List[dict]] = defaultdict(list)
    for c in comps.values():
        by_file[c["file"]].append(c)
    pseudo = {c["id"] for cs in by_file.values() for c in cs
              if not c["methods"] and c["qualified_name"] and any(d is not c and d["qualified_name"].startswith(c["qualified_name"] + ".") for d in cs)}
    for k in pseudo:  # namespace / package markers the model records as types: a part that only prefixes the real types of its file
        comps.pop(k, None)
    order = [i for i in order if i in comps]
    for c in comps.values():
        c["methods"].sort(key=lambda x: (x["line"], x["name"]))
        c["layer_source"] = "model" if c["layer"] else "inferred"
        c["layer"] = c["layer"] or infer_layer(c["name"], c["file"]) or "Unassigned"
    # edges between classes (calls aggregated from method calls) and inheritance
    edges: Dict[Tuple[str, str], dict] = {}
    for r in rels:
        t = r.get("type")
        if t not in ("CALLS", "USES", "DEPENDS_ON", "REFERENCE_TYPE", "EXTENDS", "INHERITS"):
            continue
        a, b = container_of(r.get("from", "")), container_of(r.get("to", ""))
        if t in ("EXTENDS", "INHERITS") and a in comps:
            tgt = pid.get(r.get("to", ""))
            nm = (ident(tgt).get("name") if tgt else None) or (r.get("properties") or {}).get("to_name") or ""
            if nm and not comps[a]["extends"]:
                comps[a]["extends"] = nm
            continue
        if not a or not b or a == b or a not in comps or b not in comps:
            continue
        e = edges.setdefault((a, b), {"from": comps[a]["name"], "to": comps[b]["name"], "from_id": a, "to_id": b, "calls": 0, "uses": 0, "ref": comps[a]["ref"]})
        e["calls" if t == "CALLS" else "uses"] += 1
    # external dependencies from the model (grouped by type)
    ext: Dict[Tuple[str, str], dict] = {}
    skipped_ext = 0
    for i in internal:
        raw = (pid[i].get("cognitive") or {}).get("external_dependencies")
        try:
            lst = json.loads(raw) if isinstance(raw, str) and raw.strip() else (raw if isinstance(raw, list) else [])
        except ValueError:
            lst = []
        c = comps.get(container_of(i) or "")
        if c is None:
            continue
        for d in lst if isinstance(lst, list) else []:
            if not isinstance(d, dict):
                continue
            typ = str(d.get("dependency_type") or "OTHER").upper()
            ident_ = str(d.get("endpoint_or_identifier") or d.get("called_entity") or "").strip()
            if not ident_:
                continue
            conf = d.get("confidence_score")
            if (isinstance(conf, (int, float)) and conf < 0.85) or HEDGE_RE.search(str(d.get("confidence_reason") or "")):
                skipped_ext += 1  # the model itself says "likely/inferred/common pattern": not evidence
                continue
            e = ext.setdefault((typ, ident_.lower()), {"type": typ, "entity": str(d.get("called_entity") or ident_)[:120], "identifier": ident_[:160], "used_by": [],
                                                         "purpose": first_sentence(str(d.get("purpose") or ""), 140), "ref": c["ref"], "count": 0})
            e["count"] += 1
            if c["name"] not in e["used_by"] and len(e["used_by"]) < 8:
                e["used_by"].append(c["name"])
    inbound = []
    for b in nodes.get("boundary_calls") or []:
        if isinstance(b, dict) and b.get("call_direction") == "inbound" and str(b.get("call_type", "")).upper() == "HTTP":
            refs = [comps.get(container_of(x) or "") for x in b.get("referring_component_ids") or []]
            refs = [c for c in refs if c]
            inbound.append({"method": (b.get("method_type") or "ANY").upper(), "path": b.get("endpoint_or_identifier") or "", "handler": refs[0]["name"] if refs else "",
                            "ref": refs[0]["ref"] if refs else "", "file": refs[0]["file"] if refs else "", "line": 0})
    return {"path": mcm_path, "parts": len(parts), "components": [comps[i] for i in order], "edges": list(edges.values()),
            "externals": sorted(ext.values(), key=lambda e: (e["type"], -e["count"], e["identifier"])), "inbound": inbound,
            "stats": {"merged_services": list(((m.get("metadata") or {}) if isinstance(m.get("metadata"), dict) else {}).get("merged_services") or []),
                      "parts": len(parts), "components": len(comps), "methods": n_methods, "methods_without_class": dropped, "external_dependencies_dropped_low_confidence": skipped_ext,
                      "assemblies": len(asms), "relationships": len(rels)}}


# --- regex fallback when there is no model
def _depth_fn(code: str):
    opens = [m.start() for m in re.finditer(r"\{", code)]
    closes = [m.start() for m in re.finditer(r"\}", code)]
    return lambda pos: bisect.bisect_left(opens, pos) - bisect.bisect_left(closes, pos)


_LAYER_RULES = ((r"controller|servlet|handler|route|resource|endpoint|presenter|view|page|form|filter|interceptor|middleware|listener|\.jsp$|\.cshtml$|\.aspx$", "Presentation Layer"),
                (r"service|ejb|bean|manager|usecase|use_case|facade|business|logic|workflow|processor", "Business Layer"),
                (r"util|helper|common|shared|tool", "Utility Layer"),
                (r"repositor|dao|mapper|persist|store|dal|data|entity|entities|model|dto|domain|schema|context", "Data Layer"),
                (r"config|setting|startup|bootstrap|\.xml$|\.config$", "Configuration Layer"))


def infer_layer(name: str, rel: str) -> str:
    """A layer from naming conventions (class name first, then the last folders of the path); used only where the model gives none."""
    folders = "/".join(rel.replace("\\", "/").split("/")[-4:-1]).lower()
    for text in (name.lower() + ("." + rel.rsplit(".", 1)[-1].lower() if "." in rel.split("/")[-1] and name.lower().endswith(("jsp", "xml", "aspx")) else ""), folders):
        for pat, lay in _LAYER_RULES:
            if re.search(pat, text):
                return lay
    return ""


_JAVA_METH = re.compile(r"^[ \t]*(?:@\w+(?:\([^)]*\))?[ \t]*)*((?:(?:public|protected|private|static|final|abstract|synchronized|native|default|internal|virtual|override|async|sealed|new|extern|unsafe)\s+)+)"
                        r"([\w<>\[\],.?&*]+(?:\s*<[^>]*>)?)\s+(\w+)\s*\(([^;{)]*)\)\s*(?:throws\s+[\w.,\s]+)?\s*(?:where [^{;]+)?([{;])", re.M)
_JAVA_IFACE_METH = re.compile(r"^[ \t]+([\w<>\[\],.?]+(?:\s*<[^>]*>)?)\s+(\w+)\s*\(([^;{)]*)\)\s*(?:throws\s+[\w.,\s]+)?;", re.M)
_CLASS_DECL = re.compile(r"^[ \t]*(?:@\w+(?:\([^)]*\))?\s*)*(?:(?:public|protected|private|internal|abstract|final|static|sealed|partial|export|default|data)\s+)*(class|interface|enum|struct|record|object)\s+(\w+)(?:\s*<[^>{]*>)?(?:\s*(?:extends|:|implements)\s*([\w.<>, ]+?))?\s*(?:where [^{]+)?\{", re.M)


def _loc(text: str) -> int:
    return sum(1 for ln in text.split("\n") if ln.strip())


def _complexity(body: str) -> int:
    return 1 + len(DECISION_RE.findall(body))


def source_components(P: Poly, skip_repos: Optional[set] = None, only_dirs: Optional[List[str]] = None) -> dict:
    comps: List[dict] = []
    skip_repos = skip_repos or set()

    def finish(c: dict) -> dict:
        c["layer_source"] = "inferred"
        c["layer"] = infer_layer(c["name"], c["file"]) or "Unassigned"
        c["methods"].sort(key=lambda x: (x["line"], x["name"]))
        return c
    for p in P.ctx.files:
        rel = P.ctx.rel(p)
        sfx = p.suffix.lower()
        if sfx not in (".java", ".kt", ".cs", ".vb", ".py", ".js", ".ts", ".mjs", ".go", ".bas", ".cls", ".frm", ".pas") or TEST_PATH_RE.search(rel) or P.ctx.repo_of(p) in skip_repos or "/node_modules/" in rel:
            continue
        if only_dirs is not None and not any(rel.startswith(d + "/") for d in only_dirs):
            continue
        if sfx in (".js", ".ts", ".mjs") and (p.name.endswith((".min.js", ".d.ts")) or "/public/" in rel or "/static/" in rel or "/dist/" in rel):
            continue
        text = P.text(p)
        if not text.strip():
            continue
        lang = LANG_BY_SUFFIX[sfx]
        if sfx in (".java", ".kt", ".cs") or (sfx in (".js", ".ts", ".mjs")):
            strcode = P.code(p, strings=True)
            depth = _depth_fn(strcode)
            classes = []
            for m in _CLASS_DECL.finditer(strcode):
                if depth(m.start()) > 0 and sfx in (".java", ".kt"):  # nested classes stay with their outer class
                    continue
                if sfx == ".cs" and depth(m.start()) > 1:
                    continue
                brace = m.end() - 1
                end = balanced(strcode, brace, "{", "}")
                end = end if end > 0 else len(strcode)
                classes.append((m, brace, end))
            for m, brace, end in classes:
                kindw, name = m.group(1), m.group(2)
                line = line_of(strcode, m.start(1))
                body = strcode[brace:end]
                c = {"id": f"s:{rel}:{name}", "name": name, "qualified_name": name, "kind": kindw.capitalize(), "language": lang, "file": rel, "line": line, "line_end": line_of(strcode, end),
                     "loc": _loc(text[brace:end]), "complexity": _complexity(body), "layer": "", "summary": "", "ref": P.ref(p, line), "repo": P.ctx.repo_of(p),
                     "extends": (m.group(3) or "").split(",")[0].strip().split("<")[0] if m.group(3) else "", "is_endpoint": False, "methods": [], "_body": body, "source": "regex"}
                base_depth = depth(brace) + 1
                if sfx in (".java", ".kt", ".cs"):
                    for mm in _JAVA_METH.finditer(strcode, brace, end):
                        if depth(mm.start()) != base_depth or mm.group(3) in ("if", "for", "while", "switch", "catch", "return", "new", "using", "lock"):
                            continue
                        mline = line_of(strcode, mm.start(3))
                        mbody = ""
                        if mm.group(5) == "{":
                            me = balanced(strcode, mm.end() - 1, "{", "}")
                            mbody = strcode[mm.end():me if me > 0 else end]
                        c["methods"].append({"name": mm.group(3), "params": [x.strip().split()[-2] if len(x.strip().split()) > 1 else x.strip() for x in split_top(mm.group(4))][:8] if mm.group(4).strip() else [],
                                             "line": mline, "line_end": mline + mbody.count("\n") if mbody else None, "loc": _loc(mbody) if mbody else 0, "complexity": _complexity(mbody) if mbody else 0,
                                             "summary": "", "ref": P.ref(p, mline), "endpoint": False})
                    if kindw == "interface":
                        for mm in _JAVA_IFACE_METH.finditer(strcode, brace, end):
                            if depth(mm.start()) == base_depth and not any(x["name"] == mm.group(2) for x in c["methods"]):
                                mline = line_of(strcode, mm.start(2))
                                c["methods"].append({"name": mm.group(2), "params": [], "line": mline, "line_end": None, "loc": 0, "complexity": 0, "summary": "", "ref": P.ref(p, mline), "endpoint": False})
                else:
                    for mm in re.finditer(r"^[ \t]+(?:static\s+)?(?:async\s+)?(?:get\s+|set\s+)?(\w+)\s*\(([^)]*)\)\s*(?::\s*[\w<>\[\]|, ]+)?\s*\{", strcode[brace:end], re.M):
                        if mm.group(1) in ("if", "for", "while", "switch", "catch", "function", "return"):
                            continue
                        pos = brace + mm.start()
                        if depth(pos) != base_depth:
                            continue
                        mline = line_of(strcode, brace + mm.start(1))
                        me = balanced(strcode, brace + mm.end() - 1, "{", "}")
                        mbody = strcode[brace + mm.end():me if me > 0 else end]
                        c["methods"].append({"name": mm.group(1), "params": [x.strip().split(":")[0].strip() for x in split_top(mm.group(2))][:8], "line": mline,
                                             "line_end": mline + mbody.count("\n"), "loc": _loc(mbody), "complexity": _complexity(mbody), "summary": "", "ref": P.ref(p, mline), "endpoint": False})
                comps.append(finish(c))
            if sfx in (".js", ".ts", ".mjs"):
                fns = []
                for mm in re.finditer(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s+(\w+)\s*\(([^)]*)\)|^(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:function\b[^(]*\(([^)]*)\)|\(([^)]*)\)\s*=>|(\w+)\s*=>)", strcode, re.M):
                    if depth(mm.start()) != 0:
                        continue
                    nm = mm.group(1) or mm.group(3)
                    ln = line_of(strcode, mm.start())
                    fns.append({"name": nm, "params": [x.strip().split(":")[0].split("=")[0].strip() for x in split_top(mm.group(2) or mm.group(4) or mm.group(5) or "")][:8], "line": ln, "line_end": None,
                                "loc": 0, "complexity": 0, "summary": "", "ref": P.ref(p, ln), "endpoint": False})
                if fns and not classes:
                    comps.append(finish({"id": f"s:{rel}", "name": Path(rel).with_suffix("").as_posix().split("/")[-1], "qualified_name": rel, "kind": "Module", "language": lang, "file": rel, "line": 1, "line_end": None,
                                         "loc": _loc(text), "complexity": 0, "layer": "", "summary": "", "ref": P.ref(p, 1), "repo": P.ctx.repo_of(p), "extends": "", "is_endpoint": False,
                                         "methods": fns, "_body": strcode, "source": "regex"}))
        elif sfx == ".vb":
            code = P.code(p, strings=True)
            for m in re.finditer(r"(?im)^[ \t]*(?:(?:Public|Private|Friend|Partial|MustInherit|NotInheritable)\s+)*(Class|Module|Structure|Interface)\s+(\w+)\b", code):
                endm = re.search(r"(?im)^[ \t]*End\s+(?:Class|Module|Structure|Interface)\b", code[m.end():])
                end = m.end() + (endm.start() if endm else len(code) - m.end())
                body = code[m.end():end]
                inh = re.search(r"(?im)^\s*Inherits\s+([\w.]+)", body)
                line = line_of(code, m.start(1))
                c = {"id": f"s:{rel}:{m.group(2)}", "name": m.group(2), "qualified_name": m.group(2), "kind": m.group(1).capitalize(), "language": lang, "file": rel, "line": line, "line_end": line_of(code, end),
                     "loc": _loc(text[m.end():end]), "complexity": _complexity(body), "layer": "", "summary": "", "ref": P.ref(p, line), "repo": P.ctx.repo_of(p),
                     "extends": inh.group(1) if inh else "", "is_endpoint": False, "methods": [], "_body": body, "source": "regex"}
                for mm in re.finditer(r"(?im)^[ \t]*(?:(?:Public|Private|Protected|Friend|Shared|Overrides|Overridable|Overloads|Async|MustOverride)\s+)*(Sub|Function)\s+(\w+)\s*(?:\(([^)]*)\))?", body):
                    ln = line_of(code, m.end() + mm.start(2))
                    em = re.search(r"(?im)^[ \t]*End\s+" + mm.group(1), body[mm.end():])
                    mbody = body[mm.end():mm.end() + em.start()] if em else ""
                    c["methods"].append({"name": mm.group(2), "params": [x.strip().split()[1] if len(x.strip().split()) > 1 else x.strip() for x in split_top(mm.group(3) or "")][:8], "line": ln,
                                         "line_end": ln + mbody.count("\n") + 1 if em else None, "loc": _loc(mbody), "complexity": _complexity(mbody), "summary": "", "ref": P.ref(p, ln), "endpoint": False})
                comps.append(finish(c))
        elif sfx == ".py":
            code = P.code(p, strings=True)
            lines = code.split("\n")
            heads = [(i + 1, len(ln) - len(ln.lstrip()), re.match(r"^\s*(class|def|async def)\s+(\w+)\s*(?:\(([^)]*)\))?", ln)) for i, ln in enumerate(lines)]
            heads = [(n, ind, m) for n, ind, m in heads if m]

            def block_end(idx: int) -> int:
                n0, ind0, _ = heads[idx]
                for j in range(n0, len(lines)):
                    if lines[j].strip() and (len(lines[j]) - len(lines[j].lstrip())) <= ind0 and not lines[j].lstrip().startswith(("@", ")", "]", "}")):
                        return j
                return len(lines)
            mod = {"id": f"s:{rel}", "name": Path(rel).stem, "qualified_name": rel, "kind": "Module", "language": lang, "file": rel, "line": 1, "line_end": None, "loc": _loc(text),
                   "complexity": 0, "layer": "", "summary": "", "ref": P.ref(p, 1), "repo": P.ctx.repo_of(p), "extends": "", "is_endpoint": False, "methods": [], "_body": code, "source": "regex"}
            for idx, (n, ind, m) in enumerate(heads):
                if m.group(1) == "class" and ind == 0:
                    end = block_end(idx)
                    body = "\n".join(lines[n:end])
                    c = {"id": f"s:{rel}:{m.group(2)}", "name": m.group(2), "qualified_name": m.group(2), "kind": "Class", "language": lang, "file": rel, "line": n, "line_end": end,
                         "loc": _loc(body), "complexity": _complexity(body), "layer": "", "summary": "", "ref": P.ref(p, n), "repo": P.ctx.repo_of(p),
                         "extends": (m.group(3) or "").split(",")[0].strip(), "is_endpoint": False, "methods": [], "_body": body, "source": "regex"}
                    for jdx in range(idx + 1, len(heads)):
                        n2, ind2, m2 = heads[jdx]
                        if n2 > end:
                            break
                        if m2.group(1) != "class" and ind2 > 0 and n2 <= end:
                            e2 = block_end(jdx)
                            mb = "\n".join(lines[n2:e2])
                            c["methods"].append({"name": m2.group(2), "params": [x.strip().split(":")[0].split("=")[0].strip() for x in split_top(m2.group(3) or "")][:8], "line": n2, "line_end": e2,
                                                 "loc": _loc(mb), "complexity": _complexity(mb), "summary": "", "ref": P.ref(p, n2), "endpoint": False})
                    comps.append(finish(c))
                elif m.group(1) != "class" and ind == 0:
                    e2 = block_end(idx)
                    mb = "\n".join(lines[n:e2])
                    mod["methods"].append({"name": m.group(2), "params": [x.strip().split(":")[0].split("=")[0].strip() for x in split_top(m.group(3) or "")][:8], "line": n, "line_end": e2,
                                           "loc": _loc(mb), "complexity": _complexity(mb), "summary": "", "ref": P.ref(p, n), "endpoint": False})
            if mod["methods"]:
                comps.append(finish(mod))
        elif sfx in (".bas", ".cls", ".frm"):  # VB6: one module, class or form per file
            code = P.code(p, strings=True)
            nm = re.search(r'(?im)^Attribute\s+VB_Name\s*=\s*"(\w+)"', P.text(p))
            name = nm.group(1) if nm else p.stem
            c = {"id": f"s:{rel}", "name": name, "qualified_name": name, "kind": {".bas": "Module", ".cls": "Class", ".frm": "Form"}[sfx], "language": "VB6", "file": rel, "line": 1,
                 "line_end": None, "loc": _loc(text), "complexity": _complexity(code), "layer": "", "summary": "", "ref": P.ref(p, 1), "repo": P.ctx.repo_of(p),
                 "extends": "", "is_endpoint": False, "methods": [], "source": "regex"}
            for mm in re.finditer(r"(?im)^[ \t]*(?:(?:Public|Private|Friend|Static)\s+)*(Sub|Function|Property\s+(?:Get|Let|Set))\s+(\w+)\s*(?:\(([^)]*)\))?", code):
                ln = line_of(code, mm.start(2))
                em = re.search(r"(?im)^[ \t]*End\s+(?:Sub|Function|Property)\b", code[mm.end():])
                mbody = code[mm.end():mm.end() + em.start()] if em else ""
                c["methods"].append({"name": mm.group(2), "params": [x.strip().split()[-3] if len(x.strip().split()) >= 3 else x.strip() for x in split_top(mm.group(3) or "")][:8], "line": ln,
                                     "line_end": ln + mbody.count("\n") + 1 if em else None, "loc": _loc(mbody), "complexity": _complexity(mbody), "summary": "", "ref": P.ref(p, ln), "endpoint": False})
            if c["methods"] or c["loc"]:
                c["_body"] = code
                comps.append(finish(c))
        elif sfx == ".pas":  # Delphi: classes declared as TName = class, methods implemented as TName.Method
            code = P.code(p, strings=True)
            unit = re.search(r"(?im)^\s*unit\s+([\w.]+)\s*;", code)
            cls = {}
            for m in re.finditer(r"(?im)^\s*(T\w+)\s*=\s*class\b(?:\s*\(([\w., ]+)\))?", code):
                cls[m.group(1)] = {"id": f"s:{rel}:{m.group(1)}", "name": m.group(1), "qualified_name": m.group(1), "kind": "Class", "language": "Delphi", "file": rel,
                                   "line": line_of(code, m.start(1)), "line_end": None, "loc": 0, "complexity": 0, "layer": "", "summary": "", "ref": P.ref(p, line_of(code, m.start(1))),
                                   "repo": P.ctx.repo_of(p), "extends": (m.group(2) or "").split(",")[0].strip(), "is_endpoint": False, "methods": [], "source": "regex", "_body": ""}
            free = []
            for m in re.finditer(r"(?im)^\s*(?:class\s+)?(procedure|function|constructor|destructor)\s+(?:(T\w+)\.)?(\w+)\s*(?:\(([^)]*)\))?", code):
                if m.group(2) is None and m.start() < (code.lower().find("implementation") if "implementation" in code.lower() else 0):
                    continue  # interface-section declarations are not implementations
                ln = line_of(code, m.start(3))
                em = re.search(r"(?im)^\s*end\s*;", code[m.end():])
                mbody = code[m.end():m.end() + em.start()] if em else ""
                d = {"name": m.group(3), "params": [x.strip().split(":")[0].replace("const ", "").replace("var ", "").strip() for x in split_top(m.group(4) or "", ";")][:8], "line": ln,
                     "line_end": ln + mbody.count("\n") + 1 if em else None, "loc": _loc(mbody), "complexity": _complexity(mbody), "summary": "", "ref": P.ref(p, ln), "endpoint": False}
                if m.group(2) in cls:
                    cls[m.group(2)]["methods"].append(d)
                    cls[m.group(2)]["loc"] += d["loc"]
                elif m.group(2) is None:
                    free.append(d)
            for c in cls.values():
                comps.append(finish(c))
            if free:
                comps.append(finish({"id": f"s:{rel}", "name": unit.group(1) if unit else p.stem, "qualified_name": rel, "kind": "Module", "language": "Delphi", "file": rel, "line": 1, "line_end": None,
                                     "loc": _loc(text), "complexity": 0, "layer": "", "summary": "", "ref": P.ref(p, 1), "repo": P.ctx.repo_of(p), "extends": "", "is_endpoint": False,
                                     "methods": free, "_body": "", "source": "regex"}))
        elif sfx == ".go":
            code = P.code(p, strings=True)
            types = {m.group(1): m for m in re.finditer(r"^type\s+(\w+)\s+(?:struct|interface)\b", code, re.M)}
            by_type: Dict[str, List[dict]] = defaultdict(list)
            pkgfns = []
            for m in re.finditer(r"^func\s+(?:\(\s*\w*\s*\*?\s*(\w+)\s*\)\s*)?(\w+)\s*\(([^)]*)\)", code, re.M):
                ln = line_of(code, m.start())
                e = balanced(code, code.find("{", m.end()), "{", "}") if code.find("{", m.end()) > 0 else -1
                mb = code[m.end():e] if e > 0 else ""
                d = {"name": m.group(2), "params": [x.strip().split()[0] for x in split_top(m.group(3)) if x.strip()][:8], "line": ln, "line_end": ln + mb.count("\n") + 1, "loc": _loc(mb),
                     "complexity": _complexity(mb), "summary": "", "ref": P.ref(p, ln), "endpoint": False}
                (by_type[m.group(1)] if m.group(1) else pkgfns).append(d)
            for nm, tm in types.items():
                ln = line_of(code, tm.start())
                comps.append(finish({"id": f"s:{rel}:{nm}", "name": nm, "qualified_name": nm, "kind": "Struct", "language": lang, "file": rel, "line": ln, "line_end": None, "loc": 0, "complexity": 0,
                                     "layer": "", "summary": "", "ref": P.ref(p, ln), "repo": P.ctx.repo_of(p), "extends": "", "is_endpoint": False, "methods": by_type.get(nm, []), "_body": "", "source": "regex"}))
            if pkgfns:
                comps.append(finish({"id": f"s:{rel}", "name": p.stem, "qualified_name": rel, "kind": "Module", "language": lang, "file": rel, "line": 1, "line_end": None, "loc": _loc(text), "complexity": 0,
                                     "layer": "", "summary": "", "ref": P.ref(p, 1), "repo": P.ctx.repo_of(p), "extends": "", "is_endpoint": False, "methods": pkgfns, "_body": "", "source": "regex"}))
    # class-to-class "uses" edges from type names appearing in bodies
    names: Dict[str, List[dict]] = defaultdict(list)
    for c in comps:
        names[c["name"]].append(c)
    edges: Dict[Tuple[str, str], dict] = {}
    for c in comps:
        words_ = set(re.findall(r"\b[A-Z]\w{2,}\b", c.get("_body", "")))
        for w in words_:
            cands = [t for t in names.get(w, []) if t is not c]
            if len(cands) > 1:  # same simple name in several modules: keep only the one in the same module, never guess
                root = "/".join(c["file"].split("/")[:2])
                cands = [t for t in cands if "/".join(t["file"].split("/")[:2]) == root]
                if len(cands) != 1:
                    continue
            for t in cands:
                e = edges.setdefault((c["id"], t["id"]), {"from": c["name"], "to": t["name"], "from_id": c["id"], "to_id": t["id"], "calls": 0, "uses": 0, "ref": c["ref"]})
                e["uses"] += 1
    for c in comps:
        c.pop("_body", None)
    return {"path": "", "parts": 0, "components": comps, "edges": list(edges.values()), "externals": [], "inbound": [], "stats": {"components": len(comps), "methods": sum(len(c["methods"]) for c in comps)}}


def link_route_methods(comps: List[dict], endpoints: List[dict]) -> int:
    """The model names anonymous route handlers router_<verb>_<path>; point them at the route statement that declares them."""
    norm = lambda x: re.sub(r"[^a-z0-9]+", "_", x.lower()).strip("_")
    n = 0
    for c in comps:
        for m in c["methods"]:
            mm = re.match(r"^(?:router|app|route|r)_(get|post|put|delete|patch|all|head|options)_(.+)$", m["name"])
            if not mm or m.get("exact", True):
                continue
            want = norm(mm.group(2))
            for e in endpoints:
                if e["file"] == c["file"] and (e["method"].lower() == mm.group(1) or mm.group(1) == "all") and (norm(e["path"]) == want or norm(e["path"]).endswith("_" + want)) and e["line"]:
                    m["line"], m["ref"], m["endpoint"] = e["line"], e["ref"], True
                    n += 1
                    break
    return n


def php_to_components(P: Poly, classes: List[dict], skip_repos: set) -> List[dict]:
    out = []
    for c in classes:
        if c.get("repo") in skip_repos or TEST_PATH_RE.search(c["ref"]):
            continue
        out.append({"id": f"s:{c['ref']}", "name": c["name"], "qualified_name": (c["ns"] + "\\" if c.get("ns") else "") + c["name"], "kind": c["kind"].capitalize(), "language": "PHP",
                    "file": c["ref"].split(":")[0], "line": int(c["ref"].split(":")[1]) if ":" in c["ref"] else 1, "line_end": None, "loc": c["lines"], "complexity": 0,
                    "layer": infer_layer(c["name"], c["ref"]) or "Unassigned", "layer_source": "inferred", "summary": "", "ref": c["ref"], "repo": c.get("repo", ""), "extends": c.get("extends") or "", "is_endpoint": False,
                    "methods": [{"name": m["name"], "params": [], "line": m["line"], "line_end": None, "loc": 0, "complexity": 0, "summary": "", "ref": f"{c['ref'].split(':')[0]}:{m['line']}", "endpoint": False}
                                for m in c["methods"] if m.get("vis") == "public"], "source": "regex"})
    return out


# ----------------------------------------------------------------------------------------------- polyglot: assembly
SERVICE_TEST_DIR_RE = re.compile(r"(?i)(?:^|[/._-])(?:unit|integration|e2e|functional|acceptance)?[._-]?(?:tests?|specs?)(?:$|[/._-])")


CODE_EXTS = (".java", ".kt", ".cs", ".vb", ".py", ".js", ".ts", ".tsx", ".jsx", ".mjs", ".go", ".php", ".rb", ".pas", ".bas", ".cls", ".frm")


def test_files_by_folder(P: Poly, stacks: List[dict]) -> Dict[str, dict]:
    """Test source files per build-manifest folder (the component inventory leaves tests out, so without this the
    briefs show only the few tests a scanner labels as tests and collectors conclude those are all of them)."""
    dirs = sorted({s.get("dir") or "." for s in stacks}, key=lambda d: -len(d))
    out: Dict[str, dict] = {}
    for p in P.ctx.files:
        rel = P.ctx.rel(p)
        if p.suffix.lower() not in CODE_EXTS or "/node_modules/" in rel or not TEST_PATH_RE.search(rel):
            continue
        d = next((x for x in dirs if x != "." and (rel == x or rel.startswith(x + "/"))), ".")
        e = out.setdefault(d, {"files": 0, "examples": []})
        e["files"] += 1
        if len(e["examples"]) < 3:
            e["examples"].append(rel)
    return dict(sorted(out.items()))


_ENUM_BRACE = re.compile(r"\benum\s+(?:class\s+)?([A-Z]\w*)(?:\s*:\s*[\w.]+)?\s*\{([^{}]*?)(?:;|\})", re.S)   # Java, C#, TS, Kotlin
_ENUM_VB = re.compile(r"(?ims)^\s*(?:Public\s+|Friend\s+|Private\s+)?Enum\s+(\w+)[^\n]*\n(.*?)^\s*End\s+Enum")
_ENUM_PY = re.compile(r"(?m)^class\s+(\w+)\((?:[\w.]*Enum|str,\s*[\w.]*Enum|int,\s*[\w.]*Enum)\):\s*\n((?:[ \t]+.*\n?)+)")


def detect_enums(P: Poly) -> List[dict]:
    """Enumerations with their members, read from the source (collectors otherwise guess the member list)."""
    out: List[dict] = []
    for p in P.ctx.files:
        rel = P.ctx.rel(p)
        sfx = p.suffix.lower()
        if sfx not in (".java", ".kt", ".cs", ".ts", ".tsx", ".vb", ".py") or "/node_modules/" in rel or TEST_PATH_RE.search(rel):
            continue
        text = P.text(p)
        if "enum" not in text.lower():
            continue
        found = []
        if sfx == ".vb":
            for m in _ENUM_VB.finditer(text):
                found.append((m.group(1), [x.split("=")[0].strip() for x in m.group(2).splitlines() if re.match(r"^\s*[A-Za-z_]\w*\s*(=|$)", x)], m.start()))
        elif sfx == ".py":
            for m in _ENUM_PY.finditer(text):
                found.append((m.group(1), re.findall(r"(?m)^[ \t]+([A-Z_][A-Z0-9_]*)\s*=", m.group(2)), m.start()))
        else:
            for m in _ENUM_BRACE.finditer(text):
                body = re.sub(r"//[^\n]*|/\*.*?\*/", "", m.group(2), flags=re.S)
                body = re.sub(r"\([^()]*\)|@\w+|\[[^\]]*\]", "", body)
                names = [re.split(r"[\s=(]", x.strip())[0] for x in body.split(",")]
                found.append((m.group(1), [n for n in names if re.fullmatch(r"[A-Za-z_]\w*", n)], m.start()))
        for name, members, pos in found:
            if members:
                line = text.count("\n", 0, pos) + 1
                out.append({"name": name, "members": members[:40], "count": len(members), "file": rel, "ref": P.ref(p, line)})
    return sorted(out, key=lambda e: (e["file"], e["name"]))


def unmodelled_service_dirs(P: Poly, comps: List[dict]) -> List[str]:
    """Folders holding a build manifest (a service or module) with no component under them, outermost only."""
    dirs = sorted({s["dir"] for s in detect_stacks(P) if s.get("dir") not in (None, "", ".") and not SERVICE_TEST_DIR_RE.search(s["dir"])},
                  key=lambda d: (d.count("/"), d))
    have = [c.get("file") or "" for c in comps]
    out: List[str] = []
    for d in dirs:
        if any(d.startswith(o + "/") for o in out) or any(f.startswith(d + "/") for f in have):
            continue
        out.append(d)
    return out


def polyglot(ctx: Ctx, classes: List[dict], laravel: List[dict], mcm: Optional[str] = None) -> dict:
    P = Poly(ctx)
    laravel_repos = {a["repo"] for a in laravel}
    out: dict = {"mcm": None, "components": [], "edges": [], "externals": [], "layers": {}}
    comp = mcm_components(P, mcm) if mcm else None
    if comp and not comp["components"]:  # an empty or unusable model: read the source instead
        comp = None
    if comp:
        out["mcm"] = dict(comp["stats"], path=str(mcm))
        # a service the model leaves out (not scanned, or the scan wrote another service's copy under its name):
        # read that service's source, so every deployable has components
        # only for a joined microservices model: a whole-application model leaves folders out on purpose
        missing = unmodelled_service_dirs(P, comp["components"]) if comp["stats"].get("merged_services") else []
        if missing:
            extra = source_components(P, laravel_repos, only_dirs=missing)
            comp["components"] += extra["components"]
            comp["edges"] += extra["edges"]
            out["mcm"]["services_from_source"] = [d for d in missing if any(c["file"].startswith(d + "/") for c in extra["components"])]
    else:
        comp = source_components(P, laravel_repos)
        comp["components"] += php_to_components(P, classes, laravel_repos)
        out["mcm"] = None
    if laravel_repos:  # the Laravel adapter already inventories the PHP classes of its applications
        comp["components"] = [c for c in comp["components"] if not (c["repo"] in laravel_repos and c["language"] == "PHP")]
        keep = {c["id"] for c in comp["components"]}
        comp["edges"] = [e for e in comp["edges"] if e["from_id"] in keep and e["to_id"] in keep]
    out["components"], out["edges"], out["externals"] = comp["components"], comp["edges"], comp["externals"]
    out["component_source"] = "mcm" if out["mcm"] else "regex"
    layers: Dict[str, int] = Counter(c["layer"] for c in out["components"])
    out["layers"] = dict(layers.most_common())
    out["endpoints"] = detect_endpoints(P, laravel_repos)
    link_route_methods(out["components"], out["endpoints"])
    if not out["endpoints"] and comp.get("inbound"):
        for e in comp["inbound"]:
            if e["path"].startswith("/") and e["ref"]:
                e = dict(e, framework="scanner boundary call", source="mcm")
                out["endpoints"].append(e)
    out["schema"] = detect_schema(P)
    out["config"] = detect_config(P)
    out["env_refs"] = detect_env_refs(P)
    out["stacks"] = detect_stacks(P)
    out["tests"] = test_files_by_folder(P, out["stacks"])
    out["enums"] = detect_enums(P)
    out["libraries"] = detect_libraries(P)
    return out


# ----------------------------------------------------------------------------------------------- lifecycle, front-end libraries, external assets, backup
# Support dates of runtimes and frameworks, from endoflife.date (and the vendors' own pages) as of LIFECYCLE_AS_OF.
# A cycle is (release line, end of active support, end of life). A date is "YYYY-MM-DD" or "YYYY-MM" (the month's
# last day counts); True = ended, date not recorded; None = not ended or not announced. Only dates known for sure are
# listed: a release line that is missing gets "unknown", and a release older than every listed line is end of life.
LIFECYCLE_AS_OF = "2026-12-15"
LIFECYCLE_SOURCE = "endoflife.date"
LIFECYCLE: Dict[str, dict] = {
    "PHP": {"cycles": [("5.6", True, "2018-12-31"), ("7.0", True, "2019-01-10"), ("7.1", True, "2019-12-01"), ("7.2", True, "2020-11-30"),
                       ("7.3", True, "2021-12-06"), ("7.4", True, "2022-11-28"), ("8.0", True, "2023-11-26"), ("8.1", True, "2025-12-31"),
                       ("8.2", "2024-12-31", "2026-12-31"), ("8.3", "2025-12-31", "2027-12-31"), ("8.4", "2026-12-31", "2028-12-31"),
                       ("8.5", "2027-12-31", "2029-12-31")]},
    "Laravel": {"cycles": [("6", "2022-01-25", "2022-09-06"), ("7", True, "2021-03-03"), ("8", True, "2023-01-24"), ("9", True, "2024-02-06"),
                           ("10", True, "2025-02-04"), ("11", True, "2026-03-12"), ("12", "2026-08-13", "2027-02-24")]},
    "Symfony": {"cycles": [("3.4", True, "2021-11"), ("4.0", True, True), ("4.1", True, True), ("4.2", True, True), ("4.3", True, True),
                           ("4.4", True, "2023-11"), ("5.0", True, True), ("5.1", True, True), ("5.2", True, True), ("5.3", True, True),
                           ("6.0", True, True), ("6.1", True, True), ("6.2", True, True), ("6.3", True, True), ("6.4", "2026-11", "2027-11"),
                           ("7.0", True, True), ("7.1", True, True), ("7.2", True, True), ("7.3", True, True), ("7.4", "2028-11", "2029-11"),
                           ("8.0", True, True)]},
    # Java: the first date is the end of Oracle Premier Support; free OpenJDK builds and extended support vary by vendor
    "Java": {"note": "vendor support varies: Oracle Premier Support ended on the first date; Temurin, Red Hat, Azul, Amazon and Oracle Extended Support run longer",
             "cycles": [("6", True, True), ("7", True, True), ("8", "2022-03", None), ("9", True, True), ("10", True, True), ("11", "2023-09", None),
                        ("12", True, True), ("13", True, True), ("14", True, True), ("15", True, True), ("16", True, True), ("17", "2026-09", None),
                        ("18", True, True), ("19", True, True), ("20", True, True), ("21", "2028-09", None), ("22", True, True), ("23", True, True),
                        ("24", True, True)]},
    "Spring Boot": {"note": "dates are the end of open-source support; commercial support runs longer",
                    "cycles": [("1", True, True), ("2.0", True, True), ("2.1", True, True), ("2.2", True, True), ("2.3", True, True), ("2.4", True, True),
                               ("2.5", True, True), ("2.6", True, True), ("2.7", True, True), ("3.0", True, True), ("3.1", True, True), ("3.2", True, True),
                               ("3.3", True, True), ("3.4", True, True)]},
    "Spring Framework": {"note": "dates are the end of open-source support; commercial support runs longer",
                         "cycles": [("3", True, True), ("4.0", True, True), ("4.1", True, True), ("4.2", True, True), ("4.3", True, "2020-12-31"),
                                    ("5.0", True, True), ("5.1", True, True), ("5.2", True, True), ("5.3", True, "2024-08-31"), ("6.0", True, "2024-08-31"),
                                    ("6.1", True, True)]},
    ".NET Framework": {"note": "4.6.2 and later are supported as a component of Windows",
                       "cycles": [("1.0", True, True), ("1.1", True, True), ("2.0", True, True), ("3.0", True, True), ("3.5", None, "2029-01-09"),
                                  ("4.0", True, "2016-01-12"), ("4.5", True, "2016-01-12"), ("4.5.1", True, "2016-01-12"), ("4.5.2", True, "2022-04-26"),
                                  ("4.6", True, "2022-04-26"), ("4.6.1", True, "2022-04-26"), ("4.6.2", None, None), ("4.7", None, None),
                                  ("4.7.1", None, None), ("4.7.2", None, None), ("4.8", None, None), ("4.8.1", None, None)]},
    ".NET": {"cycles": [("1.0", True, "2019-06-27"), ("1.1", True, "2019-06-27"), ("2.0", True, "2018-10-01"), ("2.1", True, "2021-08-21"),
                        ("2.2", True, "2019-12-23"), ("3.0", True, "2020-03-03"), ("3.1", True, "2022-12-13"), ("5.0", True, "2022-05-10"),
                        ("6.0", True, "2024-11-12"), ("7.0", True, "2024-05-14"), ("8.0", None, "2026-11-10"), ("9.0", None, "2026-11-10"),
                        ("10.0", None, "2028-11-14")]},
    "Node.js": {"cycles": [("10", True, "2021-04-30"), ("11", True, True), ("12", True, "2022-04-30"), ("13", True, True), ("14", True, "2023-04-30"),
                           ("15", True, True), ("16", True, "2023-09-11"), ("17", True, True), ("18", True, "2025-04-30"), ("19", True, True),
                           ("20", True, "2026-04-30"), ("21", True, True), ("22", "2025-10-21", "2027-04-30"), ("23", True, True),
                           ("24", "2026-10-20", "2028-04-30"), ("25", True, True)]},
    "Python": {"cycles": [("2.7", True, "2020-01-01"), ("3.0", True, True), ("3.1", True, True), ("3.2", True, True), ("3.3", True, True),
                          ("3.4", True, True), ("3.5", True, True), ("3.6", True, "2021-12-23"), ("3.7", True, "2023-06-27"), ("3.8", True, "2024-10-07"),
                          ("3.9", True, "2025-10"), ("3.10", True, "2026-10"), ("3.11", True, "2027-10"), ("3.12", True, "2028-10"),
                          ("3.13", "2026-10", "2029-10"), ("3.14", "2027-10", "2030-10")]},
    "Django": {"cycles": [("1.11", True, "2020-04"), ("2.0", True, True), ("2.1", True, True), ("2.2", True, "2022-04"), ("3.0", True, True),
                          ("3.1", True, True), ("3.2", True, "2024-04"), ("4.0", True, True), ("4.1", True, True), ("4.2", True, "2026-04"),
                          ("5.0", True, True), ("5.1", True, True), ("5.2", "2025-12", "2028-04"), ("6.0", "2026-08", "2027-04")]},
    "Flask": {"note": "only the newest feature release receives fixes", "cycles": [("0", True, True), ("1", True, True), ("2", True, True)]},
    "Angular": {"cycles": [(str(v), True, True) for v in (2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19)]
                + [("20", True, "2026-11"), ("21", "2026-05", "2027-05")]},
    "AngularJS": {"cycles": [("1", True, "2021-12-31")]},
    "React": {"note": "React publishes no support dates; only the newest major receives fixes",
              "cycles": [("0", True, True), ("15", True, True), ("16", True, True), ("17", True, True)]},
    "Vue": {"cycles": [("1", True, True), ("2", True, "2023-12-31"), ("3", None, None)]},
    "jQuery": {"cycles": [("1", True, True), ("2", True, True)]},
    "Bootstrap": {"cycles": [("2", True, True), ("3", True, "2019-07-24"), ("4", True, "2023-01-01")]},
}
LIFECYCLE["ASP.NET Core"] = dict(LIFECYCLE[".NET"], note="follows the .NET release it runs on")


def ver_tuple(v: str) -> Tuple[int, ...]:
    m = re.search(r"(\d+(?:\.\d+){0,3})", str(v or "").lstrip("vV"))
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def _end_of(d) -> Optional[_dtm.date]:
    """'2026-12-31' or '2026-12' (the month's last day) as a date; None for anything else."""
    m = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", str(d or ""))
    if not m:
        return None
    y, mo = int(m.group(1)), int(m.group(2))
    return _dtm.date(y, mo, int(m.group(3)) if m.group(3) else calendar.monthrange(y, mo)[1])


def support_status(product: str, version: str, today=None) -> Optional[dict]:
    """Support status of a release on `today`: supported, security-only, end of life or unknown (None: product not tracked)."""
    entry = LIFECYCLE.get(product)
    if not entry:
        return None
    today = today or _dtm.date.today()
    vt = ver_tuple(version)
    if product == "Java" and vt[:1] == (1,) and len(vt) > 1:   # 1.8 = Java 8
        vt = vt[1:]
    if not vt:
        return {"cycle": "", "status": "unknown", "since": None, "until": None, "note": "no version declared"}
    cycles = entry["cycles"]
    best = None
    for cand in (vt, vt + (0,)):
        for c in cycles:
            ct = ver_tuple(c[0])
            if cand[:len(ct)] == ct and (best is None or len(ct) > len(ver_tuple(best[0]))):
                best = c
        if best:
            break
    note = entry.get("note", "")
    if best is None:
        if vt < min(ver_tuple(c[0]) for c in cycles):
            return {"cycle": ".".join(map(str, vt[:2])), "status": "end of life", "since": None, "until": None,
                    "note": "older than every release line still tracked"}
        return {"cycle": ".".join(map(str, vt[:2])), "status": "unknown", "since": None, "until": None, "note": "release line not in the lifecycle table"}
    cycle, support, eol = best
    if eol is True or (_end_of(eol) and today > _end_of(eol)):
        return {"cycle": cycle, "status": "end of life", "since": eol if eol is not True else None, "until": None, "note": note}
    if support is True or (_end_of(support) and today > _end_of(support)):
        return {"cycle": cycle, "status": "security-only", "since": support if support is not True else None,
                "until": eol if isinstance(eol, str) else None, "note": note}
    return {"cycle": cycle, "status": "supported", "since": None, "until": support if isinstance(support, str) else (eol if isinstance(eol, str) else None),
            "note": note}


_LC_RUNTIME = ((r"^PHP\s+(.+)$", "PHP"), (r"^Java\s+(.+)$", "Java"), (r"^Node\s+(.+)$", "Node.js"), (r"^Python\s+(.+)$", "Python"),
               (r"^\.NET Framework\s+(.+)$", ".NET Framework"), (r"^\.NET Core\s+(.+)$", ".NET"), (r"^\.NET\s+(\d.*)$", ".NET"))
_LC_FRAMEWORK = (("Laravel", "Laravel"), ("Symfony", "Symfony"), ("Spring Boot", "Spring Boot"), ("Spring Framework", "Spring Framework"),
                 ("Django", "Django"), ("Flask", "Flask"), ("Angular", "Angular"), ("Vue", "Vue"), ("React", "React"))
_LC_DEPS = ((r"^laravel/framework$", "Laravel"), (r"^symfony/(?:framework-bundle|http-kernel)$", "Symfony"),
            (r"^org\.springframework\.boot:", "Spring Boot"), (r"^org\.springframework:spring-(?:core|context|web|webmvc|beans)$", "Spring Framework"),
            (r"^(?i:django)$", "Django"), (r"^(?i:flask)$", "Flask"), (r"^@angular/core$", "Angular"), (r"^angular$", "AngularJS"),
            (r"^react$", "React"), (r"^vue$", "Vue"), (r"^jquery$", "jQuery"), (r"^bootstrap$", "Bootstrap"))


def lifecycle(facts: dict, today=None) -> dict:
    """Support status of every runtime and framework the build manifests declare (locked versions first)."""
    today = today or _dtm.date.today()
    locks = {r.get("path") or ".": r.get("composer_lock") or {} for r in facts.get("repos", [])}
    items: List[dict] = []
    seen = set()

    def add(product: str, version: str, s: dict, source: str = "declared") -> None:
        version = (version or "").strip()
        if not ver_tuple(version) or (product, s["file"]) in seen:
            return
        seen.add((product, s["file"]))
        if source == "declared" and re.search(r"[\^~<>=*|]|\.x\b", version):
            source = "constraint (lowest allowed release)"
        st = support_status(product, version, today)
        if st:
            items.append(dict(st, product=product, version=version, version_source=source, ref=s["ref"], dir=s.get("dir") or "."))
    for s in (facts.get("polyglot") or {}).get("stacks", []):
        lock = locks.get(s.get("dir") or ".", {})
        for rx, prod in _LC_RUNTIME:
            m = re.match(rx, s.get("runtime") or "")
            if m:
                add(prod, m.group(1), s)
                break
        for part in (s.get("framework") or "").split(" + "):
            for label, prod in _LC_FRAMEWORK:
                if part.startswith(label + " "):
                    dep = {"Laravel": "laravel/framework", "Symfony": "symfony/framework-bundle"}.get(prod)
                    if dep and lock.get(dep):
                        add(prod, lock[dep], s, "locked")
                    add(prod, part[len(label):], s)
                    break
            if part.startswith("ASP.NET Core"):
                m = re.match(r"^\.NET(?: Core)?\s+(\d.*)$", s.get("runtime") or "")
                if m:
                    add("ASP.NET Core", m.group(1), s)
        for d in s.get("deps") or []:
            for rx, prod in _LC_DEPS:
                if re.search(rx, d["name"]):
                    if lock.get(d["name"]):
                        add(prod, lock[d["name"]], s, "locked")
                    add(prod, d["version"], s)
                    break
    order = {"end of life": 0, "security-only": 1, "unknown": 2, "supported": 3}
    items.sort(key=lambda x: (order.get(x["status"], 9), x["product"], x["dir"]))
    merged: Dict[Tuple[str, str], dict] = {}   # the same release declared by several manifests (services, test projects): one row
    for x in items:
        e = merged.setdefault((x["product"], x["version"]), dict(x, refs=[]))
        e["refs"].append(x["ref"])
    out = list(merged.values())
    for e in out:
        e["declared_in"] = len(e["refs"])
        e["refs"] = e["refs"][:6]
    return {"as_of": LIFECYCLE_AS_OF, "source": LIFECYCLE_SOURCE, "checked_on": today.isoformat(), "items": out[:120]}


# --- front-end libraries copied into the source (static folders) or loaded by page templates
STATIC_DIRS = {"public", "wwwroot", "static", "assets", "scripts", "content", "webapp", "webcontent", "web", "www", "bower_components", "lib",
               "libs", "vendor", "vendors", "plugins", "js", "css", "javascripts", "stylesheets"}
STATIC_PRUNE = {".git", "node_modules", "__pycache__", ".venv", "venv", "target", "packages", ".idea", ".vscode", "coverage"}
FRONTEND_ALIASES = {
    "jquery": "jquery", "jquery-ui": "jquery-ui", "jqueryui": "jquery-ui", "jquery.ui": "jquery-ui", "ui": "jquery-ui",
    "bootstrap": "bootstrap", "twitter-bootstrap": "bootstrap", "leaflet": "leaflet", "leaflet.draw": "leaflet.draw", "leaflet-draw": "leaflet.draw",
    "angular": "angularjs", "angularjs": "angularjs", "angular.js": "angularjs", "moment": "moment", "moment.js": "moment", "moment-with-locales": "moment",
    "bootstrap-editable": "x-editable", "bootstrap3-editable": "x-editable", "bootstrap2-editable": "x-editable", "jquery-editable": "x-editable",
    "jqueryui-editable": "x-editable", "x-editable": "x-editable", "jquery-editable-poshytip": "x-editable",
    "jquery.datatables": "datatables", "datatables": "datatables", "datatables.net": "datatables", "select2": "select2",
    "font-awesome": "font-awesome", "fontawesome": "font-awesome", "lodash": "lodash", "underscore": "underscore", "handlebars": "handlebars",
    "knockout": "knockout", "backbone": "backbone", "modernizr": "modernizr", "chart": "chart.js", "chart.js": "chart.js", "chartjs": "chart.js",
    "d3": "d3", "ckeditor": "ckeditor", "tinymce": "tinymce", "vue": "vue", "react": "react", "react-dom": "react", "popper": "popper.js",
    "popper.js": "popper.js", "require": "requirejs", "requirejs": "requirejs", "jquery.validate": "jquery-validation", "jquery-validation": "jquery-validation", "jquery-validate": "jquery-validation",
}
# minimum major (or major.minor) below which a copied library is outdated, or a verdict that holds for every version
FRONTEND_RULES = {
    "jquery": ((3,), "jQuery 1.x and 2.x no longer receive fixes", "jQuery"),
    "jquery-ui": ((1, 13), "releases before 1.13 lack the 2021 XSS fixes", None),
    "bootstrap": ((4,), "Bootstrap 3 and 4 no longer receive fixes", "Bootstrap"),
    "leaflet": ((1,), "Leaflet 0.x predates the 1.0 API", None),
    "leaflet.draw": ((1,), "Leaflet.draw 0.x targets Leaflet 0.7", None),
    "angularjs": ("end of life", "AngularJS support ended", "AngularJS"),
    "moment": ("deprecated", "Moment.js is in maintenance mode and advises other libraries for new work", None),
    "x-editable": ("abandoned", "X-editable is no longer maintained", None),
    "datatables": ((1, 10), "DataTables before 1.10 uses the legacy API", None),
    "select2": ((4,), "Select2 3.x is no longer maintained", None),
    "font-awesome": ((5,), "Font Awesome 4 is no longer updated", None),
    "lodash": ((4,), "lodash before 4 is no longer maintained", None),
    "underscore": ((1, 13), "Underscore before 1.13 lacks security fixes", None),
    "handlebars": ((4,), "Handlebars before 4 is no longer maintained", None),
    "knockout": ((3,), "Knockout before 3 is no longer maintained", None),
    "backbone": ((1,), "Backbone 0.x is no longer maintained", None),
    "modernizr": ((3,), "Modernizr 2 is no longer maintained", None),
    "chart.js": ((3,), "Chart.js 2 and older are no longer maintained", None),
    "d3": ((4,), "D3 3 and older are no longer maintained", None),
    "ckeditor": ((5,), "CKEditor 4 open-source support has ended", None),
    "tinymce": ((6,), "TinyMCE 5 and older are out of support", None),
    "popper.js": ((2,), "popper.js 1 is replaced by @popperjs/core 2", None),
    "vue": (None, "", "Vue"), "react": (None, "", "React"),
}
_FE_BANNERS = (
    ("jquery-ui", r"jQuery UI\s*-\s*v?(\d+\.\d+(?:\.\d+)?)"), ("x-editable", r"X-editable\s*-\s*v?(\d+\.\d+(?:\.\d+)?)"),
    ("jquery", r"jQuery(?: JavaScript Library)? v?(\d+\.\d+(?:\.\d+)?)"), ("bootstrap", r"Bootstrap v(\d+\.\d+(?:\.\d+)?)"),
    ("leaflet.draw", r"Leaflet\.draw v?(\d+\.\d+(?:\.\d+)?)"), ("leaflet", r"Leaflet v?(\d+\.\d+(?:\.\d+)?)"),
    ("angularjs", r"AngularJS v(\d+\.\d+(?:\.\d+)?)"), ("moment", r"moment\.js[\s\S]{0,40}?version\s*:\s*(\d+\.\d+(?:\.\d+)?)"),
    ("datatables", r"DataTables v?(\d+\.\d+(?:\.\d+)?)"), ("select2", r"Select2 v?(\d+\.\d+(?:\.\d+)?)"),
    ("font-awesome", r"Font Awesome (?:Free |Pro )?v?(\d+\.\d+(?:\.\d+)?)"), ("lodash", r"(?i)lodash(?: \(Custom Build\))?\s+v?(\d+\.\d+\.\d+)"),
    ("underscore", r"Underscore\.js v?(\d+\.\d+(?:\.\d+)?)"), ("handlebars", r"(?i)handlebars v(\d+\.\d+(?:\.\d+)?)"),
    ("knockout", r"Knockout JavaScript library v(\d+\.\d+(?:\.\d+)?)"), ("backbone", r"Backbone\.js v?(\d+\.\d+(?:\.\d+)?)"),
    ("modernizr", r"(?i)modernizr v?(\d+\.\d+(?:\.\d+)?)"), ("chart.js", r"Chart\.js v?(\d+\.\d+(?:\.\d+)?)"),
    ("d3", r"d3js\.org v(\d+\.\d+(?:\.\d+)?)"), ("vue", r"Vue\.js v(\d+\.\d+(?:\.\d+)?)"), ("react", r"@license React v(\d+\.\d+(?:\.\d+)?)"),
    ("popper.js", r"(?:Popper\.js|@popperjs/core) v?(\d+\.\d+(?:\.\d+)?)"), ("tinymce", r"TinyMCE version (\d+\.\d+(?:\.\d+)?)"),
)
_FE_GENERIC_BANNER = re.compile(r"(?m)^\s*/?\*[!*]?\s*(?:@license\s+)?([A-Za-z][\w.\-]*(?: [A-Za-z][\w.\-]*){0,2}) v?(\d+\.\d+(?:\.\d+)?)\b")
_FE_FILE = re.compile(r"^(?P<name>[a-z][\w.\-]*?)[-._@]v?(?P<ver>\d+(?:\.\d+){1,3}(?:-(?:rc|beta|alpha)[\w.]*)?)"
                      r"(?:[.\-](?:min|slim|full|bundle|pack|esm|umd|dev|prod|custom|pkgd|all))*$")
_FE_SUFFIX = re.compile(r"(?:[.\-](?:min|slim|full|bundle|pack|esm|umd|dev|prod|custom|pkgd|all))+$")
_FE_VER_SEG = re.compile(r"^v?(\d+(?:\.\d+){1,3}(?:-(?:rc|beta|alpha)[\w.]*)?)$")
_FE_GENERIC_SEGS = {"js", "css", "dist", "lib", "libs", "ajax", "npm", "gh", "releases", "release", "ui", "sdk", "min", "cdn", "build", "assets", "static"}
TEMPLATE_EXTS = (".html", ".htm", ".php", ".cshtml", ".vbhtml", ".aspx", ".ascx", ".master", ".jsp", ".jspf", ".twig", ".hbs", ".ejs", ".erb",
                 ".ftl", ".vm", ".njk", ".mustache", ".liquid")
_FE_REF_ATTR = re.compile(r"""(?i)\b(?:src|href|data-src)\s*=\s*["']([^"'\s]+?\.(?:js|css))(?:\?[^"'\s]*)?["']""")
_FE_REF_CALL = re.compile(r"""(?:mix|asset|Url\.Content|ResolveUrl|url_for|static|elixir|vite_asset)\(\s*['"]([^'"\s]+?\.(?:js|css))['"]""")


def frontend_status(lib: str, version: str, today=None) -> Tuple[str, bool, str]:
    """(status, outdated, note) for a front-end library against FRONTEND_RULES and the lifecycle table."""
    rule = FRONTEND_RULES.get(lib)
    if not rule:
        return ("not checked", False, "")
    minimum, note, product = rule
    if product and version:
        st = support_status(product, version, today)
        if st and st["status"] == "end of life":
            return ("end of life" + (f" since {st['since']}" if st.get("since") else ""), True, note or st.get("note") or "")
    if isinstance(minimum, str):
        return (minimum, True, note)
    if not version:
        return ("version not found", False, note)
    if minimum and ver_tuple(version)[:len(minimum)] < minimum:
        return (f"outdated (below {'.'.join(map(str, minimum))})", True, note)
    return ("at or above the minimum" if minimum else "supported", False, "")


def _fe_name(raw: str) -> str:
    n = _FE_SUFFIX.sub("", raw.lower())
    return FRONTEND_ALIASES.get(n, n)


def _fe_from_path(path: str) -> Tuple[str, str]:
    """(library, version) from a file path or URL: name-version.min.js, a /name/1.2.3/ folder, name@1.2.3 or a name-1.2.3 folder."""
    segs = [s for s in re.split(r"[/\\]", path.split("?")[0].split("#")[0]) if s]
    fname = segs[-1] if segs else ""
    stem = re.sub(r"\.(?:js|css)$", "", fname, flags=re.I)
    m = _FE_FILE.match(stem.lower())
    if m:
        return _fe_name(m.group("name")), m.group("ver")
    for i, s in enumerate(segs[:-1]):
        if "@" in s:
            nm, _, ver = s.rpartition("@")
            if _FE_VER_SEG.match(ver) and nm:
                return _fe_name(nm.lstrip("@").split("/")[-1]), _FE_VER_SEG.match(ver).group(1)
        vm = _FE_VER_SEG.match(s)
        if vm:
            prev = segs[i - 1] if i > 0 else ""
            if prev and prev.lower() not in _FE_GENERIC_SEGS and "." not in prev.strip(".") or prev.lower() in FRONTEND_ALIASES:
                return _fe_name(prev), vm.group(1)
            return _fe_name(stem), vm.group(1)
        m = _FE_FILE.match(s.lower())
        if m and i >= len(segs) - 4:
            return _fe_name(m.group("name")), m.group("ver")
    return _fe_name(stem), ""


def _fe_banner(head: str) -> Tuple[str, str]:
    hits = [(m.start(), lib, m.group(1)) for lib, rx in _FE_BANNERS for m in [re.search(rx, head)] if m]
    if hits:
        _, lib, ver = min(hits)
        return lib, ver
    m = _FE_GENERIC_BANNER.search(head[:600])
    if m and not re.search(r"(?i)license|copyright|for license|generated", m.group(1)):
        return _fe_name(m.group(1).replace(" ", "-")), m.group(2)
    return "", ""


def _composer_vendor(dirpath: str, d: str) -> bool:
    return d == "vendor" and os.path.isfile(os.path.join(dirpath, "composer.json"))


def frontend_libraries(ctx: Ctx, today=None) -> List[dict]:
    """Front-end libraries copied into static folders (name and version from the file name or the header banner) and
    libraries the page templates load from a CDN or a local path; each with an outdated flag."""
    found: Dict[Tuple[str, str], dict] = {}
    copied_names: set = set()

    def note(lib: str, ver: str, how: str, where: str) -> None:
        e = found.setdefault((lib, ver), {"library": lib, "version": ver, "included_as": set(), "files": [], "count": 0})
        e["included_as"].add(how)
        e["count"] += 1
        if len(e["files"]) < 3 and where not in e["files"]:
            e["files"].append(where)
    visited = 0
    for dirpath, dirnames, filenames in os.walk(ctx.root):
        dirnames[:] = sorted(d for d in dirnames if d not in STATIC_PRUNE and not _composer_vendor(dirpath, d) and not (d.startswith(".") and d != ".well-known")
                             and not (d in ("bin", "obj") and _is_build_output(os.path.join(dirpath, d))))
        rel_dir = os.path.relpath(dirpath, ctx.root).replace(os.sep, "/")
        segs = {s.lower() for s in rel_dir.split("/")}
        if not segs & STATIC_DIRS or TEST_PATH_RE.search(rel_dir + "/"):
            continue
        for name in sorted(filenames):
            if not name.lower().endswith((".js", ".css")):
                continue
            visited += 1
            if visited > 30000:
                break
            rel = f"{rel_dir}/{name}" if rel_dir != "." else name
            lib, ver = _fe_from_path(rel)
            try:
                with open(os.path.join(dirpath, name), "rb") as fh:
                    head = fh.read(2048).decode("utf-8", "replace")
            except OSError:
                head = ""
            blib, bver = _fe_banner(head)
            if blib and (blib in FRONTEND_RULES or lib not in FRONTEND_RULES):
                lib, ver = blib, bver or ver
            elif blib == lib and bver and not ver:
                ver = bver
            vendored = bool(segs & {"bower_components", "vendor", "vendors", "lib", "libs", "plugins"}) or ".min." in name.lower()
            if (ver and (blib or vendored or _FE_FILE.match(re.sub(r"\.(?:js|css)$", "", name.lower())))) or (lib in FRONTEND_RULES and (blib == lib or vendored)):
                note(lib, ver, "copied file", rel)
                copied_names.add(name.lower())
    for p in ctx.files:
        if not p.name.lower().endswith(TEMPLATE_EXTS):
            continue
        text = ctx.text(p)
        if ".js" not in text and ".css" not in text:
            continue
        for rx in (_FE_REF_ATTR, _FE_REF_CALL):
            for m in rx.finditer(text):
                url = m.group(1)
                if "{{" in url or "<?" in url or "@{" in url:
                    continue
                remote = bool(re.match(r"(?i)(?:https?:)?//", url))
                base = url.split("?")[0].rsplit("/", 1)[-1].lower()
                if not remote and base in copied_names:
                    continue
                lib, ver = _fe_from_path(re.sub(r"(?i)^(?:https?:)?//[^/]+", "", url))
                if not lib or (not ver and lib not in FRONTEND_RULES and not (re.search(r"\.min\.(?:js|css)$", base) and not remote)):
                    continue
                note(lib, ver, "CDN" if remote else "page reference (file not in the repository)", ctx.ref(p, line_of(text, m.start())))
    out = []
    for e in found.values():
        status, outdated, why = frontend_status(e["library"], e["version"], today)
        out.append({"library": e["library"], "version": e["version"], "included_as": ", ".join(sorted(e["included_as"])), "files": e["files"],
                    "references": e["count"], "status": status, "outdated": outdated, "note": why})
    out.sort(key=lambda x: (not x["outdated"], x["library"], x["version"]))
    return out[:150]


# --- external assets: hosts, third-party accounts (key names only), licences
_HOST_RE = re.compile(r"(?i)\b(?:https?|wss?|s?ftp|s3|redis|rediss|amqps?|mongodb(?:\+srv)?|mysql|postgres(?:ql)?|jdbc:[a-z]+|ldaps?|smtps?)://"
                      r"(?:[^\s/@'\"<>]+@)?([a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*\.[a-z]{2,24})(?![\w-])")
_HOST_REL_RE = re.compile(r"(?i)[\"'(]//([a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*\.[a-z]{2,24})/")
HOST_NOISE = {"localhost", "example.com", "example.org", "example.net", "w3.org", "www.w3.org", "schemas.xmlsoap.org", "schemas.microsoft.com",
              "schemas.openxmlformats.org", "json-schema.org", "maven.apache.org", "www.springframework.org", "java.sun.com", "xmlns.jcp.org",
              "jakarta.ee", "purl.org", "hibernate.org", "www.hibernate.org", "hibernate.sourceforge.net", "mybatis.org", "tempuri.org", "schema.org",
              "www.ietf.org", "tools.ietf.org", "www.apache.org", "apache.org", "struts.apache.org", "go.microsoft.com", "aka.ms", "docs.microsoft.com",
              "learn.microsoft.com", "laravel.com", "php.net", "www.php.net", "getcomposer.org", "nodejs.org", "docs.python.org", "spring.io",
              "www.gnu.org", "opensource.org", "github.com", "gist.github.com", "stackoverflow.com", "developer.mozilla.org", "www.youtube.com",
              "dtd.mybatis.org", "www.mybatis.org", "xml.apache.org", "javaee", "xmlns.oracle.com", "www.oracle.com", "jsonplaceholder.typicode.com",
              # links on framework scaffolding pages (welcome pages, default layouts), not integrations
              "laracasts.com", "laravel-news.com", "envoyer.io", "laravel.bigcartel.com", "tailwindcss.com", "getbootstrap.com", "symfony.com",
              "www.djangoproject.com", "docs.djangoproject.com", "reactjs.org", "react.dev", "vuejs.org", "angular.io", "angular.dev", "fonts.bunny.net"}
HOST_NOISE_SUFFIX = (".local", ".test", ".invalid", ".localhost", ".example", ".dtd", ".xsd", ".loc", ".laravel.com", "safelinks.protection.outlook.com")
HOST_KINDS = ((r"amazonaws\.com$|\.aws\.amazon\.com$|cloudfront\.net$", "AWS"), (r"googleapis\.com$|gstatic\.com$", "Google APIs / fonts"),
              (r"googletagmanager\.com$|google-analytics\.com$", "Google Analytics / Tag Manager"), (r"(?:^|\.)google\.com$", "Google"),
              (r"cdnjs\.cloudflare\.com$|jsdelivr\.net$|unpkg\.com$|code\.jquery\.com$|bootstrapcdn\.com$|cdn\.datatables\.net$|ajax\.aspnetcdn\.com$",
               "CDN (front-end libraries)"), (r"twilio\.com$|twiliocdn\.com$", "Twilio"), (r"stripe\.com$", "Stripe"), (r"paypal\.com$", "PayPal"),
              (r"sendgrid\.(?:com|net)$", "SendGrid"), (r"mailgun\.(?:net|org|com)$", "Mailgun"), (r"pusher(?:app)?\.com$", "Pusher"),
              (r"sentry\.io$", "Sentry"), (r"slack\.com$", "Slack"), (r"openstreetmap\.org$", "OpenStreetMap"), (r"mapbox\.com$", "Mapbox"),
              (r"windows\.net$|azure\.(?:com|net)$|azurewebsites\.net$|microsoftonline\.com$", "Microsoft Azure"),
              (r"office365\.com$|outlook\.com$|graph\.microsoft\.com$", "Microsoft 365"), (r"fontawesome\.com$", "Font Awesome"),
              (r"ckeditor\.com$", "CKEditor"), (r"firebaseio\.com$|firebase\.google\.com$|fcm\.googleapis\.com$", "Firebase"),
              (r"salesforce\.com$", "Salesforce"), (r"zoom\.us$", "Zoom"), (r"docusign\.(?:com|net)$", "DocuSign"), (r"okta\.com$", "Okta"),
              (r"auth0\.com$", "Auth0"), (r"hubspot\.com$", "HubSpot"), (r"zendesk\.com$", "Zendesk"), (r"api\.github\.com$", "GitHub"))
VENDOR_TOKENS = {"AWS": "AWS", "S3": "AWS", "SES": "AWS", "SQS": "AWS", "SNS": "AWS", "DYNAMODB": "AWS", "COGNITO": "AWS", "STRIPE": "Stripe",
                 "PAYPAL": "PayPal", "BRAINTREE": "Braintree", "TWILIO": "Twilio", "SENDGRID": "SendGrid", "MAILGUN": "Mailgun",
                 "MAILCHIMP": "Mailchimp", "MANDRILL": "Mandrill", "POSTMARK": "Postmark", "SPARKPOST": "SparkPost", "NEXMO": "Vonage (Nexmo)",
                 "VONAGE": "Vonage (Nexmo)", "PUSHER": "Pusher", "SLACK": "Slack", "GOOGLE": "Google", "GCP": "Google Cloud", "GCS": "Google Cloud",
                 "FIREBASE": "Firebase", "FCM": "Firebase", "RECAPTCHA": "Google reCAPTCHA", "FACEBOOK": "Facebook", "TWITTER": "Twitter",
                 "GITHUB": "GitHub", "AZURE": "Microsoft Azure", "SENTRY": "Sentry", "BUGSNAG": "Bugsnag", "ROLLBAR": "Rollbar", "NEWRELIC": "New Relic",
                 "DATADOG": "Datadog", "ALGOLIA": "Algolia", "MAPBOX": "Mapbox", "OPENAI": "OpenAI", "ANTHROPIC": "Anthropic", "AUTH0": "Auth0",
                 "OKTA": "Okta", "SALESFORCE": "Salesforce", "HUBSPOT": "HubSpot", "ZENDESK": "Zendesk", "SHOPIFY": "Shopify", "DROPBOX": "Dropbox",
                 "ONESIGNAL": "OneSignal", "CLOUDINARY": "Cloudinary", "DOCUSIGN": "DocuSign", "ZOOM": "Zoom", "PLAID": "Plaid", "ADYEN": "Adyen",
                 "INTERCOM": "Intercom", "MIXPANEL": "Mixpanel", "SEGMENT": "Segment", "AMPLITUDE": "Amplitude", "PAPERTRAIL": "Papertrail",
                 "LOGGLY": "Loggly", "ABLY": "Ably", "SMTP": "Mail server (SMTP)", "MAIL": "Mail server (SMTP)", "LDAP": "LDAP directory",
                 "SFTP": "SFTP server", "FTP": "FTP server", "OFFICE365": "Microsoft 365", "MSGRAPH": "Microsoft 365", "SPLUNK": "Splunk",
                 "ELASTIC": "Elastic", "MEILISEARCH": "Meilisearch", "GEOCODIO": "Geocodio", "ESRI": "Esri", "ARCGIS": "Esri"}
_ACCOUNT_WORDS = re.compile(r"(?i)key|secret|token|client[_.\-:]?id|account|sid|user(?:name)?|password|passwd|api|dsn|webhook|app[_.\-:]?id|tenant|region|bucket|host|endpoint|url|from")
_LICENCE_WORDS = re.compile(r"(?i)licen[cs]e|serial[_.\-]?(?:no|number|key)|activation[_.\-]?key")


def _name_tokens(name: str) -> List[str]:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return [t.upper() for t in re.split(r"[^A-Za-z0-9]+", s) if t]


def external_assets(ctx: Ctx, facts: dict, fe_libs: List[dict]) -> dict:
    """External hosts named in code and configuration (hostnames only), third-party service accounts (setting NAMES
    only, never values) and licence files and licence-key settings. Owners are 'not stated in code'."""
    owner = "not stated in code"
    lib_files = {f for x in fe_libs if "copied file" in x["included_as"] for f in x["files"]}
    hosts: Dict[str, dict] = {}
    cfg_ext = {".yml", ".yaml", ".xml", ".config", ".properties", ".ini", ".toml", ".conf", ".cfg", ".tf", ".tfvars", ".env", ".example", ".settings"}
    skip_names = {"package.json", "package-lock.json", "composer.json", "composer.lock", "yarn.lock", "pom.xml", "packages.config", "pnpm-lock.yaml",
                  "phpunit.xml", "phpunit.xml.dist", ".travis.yml"}
    for p in ctx.files:
        rel = ctx.rel(p)
        sfx = p.suffix.lower()
        is_code = sfx in LANG_BY_EXT and sfx not in (".sql", ".css", ".scss")
        if not (is_code or sfx in cfg_ext or p.name.startswith(".env") or p.name.lower().endswith(TEMPLATE_EXTS)) or p.name in skip_names or sfx in (".csproj", ".vbproj", ".sln"):
            continue
        if TEST_PATH_RE.search(rel) or rel in lib_files or re.search(r"\.min\.js$", p.name) or "/migrations/" in rel:
            continue
        raw = ctx.text(p)
        if "//" not in raw or len(raw) / (raw.count("\n") + 1) > 400 or re.search(r"\.[0-9a-f]{8,}\.(?:js|css)$", p.name):
            continue   # minified or hashed build bundles carry their libraries' links, not the application's
        if p.name.lower().endswith(TEMPLATE_EXTS) and not is_code:
            text = re.sub(r"<!--[\s\S]*?-->", lambda m: _blank(m.group(0)), raw)
        elif is_code:
            text = mask(raw, lang_key(p))
        elif sfx in (".xml", ".config"):
            text = _MASK_XML.sub(lambda m: _blank(m.group(0)), raw)
        else:
            text = re.sub(r"(?m)^\s*[#;].*$", "", raw)
        for rx in (_HOST_RE, _HOST_REL_RE):
            for m in rx.finditer(text):
                h = m.group(1).lower().rstrip(".")
                if h in HOST_NOISE or h.endswith(HOST_NOISE_SUFFIX) or h.startswith("www.w3."):
                    continue
                if re.search(r"(?i)\.(?:php|js|css|html?|json|xml|png|jpe?g|svg|gif)$", h):
                    continue
                e = hosts.setdefault(h, {"host": h, "service": next((lab for rx_, lab in HOST_KINDS if re.search(rx_, h)), ""), "files": set(),
                                         "ref": ctx.ref(p, line_of(text, m.start())), "owner": owner})
                e["files"].add(rel)
    host_rows = sorted(({**e, "files": len(e["files"])} for e in hosts.values()), key=lambda e: (-e["files"], e["host"]))[:120]
    # setting names: .env examples, settings read by the code, configuration keys, PHP env() calls in config files
    names: Dict[str, str] = {}
    for e in facts.get("env", []):
        for k in e.get("keys", []):
            names.setdefault(k, e["ref"])
    pg = facts.get("polyglot") or {}
    for e in pg.get("env_refs", []):
        names.setdefault(e["name"], e["ref"])
    for e in pg.get("config", []):
        names.setdefault(e["key"], e["ref"])
    for p in ctx.files:
        if p.suffix == ".php" and "/config/" in "/" + ctx.rel(p):
            src = ctx.text(p)
            for m in re.finditer(r"env\(\s*['\"](\w+)['\"]", src):
                names.setdefault(m.group(1), ctx.ref(p, line_of(src, m.start())))
    accounts: Dict[str, dict] = {}
    licence_keys = []
    for n, ref in sorted(names.items()):
        toks = _name_tokens(n)
        if _LICENCE_WORDS.search(n):
            licence_keys.append({"setting": n, "ref": ref})
        vendor = next((VENDOR_TOKENS[t] for t in toks if t in VENDOR_TOKENS), "")
        if not vendor or not _ACCOUNT_WORDS.search(n):
            continue
        a = accounts.setdefault(vendor, {"service": vendor, "settings": [], "ref": ref, "owner": owner})
        if n not in a["settings"]:
            a["settings"].append(n)
    acc_rows = sorted(accounts.values(), key=lambda a: (-len(a["settings"]), a["service"]))
    for a in acc_rows:
        a["count"] = len(a["settings"])
        a["settings"] = a["settings"][:25]
    lic_files = []
    for p in ctx.files:
        nm = p.name.lower()
        if re.fullmatch(r"(?:licen[cs]e|copying|notice|third[-_]?party[-_]?notices?)(?:[.\-_]\w+)?", nm) or nm.endswith((".lic", ".licx")):
            rel = ctx.rel(p)
            if TEST_PATH_RE.search(rel):
                continue
            text = ctx.text(p) if p.stat().st_size < 200_000 else ""
            if nm.endswith(".licx"):
                comps = sorted({ln.split(",")[1].strip() if "," in ln else ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith("#")})
                detail = "licensed components: " + ", ".join(comps[:8])
                kind = "component licence list (.licx)"
            elif nm.endswith(".lic"):
                detail, kind = "licence file (contents not shown)", "licence key file"
            else:
                first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
                detail, kind = redact_line(first)[:100], "licence text"
            lic_files.append({"file": rel, "kind": kind, "detail": detail, "owner": owner})
    return {"hosts": host_rows, "accounts": acc_rows[:60], "licence_files": lic_files[:40], "licence_settings": licence_keys[:40], "owner_default": owner}


# --- configured versus default (Laravel config: a configured disk, mailer, queue or cache store that is not the default)
_CFG_CONCERNS = {"filesystems": ("disks", (r"disk\(\s*['\"]{n}['\"]", r"['\"]disks?['\"]\s*=>\s*(?:\[[^\]]*?)?['\"]{n}['\"]")),
                 "mail": ("mailers", (r"mailer\(\s*['\"]{n}['\"]",)),
                 "queue": ("connections", (r"(?:onConnection|connection)\(\s*['\"]{n}['\"]", r"\$connection\s*=\s*['\"]{n}['\"]")),
                 "cache": ("stores", (r"store\(\s*['\"]{n}['\"]",)),
                 "database": ("connections", (r"(?:connection|on)\(\s*['\"]{n}['\"]", r"\$connection\s*=\s*['\"]{n}['\"]")),
                 "broadcasting": ("connections", (r"broadcaster\(\s*['\"]{n}['\"]", r"connection\(\s*['\"]{n}['\"]"))}


def app_env_values(ctx: Ctx, repo: Path, envs: List[dict]) -> Dict[str, str]:
    """The .env example values of one application: only the example files inside its own folder (the one at its root
    last, so it wins), never another application's (PR #102 review: one app's FILESYSTEM_DISK became the other's)."""
    base = ctx.rel(repo)
    mine = [e for e in envs if base in (".", "") or e.get("ref", "") == base or e.get("ref", "").startswith(base + "/")]
    mine.sort(key=lambda e: -e.get("ref", "").count("/"))
    out: Dict[str, str] = {}
    for e in mine:
        out.update(e.get("values") or {})
    return out


def configured_services(ctx: Ctx, facts: dict) -> None:
    """For each Laravel application, mark every configured disk, mailer, queue connection, cache store, database
    connection and broadcaster as the default, used by name in code, or configured only (so it is not described as used)."""
    for app in facts.get("laravel", []):
        repo = next((r for r in ctx.repos if r.name == app["repo"]), None)
        cfg = app.get("config") or {}
        if repo is None or not cfg:
            continue
        env_vals = app_env_values(ctx, repo, facts.get("env", []))
        files = [p for p in ctx.in_repo(repo, ".php") if not TEST_PATH_RE.search(ctx.rel(p))]
        stripped: Dict[Path, str] = {}
        out = []
        for concern, (block, pats) in _CFG_CONCERNS.items():
            c = cfg.get(concern) or {}
            entries = c.get(block) or {}
            if not entries:
                continue
            d = str(c.get("default") or "")
            m = re.match(r"env (\w+)(?: \(default '([^']*)'\))?$", d)
            env_key, fallback = (m.group(1), m.group(2)) if m else ("", d)
            example = env_vals.get(env_key, "") if env_key else ""
            defaults = {x for x in (fallback, example) if x}
            how = (f"env {env_key}" + (f", fallback '{fallback}'" if fallback else "") + (f", .env example '{example}'" if example else "")) if env_key else f"'{fallback}'"
            own = repo / "config" / f"{concern}.php"
            rx = re.compile("|".join(p.format(n=r"([\w.\-]+)") for p in pats))   # one pass per concern, every name at once
            used: Dict[str, List[str]] = defaultdict(list)
            for p in files:
                if p == own:
                    continue
                src = ctx.text(p)
                if not any(n in src for n in entries):
                    continue
                if p not in stripped:
                    stripped[p] = strip_php_comments(src)
                for mm in rx.finditer(stripped[p]):
                    n = next((g for g in mm.groups() if g), "")
                    if n in entries:
                        used[n].append(ctx.ref(p, line_of(src, mm.start())))
            for name, ent in entries.items():
                refs = used.get(name, [])
                if name in defaults:
                    status = "default"
                elif refs:
                    status = f"configured, used by name in code ({len(refs)} references)"
                else:
                    status = "configured only: not the default and not used by name in code"
                out.append({"concern": concern, "name": name, "driver": ent.get("driver") or "", "status": status, "default": how,
                            "used_at": refs[:3], "ref": ctx.ref(own)})
        app["configured_services"] = out


# --- backup and disaster recovery evidence
BACKUP_PATTERNS = (
    ("dump or backup command", re.compile(r"(?i)\b(mysqldump|mysqlpump|mariadb-dump|mariabackup|xtrabackup|pg_dumpall|pg_dump|pg_basebackup|pgbackrest|"
                                          r"wal-g|mongodump|expdp|Backup-SqlDatabase|Backup-DbaDatabase|etcdctl\s+snapshot\s+save|velero\s+backup|restic\s+backup|"
                                          r"borg\s+create|rdiff-backup|duplicity|sqlpackage\b[^\n]*?/a(?:ction)?:export|redis-cli\b[^\n]*\b(?:bgsave|save)\b)")),
    ("dump or backup command", re.compile(r"\b(BACKUP\s+(?:DATABASE|LOG))\b", re.I)),
    ("restore command", re.compile(r"(?i)\b(pg_restore|mongorestore|RESTORE\s+(?:DATABASE|LOG)|Restore-SqlDatabase)\b")),
    ("retention setting", re.compile(r"(?i)\b(keep_(?:all|daily|weekly|monthly|yearly)_backups(?:_for_\w+)?|delete_oldest_backups_when_using_more_megabytes_than|"
                                     r"backup_retention_period|BackupRetentionPeriod|backup_retention_days|backupRetentionDays|retention_in_days|"
                                     r"snapshot_retention_limit|point_in_time_recovery(?:_enabled)?|PointInTimeRecovery\w*|keep-(?:daily|weekly|monthly)|"
                                     r"backup[_.\-]?(?:retention|keep|days|count|max)\w*)\b")),
    ("infrastructure (IaC) backup or snapshot", re.compile(r"(?i)\b(aws_db_snapshot|aws_rds_cluster_snapshot|aws_backup_(?:plan|vault|selection)|"
                                                           r"azurerm_backup_\w+|azurerm_recovery_services_vault|backup_configuration|AWS::Backup::\w+|"
                                                           r"AWS::RDS::DBClusterSnapshot|VolumeSnapshot(?:Class)?|final_snapshot_identifier|skip_final_snapshot|"
                                                           r"copy_tags_to_snapshot|automated_backups?\w*|geo_redundant_backup\w*)\b")),
    ("replication or failover", re.compile(r"(?i)(\bread_replica\w*|\breplicate_source_db\b|\bmulti_az\s*=\s*true\b|\bMultiAZ\b\s*[:=]\s*['\"]?true|"
                                           r"\breplicaSet=\w+|\breplica_?set\s*[:=]|Failover Partner\s*=|MultiSubnetFailover\s*=\s*(?:True|Yes)|"
                                           r"ApplicationIntent\s*=\s*ReadOnly|\bredis[_\-]?sentinel\b|\bsentinels?\s*[:=]|\bhot_standby\b|\bprimary_conninfo\b|"
                                           r"\bstandby_mode\b|['\"]read['\"]\s*=>\s*\[|\bfailover\s*[:=]\s*(?:true|['\"])|\bspring\.datasource\.[\w.\-]*replica\w*)")),
    ("scheduled backup job", re.compile(r"(?i)((?:@Scheduled|RecurringJob\.AddOrUpdate|schedule\.every|cron\.schedule|->(?:command|job|call|exec)\()[^\n]*"
                                        r"(?:backup|dump|snapshot)|^\s*(?:[\d*/,\-]+\s+){5}[^\n]*\b(?:backup|mysqldump|pg_dump|mongodump)\b)")),
)
# kinds that are a backup mechanism; replication, restore commands, data volumes and classes named *Backup are listed but are not one
BACKUP_FOUND_KINDS = {"dump or backup command", "backup script", "backup package", "backup configuration", "retention setting",
                      "infrastructure (IaC) backup or snapshot", "scheduled backup job"}
BACKUP_PACKAGES = re.compile(r"(?i)^(spatie/laravel-backup|backup-manager/\S+|django-dbbackup|django-backup\S*|\S*mysql-?backup\S*|\S*mongo\S*-backup|"
                             r"\S*pg-?backup\S*|\S*db-?backup\S*|velero\S*|restic\S*)$")
_BACKUP_FILE_EXTS = {".sh", ".bash", ".ps1", ".bat", ".cmd", ".tf", ".tfvars", ".hcl", ".yml", ".yaml", ".json", ".xml", ".config", ".properties",
                     ".ini", ".toml", ".conf", ".cfg", ".env", ".example", ".sql", ".php", ".py", ".js", ".ts", ".java", ".kt", ".cs", ".vb", ".go",
                     ".rb", ".cron", ".service", ".timer", ".groovy"}
ABSENT_BACKUP = "No backup or recovery mechanism is defined in the code."


def backup_evidence(ctx: Ctx, facts: dict) -> dict:
    """Backup and disaster-recovery evidence: dump/backup commands and scripts, backup packages and their config,
    retention settings, scheduled backup jobs, IaC snapshots and retention, replication and failover settings."""
    items: List[dict] = []
    seen = set()

    def add(kind: str, label: str, ref: str, line: str = "") -> None:
        key = (kind, label.lower(), ref.split(":")[0])
        if key in seen or len(items) >= 120:
            return
        seen.add(key)
        items.append({"kind": kind, "label": label, "ref": ref, "line": redact_line(line.strip())[:160]})
    for p in ctx.files:
        rel = ctx.rel(p)
        sfx = p.suffix.lower()
        if TEST_PATH_RE.search(rel) or "/migrations/" in rel:
            continue
        named = p.name in ("Dockerfile", "Makefile", "crontab", "Jenkinsfile", "Procfile") or p.name.startswith((".env", "docker-compose"))
        if not (sfx in _BACKUP_FILE_EXTS or named) or p.name.endswith((".min.js", ".lock")) or p.name in ("package-lock.json", "composer.lock"):
            continue
        if re.search(r"(?i)(?:^|[/_\-.])(?:backup|db[_\-]?dump|dump[_\-]?db|snapshot)[^/]*\.(?:sh|bash|ps1|bat|cmd|py|php|js|sql)$", rel):
            add("backup script", p.name, ctx.ref(p), "")
        text = ctx.text(p)
        if not text:
            continue
        low = text.lower()
        if not re.search(r"backup|dump|snapshot|retention|replica|failover|sentinel|standby|restore|multi_?az|'read'|\"read\"|recovery", low):
            continue
        lines = text.split("\n")
        per_file = Counter()
        for i, ln in enumerate(lines, 1):
            if len(ln) > 2000 or (sfx == ".sql" and ln.lstrip().startswith("--")):
                continue
            for kind, rx in BACKUP_PATTERNS:
                m = rx.search(ln)
                if m and per_file[kind] < 5:
                    if kind == "replication or failover" and sfx in (".js", ".ts", ".py", ".java", ".cs", ".vb", ".go", ".rb", ".kt") and "read" in m.group(0).lower():
                        continue
                    per_file[kind] += 1
                    label = re.sub(r"\s+", " ", m.group(1))[:60]
                    if re.match(r"""['"]read['"]""", label):
                        label = "read/write split (a separate 'read' connection)"
                    add(kind, label, ctx.ref(p, i), ln)
        if re.search(r"(?m)^kind:\s*CronJob\b", text) and re.search(r"(?i)backup|dump|snapshot", text):
            add("scheduled backup job", "Kubernetes CronJob", ctx.ref(p), next((x for x in lines if re.search(r"(?i)backup|dump|snapshot", x)), ""))
        if p.name.startswith("docker-compose") and re.search(r"(?m)^volumes:\s*$", text):
            add("data volume (persistence, not a backup)", "named Docker volumes", ctx.ref(p, line_of(text, re.search(r"(?m)^volumes:\s*$", text).start())), "volumes:")
    pg = facts.get("polyglot") or {}
    for s in pg.get("stacks", []):
        for d in s.get("deps") or []:
            if BACKUP_PACKAGES.match(d["name"]):
                add("backup package", f"{d['name']} {d['version']}".strip(), s["ref"])
    for app in facts.get("laravel", []):
        repo = next((r for r in ctx.repos if r.name == app["repo"]), None)
        if repo is not None and (repo / "config" / "backup.php").is_file():
            add("backup configuration", "config/backup.php", ctx.ref(repo / "config" / "backup.php"))
        for c in app.get("commands", []):
            if re.search(r"(?i)backup|(?:^|:)dump|dump(?::|$)|db-dump", c["signature"]):
                add("backup code", f"command {c['signature']} ({c['class']})", c["ref"])
        for s in app.get("schedule", []):
            if re.search(r"(?i)backup|dump|snapshot", str(s.get("target"))):
                add("scheduled backup job", f"{s['kind']} {s['target']} {', '.join(s.get('frequency') or [])}".strip(), s["ref"])
    for c in pg.get("components", []):
        if re.search(r"(?i)backup|(?:db|database)[_\-]?dump", c["name"]):
            add("backup code", f"{c['kind']} {c['name']}", c["ref"])
    for w in (facts.get("ci") or {}).get("workflows", []):
        if re.search(r"(?i)backup|dump|snapshot", w["file"] + " " + (w.get("name") or "")):
            add("scheduled backup job" if "schedule" in json.dumps(w.get("on"), default=str) else "backup script", f"workflow {w['file']}", w["ref"])
    kinds = Counter(i["kind"] for i in items)
    found = any(k in BACKUP_FOUND_KINDS for k in kinds)
    statement = None
    if not found:
        statement = ABSENT_BACKUP if not kinds.get("replication or failover") else \
            "No backup mechanism is defined in the code; the replication or failover settings keep a second copy for availability, which is not a backup."
    order = ["dump or backup command", "backup script", "backup package", "backup configuration", "retention setting", "scheduled backup job",
             "infrastructure (IaC) backup or snapshot", "replication or failover", "backup code", "restore command", "data volume (persistence, not a backup)"]
    items.sort(key=lambda i: (order.index(i["kind"]) if i["kind"] in order else 99, i["ref"]))
    return {"found": found, "kinds": dict(kinds), "items": items, "statement": statement,
            "checked": "dump and backup commands and scripts, backup packages and configuration, retention settings, scheduled backup jobs, "
                       "infrastructure-as-code snapshots and retention, replication and failover settings"}


# ----------------------------------------------------------------------------------------------- main
def identifiers(ctx: Ctx, classes: List[dict], facts: dict) -> List[str]:
    names = set()
    for c in classes:
        names.add(c["name"])
        names.update(m["name"] for m in c["methods"])
        names.update(x[0] for x in c["cases"])
    for app in facts.get("laravel", []):
        for t, tb in app["schema"]["tables"].items():
            names.add(t)
            names.update(tb["columns"])
        for r in app["routes"]:
            names.add(r["uri"])
        for c in app["commands"]:
            names.add(c["signature"])
    names.update(poly_identifiers(facts.get("polyglot") or {}))
    for p in ctx.files:
        names.add(p.name)
    return sorted(n for n in names if n)


def poly_identifiers(poly: dict) -> set:
    """Every name the polyglot inventory knows (classes, methods, tables, columns, endpoint paths, config keys, dependencies)."""
    names = set()
    for c in poly.get("components", []):
        names.update((c["name"], c.get("qualified_name") or ""))
        names.update(m["name"] for m in c["methods"] if m.get("exact", True))  # names the scanner synthesised (router_get_login) are not in the code
    for t in (poly.get("schema") or {}).get("tables", {}).values():
        names.add(t["name"])
        names.update(t["columns"])
        if t.get("entity"):
            names.add(t["entity"])
    for e in poly.get("endpoints", []):
        names.add(e["path"])
        names.add(e["handler"])
        names.update(re.findall(r"\{(\w+)\}", e["path"]))
    for e in poly.get("config", []):
        names.add(e["key"])
    for e in poly.get("env_refs", []):
        names.add(e["name"])
    for s in poly.get("stacks", []):
        names.update(d["name"] for d in s.get("deps", []))
        names.add(s.get("name") or "")
    for x in poly.get("libraries", []):
        names.add(x["library"])
    for e in poly.get("externals", []):
        names.update((e["identifier"], e["entity"]))
    return {n for n in names if n}


def build(src: Path, out: Path, mcm: Optional[str] = None) -> dict:
    ctx = Ctx(src)
    classes = php_classes(ctx)
    facts: dict = {"schema_version": 1, "source_root": str(ctx.root), "repos": manifests(ctx),
                   "ci": ci_and_deploy(ctx), "env": env_examples(ctx), "docs": docs(ctx)}
    facts["laravel"] = laravel(ctx, classes)
    facts["polyglot"] = polyglot(ctx, classes, facts["laravel"], mcm if mcm and Path(mcm).is_file() else None)
    facts["signals"] = signals(ctx)
    facts["external_namespaces"] = external_namespaces(ctx, classes)
    facts["anomalies"] = anomalies(classes)
    facts["frontend"] = frontend(ctx)
    configured_services(ctx, facts)
    facts["lifecycle"] = lifecycle(facts)
    facts["frontend_libraries"] = frontend_libraries(ctx)
    facts["external_assets"] = external_assets(ctx, facts, facts["frontend_libraries"])
    facts["backup"] = backup_evidence(ctx, facts)
    facts["languages"] = dict(sum((Counter(r["languages"]) for r in facts["repos"]), Counter()))
    out.mkdir(parents=True, exist_ok=True)
    (out / "facts.json").write_text(json.dumps(facts, indent=1, default=str), encoding="utf-8")
    (out / "identifiers.txt").write_text("\n".join(identifiers(ctx, classes, facts)), encoding="utf-8")
    (out / "files.txt").write_text("\n".join(ctx.rel(p) for p in ctx.files), encoding="utf-8")
    with (out / "corpus.txt").open("w", encoding="utf-8") as fh:
        for p in ctx.files:
            if p.suffix.lower() in TEXT_EXTS or p.name in ("Dockerfile", "Jenkinsfile", "artisan") or p.name.startswith(".env"):
                fh.write(f"\n\x00FILE {ctx.rel(p)}\n")
                fh.write(redact_text(ctx.text(p), p.suffix.lower() in LANG_BY_EXT and p.suffix.lower() != ".sql"))  # names stay for the grounding check; secret values do not
        known = {ctx.rel(p) for p in ctx.files}
        for lib in facts["frontend_libraries"]:   # copied libraries under folders the walk skips (bower_components, public/vendor): real files
            for f in lib["files"]:
                if not re.search(r":\d+$", f) and f not in known:
                    known.add(f)
                    fh.write(f"\n\x00FILE {f}\n{lib['library']} {lib['version']}\n")
    return facts


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit("usage: tsd_extract.py <source_root> <out_dir> [meta_cognitive_model.json]")
    import time
    t = time.time()
    f = build(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3] if len(sys.argv) == 4 else None)
    lv = f["laravel"]
    pg = f.get("polyglot") or {}
    print(json.dumps({"seconds": round(time.time() - t, 1), "repos": [r["repo"] for r in f["repos"]],
                      "components": len(pg.get("components", [])), "methods": sum(len(c["methods"]) for c in pg.get("components", [])),
                      "component_source": pg.get("component_source"), "endpoints": len(pg.get("endpoints", [])),
                      "tables": len((pg.get("schema") or {}).get("tables", {})), "config_keys": len(pg.get("config", [])),
                      "laravel_apps": [{"repo": a["repo"], "routes": len(a["routes"]), "models": len(a["models"]),
                                        "tables": len(a["schema"]["tables"]), "commands": len(a["commands"]),
                                        "jobs": len(a["jobs"]), "events": len(a["events"]), "schedule": len(a["schedule"])} for a in lv]}))
