#!/usr/bin/env python3
"""State machine for the php-fsd-refine agent.

The agent never scores, picks a version, or writes the published FSD itself.
Each of those steps is a subcommand here, so a run can be audited and resumed
from the work root alone.

Work root (<project>/.legacyleap/fsd-refine/<project_id>/):
  input/Draft_fsd.md                  byte-exact copy of the CLI draft
  versions/v_<n>.md                   working versions; v_0 is the draft with
                                      long prose lines wrapped for the read tool
  snapshots/v_<n>.md                  pristine copy of every finished version
  evidence.json                       written by php-fsd-evidence-collector
  evaluations/v_<n>/correctness.json  written by php-fsd-correctness-evaluator
  evaluations/v_<n>/quality.json      written by php-fsd-quality-evaluator
  evaluations/v_<n>/scores.json       computed by `score`
  state.json, report.md, result.json

Exit codes: 0 ok, 1 usage or state error, 2 a subagent output must be redone
(score, end-edit, lint), 3 not a PHP project (check-evidence).
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

SCHEMA_VERSION = 1
AGENT_NAME = "php-fsd-refine"

WEIGHTS = {
    "coverage": 0.25,
    "correctness": 0.25,
    "depth": 0.15,
    "domain": 0.15,
    "diagrams": 0.10,
    "readability": 0.10,
}
QUALITY_DIMENSIONS = ("coverage", "domain", "depth", "diagrams", "readability")
VERDICT_CREDIT = {"VERIFIED": 1.0, "PARTIAL": 0.5, "UNSUPPORTED": 0.0, "CONTRADICTED": 0.0}
CONTRADICTED_PENALTY = 0.5
MIN_CLAIMS = 5

# legacyleap-ai _FSD_KPI_FIELDS; the flow reads them from Latest_fsd_metrics.json.
KPI_FIELDS = (
    "business_functions",
    "user_roles",
    "user_journeys",
    "business_rules",
    "integration_points",
    "issues_anomalies",
)
EVIDENCE_LISTS = (
    "frameworks",
    "modules",
    "entry_points",
    "user_roles",
    "entities",
    "business_rules",
    "integrations",
    "jobs",
)
STRUCTURE_LISTS = ("modules", "entry_points", "entities")

DEFAULT_THRESHOLD = 9.5
DEFAULT_MAX_ITERATIONS = 3
MAX_ITERATIONS_LIMIT = 10
PLATEAU_DELTA = 0.05
MIN_LENGTH_RATIO = 0.6
MAX_REPORTED = 30

# The TUI read tool cuts every line at 2000 characters and appends "...".
READ_LINE_LIMIT = 2000
WRAP_AT = 1000
MIN_WRAP = 200

PUBLISH_STATUSES = (
    "threshold_met",
    "max_iterations",
    "plateau",
    "loop_error",
    "passthrough_not_php",
    "passthrough_evidence_unavailable",
    "passthrough_evaluation_failed",
)
# init publishes the draft under this status, so the flow still gets a document
# if the agent stops before its final publish.
PROVISIONAL_STATUS = "in_progress"
# legacyleap-ai find_fsd_output accepts exactly one fresh file matching this.
PUBLISH_GLOB = "*/comprehend/functional_doc/*/Latest_fsd.md"

# legacyleap-ai _validate_fsd_content rejects a document whose opening contains these.
REFUSAL_WINDOW = 1500
REFUSAL_MARKERS = (
    "i apologize",
    "i'm sorry",
    "sorry, but",
    "unable to access",
    "difficulties accessing",
    "cannot access",
    "don't have access",
    "do not have access",
    "system restrictions",
    "template that you can fill",
    "template you can fill",
)
META_PATTERNS = (
    (re.compile(r"\bmcm_[a-z_]+"), "tool name"),
    (re.compile(r"\bMCP\b"), "MCP mention"),
    (re.compile(r"\b(evidence|correctness|quality|scores|state)\.json\b"), "work file name"),
    (re.compile(r"\b(correctness|coverage|quality|readability|depth|overall) score\b", re.I), "score talk"),
    (re.compile(r"\[(VERIFIED|PARTIAL|UNSUPPORTED|CONTRADICTED)\]"), "verdict label"),
    (
        re.compile(r"\b(verified|confirmed|checked) (against|in|from) (the )?(source|code|codebase|repository)\b", re.I),
        "verification note",
    ),
    (re.compile(r"\b(refinement|evaluation) (iteration|round|pass|loop)\b", re.I), "process note"),
)

HEADING_RE = re.compile(r"^#{1,3}\s+\S")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
MERMAID_OPEN_RE = re.compile(r"^\s*```\s*mermaid\b")
IMAGE_RE = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)")
MERMAID_TYPE_RE = re.compile(
    r"^(flowchart|graph|sequenceDiagram|classDiagram|stateDiagram(-v2)?|erDiagram|journey|"
    r"gantt|pie|mindmap|timeline|quadrantChart|requirementDiagram|gitGraph|block-beta)\b"
)
MERMAID_THEME_RE = re.compile(r"^\s*(%%\{|style\s|classDef\s|linkStyle\s)|:::[A-Za-z_]")
BLOCK_START_RE = re.compile(r"^(([-*+]|\d+[.)])(\s|$)|#|>|\||```|~~~|<|[=\-_*]{3,}\s*$)")
SENTENCE_END_RE = re.compile(r"[.!?][\"')\]]?\s+(?=[A-Z])")
LIST_ITEM_RE = re.compile(r"^(\s*)([-*+]|\d+[.)])(\s+)")
QUOTE_RE = re.compile(r"^(\s*>\s?)+")


class Failure(Exception):
    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def emit(payload) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_json(path: Path, payload) -> None:
    write_atomic(path, (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Failure(f"missing {path}")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Failure(f"{path} is not valid JSON: {exc}")


# ---------------------------------------------------------------- state


def load(work_root: str) -> Tuple[Path, dict]:
    root = Path(work_root).absolute()
    path = root / "state.json"
    if not path.is_file():
        raise Failure(f"no state at {path}; run init first")
    return root, read_json(path)


def save(root: Path, state: dict) -> None:
    write_json(root / "state.json", state)


def version_file(root: Path, n: int) -> Path:
    return root / "versions" / f"v_{n}.md"


def snapshot_file(root: Path, n: int) -> Path:
    return root / "snapshots" / f"v_{n}.md"


def eval_dir(root: Path, n: int) -> Path:
    return root / "evaluations" / f"v_{n}"


def entry_for(state: dict, n: int) -> dict:
    entry = state["versions"].get(str(n))
    if entry is None:
        raise Failure(f"v_{n} does not exist")
    return entry


def version_numbers(state: dict) -> List[int]:
    return sorted(int(key) for key in state["versions"])


def overall_of(state: dict, n: int) -> Optional[float]:
    entry = state["versions"][str(n)]
    return entry["overall"] if entry.get("status") == "scored" else None


def best_version(state: dict) -> Optional[int]:
    """Highest overall score; a tie goes to the later version."""
    best = None
    for n in version_numbers(state):
        score = overall_of(state, n)
        if score is not None and (best is None or score >= overall_of(state, best)):
            best = n
    return best


def restore_tampered(root: Path, state: dict) -> List[str]:
    """Put back finished versions that a subagent edited by mistake."""
    restored = []
    for n in version_numbers(state):
        entry = state["versions"][str(n)]
        expected = entry.get("sha256")
        path = version_file(root, n)
        if not expected or entry.get("status") in ("editing", "lint_failed", "failed"):
            continue
        if not path.is_file() or sha256_file(path) != expected:
            shutil.copyfile(snapshot_file(root, n), path)
            restored.append(f"v_{n}")
    return restored


def version_summary(state: dict) -> List[dict]:
    summary = []
    for n in version_numbers(state):
        entry = state["versions"][str(n)]
        summary.append(
            {
                "version": n,
                "base": entry.get("base"),
                "status": entry["status"],
                "overall": entry.get("overall"),
                "scores": entry.get("scores"),
            }
        )
    return summary


def decide(state: dict) -> Tuple[str, Optional[str]]:
    for n in version_numbers(state):
        status = state["versions"][str(n)]["status"]
        if status in ("editing", "lint_failed", "evaluating"):
            raise Failure(f"v_{n} is still {status}; finish it (end-edit, fail-version, score or eval-failed) first")
    best = best_version(state)
    if best is None:
        return "publish", "passthrough_evaluation_failed"
    if overall_of(state, best) >= state["threshold"]:
        return "publish", "threshold_met"
    edits = [n for n in version_numbers(state) if n > 0]
    if len(edits) >= state["max_iterations"]:
        return "publish", "max_iterations"
    if len(edits) >= 2:
        recent = edits[-2:]
        earlier = [overall_of(state, n) for n in version_numbers(state) if n < recent[0]]
        latest = [overall_of(state, n) for n in recent]
        earlier_best = max((s for s in earlier if s is not None), default=None)
        recent_best = max((s for s in latest if s is not None), default=None)
        if earlier_best is not None and (recent_best is None or recent_best < earlier_best + PLATEAU_DELTA):
            return "publish", "plateau"
    return "edit", None


# ---------------------------------------------------------------- markdown


def outside_fences(lines: List[str]) -> Iterator[Tuple[int, str]]:
    in_fence = False
    for index, line in enumerate(lines):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            yield index, line


def headings(text: str) -> List[str]:
    return [line.strip() for _, line in outside_fences(text.split("\n")) if HEADING_RE.match(line)]


def missing_headings(expected: List[str], actual: List[str]) -> List[str]:
    missing = []
    position = 0
    for heading in expected:
        try:
            position = actual.index(heading, position) + 1
        except ValueError:
            missing.append(heading)
    return missing


def word_count(text: str) -> int:
    return len(re.findall(r"\w+", text))


def wrappable(line: str) -> bool:
    if line.startswith(("    ", "\t")):
        return False
    if line.lstrip().startswith(("#", "|", "<", "!", "[")):
        return False
    return line.count("|") < 2


def continuation_prefix(line: str) -> str:
    quote = QUOTE_RE.match(line)
    if quote:
        return quote.group(0)
    item = LIST_ITEM_RE.match(line)
    if item:
        return " " * len(item.group(0))
    return re.match(r"^\s*", line).group(0)


def safe_cut(line: str, cut: int) -> bool:
    before, after = line[:cut], line[cut:].lstrip()
    if not after or BLOCK_START_RE.match(after):
        return False
    if before.count("`") % 2 or before.count("**") % 2:
        return False
    return before.count("[") == before.count("]") and before.count("(") == before.count(")")


def find_cut(line: str, floor: int) -> Optional[int]:
    low = max(MIN_WRAP, floor + 1)
    sentence_ends = [m.end() for m in SENTENCE_END_RE.finditer(line, 0, WRAP_AT + 1)]
    spaces = [m.end() for m in re.finditer(r"\s+", line[: WRAP_AT + 1])]
    for candidates in (sentence_ends, spaces):
        for cut in reversed(candidates):
            if low <= cut <= WRAP_AT and safe_cut(line, cut):
                return cut
    return None


def split_line(line: str) -> List[str]:
    prefix = continuation_prefix(line)
    pieces: List[str] = []
    rest = line
    while len(rest) > WRAP_AT:
        cut = find_cut(rest, len(prefix) if pieces else 0)
        if cut is None:
            break
        pieces.append(rest[:cut].rstrip())
        rest = prefix + rest[cut:].lstrip()
    pieces.append(rest)
    return pieces


def soft_wrap(text: str) -> Tuple[str, int]:
    """Split long prose lines at sentence boundaries; Markdown renders them unchanged."""
    out: List[str] = []
    wrapped = 0
    in_fence = False
    for line in text.split("\n"):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence or len(line) <= WRAP_AT or not wrappable(line):
            out.append(line)
            continue
        pieces = split_line(line)
        wrapped += len(pieces) > 1
        out.extend(pieces)
    return "\n".join(out), wrapped


class MermaidValidator:
    def __init__(self, path: Path) -> None:
        self.path = path

    def check(self, code: str) -> Tuple[bool, str]:
        try:
            done = subprocess.run(
                [sys.executable, str(self.path), "--stdin", "--json"],
                input=code,
                capture_output=True,
                text=True,
                timeout=120,
            )
            out = done.stdout
            payload = json.loads(out[out.index("{") : out.rindex("}") + 1])
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            return False, f"validator failed: {exc}"
        if payload.get("valid"):
            return True, str(payload.get("type", ""))
        return False, str(payload.get("message", "invalid"))


def find_validator(root: Optional[Path]) -> Optional[MermaidValidator]:
    """validate_mermaid.py needs Node 20+ or Bun and calls every diagram invalid without one, so probe it first."""
    override = os.environ.get("PHP_FSD_REFINE_MERMAID_VALIDATOR", "")
    if override == "none":
        return None
    candidates = [Path(override)] if override else []
    if root is not None:
        candidates.append(root.parent.parent / "tool" / "leap-os" / "validate_mermaid.py")
    candidates.append(Path(".legacyleap/tool/leap-os/validate_mermaid.py"))
    for path in candidates:
        if path.is_file():
            validator = MermaidValidator(path)
            return validator if validator.check("flowchart TD\n    A --> B")[0] else None
    return None


def mermaid_blocks(lines: List[str]) -> Iterator[Tuple[int, List[str]]]:
    index = 0
    while index < len(lines):
        if MERMAID_OPEN_RE.match(lines[index]):
            end = index + 1
            while end < len(lines) and not FENCE_RE.match(lines[end]):
                end += 1
            yield index + 2, lines[index + 1 : end]
            index = end + 1
        else:
            index += 1


def mermaid_errors(line_no: int, body: List[str], validator: Optional[MermaidValidator]) -> List[str]:
    statements = [line.strip() for line in body if line.strip() and not re.match(r"^\s*%%(?!\{)", line)]
    if not statements:
        return [f"line {line_no}: empty mermaid block"]
    errors = []
    if not MERMAID_TYPE_RE.match(statements[0]):
        errors.append(f"line {line_no}: mermaid block must start with a diagram type such as 'flowchart TD'")
    class_diagram = statements[0].startswith("classDiagram")
    for offset, line in enumerate(body):
        stripped = line.strip()
        if MERMAID_THEME_RE.search(stripped) or (not class_diagram and re.match(r"^class\s", stripped)):
            errors.append(f"line {line_no + offset}: mermaid styling is not allowed ({stripped[:60]})")
    if not errors and validator is not None:
        valid, message = validator.check("\n".join(body))
        if not valid:
            errors.append(f"line {line_no}: invalid mermaid: {message[:200]}")
    return errors


def lint(text: str, draft: str, validator: Optional[MermaidValidator]) -> List[str]:
    if not text.strip():
        return ["document is empty"]
    errors: List[str] = []
    lines = text.split("\n")
    if sum(1 for line in lines if FENCE_RE.match(line)) % 2:
        errors.append("a code fence is never closed")
    missing = missing_headings(headings(draft), headings(text))
    if missing:
        errors.append("draft headings missing or out of order: " + "; ".join(missing[:5]))
    draft_words, words = word_count(draft), word_count(text)
    if draft_words and words < MIN_LENGTH_RATIO * draft_words:
        errors.append(f"document shrank to {round(100 * words / draft_words)}% of the draft's words")
    for index, line in outside_fences(lines):
        n = index + 1
        for match in IMAGE_RE.finditer(line):
            if not re.match(r"(?i)(https?|data):", match.group(1)):
                errors.append(f"line {n}: image link to a local file ({match.group(1)[:80]}); use an inline mermaid block")
        if "{width=" in line:
            errors.append(f"line {n}: leftover image attribute {{width=...}}")
        if len(line) > READ_LINE_LIMIT:
            errors.append(f"line {n}: {len(line)} characters; keep lines under {WRAP_AT}")
        elif len(line) == READ_LINE_LIMIT + 3 and line.endswith("..."):
            errors.append(f"line {n}: ends where the read tool truncates lines; restore the full text")
        for pattern, label in META_PATTERNS:
            found = pattern.search(line)
            if found:
                errors.append(f"line {n}: {label} in published text ({found.group(0)})")
    opening = text.strip().lower()[:REFUSAL_WINDOW]
    if opening.startswith("cat:"):
        errors.append("document starts like a file-read error ('cat:')")
    errors.extend(f"refusal-style wording near the top ({marker})" for marker in REFUSAL_MARKERS if marker in opening)
    for line_no, body in mermaid_blocks(lines):
        errors.extend(mermaid_errors(line_no, body, validator))
    return errors


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[*_`#>|]", " ", text.lower())).strip()


# ---------------------------------------------------------------- edit guard
#
# The editor sees only the PHP evidence pack and the MCP tools, and cannot run
# scripts. These checks keep an edit from losing what the base version already
# earned, and give the editor an exact list of the code-speak that costs the
# domain score. Both run on the version's text alone.

MIN_BASE_LENGTH_RATIO = 0.85
MAX_NAMES_LOST_RATIO = 0.15
DOMAIN_SLACK = 2
MAX_SCAN_HITS = 60

# "See the Sign in journey for the complete logic": a statement replaced by a pointer. It reads as tidy
# de-duplication, but the rule loses its condition and outcome, so depth and coverage fall.
DEFERRAL_RE = re.compile(
    r"\b(?:see|refer to|described in|covered in|detailed in)\s+(?:the\s+)?[^.\n]{0,90}?\b(?:journeys?|sections?)\b",
    re.I,
)
MAX_NEW_DEFERRALS = 1

DOMAIN_PATTERNS = (
    (re.compile(r"\b[\w./-]+\.(?:php|inc|sql|js|json|xml|ya?ml|ini|env|db|html?|css)\b"), "file name"),
    (re.compile(r"\b\w+(?:::|->)\w+"), "code reference"),
    (re.compile(r"\$(?:_[A-Z]+|[a-z]\w*)\b"), "PHP variable"),
    (
        re.compile(
            r"\b[A-Z][A-Za-z]*(?:Controller|Service|Repository|Middleware|Model|Provider|Handler|Manager|Factory"
            r"|Helper|Listener|Policy)\b"
        ),
        "class name",
    ),
    (re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b"), "snake_case name"),
    (re.compile(r"\b[a-z]+[A-Z][A-Za-z0-9]*\b"), "camelCase name"),
    (re.compile(r"\b\w+\(\)"), "function call"),
    (re.compile(r"https?://\S+"), "URL"),
    (re.compile(r"(?<![\w/:.])/[A-Za-z0-9_{}-]+(?:/[A-Za-z0-9_{}.:-]+)+"), "URL path"),
    (re.compile(r"\b(?:GET|POST|PUT|PATCH|DELETE)\s+/"), "HTTP verb"),
    (re.compile(r"\b(?:SELECT\b.+\bFROM|INSERT INTO|DELETE FROM|CREATE TABLE|UPDATE\s+\w+\s+SET)\b"), "SQL"),
    (re.compile(r"\b(?:Eloquent|artisan|PDO|ORM|(?i:middleware|controllers?|namespaces?))\b"), "framework term"),
)


def domain_hits(text: str) -> List[dict]:
    """Code identifiers and framework talk in prose, tables and headings (code fences are skipped)."""
    hits: List[dict] = []
    for index, line in outside_fences(text.split("\n")):
        line = IMAGE_RE.sub(" ", line)  # a dead image link is the lint's business, not code-speak
        taken: List[Tuple[int, int]] = []
        for pattern, kind in DOMAIN_PATTERNS:
            for match in pattern.finditer(line):
                start, end = match.span()
                if any(start < other_end and other_start < end for other_start, other_end in taken):
                    continue
                taken.append((start, end))
                hits.append({"line": index + 1, "token": match.group(0)[:80], "kind": kind})
    return sorted(hits, key=lambda hit: hit["line"])


def kpi_names(quality: dict) -> List[str]:
    items = quality.get("kpi_items") if isinstance(quality, dict) else None
    items = items if isinstance(items, dict) else {}
    names: List[str] = []
    for field in KPI_FIELDS:
        values = items.get(field, [])
        for name in values if isinstance(values, list) else []:
            if isinstance(name, str) and name.strip() and name.strip() not in names:
                names.append(name.strip())
    return names


def mermaid_count(text: str) -> int:
    return sum(1 for _ in mermaid_blocks(text.split("\n")))


def refuted_text(correctness) -> str:
    """The claims the evaluator found false or baseless; the editor may remove what they name."""
    claims = correctness.get("claims") if isinstance(correctness, dict) else None
    parts = []
    for claim in claims if isinstance(claims, list) else []:
        if isinstance(claim, dict) and str(claim.get("verdict", "")).upper() in ("CONTRADICTED", "UNSUPPORTED"):
            parts.append(str(claim.get("claim", "")))
    return normalize(" ".join(parts))


def base_guard(base: str, text: str, names: List[str], refuted: str = "") -> List[str]:
    """What an edit may not lose from the version it started from."""
    errors: List[str] = []
    base_flat, flat = normalize(base), normalize(text)
    present = [name for name in names if normalize(name) in base_flat]
    lost = [
        name for name in present
        if normalize(name) not in flat and not (refuted and normalize(name) in refuted)
    ]
    if len(lost) > max(2, int(MAX_NAMES_LOST_RATIO * len(present))):
        errors.append(
            f"{len(lost)} of {len(present)} named items of the base version are gone ("
            + "; ".join(lost[:6])
            + "); restore them, or keep them in a shorter form"
        )
    removed = mermaid_count(base) - mermaid_count(text)
    if removed > 0:
        errors.append(f"{removed} diagram(s) of the base version were removed; keep every diagram")
    base_words, words = word_count(base), word_count(text)
    if base_words and words < MIN_BASE_LENGTH_RATIO * base_words:
        errors.append(
            f"document shrank to {round(100 * words / base_words)}% of the base version's words; "
            "do not drop correct content"
        )
    pointers = len(DEFERRAL_RE.findall(text)) - len(DEFERRAL_RE.findall(base))
    if pointers > MAX_NEW_DEFERRALS:
        errors.append(
            f"{pointers} statements now only point to another section ('See the ... journey'); "
            "state the condition, value and outcome in place and keep the other mention to one short sentence"
        )
    base_hits, hits = domain_hits(base), domain_hits(text)
    if len(hits) > len(base_hits) + DOMAIN_SLACK:
        fresh = [hit for hit in hits if hit["token"] not in {old["token"] for old in base_hits}]
        sample = "; ".join(f"line {hit['line']} {hit['token']}" for hit in fresh[:5])
        errors.append(f"{len(hits)} code identifiers in prose, up from {len(base_hits)} in the base version ({sample})")
    return errors


# ---------------------------------------------------------------- evaluations


def common_problems(data, evaluator: str, n: int, token: str) -> List[str]:
    if not isinstance(data, dict):
        return ["evaluation must be a JSON object"]
    problems = []
    if data.get("evaluator") != evaluator:
        problems.append(f"evaluator must be {evaluator!r}")
    if str(data.get("version")) != str(n):
        problems.append(f"version must be {n}")
    if data.get("token") != token:
        problems.append("token does not match this evaluation round (stale or copied output)")
    return problems


def correctness_problems(data, n: int, token: str) -> List[str]:
    problems = common_problems(data, "correctness", n, token)
    if problems:
        return problems
    claims = data.get("claims")
    if not isinstance(claims, list) or len(claims) < MIN_CLAIMS:
        return [f"claims must list at least {MIN_CLAIMS} checked claims"]
    for index, claim in enumerate(claims):
        if not isinstance(claim, dict) or not str(claim.get("claim", "")).strip():
            problems.append(f"claims[{index}] needs a claim")
        elif str(claim.get("verdict", "")).upper() not in VERDICT_CREDIT:
            problems.append(f"claims[{index}] verdict must be one of {', '.join(VERDICT_CREDIT)}")
    return problems[:10]


def quality_problems(data, n: int, token: str) -> List[str]:
    problems = common_problems(data, "quality", n, token)
    if problems:
        return problems
    scores = data.get("scores")
    if not isinstance(scores, dict):
        return ["scores must be an object"]
    for key in QUALITY_DIMENSIONS:
        value = scores.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 10:
            problems.append(f"scores.{key} must be a number from 0 to 10")
    if not isinstance(data.get("gaps", []), list):
        problems.append("gaps must be a list")
    kpi = data.get("kpi_items", {})
    if not isinstance(kpi, dict) or not all(isinstance(kpi.get(field, []), list) for field in KPI_FIELDS):
        problems.append("kpi_items must map each KPI field to a list of names")
    return problems


def claim_counts(claims: List[dict]) -> Dict[str, int]:
    counts = {verdict.lower(): 0 for verdict in VERDICT_CREDIT}
    for claim in claims:
        counts[str(claim["verdict"]).lower()] += 1
    counts["checked"] = len(claims)
    return counts


def correctness_score(counts: Dict[str, int]) -> float:
    credit = sum(weight * counts[verdict.lower()] for verdict, weight in VERDICT_CREDIT.items())
    raw = 10 * credit / counts["checked"] - CONTRADICTED_PENALTY * counts["contradicted"]
    return round(max(0.0, raw), 2)


def kpi_counts(root: Path, version: Optional[int], text: str) -> Dict[str, int]:
    """Count only the KPI names the quality evaluator listed that really appear in the document."""
    counts = {field: 0 for field in KPI_FIELDS}
    if version is None:
        return counts
    try:
        items = read_json(eval_dir(root, version) / "quality.json").get("kpi_items") or {}
    except Failure:
        return counts
    haystack = normalize(text)
    for field in KPI_FIELDS:
        names = {normalize(name) for name in items.get(field, []) if isinstance(name, str)}
        counts[field] = sum(1 for name in names if name and name in haystack)
    return counts


def publish_target(root: Path, raw: str) -> Path:
    output = Path(raw).absolute()
    if not fnmatch.fnmatchcase(output.as_posix(), PUBLISH_GLOB):
        raise Failure(f"output must match {PUBLISH_GLOB}; got {output}")
    if root in output.parents:
        raise Failure(f"output {output} is inside the work root")
    return output


def publish_document(root: Path, state: dict, output: Path, status: str, version: Optional[int]) -> Path:
    """Write the draft (version None) or a scored version to output, plus the metrics sidecar."""
    source = root / "input" / "Draft_fsd.md" if version is None else version_file(root, version)
    data = source.read_bytes()
    write_atomic(output, data)
    metrics = {
        "refine_status": status,
        "refine_agent": AGENT_NAME,
        "refined_version": version,
        "overall_score": overall_of(state, version) if version is not None else None,
        "threshold": state["threshold"],
    }
    metrics.update(kpi_counts(root, version, data.decode("utf-8", errors="replace")))
    metrics_path = output.parent / "Latest_fsd_metrics.json"
    write_json(metrics_path, metrics)
    return metrics_path


# ---------------------------------------------------------------- commands


# ---------------------------------------------------------------- source and MCM
#
# Like the Java refinement, the agents read the legacy code from disk and the scan's
# MCM when the flow copied them in. MCP stays the fallback for whatever is missing.

SOURCE_LINK = "source"
SOURCE_SKIP_DIRS = {".git", ".svn", ".idea", "vendor", "node_modules", "tests", "test", "storage", "cache", "tmp"}
PHP_SUFFIXES = (".php", ".phtml", ".inc")
PHP_MARKERS = ("composer.json", "artisan", "wp-config.php", "system/core/CodeIgniter.php", "index.php")
SAMPLE_FILES = 25
MCM_MAX_BYTES = 512 * 1024 * 1024
MCM_DIGEST_PARTS = 400
MCM_DIGEST_CALLS = 120
INTENT_CHARS = 280


def source_profile(src: Path) -> dict:
    """What the tree holds, without reading file contents: the evidence collector's PHP gate."""
    by_extension: Dict[str, int] = {}
    php_files: List[str] = []
    top_dirs: Dict[str, int] = {}
    total = 0
    for current, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d.lower() not in SOURCE_SKIP_DIRS)
        for name in files:
            total += 1
            suffix = Path(name).suffix.lower() or name.lower()
            by_extension[suffix] = by_extension.get(suffix, 0) + 1
            if suffix in PHP_SUFFIXES:
                rel = (Path(current) / name).relative_to(src).as_posix()
                php_files.append(rel)
                top = rel.split("/", 1)[0] if "/" in rel else "."
                top_dirs[top] = top_dirs.get(top, 0) + 1
    composer = {}
    for candidate in sorted(src.glob("composer.json")) + sorted(src.glob("*/composer.json")):
        try:
            composer = json.loads(candidate.read_text(encoding="utf-8")).get("require", {}) or {}
            break
        except (OSError, ValueError, AttributeError):
            continue
    markers = [m for m in PHP_MARKERS if (src / m).exists() or any(src.glob(f"*/{m}"))]
    php_files.sort(key=lambda rel: (rel.count("/"), rel))
    return {
        "root": str(src),
        "files": total,
        "by_extension": dict(sorted(by_extension.items(), key=lambda item: -item[1])[:15]),
        "php_files": len(php_files),
        "php_by_top_dir": dict(sorted(top_dirs.items(), key=lambda item: -item[1])[:15]),
        "sample_php_files": php_files[:SAMPLE_FILES],
        "composer_require": sorted(composer)[:40] if isinstance(composer, dict) else [],
        "markers": markers,
        "skipped_dirs": sorted(SOURCE_SKIP_DIRS),
    }


def mcm_digest(path: Path) -> dict:
    """A compact view of the scan's MCM, as the Java pipeline's project digest gives its evaluators."""
    size = path.stat().st_size
    if size > MCM_MAX_BYTES:
        return {"source": str(path), "skipped": f"MCM is {size // (1024 * 1024)} MB; use MCP for the graph"}
    try:
        mcm = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"source": str(path), "skipped": f"MCM is not readable JSON: {exc}"}
    nodes = mcm.get("nodes") if isinstance(mcm, dict) else None
    nodes = nodes if isinstance(nodes, dict) else {}
    parts = [p for p in nodes.get("parts", []) if isinstance(p, dict)]
    kinds: Dict[str, int] = {}
    languages: Dict[str, int] = {}
    for part in parts:
        identity = part.get("identity") or {}
        kinds[str(part.get("kind"))] = kinds.get(str(part.get("kind")), 0) + 1
        language = str(identity.get("language") or "")
        languages[language] = languages.get(language, 0) + 1

    def rank(part: dict) -> Tuple[int, str]:
        kind = str(part.get("kind") or "")
        return ({"Module": 0, "Class": 1, "Interface": 1, "Function": 2}.get(kind, 3), str((part.get("identity") or {}).get("name")))

    listed = []
    for part in sorted(parts, key=rank)[:MCM_DIGEST_PARTS]:
        identity = part.get("identity") or {}
        cognitive = part.get("cognitive") or {}
        listed.append(
            {
                "name": identity.get("name"),
                "kind": part.get("kind"),
                "ref": f"{identity.get('file_path')}:{identity.get('line_start')}",
                "intent": str(cognitive.get("intent") or "")[:INTENT_CHARS],
            }
        )
    calls = []
    for call in [c for c in nodes.get("boundary_calls", []) if isinstance(c, dict)][:MCM_DIGEST_CALLS]:
        calls.append(
            {
                "name": call.get("display_name"),
                "type": call.get("call_type"),
                "direction": call.get("call_direction"),
                "key": call.get("portable_key"),
            }
        )
    assemblies = [
        {"name": (a.get("identity") or {}).get("name") or a.get("id"), "kind": a.get("kind")}
        for a in nodes.get("assemblies", []) if isinstance(a, dict)
    ][:50]
    return {
        "source": str(path),
        "project": (mcm.get("metadata") or {}).get("name") if isinstance(mcm, dict) else None,
        "counts": {"parts": len(parts), "by_kind": kinds, "by_language": languages,
                   "boundary_calls": len(nodes.get("boundary_calls", []) or [])},
        "assemblies": assemblies,
        "parts": listed,
        "boundary_calls": calls,
    }


def attach_inputs(root: Path, source: str, mcm: str) -> Dict[str, str]:
    """Link the source tree into the work root and digest the MCM; missing inputs are not errors."""
    found = {"source": "", "source_profile": "", "mcm_digest": "", "input_notes": []}
    if source:
        src = Path(source).expanduser()
        if src.is_dir():
            link = root / SOURCE_LINK
            link.symlink_to(src.resolve(), target_is_directory=True)
            profile = root / "source_profile.json"
            write_json(profile, source_profile(src.resolve()))
            found.update(source=str(link), source_profile=str(profile))
        else:
            found["input_notes"].append(f"source {source} is not a directory; agents use MCP for code")
    if mcm:
        path = Path(mcm).expanduser()
        if path.is_file():
            digest = root / "mcm_digest.json"
            write_json(digest, mcm_digest(path))
            found["mcm_digest"] = str(digest)
        else:
            found["input_notes"].append(f"MCM {mcm} not found; agents use MCP for the graph")
    return found


def inputs_of(state: dict) -> Dict[str, str]:
    inputs = state.get("inputs") or {}
    return {key: inputs.get(key, "") for key in ("source", "source_profile", "mcm_digest")}


def cmd_init(args) -> int:
    project_id = args.project_id.strip()
    if not project_id or project_id in (".", "..") or re.search(r"[/\\\s]", project_id):
        raise Failure(f"invalid project_id {args.project_id!r}; use a single directory name")
    root = Path(args.work_root).absolute()
    if root.name != project_id or root.parent.name != "fsd-refine":
        raise Failure(f"work root must end with fsd-refine/{project_id}, got {root}")
    if fnmatch.fnmatchcase(root.as_posix() + "/", "*/comprehend/functional_doc/*") or "/fsd-output/" in root.as_posix():
        raise Failure(f"work root {root} would be picked up as FSD output; keep it under .legacyleap/fsd-refine")
    if not 0 < args.threshold <= 10:
        raise Failure("threshold must be greater than 0 and at most 10")
    if not 0 <= args.max_iterations <= MAX_ITERATIONS_LIMIT:
        raise Failure(f"max-iterations must be between 0 and {MAX_ITERATIONS_LIMIT}")
    output = publish_target(root, args.output)
    source = Path(args.input)
    if not source.is_file():
        raise Failure(f"draft not found at {source}")
    raw = source.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Failure(f"draft is not UTF-8: {exc}")
    if not text.strip():
        raise Failure(f"draft at {source} is empty")

    if root.exists():
        shutil.rmtree(root)
    for sub in ("input", "versions", "snapshots", "evaluations"):
        (root / sub).mkdir(parents=True)
    inputs = attach_inputs(root, args.source, args.mcm)
    draft = root / "input" / "Draft_fsd.md"
    draft.write_bytes(raw)
    wrapped, wrapped_lines = soft_wrap(text)
    v0 = version_file(root, 0)
    v0.write_text(wrapped, encoding="utf-8")
    shutil.copyfile(v0, snapshot_file(root, 0))
    state = {
        "schema_version": SCHEMA_VERSION,
        "agent": AGENT_NAME,
        "project_id": project_id,
        "application_id": args.application_id,
        "input": str(source.absolute()),
        "input_sha256": hashlib.sha256(raw).hexdigest(),
        "output": str(output),
        "threshold": args.threshold,
        "max_iterations": args.max_iterations,
        "created_at": now(),
        "evidence": {"status": "pending"},
        "inputs": inputs,
        "versions": {"0": {"origin": "draft", "status": "created", "sha256": sha256_file(v0), "created_at": now()}},
    }
    metrics_path = publish_document(root, state, output, PROVISIONAL_STATUS, None)
    state["published"] = {
        "status": PROVISIONAL_STATUS,
        "output": str(output),
        "metrics": str(metrics_path),
        "version": None,
        "published_at": now(),
    }
    save(root, state)
    emit(
        {
            "work_root": str(root),
            "draft": str(draft),
            "version": 0,
            "document": str(v0),
            "wrapped_lines": wrapped_lines,
            "output": str(output),
            "published": PROVISIONAL_STATUS,
            "threshold": args.threshold,
            "max_iterations": args.max_iterations,
            **inputs,
        }
    )
    return 0


def evidence_problems(evidence, project_id: str) -> List[str]:
    if not isinstance(evidence, dict):
        return ["evidence must be a JSON object"]
    problems = []
    if evidence.get("schema_version") != SCHEMA_VERSION:
        problems.append(f"schema_version must be {SCHEMA_VERSION}")
    if str(evidence.get("project_id", "")) != project_id:
        problems.append(f"project_id must be {project_id!r}")
    if not isinstance(evidence.get("is_php"), bool):
        problems.append("is_php must be true or false")
    if not isinstance(evidence.get("language_evidence"), dict):
        problems.append("language_evidence must be an object")
    if evidence.get("is_php") is True:
        for key in EVIDENCE_LISTS:
            value = evidence.get(key)
            if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
                problems.append(f"{key} must be a list of objects")
        journeys = evidence.get("journeys", [])
        if not isinstance(journeys, list) or not all(isinstance(item, dict) for item in journeys):
            problems.append("journeys must be a list of objects")
        if not problems and not any(evidence[key] for key in STRUCTURE_LISTS):
            problems.append("no modules, entry points or entities: the MCM graph has nothing for this project")
    return problems


def cmd_check_evidence(args) -> int:
    root, state = load(args.work_root)
    path = root / "evidence.json"
    try:
        evidence = read_json(path)
        problems = evidence_problems(evidence, state["project_id"])
    except Failure as exc:
        evidence, problems = None, [str(exc)]
    if problems:
        state["evidence"] = {"status": "invalid", "problems": problems, "checked_at": now()}
        save(root, state)
        emit({"evidence": "invalid", "problems": problems})
        return 1
    if not evidence["is_php"]:
        state["evidence"] = {"status": "not_php", "checked_at": now()}
        save(root, state)
        emit({"evidence": "not_php", "language_evidence": evidence["language_evidence"]})
        return 3
    counts = {key: len(evidence[key]) for key in EVIDENCE_LISTS}
    counts["journeys"] = len(evidence.get("journeys", []))
    state["evidence"] = {"status": "php", "counts": counts, "checked_at": now()}
    save(root, state)
    emit({"evidence": "php", "counts": counts})
    return 0


def cmd_begin_eval(args) -> int:
    root, state = load(args.work_root)
    if state["evidence"].get("status") != "php":
        raise Failure("evidence has not been accepted; run check-evidence first")
    n = args.version
    entry = entry_for(state, n)
    if entry["status"] not in ("created", "edited", "evaluating", "scored", "evaluation_failed"):
        raise Failure(f"v_{n} is {entry['status']}; it cannot be evaluated")
    restore_tampered(root, state)
    document = version_file(root, n)
    directory = eval_dir(root, n)
    directory.mkdir(parents=True, exist_ok=True)
    for name in ("correctness.json", "quality.json", "scores.json"):
        (directory / name).unlink(missing_ok=True)
    token = secrets.token_hex(8)
    for key in ("overall", "scores", "claims", "reason"):
        entry.pop(key, None)
    entry.update(status="evaluating", eval={"token": token, "document_sha256": sha256_file(document), "issued_at": now()})
    save(root, state)
    emit(
        {
            "version": n,
            "token": token,
            "document": str(document),
            "draft": str(version_file(root, 0)),
            "evidence": str(root / "evidence.json"),
            "correctness_output": str(directory / "correctness.json"),
            "quality_output": str(directory / "quality.json"),
            **inputs_of(state),
        }
    )
    return 0


def cmd_score(args) -> int:
    root, state = load(args.work_root)
    n = args.version
    entry = entry_for(state, n)
    issued = entry.get("eval")
    if entry["status"] not in ("evaluating", "scored") or not issued:
        raise Failure(f"v_{n} has no open evaluation; run begin-eval first")
    if sha256_file(version_file(root, n)) != issued["document_sha256"]:
        raise Failure(f"v_{n} changed after begin-eval; run begin-eval again")
    directory = eval_dir(root, n)
    outputs, retry = {}, {}
    for evaluator, filename, check in (
        ("php-fsd-correctness-evaluator", "correctness.json", correctness_problems),
        ("php-fsd-quality-evaluator", "quality.json", quality_problems),
    ):
        try:
            data = read_json(directory / filename)
            problems = check(data, n, issued["token"])
        except Failure as exc:
            data, problems = None, [str(exc)]
        if problems:
            retry[evaluator] = problems
        else:
            outputs[filename] = data
    if retry:
        emit({"version": n, "retry": retry})
        return 2

    claims = claim_counts(outputs["correctness.json"]["claims"])
    scores = {"correctness": correctness_score(claims)}
    scores.update({key: round(float(outputs["quality.json"]["scores"][key]), 2) for key in QUALITY_DIMENSIONS})
    overall = round(sum(WEIGHTS[key] * scores[key] for key in WEIGHTS), 2)
    write_json(
        directory / "scores.json",
        {"version": n, "overall": overall, "scores": scores, "weights": WEIGHTS, "claims": claims, "computed_at": now()},
    )
    entry.update(status="scored", overall=overall, scores=scores, claims=claims, scored_at=now())
    save(root, state)
    best = best_version(state)
    emit(
        {
            "version": n,
            "overall": overall,
            "scores": scores,
            "claims": claims,
            "best_version": best,
            "best_overall": overall_of(state, best),
            "threshold": state["threshold"],
        }
    )
    return 0


def cmd_eval_failed(args) -> int:
    root, state = load(args.work_root)
    entry = entry_for(state, args.version)
    entry.update(status="evaluation_failed", reason=args.reason, failed_at=now())
    save(root, state)
    emit({"version": args.version, "status": "evaluation_failed"})
    return 0


def cmd_next_step(args) -> int:
    _, state = load(args.work_root)
    action, status = decide(state)
    best = best_version(state)
    print(f"{action} {status}" if status else action)
    emit(
        {
            "best_version": best,
            "best_overall": overall_of(state, best) if best is not None else None,
            "edits": len([n for n in version_numbers(state) if n > 0]),
            "max_iterations": state["max_iterations"],
            "threshold": state["threshold"],
        }
    )
    return 0


def cmd_begin_edit(args) -> int:
    root, state = load(args.work_root)
    action, status = decide(state)
    if action != "edit":
        raise Failure(f"next-step is 'publish {status}'; no further edits")
    restore_tampered(root, state)
    base = best_version(state)
    n = max(version_numbers(state)) + 1
    target = version_file(root, n)
    shutil.copyfile(version_file(root, base), target)
    state["versions"][str(n)] = {
        "origin": "edit",
        "base": base,
        "base_sha256": state["versions"][str(base)]["sha256"],
        "status": "editing",
        "attempts": 0,
        "created_at": now(),
    }
    save(root, state)
    base_dir = eval_dir(root, base)
    brief = edit_brief(root, state, n, base)
    brief_path = root / "briefs" / f"v_{n}.json"
    write_json(brief_path, brief)
    emit(
        {
            "version": n,
            "target": str(target),
            "base_version": base,
            "base_document": str(version_file(root, base)),
            "draft": str(version_file(root, 0)),
            "evidence": str(root / "evidence.json"),
            "correctness": str(base_dir / "correctness.json"),
            "quality": str(base_dir / "quality.json"),
            "scores": str(base_dir / "scores.json"),
            "brief": str(brief_path),
            **inputs_of(state),
        }
    )
    return 0


def edit_brief(root: Path, state: dict, n: int, base: int) -> dict:
    """What the editor must keep, the code-speak to remove, and what earlier attempts got wrong."""
    base_text = version_file(root, base).read_text(encoding="utf-8")
    try:
        names = kpi_names(read_json(eval_dir(root, base) / "quality.json"))
    except Failure:
        names = []
    hits = domain_hits(base_text)
    base_scores = state["versions"][str(base)].get("scores") or {}
    attempts = []
    for m in version_numbers(state):
        entry = state["versions"][str(m)]
        if m <= base or m >= n:  # only edits made after the base: its ancestors are not failed attempts
            continue
        item = {"version": m, "base": entry.get("base"), "status": entry["status"]}
        if entry["status"] == "scored":
            scores = entry.get("scores") or {}
            changes = {}
            for key, value in scores.items():
                before = base_scores.get(key)
                if isinstance(value, (int, float)) and isinstance(before, (int, float)) and round(value - before, 2):
                    changes[key] = round(value - before, 2)
            item["overall"] = entry.get("overall")
            item["changes_vs_base"] = changes
            item["its_quality"] = str(eval_dir(root, m) / "quality.json")
        else:
            item["problems"] = (entry.get("lint_errors") or [entry.get("reason", "")])[:8]
        attempts.append(item)
    return {
        "version": n,
        "base_version": base,
        "must_keep": {
            "named_items": names[:200],
            "diagrams": mermaid_count(base_text),
            "minimum_words": int(MIN_BASE_LENGTH_RATIO * word_count(base_text)),
        },
        "code_speak": {"total": len(hits), "first": hits[:MAX_SCAN_HITS]},
        "earlier_attempts": attempts,
    }


def guard_against_base(root: Path, entry: dict, text: str) -> List[str]:
    base = entry.get("base")
    if base is None:
        return []
    try:
        names = kpi_names(read_json(eval_dir(root, base) / "quality.json"))
    except Failure:
        names = []
    try:
        refuted = refuted_text(read_json(eval_dir(root, base) / "correctness.json"))
    except Failure:
        refuted = ""
    return base_guard(version_file(root, base).read_text(encoding="utf-8"), text, names, refuted)


def cmd_end_edit(args) -> int:
    root, state = load(args.work_root)
    n = args.version
    entry = entry_for(state, n)
    if entry["status"] not in ("editing", "lint_failed"):
        raise Failure(f"v_{n} is {entry['status']}; only an open edit can be finished")
    restored = restore_tampered(root, state)
    target = version_file(root, n)
    errors: List[str] = []
    if not target.is_file():
        errors.append(f"{target} is missing")
    else:
        if sha256_file(target) == entry["base_sha256"]:
            errors.append("the target is unchanged from its base version")
        try:
            text = target.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            errors.append(f"the target is not UTF-8: {exc}")
        else:
            draft = version_file(root, 0).read_text(encoding="utf-8")
            errors.extend(lint(text, draft, find_validator(root)))
            if not errors:
                errors.extend(guard_against_base(root, entry, text))
    entry["attempts"] = entry.get("attempts", 0) + 1
    if errors:
        entry.update(status="lint_failed", lint_errors=errors[:MAX_REPORTED])
        save(root, state)
        emit({"version": n, "errors": errors[:MAX_REPORTED], "restored": restored})
        return 2
    entry.update(status="edited", sha256=sha256_file(target), edited_at=now())
    entry.pop("lint_errors", None)
    shutil.copyfile(target, snapshot_file(root, n))
    save(root, state)
    emit({"version": n, "status": "edited", "restored": restored})
    return 0


def cmd_fail_version(args) -> int:
    root, state = load(args.work_root)
    entry = entry_for(state, args.version)
    if entry["status"] not in ("editing", "lint_failed"):
        raise Failure(f"v_{args.version} is {entry['status']}; only an open edit can be failed")
    entry.update(status="failed", reason=args.reason, failed_at=now())
    save(root, state)
    emit({"version": args.version, "status": "failed"})
    return 0


def cmd_lint(args) -> int:
    if args.work_root:
        if args.version is None:
            raise Failure("--version is required with --work-root")
        root, _ = load(args.work_root)
        text = version_file(root, args.version).read_text(encoding="utf-8")
        draft = version_file(root, 0).read_text(encoding="utf-8")
        validator = find_validator(root)
    elif args.file and args.draft:
        text = Path(args.file).read_text(encoding="utf-8")
        draft = Path(args.draft).read_text(encoding="utf-8")
        validator = find_validator(None)
    else:
        raise Failure("use --work-root with --version, or --file with --draft")
    errors = lint(text, draft, validator)
    emit({"errors": errors[:MAX_REPORTED], "mermaid_parser": "on" if validator else "off"})
    return 2 if errors else 0


def cmd_best_version(args) -> int:
    _, state = load(args.work_root)
    best = best_version(state)
    print(best if best is not None else 0)
    return 0


def remaining_issues(root: Path, version: int) -> List[str]:
    lines = ["", "## Open issues in the published version", ""]
    try:
        claims = read_json(eval_dir(root, version) / "correctness.json").get("claims", [])
        quality = read_json(eval_dir(root, version) / "quality.json")
    except Failure:
        return lines + ["Evaluation files are unavailable."]
    verdicts = [str(claim.get("verdict", "")).upper() for claim in claims if isinstance(claim, dict)]
    lines.append(
        f"- Claims: {verdicts.count('CONTRADICTED')} contradicted, "
        f"{verdicts.count('UNSUPPORTED')} unsupported, {verdicts.count('PARTIAL')} partial of {len(verdicts)} checked"
    )
    rank = {"high": 0, "medium": 1, "low": 2}
    gaps = [gap for gap in quality.get("gaps", []) if isinstance(gap, dict)]
    gaps.sort(key=lambda gap: rank.get(str(gap.get("priority", "")).lower(), 3))
    for gap in gaps[:8]:
        lines.append(
            f"- [{gap.get('priority', '-')}] {gap.get('dimension', '-')} / {gap.get('section', '-')}: {gap.get('issue', '')}"
        )
    return lines


def render_report(root: Path, state: dict, result: dict) -> str:
    def cell(value) -> str:
        return "-" if value is None else str(value)

    origin = f"from v_{result['version']}" if result["version"] is not None else "(CLI draft unchanged)"
    application = f" (application {state['application_id']})" if state.get("application_id") else ""
    lines = [
        "# PHP FSD refinement report",
        "",
        f"- Project: {state['project_id']}{application}",
        f"- Status: {result['status']}",
        f"- Published: {result['output']} {origin}",
        f"- Overall: {cell(result['overall'])} / 10 (threshold {state['threshold']})",
        "",
        "| Version | Base | Status | Overall | " + " | ".join(key.capitalize() for key in WEIGHTS) + " |",
        "|" + "---|" * (4 + len(WEIGHTS)),
    ]
    for item in result["versions"]:
        scores = item.get("scores") or {}
        base = "-" if item.get("base") is None else f"v_{item['base']}"
        cells = [f"v_{item['version']}", base, item["status"], cell(item.get("overall"))]
        cells += [cell(scores.get(key)) for key in WEIGHTS]
        lines.append("| " + " | ".join(cells) + " |")
    if result["version"] is not None:
        lines += remaining_issues(root, result["version"])
    return "\n".join(lines) + "\n"


def cmd_publish(args) -> int:
    root, state = load(args.work_root)
    output = publish_target(root, args.output)
    if str(output) != state["output"]:
        raise Failure(f"output must be {state['output']}, where init published the draft")

    status = args.status
    version = None
    if not status.startswith("passthrough_"):
        version = args.version if args.version is not None else best_version(state)
        if version is None and status != "loop_error":
            raise Failure("no scored version to publish; publish a passthrough status instead")
    if version is not None:
        if entry_for(state, version)["status"] != "scored":
            raise Failure(f"v_{version} is {state['versions'][str(version)]['status']}; only scored versions are published")
        restore_tampered(root, state)
    metrics_path = publish_document(root, state, output, status, version)

    result = {
        "status": status,
        "output": str(output),
        "metrics": str(metrics_path),
        "version": version,
        "overall": overall_of(state, version) if version is not None else None,
        "threshold": state["threshold"],
        "work_root": str(root),
        "versions": version_summary(state),
        "published_at": now(),
    }
    state["published"] = result
    save(root, state)
    write_json(root / "result.json", result)
    write_atomic(root / "report.md", render_report(root, state, result).encode("utf-8"))
    emit(result)
    return 0


def cmd_status(args) -> int:
    _, state = load(args.work_root)
    best = best_version(state)
    emit(
        {
            "project_id": state["project_id"],
            "threshold": state["threshold"],
            "max_iterations": state["max_iterations"],
            "evidence": state["evidence"].get("status"),
            "best_version": best,
            "versions": version_summary(state),
            "published": state.get("published"),
        }
    )
    return 0


def cmd_domain_scan(args) -> int:
    try:
        text = Path(args.file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise Failure(f"cannot read {args.file}: {exc}")
    hits = domain_hits(text)
    emit({"total": len(hits), "hits": hits[:MAX_SCAN_HITS]})
    return 0


LOCAL_REFINED_PATH = Path("comprehend/functional_doc/refined/Latest_fsd.md")


def parse_raw_arguments(raw: str) -> Dict[str, str]:
    """Read `key=value` tokens, or exactly three words: project_id input output."""
    try:
        words = shlex.split(raw)
    except ValueError:
        words = raw.split()
    found: Dict[str, str] = {}
    positional: List[str] = []
    for word in words:
        key, sep, value = word.partition("=")
        if sep and re.fullmatch(r"[a-z_]+", key):
            found[key] = value
        else:
            positional.append(word)
    if not found and len(positional) == 3:
        found = dict(zip(("project_id", "input", "output"), positional))
    return found


def discover_local_draft(root: Path) -> Optional[Path]:
    """Newest CLI draft: the pod-style input file, else the highest published FSD version."""
    pod_style = root / ".legacyleap" / "fsd-input" / "Draft_fsd.md"
    if pod_style.is_file():
        return pod_style
    base = root / "comprehend" / "functional_doc"
    versions = []
    for folder in base.glob("v_*"):
        number = folder.name[2:]
        if number.isdigit() and (folder / "Latest_fsd.md").is_file():
            versions.append((int(number), folder / "Latest_fsd.md"))
    if versions:
        return max(versions)[1]
    plain = base / "Latest_fsd.md"
    return plain if plain.is_file() else None


def discover_local_project_id(root: Path) -> str:
    """The one project folder FSD generation left behind, else the workspace name."""
    scratch = root / ".legacyleap" / "fsd-output"
    names = sorted(p.name for p in scratch.iterdir() if p.is_dir() and not p.name.startswith("app_")) if scratch.is_dir() else []
    return names[0] if len(names) == 1 else root.name


def local_metadata(root: Path) -> dict:
    try:
        data = json.loads((root / ".legacyleap" / "metadata.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def discover_local_source(root: Path) -> str:
    """The legacy source tree, found the way the Java fsd-refine orchestrator finds it."""
    candidates = [local_metadata(root).get("legacy_code", ""), "legacy_code"]
    for candidate in candidates:
        if candidate and (root / candidate).is_dir():
            return str((root / candidate).resolve())
    return ""


def discover_local_mcm(root: Path) -> str:
    reports = local_metadata(root).get("scan_assessment_reports") or "scan_assessment_reports"
    path = root / reports / "meta_cognitive_model.json"
    return str(path.resolve()) if path.is_file() else ""


def cmd_resolve_input(args) -> int:
    """Turn whatever the caller typed into init arguments, filling gaps from the workspace."""
    root = Path(args.root).resolve()
    values = parse_raw_arguments(args.raw or "")
    sources: Dict[str, str] = {key: "arguments" for key in values}
    if not values.get("input"):
        draft = discover_local_draft(root)
        if draft is not None:
            values["input"] = str(draft)
            sources["input"] = "found in workspace"
    if not values.get("output"):
        values["output"] = str(root / LOCAL_REFINED_PATH)
        sources["output"] = "workspace default"
    if not values.get("project_id"):
        values["project_id"] = discover_local_project_id(root)
        sources["project_id"] = "workspace"
    if not values.get("input") or not Path(values["input"]).is_file():
        raise Failure(
            "no FSD draft to refine. Looked for .legacyleap/fsd-input/Draft_fsd.md and "
            "comprehend/functional_doc/v_<n>/Latest_fsd.md under "
            f"{root}. Run the fsd command first, or pass input=<path to the draft>.",
            2,
        )
    for key, finder in (("source", discover_local_source), ("mcm", discover_local_mcm)):
        if not values.get(key):
            found = finder(root)
            if found:
                values[key] = found
                sources[key] = "found in workspace"
    keep = ("project_id", "application_id", "input", "output", "threshold", "max_iterations", "source", "mcm")
    emit({**{key: values[key] for key in keep if values.get(key)}, "sources": sources})
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="State machine for the php-fsd-refine agent.")
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, handler, help_text: str, version: bool = False) -> argparse.ArgumentParser:
        command = sub.add_parser(name, help=help_text)
        command.add_argument("--work-root", required=True)
        if version:
            command.add_argument("--version", type=int, required=True)
        command.set_defaults(handler=handler)
        return command

    command = add("init", cmd_init, "start a run from the CLI draft and publish the draft provisionally")
    command.add_argument("--input", required=True)
    command.add_argument("--output", required=True)
    command.add_argument("--project-id", required=True)
    command.add_argument("--application-id", default="")
    command.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    command.add_argument("--max-iterations", type=int, default=DEFAULT_MAX_ITERATIONS)
    command.add_argument("--source", default="", help="legacy source tree on disk (the flow copies it to /app/legacy_code)")
    command.add_argument("--mcm", default="", help="meta_cognitive_model.json from the scan")
    add("check-evidence", cmd_check_evidence, "validate evidence.json; exit 3 when the project is not PHP")
    add("begin-eval", cmd_begin_eval, "open an evaluation round for one version", version=True)
    add("score", cmd_score, "score a version from its two evaluations; exit 2 names evaluators to rerun", version=True)
    command = add("eval-failed", cmd_eval_failed, "record that a version could not be evaluated", version=True)
    command.add_argument("--reason", default="")
    add("next-step", cmd_next_step, "print 'edit' or 'publish <status>'")
    add("begin-edit", cmd_begin_edit, "copy the best version into the next one for the editor")
    add("end-edit", cmd_end_edit, "check the editor's version; exit 2 lists what to fix", version=True)
    command = add("fail-version", cmd_fail_version, "abandon an edit that could not pass end-edit", version=True)
    command.add_argument("--reason", default="")
    add("best-version", cmd_best_version, "print the best scored version (0 when none)")
    command = add("publish", cmd_publish, "write the chosen version to the output path with its metrics sidecar")
    command.add_argument("--output", required=True)
    command.add_argument("--status", required=True, choices=PUBLISH_STATUSES)
    command.add_argument("--version", type=int)
    add("status", cmd_status, "print a summary of the run")

    command = sub.add_parser("resolve-input", help="work out init arguments from typed text and the local workspace")
    command.add_argument("--raw", default="", help="the text the caller typed; may be empty")
    command.add_argument("--root", default=".")
    command.set_defaults(handler=cmd_resolve_input)

    command = sub.add_parser("domain-scan", help="list code identifiers and framework talk in a document's prose")
    command.add_argument("--file", required=True)
    command.set_defaults(handler=cmd_domain_scan)

    command = sub.add_parser("lint", help="check a version (or any file) against the draft")
    command.add_argument("--work-root")
    command.add_argument("--version", type=int)
    command.add_argument("--file")
    command.add_argument("--draft")
    command.set_defaults(handler=cmd_lint)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except Failure as exc:
        print(f"error: {exc}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
